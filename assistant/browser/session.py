"""One long-lived browser ALINA drives like a person would.

The browser is deliberately persistent: it keeps a profile directory, so a
site you logged into once stays logged in for later tasks. That is what makes
"look at my GitLab issues" possible without handling your password at all.

Playwright is imported lazily and every call goes through a small surface, so
the rest of ALINA - and every test - can work against a stand-in instead of a
real browser.
"""

import concurrent.futures
import contextvars
import functools
import ipaddress
import logging
import queue
import re
import threading
import time
import urllib.parse
from pathlib import Path

from assistant import call_context
from assistant import paths as _paths
from assistant.config import get_setting
from assistant.reliability import lifecycle

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

# The logged-in profile lives here. Treat it like a password store. It is
# user state: on an installed copy it resolves under the writable profile.
PROFILE_DIR = _paths.data_root() / "browser_profile"

# How long to wait for a page to settle before reading it.
DEFAULT_TIMEOUT_MS = 20_000

# Default discovery window returned to models. Full bounded scan is larger so
# targeted queries, pagination, and find() can still locate elements beyond 60.
MAX_ELEMENTS = 60
MAX_SCAN_ELEMENTS = 400

# What counts as something a person could interact with.
INTERACTIVE_SELECTOR = (
    "a[href], button, input:not([type=hidden]), textarea, select, "
    "[role=button], [role=link], [role=tab], [role=menuitem], "
    "[role=combobox], [role=listbox], [role=option], [role=switch], "
    "[role=checkbox], [role=searchbox], [role=textbox], [contenteditable=true]"
)

# Sensitive field detectors: never fill or echo these values.
_SENSITIVE_AUTOCOMPLETE = frozenset({
    "current-password", "new-password", "one-time-code",
    "cc-number", "cc-csc", "cc-exp", "cc-exp-month", "cc-exp-year",
})
_SENSITIVE_LABEL_RE = re.compile(
    r"\b(?:password|passwd|passcode|cvv|cvc|security\s+code|pin\s+code|"
    r"api\s*key|access\s*token|secret\s*key|one[- ]time\s+code|otp)\b",
    re.IGNORECASE,
)
_LOGIN_URL_RE = re.compile(
    r"(?:^|/)(?:log[-_]?in|sign[-_]?in|signin|auth|oauth2?|sso|verify)(?:/|$|[?#])",
    re.IGNORECASE,
)
_LOGIN_HEADING_RE = re.compile(
    r"\b(?:sign\s+in|log\s+in|login|single\s+sign[- ]on|authenticate|"
    r"verify\s+your\s+identity)\b",
    re.IGNORECASE,
)
_STRONG_GATE_RE = re.compile(
    r"\b(?:two[- ]factor|2fa|verify\s+it['’]s\s+you|enter\s+(?:the\s+)?verification\s+code|"
    r"one[- ]time\s+password|authentication\s+code|multi[- ]factor)\b",
    re.IGNORECASE,
)
_METADATA_HOST_IPS = frozenset({"169.254.169.254", "100.100.100.200", "fd00:ec2::254"})
_BLOCKED_HOSTNAMES = frozenset({
    "metadata.google.internal", "metadata.goog",
    "metadata.tencentyun.com", "instance-data", "metadata",
})


class BrowserUnavailable(Exception):
    """Playwright or its browser is not installed or usable."""


class BlockedBrowserUrlError(ValueError):
    """The target URL uses a disallowed scheme or protected metadata host."""


class AmbiguousElementError(LookupError):
    """Multiple interactive elements matched; refusing to guess."""

    def __init__(self, target, candidates, match_kind="ambiguous"):
        self.target = target
        self.match_kind = match_kind
        self.candidates = [
            {
                "index": c["index"],
                "role": c["role"],
                "label": c["label"],
                "context": c.get("context", ""),
            }
            for c in candidates[:8]
        ]
        summary = "; ".join(
            f"[{c['index']}] {c['role']}: {c['label']}"
            + (f" ({c['context']})" if c["context"] else "")
            for c in self.candidates
        )
        extra = f" (+{len(candidates) - len(self.candidates)} more)" if len(candidates) > len(self.candidates) else ""
        super().__init__(
            f"Multiple ({len(candidates)}) {match_kind} matches for '{target}'. "
            f"Specify an index or exact label: {summary}{extra}"
        )


class StaleElementError(LookupError):
    """A referenced element is detached or invalidated by page changes."""

    def __init__(self, target, detail="The page changed; refresh elements and retry."):
        self.target = target
        super().__init__(f"Stale element reference for '{target}': {detail}")


class TargetNotActionableError(LookupError):
    """The matched element exists but is hidden, disabled, or obscured."""

    def __init__(self, target, reason):
        self.target = target
        self.reason = reason
        super().__init__(f"Target '{target}' is not actionable: {reason}")


class PartialFormError(LookupError):
    """A form stopped after updating one or more earlier fields."""

    def __init__(self, message, completed, failed):
        self.completed = list(completed)
        self.failed = failed
        super().__init__(message)


# A wedged Playwright call must fail, not freeze the task forever. Every
# legitimate single op finishes far inside this (Playwright's own timeouts
# are ~20s); anything slower means the browser side is dead.
DEFAULT_WORKER_TIMEOUT = 120.0


def _validate_browser_url(url: str) -> str:
    """Validate URL scheme and block metadata/non-http targets before navigation."""
    raw = str(url or "").strip()
    if not raw:
        raise BlockedBrowserUrlError("URL cannot be empty.")
    if "://" not in raw:
        scheme_match = re.match(r"^([a-zA-Z][a-zA-Z0-9+.-]*):(.*)$", raw)
        if scheme_match:
            after_colon = scheme_match.group(2).split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
            if not after_colon.isdigit():
                raise BlockedBrowserUrlError(
                    f"Blocked browser navigation scheme '{scheme_match.group(1).lower()}:'. "
                    "Only http and https are allowed."
                )
        raw = "https://" + raw
    try:
        parsed = urllib.parse.urlparse(raw)
    except ValueError as error:
        raise BlockedBrowserUrlError(f"Malformed URL: {error}") from error
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        raise BlockedBrowserUrlError(
            f"Blocked browser navigation scheme '{scheme}:'. Only http and https are allowed."
        )
    hostname = (parsed.hostname or "").strip().lower()
    if not hostname:
        raise BlockedBrowserUrlError("URL is missing a hostname.")
    if hostname in _BLOCKED_HOSTNAMES or hostname in _METADATA_HOST_IPS:
        raise BlockedBrowserUrlError(f"Blocked protected metadata destination '{hostname}'.")
    try:
        ip = ipaddress.ip_address(hostname)
    except ValueError:
        ip = None
    if ip is not None and (str(ip) in _METADATA_HOST_IPS or (ip.is_link_local and str(ip).startswith("169.254."))):
        raise BlockedBrowserUrlError(f"Blocked protected metadata address '{hostname}'.")
    return raw


class _BrowserThread:
    """Runs every Playwright call on one dedicated thread.

    Playwright's sync API must be used from the thread that created it, but
    task steps run on pooled executor workers that change from step to step.
    Every BrowserSession method below funnels through call(), so creation and
    use always share a thread no matter who asks. Calls made from the worker
    itself (nested helpers like find() inside click()) run inline.
    """

    def __init__(self, timeout=DEFAULT_WORKER_TIMEOUT, cleanup=None):
        self._timeout = timeout
        self._cleanup = cleanup
        self._thread = None
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._queue = queue.Queue(maxsize=32)

    def _worker(self, pending, stop):
        name = f"browser:{id(pending)}"
        try:
            while not stop.is_set():
                try:
                    future, context, func, args, kwargs = pending.get(timeout=0.1)
                except queue.Empty:
                    continue
                if stop.is_set():
                    future.cancel()
                    break
                if not future.set_running_or_notify_cancel():
                    continue
                try:
                    context.run(call_context.check_cancelled)
                    future.set_result(context.run(func, *args, **kwargs))
                except BaseException as error:
                    future.set_exception(error)
        finally:
            while True:
                try:
                    pending.get_nowait()[0].cancel()
                except queue.Empty:
                    break
            try:
                if self._cleanup:
                    self._cleanup()
            finally:
                lifecycle.unregister(name, threading.current_thread())

    def _ensure(self):
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._queue = queue.Queue(maxsize=32)
                self._stop = threading.Event()
                self._thread = threading.Thread(
                    target=self._worker, args=(self._queue, self._stop),
                    daemon=True, name="vave-browser")
                lifecycle.start_thread(f"browser:{id(self._queue)}", self._thread, self._stop.set)
            elif self._stop.is_set():
                raise BrowserUnavailable("Previous browser session is still stopping.")
            return self._thread

    def close(self):
        with self._lock:
            worker = self._thread
            self._stop.set()
        if worker and worker is not threading.current_thread():
            worker.join(timeout=5)
            if worker.is_alive():
                raise TimeoutError("Browser cleanup still pending; effects uncertain.")

    def call(self, func, *args, timeout=None, **kwargs):
        call_context.check_cancelled()
        with self._lock:
            worker = self._ensure()
            if threading.current_thread() is worker:
                return func(*args, **kwargs)
            future = concurrent.futures.Future()
            try:
                self._queue.put_nowait((future, contextvars.copy_context(), func, args, kwargs))
            except queue.Full:
                raise BrowserUnavailable("Browser request queue is full.") from None
        limit = self._timeout if timeout is None else timeout
        deadline = time.monotonic() + float(limit)
        while True:
            call_context.check_cancelled()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                if future.done():
                    return future.result()
                future.cancel()
                with self._lock:
                    if self._thread is worker:
                        self._stop.set()
                        # Stateless workers can restart with a separate queue.
                        # Profile owners must finish cleanup before reuse.
                        if self._cleanup is None:
                            self._thread = None
                raise concurrent.futures.TimeoutError(
                    f"Browser worker exceeded {limit}s; effects uncertain.") from None
            wait_slice = min(remaining, 0.2)
            try:
                return future.result(timeout=wait_slice)
            except concurrent.futures.TimeoutError:
                if future.done():
                    return future.result()
                try:
                    call_context.check_cancelled()
                except BaseException:
                    future.cancel()
                    raise


def _on_browser_thread(method):
    """Run a BrowserSession method on the session's worker thread."""
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        try:
            return self._worker.call(lambda: method(self, *args, **kwargs))
        except concurrent.futures.TimeoutError:
            # Handles are bonded to the dead worker; drop them so the next
            # start() relaunches instead of driving a corpse cross-thread.
            if not isinstance(self._worker, _BrowserThread):
                self._abandon_browser()
            raise
    return wrapper


class BrowserSession:
    """A running browser, its current page, and the elements ALINA can see."""

    def __init__(self, headless=None, profile_dir=None, timeout_ms=DEFAULT_TIMEOUT_MS,
                 max_elements=MAX_ELEMENTS):
        self.headless = (get_setting("browser_headless", False)
                         if headless is None else headless)
        self.profile_dir = Path(profile_dir or PROFILE_DIR)
        self.timeout_ms = timeout_ms
        self.max_elements = max(1, int(max_elements))
        self._playwright = None
        self._context = None
        self._page = None
        self._page_epoch = 0
        self._element_scope = None
        self._all_elements = []
        self._elements = []
        self._last_discovery_meta = {
            "total": 0, "returned": 0, "offset": 0, "limit": self.max_elements,
            "truncated": False, "remaining": 0, "query": "", "scan_capped": False,
        }
        self._last_form_report = None
        self._lock = threading.RLock()
        self._worker = _BrowserThread(cleanup=self._close_handles)

    # -- lifecycle ----------------------------------------------------------

    @property
    def started(self):
        return self._page is not None

    def discovery_info(self):
        """Metadata from the most recent element discovery call."""
        return dict(self._last_discovery_meta)

    def last_form_report(self):
        """Structured summary from the most recent fill_form call (no secrets)."""
        return dict(self._last_form_report) if self._last_form_report else None

    def _invalidate_elements(self, bump_epoch=True):
        if bump_epoch:
            self._page_epoch += 1
        self._element_scope = None
        self._all_elements = []
        self._elements = []

    def _current_scope(self, page):
        try:
            url = page.url
        except Exception:
            url = ""
        return (id(page), url, self._page_epoch)

    def _ensure_active_page(self):
        """Return a live page, recovering if the previous tab was closed."""
        page = self._page
        if page is not None:
            try:
                closed = page.is_closed() if hasattr(page, "is_closed") else False
            except Exception:
                closed = True
            if not closed:
                return page
            self._invalidate_elements()
            if self._context is not None and hasattr(self._context, "pages"):
                live = [
                    p for p in self._context.pages
                    if not (hasattr(p, "is_closed") and p.is_closed())
                ]
                if live:
                    self._page = live[-1]
                    return self._page
            self._page = None
            raise BrowserUnavailable("The active browser tab was closed.")
        return self.start()

    def _abandon_browser(self):
        """Drop handles bonded to a dead worker so start() relaunches."""
        self._playwright = None
        self._context = None
        self._page = None
        self._invalidate_elements()

    @_on_browser_thread
    def start(self):
        """Open the browser if it is not already open. Returns the page."""
        with self._lock:
            if self._page is not None:
                try:
                    if not (hasattr(self._page, "is_closed") and self._page.is_closed()):
                        return self._page
                except Exception:
                    logger.debug("Checking active browser page failed; resetting handle.", exc_info=True)
                self._page = None
                self._invalidate_elements()

            try:
                from playwright.sync_api import sync_playwright
            except ImportError as error:
                raise BrowserUnavailable(
                    "Playwright is not installed. Run: pip install playwright "
                    "&& python -m playwright install chromium"
                ) from error

            self.profile_dir.mkdir(parents=True, exist_ok=True)
            self._playwright = sync_playwright().start()

            cdp_url = get_setting("browser_cdp_url", "http://127.0.0.1:9222")
            connected_via_cdp = False

            if cdp_url:
                try:
                    import urllib.request
                    _validate_browser_url(str(cdp_url))
                    # Non-blocking ping to verify if an active browser is listening on CDP port
                    req = urllib.request.Request(f"{str(cdp_url).rstrip('/')}/json/version")
                    with urllib.request.urlopen(req, timeout=0.3):
                        pass
                    browser_instance = self._playwright.chromium.connect_over_cdp(cdp_url)
                    if browser_instance.contexts:
                        self._context = browser_instance.contexts[0]
                    else:
                        self._context = browser_instance.new_context(
                            viewport={"width": 1280, "height": 900},
                            ignore_https_errors=False,
                        )
                    connected_via_cdp = True
                    logger.info(f"[BrowserSession] Attached to active daily browser via CDP at {cdp_url}")
                except Exception as e:
                    logger.debug(f"[BrowserSession] CDP attach skipped ({e}), falling back to persistent profile.")

            if not connected_via_cdp:
                try:
                    self._context = self._playwright.chromium.launch_persistent_context(
                        user_data_dir=str(self.profile_dir),
                        headless=self.headless,
                        viewport={"width": 1280, "height": 900},
                        ignore_https_errors=False,
                        args=["--disable-blink-features=AutomationControlled"],
                    )
                except Exception as error:
                    self.close()
                    raise BrowserUnavailable(
                        f"Could not start Chromium: {error}. "
                        "Run: python -m playwright install chromium"
                    ) from error

            self._context.set_default_timeout(self.timeout_ms)
            self._page = (self._context.pages[0] if self._context.pages
                          else self._context.new_page())
            self._invalidate_elements()
            return self._page

    def close(self):
        self._worker.close()

    def _close_handles(self):
        """Shut the browser down. The profile, and its logins, survive."""
        with self._lock:
            for closer in (self._context,):
                try:
                    if closer is not None:
                        closer.close() if hasattr(closer, "close") else closer.stop()
                except Exception:
                    logger.debug("Browser did not close cleanly", exc_info=True)

            if self._playwright is not None:
                try:
                    self._playwright.stop()
                except Exception:
                    logger.debug("Best-effort step failed; continuing.", exc_info=True)

            self._playwright = None
            self._context = None
            self._page = None
            self._invalidate_elements()

    # -- moving around ------------------------------------------------------

    @_on_browser_thread
    def goto(self, url):
        safe_url = _validate_browser_url(url)
        page = self._ensure_active_page()
        if self._context is not None and hasattr(self._context, "set_default_timeout"):
            self._context.set_default_timeout(self.timeout_ms)
        page.goto(safe_url, wait_until="domcontentloaded")
        self._invalidate_elements()
        self._settle()
        return self.describe()

    @_on_browser_thread
    def back(self):
        page = self._ensure_active_page()
        if self._context is not None and hasattr(self._context, "set_default_timeout"):
            self._context.set_default_timeout(self.timeout_ms)
        page.go_back(wait_until="domcontentloaded")
        self._invalidate_elements()
        self._settle()
        return self.describe()

    @_on_browser_thread
    def _settle(self):
        """Give the page a moment to finish rendering, without hanging on it."""
        try:
            if self._page is not None:
                self._page.wait_for_load_state("networkidle", timeout=3000)
        except Exception:
            logger.debug("Best-effort settle skipped; continuing.", exc_info=True)

    # -- looking ------------------------------------------------------------

    @_on_browser_thread
    def describe(self):
        """Where we are: URL and title."""
        page = self._ensure_active_page()
        return {"url": page.url, "title": page.title()}

    # Where the actual content usually lives, in order of preference. Reading
    # the whole body means reading the navigation, the cookie banner and the
    # footer too, which crowds out the part that answers the question.
    CONTENT_SELECTORS = ("main", "[role=main]", "article", "#links", "#content")

    @_on_browser_thread
    def read_text(self, limit=3000):
        """The readable text of the page, trimmed to fit a prompt."""
        page = self._ensure_active_page()
        text = ""

        for selector in self.CONTENT_SELECTORS:
            try:
                region = page.query_selector(selector)
                if region is not None and region.is_visible():
                    text = region.inner_text()
                    if len(text.split()) > 20:
                        break
            except Exception:
                continue

        if len(text.split()) <= 20:
            try:
                text = page.inner_text("body")
            except Exception:
                text = page.content()

        collapsed = " ".join(text.split())
        if len(collapsed) > limit:
            collapsed = collapsed[:limit] + " ... [trimmed]"
        return collapsed

    def _scan_elements(self, page):
        """Extract visible, enabled interactive elements via one batch JS evaluate.

        Avoids ~10-15 Playwright IPC round trips per element (2,150ms -> ~70ms
        on 75 elements). Keeps the first MAX_SCAN_ELEMENTS handles bounded and
        records ``_scan_capped`` when more interactive elements exist in DOM.
        """
        meta = None
        try:
            meta = page.evaluate(
                """({sel, maxScan}) => {
                    const roleMap = {a: 'link', button: 'button', input: 'input', textarea: 'textbox', select: 'dropdown'};
                    const norm = s => String(s || '').replace(/\\s+/g, ' ').trim();
                    const nodes = Array.from(document.querySelectorAll(sel));
                    const items = [];
                    let scanCapped = false;
                    const labelFor = (node) => {
                        const al = norm(node.getAttribute('aria-label'));
                        if (al) return al;
                        const alb = norm(node.getAttribute('aria-labelledby'));
                        if (alb) {
                            const ref = norm(alb.split(/\\s+/).map(id => document.getElementById(id)).filter(Boolean).map(el => el.innerText || el.textContent || '').join(' '));
                            if (ref) return ref;
                        }
                        if (node.labels && node.labels.length) {
                            const lb = norm(Array.from(node.labels, l => l.innerText || l.textContent || '').join(' '));
                            if (lb) return lb;
                        }
                        for (const attr of ['placeholder', 'value', 'title', 'name']) {
                            const v = norm(node.getAttribute(attr));
                            if (v) return v;
                        }
                        return norm(node.innerText || node.textContent || '');
                    };
                    const contextFor = (node) => {
                        const owner = node.closest('form, section, article, dialog, [role=dialog], li, tr, fieldset');
                        if (!owner) return '';
                        const lbl = owner.getAttribute('aria-label') || (owner.querySelector('legend, h1, h2, h3, h4')?.textContent || '');
                        return norm(lbl).slice(0, 40);
                    };
                    const isVisible = (node) => {
                        const style = window.getComputedStyle(node);
                        if (!style || style.display === 'none' || style.visibility === 'hidden' || parseFloat(style.opacity || '1') === 0) return false;
                        const rect = node.getBoundingClientRect();
                        return rect.width > 0 && rect.height > 0;
                    };
                    for (let i = 0; i < nodes.length; i++) {
                        const node = nodes[i];
                        if (!isVisible(node)) continue;
                        if (node.hasAttribute('disabled') || (node.getAttribute('aria-disabled') || '').toLowerCase() === 'true') continue;
                        const label = labelFor(node);
                        if (!label) continue;
                        if (items.length >= maxScan) {
                            scanCapped = true;
                            break;
                        }
                        const tag = (node.tagName || '').toLowerCase();
                        const role = node.getAttribute('role') || roleMap[tag] || tag || 'element';
                        const visText = (tag === 'input' || tag === 'textarea' || tag === 'select') ? '' : norm(node.innerText || '');
                        items.push({
                            domIndex: i,
                            role,
                            label: label.slice(0, 80),
                            text: (visText && visText.toLowerCase() !== label.toLowerCase()) ? visText.slice(0, 80) : '',
                            context: contextFor(node),
                        });
                    }
                    return {items, scanCapped};
                }""",
                {"sel": INTERACTIVE_SELECTOR, "maxScan": MAX_SCAN_ELEMENTS},
            )
        except Exception:
            logger.debug("Batch element scan failed; falling back to per-handle scan.", exc_info=True)

        if isinstance(meta, dict) and isinstance(meta.get("items"), list):
            handles = page.query_selector_all(INTERACTIVE_SELECTOR)
            found = []
            for entry in meta["items"]:
                dom_idx = entry.get("domIndex", -1)
                if not (0 <= dom_idx < len(handles)):
                    continue
                found.append({
                    "index": len(found) + 1,
                    "role": entry["role"],
                    "label": entry["label"],
                    "text": entry.get("text", ""),
                    "context": entry.get("context", ""),
                    "handle": handles[dom_idx],
                })
            self._all_elements = found
            self._element_scope = self._current_scope(page)
            self._scan_capped = bool(meta.get("scanCapped"))
            return found

        # Fallback for fake/mock pages that do not implement batch page.evaluate().
        found = []
        scan_capped = False
        for handle in page.query_selector_all(INTERACTIVE_SELECTOR):
            try:
                if not handle.is_visible():
                    continue
                if handle.get_attribute("disabled") is not None or (
                    handle.get_attribute("aria-disabled") or ""
                ).lower() == "true":
                    continue
                label = _label_for(handle)
                if not label:
                    continue
                if len(found) >= MAX_SCAN_ELEMENTS:
                    scan_capped = True
                    break
                vis_text = _visible_text_for(handle)
                found.append({
                    "index": len(found) + 1,
                    "role": _role_for(handle),
                    "label": label[:80],
                    "text": vis_text[:80] if vis_text and vis_text.lower() != label.lower() else "",
                    "context": _context_for(handle),
                    "handle": handle,
                })
            except Exception:
                continue
        self._all_elements = found
        self._element_scope = self._current_scope(page)
        self._scan_capped = scan_capped
        return found

    @_on_browser_thread
    def elements(self, refresh=True, query=None, offset=0, limit=None):
        """Numbered interactive elements with explicit pagination & filtering."""
        page = self._ensure_active_page()
        scope = self._current_scope(page)
        if refresh or not self._all_elements or self._element_scope != scope:
            self._scan_elements(page)

        q = str(query or "").strip().lower()
        pool = self._all_elements
        if q:
            pool = [
                item for item in pool
                if q in item["label"].lower()
                or q in item["role"].lower()
                or q in item.get("text", "").lower()
                or q in item.get("context", "").lower()
            ]

        start = max(0, int(offset or 0))
        effective_limit = self.max_elements if limit is None else max(1, min(int(limit), MAX_SCAN_ELEMENTS))
        page_slice = pool[start:start + effective_limit]
        remaining = max(0, len(pool) - (start + len(page_slice)))

        self._last_discovery_meta = {
            "total": len(pool),
            "returned": len(page_slice),
            "offset": start,
            "limit": effective_limit,
            "truncated": remaining > 0 or getattr(self, "_scan_capped", False),
            "remaining": remaining,
            "query": q,
            "scan_capped": bool(getattr(self, "_scan_capped", False)),
        }
        self._elements = page_slice
        return page_slice

    def _verify_handle_live(self, item, target):
        """Verify element is still connected, visible, enabled, and semantically unchanged."""
        handle = item.get("handle")
        if handle is None:
            return
        try:
            connected = handle.evaluate("node => Boolean(node && node.isConnected)")
        except Exception as error:
            raise StaleElementError(target, f"element could not be checked ({error})") from error
        if not connected:
            self._invalidate_elements()
            raise StaleElementError(target, "element is no longer attached to the DOM.")
        try:
            if not handle.is_visible():
                raise TargetNotActionableError(item["label"], "element is hidden.")
            if handle.get_attribute("disabled") is not None or (
                handle.get_attribute("aria-disabled") or ""
            ).lower() == "true":
                raise TargetNotActionableError(item["label"], "element is disabled.")
            live_label = _label_for(handle)
            expected_label = str(item.get("label") or "")[:80]
            if (
                item.get("role") not in ("input", "textbox", "searchbox", "combobox")
                and isinstance(live_label, str)
                and live_label
                and expected_label
                and live_label[:80].lower() != expected_label.lower()
            ):
                self._invalidate_elements()
                raise StaleElementError(
                    target,
                    f"element changed from '{expected_label}' to '{live_label[:80]}'.",
                )
        except (StaleElementError, TargetNotActionableError):
            raise
        except Exception as error:
            raise StaleElementError(target, str(error)) from error

    def _dom_match_count(self, page, wanted: str, mode: str = "exact") -> int:
        """Count visible enabled matches across the full DOM when scan was capped."""
        try:
            return int(page.evaluate(
                """({sel, wanted, mode}) => {
                    const roleMap = {a: 'link', button: 'button', input: 'input', textarea: 'textbox', select: 'dropdown'};
                    const norm = s => String(s || '').replace(/\\s+/g, ' ').trim().toLowerCase();
                    const contextFor = (node) => {
                        const owner = node.closest('form, section, article, dialog, [role=dialog], li, tr, fieldset');
                        if (!owner) return '';
                        const lbl = owner.getAttribute('aria-label') || (owner.querySelector('legend, h1, h2, h3, h4')?.textContent || '');
                        return norm(lbl).slice(0, 40);
                    };
                    let count = 0;
                    for (const node of document.querySelectorAll(sel)) {
                        const style = window.getComputedStyle(node);
                        if (!style || style.display === 'none' || style.visibility === 'hidden' || parseFloat(style.opacity || '1') === 0) continue;
                        const rect = node.getBoundingClientRect();
                        if (rect.width <= 0 || rect.height <= 0) continue;
                        if (node.hasAttribute('disabled') || (node.getAttribute('aria-disabled') || '').toLowerCase() === 'true') continue;
                        const lbl = norm(node.getAttribute('aria-label') || (node.labels && node.labels.length ? Array.from(node.labels, l => l.innerText || l.textContent || '').join(' ') : '') || node.getAttribute('placeholder') || node.getAttribute('value') || node.getAttribute('title') || node.getAttribute('name') || node.innerText || node.textContent || '').slice(0, 80);
                        const vis = norm(node.innerText || '').slice(0, 80);
                        if (!lbl && !vis) continue;
                        const tag = (node.tagName || '').toLowerCase();
                        const role = norm(node.getAttribute('role') || roleMap[tag] || tag || 'element');
                        const ctx = contextFor(node);
                        let hit = false;
                        if (mode === 'exact') {
                            hit = (lbl === wanted || vis === wanted);
                        } else if (mode === 'context') {
                            hit = (wanted === `${role}: ${lbl}` || (ctx && (wanted === `${lbl} ${ctx}` || wanted === `${ctx} ${lbl}`)));
                        } else {
                            hit = (lbl.includes(wanted) || vis.includes(wanted) || (ctx && `${lbl} ${ctx}`.includes(wanted)));
                        }
                        if (hit) count++;
                    }
                    return count;
                }""",
                {"sel": INTERACTIVE_SELECTOR, "wanted": wanted, "mode": mode},
            ))
        except Exception:
            logger.debug("Full-DOM duplicate check failed on capped scan.", exc_info=True)
            return -1

    @_on_browser_thread
    def find(self, target):
        """Resolve a target strictly: exact index, unique exact label, or unique partial.

        Never silently chooses among ambiguous targets or accepts empty strings.
        """
        page = self._ensure_active_page()
        if target is None or isinstance(target, bool) or not isinstance(target, (str, int)):
            raise LookupError("Target must be a non-empty string or element index.")
        if isinstance(target, str) and not target.strip():
            raise LookupError("Target cannot be empty.")

        scope = self._current_scope(page)
        if not self._all_elements or self._element_scope != scope:
            self._scan_elements(page)
        pool = self._all_elements

        raw = str(target).strip()
        index_str = raw[1:] if raw.startswith("#") and raw[1:].isdigit() else raw
        if isinstance(target, int) or index_str.isdigit():
            index = int(index_str)
            match = next((item for item in pool if item["index"] == index), None)
            if match is None:
                raise LookupError(f"There is no element {index} on this page.")
            self._verify_handle_live(match, target)
            return match

        wanted = raw.lower()
        exact = [
            item for item in pool
            if item["label"].lower() == wanted
            or (item.get("text") and item["text"].lower() == wanted)
        ]
        if len(exact) == 1:
            if getattr(self, "_scan_capped", False):
                total_exact = self._dom_match_count(page, wanted, mode="exact")
                if total_exact != 1:
                    raise AmbiguousElementError(
                        target, exact,
                        match_kind="potentially duplicate (scan capped)" if total_exact < 0 else f"exact ({total_exact} across full DOM)",
                    )
            self._verify_handle_live(exact[0], target)
            return exact[0]
        if len(exact) > 1:
            raise AmbiguousElementError(target, exact, match_kind="exact")

        # Try exact match against "role: label" or "label (context)"
        ctx_exact = [
            item for item in pool
            if wanted == f"{item['role']}: {item['label']}".lower()
            or (item.get("context") and wanted in (
                f"{item['label']} {item['context']}".lower(),
                f"{item['context']} {item['label']}".lower(),
            ))
        ]
        if len(ctx_exact) == 1:
            if getattr(self, "_scan_capped", False):
                total_ctx = self._dom_match_count(page, wanted, mode="context")
                if total_ctx != 1:
                    raise AmbiguousElementError(
                        target, ctx_exact,
                        match_kind="potentially duplicate (scan capped)" if total_ctx < 0 else f"context ({total_ctx} across full DOM)",
                    )
            self._verify_handle_live(ctx_exact[0], target)
            return ctx_exact[0]
        if len(ctx_exact) > 1:
            raise AmbiguousElementError(target, ctx_exact, match_kind="context")

        partial = [
            item for item in pool
            if wanted in item["label"].lower()
            or (item.get("text") and wanted in item["text"].lower())
            or (item.get("context") and wanted in f"{item['label']} {item['context']}".lower())
        ]
        if len(partial) == 1:
            if getattr(self, "_scan_capped", False):
                total_partial = self._dom_match_count(page, wanted, mode="partial")
                if total_partial != 1:
                    raise AmbiguousElementError(
                        target, partial,
                        match_kind="potentially duplicate (scan capped)" if total_partial < 0 else f"partial ({total_partial} across full DOM)",
                    )
            self._verify_handle_live(partial[0], target)
            return partial[0]
        if len(partial) > 1:
            raise AmbiguousElementError(target, partial, match_kind="partial")

        if getattr(self, "_scan_capped", False):
            raise LookupError(
                f"Nothing in the first {MAX_SCAN_ELEMENTS} interactive elements matched '{target}' "
                "(page exceeded scan cap; narrow the query or scroll/filter the page)."
            )
        raise LookupError(f"Nothing on this page looks like '{target}'.")

    # -- acting -------------------------------------------------------------

    @_on_browser_thread
    def click(self, target):
        call_context.check_cancelled()
        page = self._ensure_active_page()
        match = self.find(target)
        prev_pages = list(self._context.pages) if self._context and hasattr(self._context, "pages") else []
        opened_pages = []
        ctx_has_events = bool(self._context and hasattr(self._context, "on") and hasattr(self._context, "remove_listener"))
        def _capture_page(new_page):
            opened_pages.append(new_page)
        if ctx_has_events:
            self._context.on("page", _capture_page)
        handle = match["handle"]
        click_timeout = min(self.timeout_ms, 5000)
        try:
            # Strict normal click only: no force=True or JS DOM click fallback
            # that could bypass visibility/obstruction or double-fire actions.
            handle.click(timeout=click_timeout)
        except Exception as error:
            if ctx_has_events:
                try:
                    self._context.remove_listener("page", _capture_page)
                except Exception:
                    logger.debug("Could not detach page listener.", exc_info=True)
            msg = str(error).lower()
            if "timeout" in msg:
                raise TimeoutError(
                    f"Click on '{match['label']}' timed out; outcome uncertain. "
                    "Do not retry automatically without checking the page."
                ) from error
            if "not attached" in msg or "detached" in msg or "stale" in msg:
                self._invalidate_elements()
                raise StaleElementError(match["label"], str(error)) from error
            if any(w in msg for w in ("intercepts pointer", "not visible", "disabled", "obscured")):
                raise TargetNotActionableError(match["label"], str(error)) from error
            raise
        self._invalidate_elements()
        self._settle()
        opened_new_tab = False
        if ctx_has_events:
            try:
                if not opened_pages and hasattr(page, "wait_for_timeout"):
                    for _ in range(12):
                        if opened_pages:
                            break
                        page.wait_for_timeout(50)
            finally:
                try:
                    self._context.remove_listener("page", _capture_page)
                except Exception:
                    logger.debug("Could not detach page listener.", exc_info=True)
        if self._context and hasattr(self._context, "pages"):
            live_pages = [
                p for p in self._context.pages
                if not (hasattr(p, "is_closed") and p.is_closed())
            ]
            new_candidates = [
                p for p in (opened_pages or live_pages)
                if p not in prev_pages and not (hasattr(p, "is_closed") and p.is_closed())
            ]
            if new_candidates:
                self._page = new_candidates[-1]
                try:
                    self._page.wait_for_load_state("domcontentloaded", timeout=min(self.timeout_ms, 3000))
                except Exception:
                    logger.debug("New tab DOM load wait skipped.", exc_info=True)
                self._settle()
                opened_new_tab = True
                logger.info(f"[BrowserSession] Switched active page to newly opened tab: {self._page.url}")
            elif page.is_closed() if hasattr(page, "is_closed") else False:
                if live_pages:
                    self._page = live_pages[-1]
        return {"clicked": match["label"], "new_tab": opened_new_tab, **self.describe()}

    @_on_browser_thread
    def type_text(self, target, text, submit=False):
        body_text = str(text or "")
        target_str = str(target or "")
        if not body_text and target_str:
            # Small models sometimes put the intended text in the target slot.
            elements = self.elements()
            inputs = [item for item in elements
                      if item["role"] in ("input", "combobox", "textbox", "search", "searchbox")]
            if len(inputs) == 1 and not any(
                target_str == str(item["index"]) or target_str.lower() in item["label"].lower()
                for item in elements
            ):
                body_text = target_str
                target = inputs[0]["index"]

        return self._fill_text(target, body_text, submit=submit, verify=True)

    def _is_sensitive_field(self, handle, label):
        try:
            input_type = (handle.get_attribute("type") or "").lower()
            autocomplete = (handle.get_attribute("autocomplete") or "").lower()
        except Exception:
            input_type, autocomplete = "", ""
        if input_type == "password":
            return True
        if any(tok in _SENSITIVE_AUTOCOMPLETE for tok in autocomplete.split()):
            return True
        return bool(_SENSITIVE_LABEL_RE.search(label or ""))

    def _fill_text(self, target, text, submit=False, verify=False):
        """Fill an editable text field and optionally submit from that field."""
        result = self._fill_control(target, text, submit=submit, verify=verify, allow_non_text=False)
        return {
            "typed_into": result["field"],
            "submitted": result.get("submitted", False),
            **({"warning": result["warning"]} if result.get("warning") else {}),
        }

    def _fill_control(self, target, value, submit=False, verify=True, allow_non_text=True):
        """Fill text, textarea, contenteditable, select, checkbox, radio, date/number, or safe file input."""
        match = self.find(target)
        label = match["label"]
        handle = match["handle"]
        if self._is_sensitive_field(handle, label):
            return {
                "field": label,
                "type": "sensitive",
                "status": "blocked",
                "verified": False,
                "submitted": False,
                "warning": (
                    "ALINA security policy: ALINA does not type passwords or fill "
                    "sensitive fields. Please enter it directly in the browser window."
                ),
            }

        info = handle.evaluate("""node => ({
            tag: (node.tagName || '').toLowerCase(),
            type: (node.type || '').toLowerCase(),
            role: (node.getAttribute('role') || '').toLowerCase(),
            contentEditable: Boolean(node.hasAttribute('contenteditable') && node.isContentEditable),
            readOnly: Boolean(node.readOnly)
        })""")
        tag, input_type, role = info["tag"], info["type"], info["role"]
        call_context.check_cancelled()

        # <select> dropdown
        if allow_non_text and tag == "select":
            desired = str(value)
            try:
                selected = handle.select_option(label=desired)
                if not selected:
                    selected = handle.select_option(value=desired)
            except Exception:
                selected = handle.select_option(value=desired)
            actual = handle.evaluate("""node => {
                const opt = node.options[node.selectedIndex];
                return opt ? {value: opt.value, label: (opt.textContent || '').trim()} : {value: '', label: ''};
            }""")
            if desired not in (actual["value"], actual["label"]) and actual["value"] not in (selected or []):
                raise LookupError(f"Dropdown '{label}' did not select '{desired}'.")
            return {"field": label, "type": "select", "status": "selected", "verified": True, "submitted": False}

        # Checkbox or ARIA checkbox/switch
        if allow_non_text and ((tag == "input" and input_type == "checkbox") or role in ("checkbox", "switch")):
            desired = _parse_bool_value(value)
            if tag == "input":
                handle.set_checked(desired)
                actual = handle.is_checked()
            else:
                current = (handle.get_attribute("aria-checked") or "").lower() == "true"
                if current != desired:
                    handle.click(timeout=min(self.timeout_ms, 5000))
                actual = (handle.get_attribute("aria-checked") or "").lower() == "true"
            if actual != desired:
                raise LookupError(f"Checkbox/switch '{label}' did not change to {'checked' if desired else 'unchecked'}.")
            return {"field": label, "type": "checkbox", "status": "checked" if desired else "unchecked",
                    "verified": True, "submitted": False}

        # Radio button
        if allow_non_text and tag == "input" and input_type == "radio":
            desired = _parse_bool_value(value)
            if desired:
                handle.check()
                if not handle.is_checked():
                    raise LookupError(f"Radio option '{label}' could not be selected.")
            return {"field": label, "type": "radio", "status": "selected" if desired else "skipped",
                    "verified": True, "submitted": False}

        # File input (explicitly restricted to safe non-protected local files)
        if allow_non_text and tag == "input" and input_type == "file":
            raw_path = str(value or "").strip()
            if not raw_path:
                raise LookupError(f"No file path provided for file input '{label}'.")
            from assistant.guard import is_protected_read_path
            protected = is_protected_read_path(raw_path)
            if protected:
                raise PermissionError(f"Refused to upload protected file: {protected}.")
            file_path = Path(raw_path)
            if not file_path.is_file():
                raise LookupError(f"File not found for upload input '{label}'.")
            handle.set_input_files(str(file_path.resolve()))
            count = handle.evaluate("node => (node.files ? node.files.length : 0)")
            if count < 1:
                raise LookupError(f"File input '{label}' did not accept the file.")
            return {"field": label, "type": "file", "status": "attached", "verified": True, "submitted": False}

        # Text / textarea / contenteditable / date / number / email / url
        text_field = info["contentEditable"] or tag == "textarea" or (
            tag == "input" and input_type not in (
                "hidden", "button", "submit", "reset", "image", "checkbox", "radio", "file"
            )
        )
        if not text_field or info["readOnly"] or not handle.is_editable():
            raise TargetNotActionableError(label, f"'{label}' is not an editable field.")

        text_val = str(value)
        handle.fill(text_val)
        if verify:
            actual = handle.evaluate("node => node.isContentEditable ? node.innerText : node.value")
            if info["contentEditable"]:
                matches_val = " ".join(actual.split()) == " ".join(text_val.split())
            else:
                matches_val = actual == text_val
            if not matches_val:
                if input_type in ("number", "date", "email", "url", "time"):
                    raise LookupError(f"Field '{label}' ({input_type}) rejected the supplied value.")
                raise LookupError("Browser field did not retain the requested text; form may be partially filled.")
            if tag == "input":
                valid = handle.evaluate("node => (typeof node.checkValidity === 'function' ? node.checkValidity() : true)")
                if not valid:
                    raise LookupError(f"Field '{label}' ({input_type or 'text'}) failed HTML5 validation.")

        if submit:
            call_context.check_cancelled()
            handle.press("Enter")
            self._invalidate_elements()
            self._settle()
        return {"field": label, "type": input_type or tag, "status": "filled",
                "verified": verify, "submitted": submit}

    @_on_browser_thread
    def press(self, key):
        call_context.check_cancelled()
        page = self._ensure_active_page()
        clean = str(key or "").strip()
        if not clean:
            raise LookupError("Key cannot be empty.")
        key_map = {
            "enter": "Enter",
            "return": "Enter",
            "esc": "Escape",
            "escape": "Escape",
            "tab": "Tab",
            "space": "Space",
            "backspace": "Backspace",
            "delete": "Delete",
            "del": "Delete",
            "up": "ArrowUp",
            "down": "ArrowDown",
            "left": "ArrowLeft",
            "right": "ArrowRight",
            "arrowup": "ArrowUp",
            "arrowdown": "ArrowDown",
            "arrowleft": "ArrowLeft",
            "arrowright": "ArrowRight",
            "pageup": "PageUp",
            "pagedown": "PageDown",
        }
        normalized = key_map.get(clean.lower(), clean)
        page.keyboard.press(normalized)
        self._invalidate_elements()
        self._settle()
        return self.describe()

    @_on_browser_thread
    def wait_for_content(self, min_words=40, timeout_ms=None, quiet_for=1.5):
        """Wait until the page has real content and has stopped changing."""
        deadline = time.monotonic() + (timeout_ms or self.timeout_ms) / 1000
        previous, settled_at = "", None

        while time.monotonic() < deadline:
            call_context.check_cancelled()
            if self._worker._stop.is_set():
                raise BrowserUnavailable("Browser wait cancelled.")
            current = self.read_text(limit=4000)
            if current == previous and len(current.split()) >= min_words:
                if settled_at and time.monotonic() - settled_at >= quiet_for:
                    return True
                settled_at = settled_at or time.monotonic()
            else:
                settled_at = None
            previous = current
            time.sleep(min(0.5, max(0.05, deadline - time.monotonic())))

        return False

    @_on_browser_thread
    def wait_for_text(self, text, timeout_ms=None):
        """Wait until some text shows up - how you know an answer arrived."""
        call_context.check_cancelled()
        page = self._ensure_active_page()
        page.wait_for_function(
            "needle => document.body && document.body.innerText.includes(needle)",
            arg=text, timeout=timeout_ms or self.timeout_ms)
        return True

    @_on_browser_thread
    def fill_form(self, fields):
        """Fill/select/check controls without auto-submitting. Returns updated labels."""
        filled = []
        results = []
        for target, value in fields.items():
            call_context.check_cancelled()
            if self._worker._stop.is_set():
                raise PartialFormError("Form cancelled; earlier edits may remain.", filled, target)
            try:
                result = self._fill_control(target, value, verify=True, allow_non_text=True)
            except Exception as error:
                self._last_form_report = {
                    "completed": list(filled),
                    "failed": str(target),
                    "error": str(error),
                    "results": list(results),
                }
                if filled:
                    raise PartialFormError(
                        f"Form partially filled ({', '.join(filled)}); failed on '{target}': {error}",
                        filled, target,
                    ) from error
                raise
            if result.get("warning"):
                self._last_form_report = {
                    "completed": list(filled),
                    "failed": str(target),
                    "error": result["warning"],
                    "results": list(results) + [result],
                }
                raise LookupError(result["warning"])
            filled.append(result["field"])
            results.append(result)
            # Re-scan only when page/URL changed; avoids unnecessary DOM thrashing.
            page = self._ensure_active_page()
            if self._element_scope != self._current_scope(page):
                self._scan_elements(page)
        self._last_form_report = {
            "completed": list(filled),
            "failed": None,
            "error": None,
            "results": list(results),
        }
        return filled

    @_on_browser_thread
    def tabs(self):
        """Every live open tab, so a flow that opens one can come back."""
        self.start()
        live = [
            page for page in self._context.pages
            if not (hasattr(page, "is_closed") and page.is_closed())
        ]
        return [{"index": index + 1, "title": page.title(), "url": page.url}
                for index, page in enumerate(live)]

    @_on_browser_thread
    def new_tab(self, url=None):
        self.start()
        safe_url = _validate_browser_url(url) if url else None
        page = self._context.new_page()
        self._page = page
        self._invalidate_elements()
        if safe_url:
            return self.goto(safe_url)
        return self.describe()

    @_on_browser_thread
    def switch_tab(self, index):
        self.start()
        pages = [
            page for page in self._context.pages
            if not (hasattr(page, "is_closed") and page.is_closed())
        ]
        position = int(index) - 1
        if not 0 <= position < len(pages):
            raise LookupError(f"There is no tab {index}. There are {len(pages)}.")
        self._page = pages[position]
        self._page.bring_to_front()
        self._invalidate_elements()
        return self.describe()

    @_on_browser_thread
    def looks_like_login(self):
        """Whether this page is actively asking a person to sign in.

        Requires a visible password field, an explicit MFA/verification gate,
        or a login-scoped URL/title/heading paired with a credential form or
        short auth-gate page — avoiding false positives on normal pages that
        simply contain a 'Sign in' header link.
        """
        page = self._ensure_active_page()
        try:
            for pw in page.query_selector_all("input[type=password]"):
                if pw.is_visible():
                    return True
        except Exception:
            logger.debug("Password field check skipped during login detection.", exc_info=True)

        text = self.read_text(limit=1500)
        lowered = text.lower()
        if _STRONG_GATE_RE.search(lowered):
            return True

        try:
            url = page.url or ""
            title = page.title() or ""
            h1_el = page.query_selector("h1")
            heading = (h1_el.inner_text() if h1_el and h1_el.is_visible() else "") or ""
        except Exception:
            url, title, heading = "", "", ""

        gate_hint = bool(
            _LOGIN_URL_RE.search(url)
            or _LOGIN_HEADING_RE.search(title)
            or _LOGIN_HEADING_RE.search(heading)
        )
        if not gate_hint:
            return False

        word_count = len(lowered.split())
        try:
            has_auth_input = page.query_selector(
                "input[type=email], input[name*=user i], input[name*=email i], input[autocomplete=username]"
            ) is not None
        except Exception:
            has_auth_input = False

        if has_auth_input or (word_count <= 120 and ("continue with google" in lowered or "sign in" in lowered or "log in" in lowered)):
            return True
        return False

    @_on_browser_thread
    def wait_until_signed_in(self, timeout_ms=180_000, poll_ms=2000):
        """Wait for a person to finish signing in, in the window they can see.

        ALINA never types a password. It waits, and carries on once the page
        stops asking for one.
        """
        deadline = time.monotonic() + timeout_ms / 1000
        while time.monotonic() < deadline:
            call_context.check_cancelled()
            if self._worker._stop.is_set():
                raise BrowserUnavailable("Sign-in wait cancelled.")
            if not self.looks_like_login():
                self._invalidate_elements()
                return True
            time.sleep(min(poll_ms / 1000, max(0.05, deadline - time.monotonic())))
        return False

    @_on_browser_thread
    def screenshot(self, path=None):
        page = self._ensure_active_page()
        target = Path(path or (_paths.data_root() / "browser_last.png"))
        target.parent.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(target), full_page=False)
        return str(target)


def _parse_bool_value(value) -> bool:
    if isinstance(value, bool):
        return value
    s = str(value).strip().lower()
    if s in ("true", "yes", "1", "on", "checked", "check", "select", "selected"):
        return True
    if s in ("false", "no", "0", "off", "unchecked", "uncheck"):
        return False
    raise ValueError(f"Expected a boolean/checked value, got '{value}'.")


def _visible_text_for(handle):
    """Short visible text fallback when accessible name (aria-label) differs."""
    try:
        tag = handle.evaluate("node => (node.tagName || '').toLowerCase()")
        if tag in ("input", "textarea", "select"):
            return ""
        text = handle.inner_text()
        return " ".join(str(text or "").split())
    except Exception:
        return ""


def _context_for(handle):
    """Short nearby form/section hint to disambiguate duplicate labels."""
    try:
        ctx = handle.evaluate("""node => {
            const owner = node.closest('form, section, article, dialog, [role=dialog], li, tr, fieldset');
            if (!owner) return '';
            const label = owner.getAttribute('aria-label')
                || (owner.querySelector('legend, h1, h2, h3, h4')?.textContent || '');
            return label.trim().slice(0, 40);
        }""")
        return " ".join(str(ctx or "").split())
    except Exception:
        return ""


def _label_for(handle):
    """The words a person would use for this element."""
    aria_label = handle.get_attribute("aria-label")
    if isinstance(aria_label, str) and aria_label.strip():
        return " ".join(aria_label.split())

    labelled_by = handle.get_attribute("aria-labelledby")
    if isinstance(labelled_by, str) and labelled_by.strip():
        try:
            referenced = handle.evaluate(
                """node => (node.getAttribute('aria-labelledby') || '')
                    .split(/\\s+/)
                    .map(id => document.getElementById(id))
                    .filter(Boolean)
                    .map(el => el.innerText || el.textContent || '')
                    .join(' ')"""
            )
            if isinstance(referenced, str) and referenced.strip():
                return " ".join(referenced.split())
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)

    # HTML labels can be associated via "for" or by wrapping the field.
    try:
        label = handle.evaluate(
            "node => Array.from(node.labels || [], label => (label.innerText || label.textContent || '')).join(' ')"
        )
    except Exception:
        label = ""
    if isinstance(label, str) and label.strip():
        return " ".join(label.split())

    for source in ("placeholder", "value", "title", "name"):
        try:
            value = handle.get_attribute(source)
        except Exception:
            value = None
        if isinstance(value, str) and value.strip():
            return " ".join(value.split())

    try:
        text = handle.inner_text()
    except Exception:
        text = ""
    return " ".join(text.split()) if isinstance(text, str) and text else ""


def _role_for(handle):
    try:
        explicit = handle.get_attribute("role")
        if explicit:
            return explicit
        tag = handle.evaluate("node => node.tagName.toLowerCase()")
    except Exception:
        return "element"

    return {"a": "link", "button": "button", "input": "input",
            "textarea": "textbox", "select": "dropdown"}.get(tag, tag)


_session = None
_session_lock = threading.Lock()


def get_session():
    """The shared browser. One window, reused across tasks."""
    global _session
    with _session_lock:
        if _session is None:
            _session = BrowserSession()
        return _session


def set_session(session):
    """Used by tests, and by anything embedding ALINA with its own browser."""
    global _session
    with _session_lock:
        _session = session
        return _session


def reset_session():
    global _session
    with _session_lock:
        if _session is not None:
            _session.close()
        _session = None
