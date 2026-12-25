"""Background window completion monitor for external PC apps (ChatGPT, Codex, terminals).

Polls a target window on Windows via lightweight UIAutomation / title inspection
with zero LLM/GPU usage while waiting, detects busy -> idle or output stabilization
transitions, and publishes an `APP_WATCH_FINISHED` notification through the
ControlPlane so connected phones get alerted right away.
"""

from __future__ import annotations

from assistant.identity import assistant_window
from dataclasses import dataclass
import hashlib
import logging
import os
import re
import threading
import time
import uuid
from typing import Callable, Optional

from assistant.control.models import EventType

logger = logging.getLogger(__name__)

_BUSY_KEYWORDS = (
    "stop generating",
    "stop streaming",
    "stop responding",
    "cancel request",
    "generating",
    "thinking",
    "reasoning",
    "searching the web",
)
_BUSY_CONTROL_RE = re.compile(
    r"\b(?:stop\s+(?:generating|streaming|responding)|generating|thinking|reasoning)\b",
    re.IGNORECASE,
)
_QUERY_STOPWORDS = frozenset({
    "in", "on", "at", "the", "a", "an", "my", "this", "that", "for", "with",
    "window", "tab", "app", "application", "browser", "desktop", "program",
})
_BROWSER_CONTAINER_TOKENS = frozenset({
    "brave", "chrome", "edge", "firefox", "opera", "safari",
})


def _significant_tokens(target: str) -> list[str]:
    return [
        tok for tok in re.findall(r"[a-z0-9]+", str(target or "").lower())
        if tok not in _QUERY_STOPWORDS
    ]


def _score_window_title(target: str, candidate_title: str) -> int:
    """Rank how well `candidate_title` matches `target` (0 = no match)."""
    raw_target = str(target or "").strip().lower()
    lower_title = str(candidate_title or "").strip().lower()
    if not raw_target or not lower_title or assistant_window(lower_title):
        return 0
    if lower_title == raw_target:
        return 1000
    if raw_target in lower_title:
        return 600 if lower_title.startswith(raw_target) else 500

    tokens = _significant_tokens(raw_target)
    if not tokens:
        return 0

    title_words = set(re.findall(r"[a-z0-9]+", lower_title))
    all_hit = all(tok in title_words or tok in lower_title for tok in tokens)
    if all_hit:
        return 400 + len(tokens) * 10

    primary_tokens = [tok for tok in tokens if tok not in _BROWSER_CONTAINER_TOKENS]
    if primary_tokens and all(tok in title_words or tok in lower_title for tok in primary_tokens):
        return 300 + len(primary_tokens) * 10

    return 0


def _score_browser_candidate(target: str, candidate_title: str, browser_hints: str = "") -> int:
    """Score a window using both title and browser address-bar / content hints."""
    title_score = _score_window_title(target, candidate_title)
    lower_title = str(candidate_title or "").strip().lower()
    lower_hints = str(browser_hints or "").strip().lower()
    if not lower_title or assistant_window(lower_title):
        return 0

    tokens = _significant_tokens(target)
    containers = [t for t in tokens if t in _BROWSER_CONTAINER_TOKENS]
    subjects = [t for t in tokens if t not in _BROWSER_CONTAINER_TOKENS]

    if title_score > 0:
        # Boost when both explicit container and subject hints align on a browser tab.
        if containers and any(c in lower_title for c in containers) and subjects and lower_hints:
            if all(s in lower_hints for s in subjects):
                return title_score + 100
        return title_score

    if not subjects or not lower_hints:
        return 0
    if containers and not any(c in lower_title for c in containers):
        return 0

    is_browser_title = any(c in lower_title for c in _BROWSER_CONTAINER_TOKENS)
    if containers or is_browser_title:
        if all(s in lower_hints for s in subjects):
            return 480 if containers else 280
    return 0


def _pick_matching_window(
    target: str,
    entries: list[tuple[str, object]],
    hint_fn: Optional[Callable[[object], str]] = None,
) -> Optional[tuple[str, object]]:
    """Return the highest-scoring (title, window) pair from candidates, or None."""
    tokens = _significant_tokens(target)
    containers = [t for t in tokens if t in _BROWSER_CONTAINER_TOKENS]
    subjects = [t for t in tokens if t not in _BROWSER_CONTAINER_TOKENS]

    best: Optional[tuple[int, str, object]] = None
    for title, win in entries:
        score = _score_window_title(target, title)
        lower_title = title.lower()
        need_hints = hint_fn is not None and (
            score == 0
            or (containers and subjects and any(c in lower_title for c in containers))
        )
        if need_hints and (any(c in lower_title for c in _BROWSER_CONTAINER_TOKENS)):
            hints = hint_fn(win) or ""
            score = max(score, _score_browser_candidate(target, title, hints))
        if score > 0 and (best is None or score > best[0]):
            best = (score, title, win)

    if best is not None:
        return best[1], best[2]

    # Fallback: if title scan matched nothing and hint_fn didn't inspect non-matching container titles
    if hint_fn is not None and subjects:
        for title, win in entries:
            lower_title = title.lower()
            if containers and not any(c in lower_title for c in containers):
                continue
            if any(c in lower_title for c in _BROWSER_CONTAINER_TOKENS):
                hints = hint_fn(win) or ""
                score = _score_browser_candidate(target, title, hints)
                if score > 0 and (best is None or score > best[0]):
                    best = (score, title, win)
    if best is None:
        return None
    return best[1], best[2]


@dataclass(frozen=True)
class WindowProbeSnapshot:
    """Point-in-time read-only state of a watched desktop window."""

    present: bool
    title: str = ""
    busy: bool = False
    busy_reason: str = ""
    signature: str = ""
    preview: str = ""


def _list_open_window_titles() -> list[str]:
    """Return visible non-VAVE top-level window titles on Windows."""
    try:
        import uiautomation as auto
    except Exception:
        return []

    titles: list[str] = []
    seen: set[str] = set()
    try:
        current_pid = os.getpid()
        with auto.UIAutomationInitializerInThread():
            for win in auto.GetRootControl().GetChildren():
                name = str(getattr(win, "Name", "") or "").strip()
                if not name or getattr(win, "ProcessId", None) == current_pid:
                    continue
                if assistant_window(name):
                    continue
                if name not in seen:
                    seen.add(name)
                    titles.append(name)
    except Exception:
        logger.debug("Window listing skipped.", exc_info=True)
    return titles


def _control_value_text(ctrl) -> str:
    """Read address-bar / input ValuePattern text when available."""
    try:
        vp = ctrl.GetValuePattern()
        if vp is not None:
            val = str(getattr(vp, "Value", "") or "").strip()
            if val:
                return val
    except Exception:
        logger.debug("ValuePattern read skipped.", exc_info=True)
    try:
        lp = ctrl.GetLegacyIAccessiblePattern()
        if lp is not None:
            val = str(getattr(lp, "Value", "") or "").strip()
            if val:
                return val
    except Exception:
        logger.debug("LegacyIAccessiblePattern read skipped.", exc_info=True)
    return ""


def _browser_window_hints(auto, win) -> str:
    """Collect active URL/title/top-control text from a browser window without activating it."""
    parts: list[str] = []
    cls_name = str(getattr(win, "ClassName", "") or "")
    if "chrome" in cls_name.lower():
        try:
            from assistant.system_tasks import _nudge_accessibility
            _nudge_accessibility(win)
        except Exception:
            logger.debug("Accessibility nudge skipped.", exc_info=True)
    try:
        seen = 0
        for ctrl, _depth in auto.WalkControl(win, maxDepth=8):
            seen += 1
            if seen > 110:
                break
            cname = str(getattr(ctrl, "Name", "") or "").strip()
            ctype = str(getattr(ctrl, "ControlTypeName", "") or "")
            if cname:
                parts.append(cname[:120])
            if ctype in ("EditControl", "DocumentControl", "HyperlinkControl", "LinkControl"):
                cval = _control_value_text(ctrl)
                if cval:
                    parts.append(cval[:160])
    except Exception:
        logger.debug("Browser hint scan skipped", exc_info=True)
    return "\n".join(parts)


def _extract_snapshot_from_controls(title: str, walked_items) -> WindowProbeSnapshot:
    """Pure probe aggregator: computes busy flags & full-body hash across all walked controls."""
    hasher = hashlib.sha1()
    hasher.update(title.encode("utf-8", errors="ignore"))
    preview_chunks: list[str] = []
    busy = False
    busy_reason = ""

    for cname, ctype in walked_items:
        clean_name = str(cname or "").strip()
        if not clean_name:
            continue
        truncated = clean_name[:160]
        hasher.update(b"\n")
        hasher.update(str(ctype or "").encode("utf-8", errors="ignore"))
        hasher.update(b":")
        hasher.update(truncated.encode("utf-8", errors="ignore"))
        if len(preview_chunks) < 4:
            preview_chunks.append(truncated)

        lower_c = clean_name.lower()
        if ctype in ("ButtonControl", "ProgressBarControl", "StatusBarControl", "TextControl"):
            if any(k in lower_c for k in _BUSY_KEYWORDS) or (
                ctype == "ButtonControl" and _BUSY_CONTROL_RE.search(clean_name)
            ):
                busy = True
                busy_reason = clean_name[:60]

    return WindowProbeSnapshot(
        present=True,
        title=title,
        busy=busy,
        busy_reason=busy_reason,
        signature=hasher.hexdigest()[:16],
        preview=" · ".join(preview_chunks)[:140],
    )


def _default_window_probe(target: str) -> WindowProbeSnapshot:
    """Inspect a window matching `target` via UIAutomation without activating it."""
    needle = str(target or "").strip().lower()
    if not needle:
        return WindowProbeSnapshot(present=False)

    try:
        import uiautomation as auto
    except Exception:
        return WindowProbeSnapshot(present=False)

    current_pid = os.getpid()
    try:
        with auto.UIAutomationInitializerInThread():
            candidates: list[tuple[str, object]] = []
            for win in auto.GetRootControl().GetChildren():
                name = str(getattr(win, "Name", "") or "").strip()
                if not name or getattr(win, "ProcessId", None) == current_pid:
                    continue
                if assistant_window(name):
                    continue
                candidates.append((name, win))

            picked = _pick_matching_window(
                needle,
                candidates,
                hint_fn=lambda w: _browser_window_hints(auto, w),
            )
            if picked is None:
                return WindowProbeSnapshot(present=False)
            title, matched = picked

            # Nudge Chromium/Electron hosts once if controls are initially sparse
            cls_name = str(getattr(matched, "ClassName", "") or "")
            if "chrome" in cls_name.lower():
                try:
                    from assistant.system_tasks import _nudge_accessibility
                    _nudge_accessibility(matched)
                except Exception:
                    logger.debug("Accessibility nudge skipped.", exc_info=True)

            walked: list[tuple[str, str]] = []
            for count, (ctrl, _depth) in enumerate(auto.WalkControl(matched, maxDepth=14), 1):
                if count > 600:
                    break
                cname = str(getattr(ctrl, "Name", "") or "").strip()
                ctype = str(getattr(ctrl, "ControlTypeName", "") or "")
                if cname:
                    walked.append((cname, ctype))
            return _extract_snapshot_from_controls(title, walked)
    except Exception:
        logger.debug("Window probe failed for %r.", target, exc_info=True)
        return WindowProbeSnapshot(present=False)


class AppWatchManager:
    """Tracks background window completion watchers and emits ControlPlane alerts."""

    def __init__(
        self,
        plane=None,
        probe_fn: Optional[Callable[[str], WindowProbeSnapshot]] = None,
        poll_interval: float = 3.0,
        stable_polls: int = 2,
        idle_confirm_polls: int = 5,
        max_records: int = 50,
    ):
        self.plane = plane
        self._probe_fn = probe_fn or _default_window_probe
        self.poll_interval = max(0.01, float(poll_interval))
        self.stable_polls = max(1, int(stable_polls))
        self.idle_confirm_polls = max(self.stable_polls + 1, int(idle_confirm_polls))
        self.max_records = max_records
        self._lock = threading.RLock()
        self._watches: dict[str, dict] = {}
        self._order: list[str] = []
        self._events: dict[str, threading.Event] = {}

    def _probe(self, target: str) -> WindowProbeSnapshot:
        return self._probe_fn(target)

    def _ensure_plane(self):
        if self.plane is not None:
            return self.plane
        from assistant.control.service import get_control_plane
        self.plane = get_control_plane()
        return self.plane

    def start_watch(self, target: str, note: str = "") -> dict:
        """Start monitoring `target` until it finishes or stabilizes. Raises ValueError if missing."""
        cleaned = str(target or "").strip()
        if not cleaned:
            raise ValueError("Specify which app or window to watch (e.g. 'ChatGPT').")

        snap = self._probe(cleaned)
        if not snap.present:
            open_titles = _list_open_window_titles()[:6]
            hint = f" Open windows: {', '.join(open_titles)}" if open_titles else ""
            raise ValueError(f"Could not find an open window matching '{cleaned}'.{hint}")

        # Idempotent reuse: if an identical active watch already runs, return it.
        matched_title = snap.title or cleaned
        clean_note = str(note or "").strip()[:160]
        with self._lock:
            for existing_id in reversed(self._order):
                existing = self._watches.get(existing_id)
                if (
                    existing
                    and existing.get("status") == "watching"
                    and existing.get("matched_title", "").lower() == matched_title.lower()
                    and existing.get("note", "") == clean_note
                ):
                    return dict(existing)

        watch_id = uuid.uuid4().hex[:12]
        now_ts = time.time()
        record = {
            "id": watch_id,
            "target": cleaned,
            "matched_title": snap.title or cleaned,
            "note": str(note or "").strip()[:160],
            "status": "watching",
            "busy": bool(snap.busy),
            "busy_reason": snap.busy_reason,
            "polls": 1,
            "summary": f"Watching {snap.title or cleaned}…",
            "created_at": now_ts,
            "finished_at": None,
        }
        stop_evt = threading.Event()
        with self._lock:
            self._watches[watch_id] = record
            self._events[watch_id] = stop_evt
            self._order.append(watch_id)
            while len(self._order) > self.max_records:
                oldest = self._order.pop(0)
                if self._watches.get(oldest, {}).get("status") != "watching":
                    self._watches.pop(oldest, None)
                    self._events.pop(oldest, None)

        thread = threading.Thread(
            target=self._run_watch_guarded,
            args=(watch_id, snap, stop_evt),
            daemon=True,
            name=f"vave-watch-{watch_id[:6]}",
        )
        from assistant.reliability import lifecycle
        lifecycle.start_thread(f"app_watch:{watch_id}", thread, stop_evt.set)
        return dict(record)

    def _run_watch_guarded(self, watch_id: str, initial: WindowProbeSnapshot, stop_evt: threading.Event) -> None:
        try:
            self._run_watch(watch_id, initial, stop_evt)
        finally:
            try:
                from assistant.reliability import lifecycle

                lifecycle.unregister(f"app_watch:{watch_id}", threading.current_thread())
            except Exception:
                logger.debug("Best-effort step failed; continuing.", exc_info=True)

    def _run_watch(self, watch_id: str, initial: WindowProbeSnapshot, stop_evt: threading.Event) -> None:
        saw_busy = bool(initial.busy)
        saw_change = False
        last_sig = initial.signature
        stable_count = 0 if initial.busy else 1
        idle_count = 0 if initial.busy else 1

        while not stop_evt.wait(self.poll_interval):
            with self._lock:
                cur = self._watches.get(watch_id)
                if not cur or cur.get("status") != "watching":
                    return
                target = cur["target"]
                note = cur["note"]

            snap = self._probe(target)
            with self._lock:
                cur = self._watches.get(watch_id)
                if not cur or cur.get("status") != "watching":
                    return
                cur["polls"] = int(cur.get("polls", 1)) + 1

                if not snap.present:
                    title = cur.get("matched_title") or target
                    summary = f"{title} closed or finished working."
                    self._finish_locked(watch_id, "completed", summary, note, notify=True)
                    return

                cur["matched_title"] = snap.title or cur["matched_title"]
                cur["busy"] = bool(snap.busy)
                cur["busy_reason"] = snap.busy_reason

                if snap.busy:
                    saw_busy = True
                    stable_count = 0
                    idle_count = 0
                else:
                    idle_count += 1
                    if snap.signature != last_sig:
                        saw_change = True
                        stable_count = 0
                    else:
                        stable_count += 1

                if snap.signature != last_sig and initial.signature:
                    saw_change = True
                last_sig = snap.signature

                done_after_activity = (saw_busy or saw_change) and not snap.busy and stable_count >= self.stable_polls
                done_idle_fallback = idle_count >= self.idle_confirm_polls

                if done_after_activity or done_idle_fallback:
                    title = cur.get("matched_title") or target
                    reason = "finished generating" if saw_busy else "finished updating" if saw_change else "is ready"
                    summary = f"{title} {reason}."
                    self._finish_locked(watch_id, "completed", summary, note, notify=True)
                    return

    def _finish_locked(self, watch_id: str, status: str, summary: str, note: str, notify: bool) -> None:
        cur = self._watches.get(watch_id)
        if not cur:
            return
        cur["status"] = status
        cur["busy"] = False
        cur["summary"] = summary
        cur["finished_at"] = time.time()
        msg = f"{summary} ({note})" if note else summary
        title = cur.get("matched_title") or cur.get("target") or ""

        if notify:
            try:
                plane = self._ensure_plane()
                plane.record(
                    msg,
                    event_type=EventType.APP_WATCH_FINISHED,
                    actor="VAVE Watcher",
                    metadata={"watch_id": watch_id, "target": cur.get("target", ""), "title": title},
                )
            except Exception:
                logger.exception("Failed emitting watch completion notification")

    def list_watches(self) -> list[dict]:
        with self._lock:
            return [dict(self._watches[wid]) for wid in reversed(self._order) if wid in self._watches]

    def get_watch(self, watch_id: str) -> Optional[dict]:
        with self._lock:
            rec = self._watches.get(watch_id)
            return dict(rec) if rec else None

    def cancel_watch(self, watch_id: str) -> Optional[dict]:
        with self._lock:
            rec = self._watches.get(watch_id)
            if not rec:
                return None
            evt = self._events.get(watch_id)
            if evt is not None:
                evt.set()
            if rec.get("status") == "watching":
                rec["status"] = "cancelled"
                rec["busy"] = False
                rec["summary"] = f"Stopped watching {rec.get('matched_title') or rec.get('target')}."
                rec["finished_at"] = time.time()
            return dict(rec)

    def stop_all(self) -> None:
        with self._lock:
            for wid, evt in list(self._events.items()):
                evt.set()
                rec = self._watches.get(wid)
                if rec and rec.get("status") == "watching":
                    rec["status"] = "cancelled"
                    rec["finished_at"] = time.time()


_default_watcher: Optional[AppWatchManager] = None
_watcher_lock = threading.Lock()


def get_app_watcher(plane=None) -> AppWatchManager:
    """Shared watcher manager used by the API and assistant tools."""
    global _default_watcher
    with _watcher_lock:
        if _default_watcher is None:
            _default_watcher = AppWatchManager(plane=plane)
        elif plane is not None and _default_watcher.plane is None:
            _default_watcher.plane = plane
        return _default_watcher


def watch_app_until_done(app_name: str, note: str = "") -> str:
    """Watch an open desktop app (e.g. ChatGPT) until it finishes, then notify the user."""
    try:
        from assistant.control.service import get_control_plane
        watcher = get_app_watcher(get_control_plane())
        rec = watcher.start_watch(app_name, note=note)
        return (
            f"Watching '{rec['matched_title']}' (watch {rec['id']}). "
            "I will notify your phone as soon as it finishes."
        )
    except ValueError as err:
        return f"FAILED: {err}"
    except Exception as err:
        logger.exception("watch_app_until_done failed for %r", app_name)
        return f"FAILED: Could not watch '{app_name}': {err}"
