"""Background window completion monitor for external PC apps (ChatGPT, Codex, terminals).

Polls a target window on Windows via lightweight UIAutomation / title inspection
with zero LLM/GPU usage while waiting, detects busy -> idle or output stabilization
transitions, and publishes an `APP_WATCH_FINISHED` notification through the
ControlPlane so connected phones get alerted right away.
"""

from __future__ import annotations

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


def _score_window_title(target: str, candidate_title: str) -> int:
    """Rank how well `candidate_title` matches `target` (0 = no match)."""
    raw_target = str(target or "").strip().lower()
    lower_title = str(candidate_title or "").strip().lower()
    if not raw_target or not lower_title or "vave" in lower_title:
        return 0
    if lower_title == raw_target:
        return 1000
    if raw_target in lower_title:
        return 600 if lower_title.startswith(raw_target) else 500

    tokens = [
        tok for tok in re.findall(r"[a-z0-9]+", raw_target)
        if tok not in _QUERY_STOPWORDS
    ]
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


def _pick_matching_window(target: str, entries: list[tuple[str, object]]) -> Optional[tuple[str, object]]:
    """Return the highest-scoring (title, window) pair from candidates, or None."""
    best: Optional[tuple[int, str, object]] = None
    for title, win in entries:
        score = _score_window_title(target, title)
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
                if "vave" in name.lower():
                    continue
                if name not in seen:
                    seen.add(name)
                    titles.append(name)
    except Exception:
        logger.debug("Window listing skipped.", exc_info=True)
    return titles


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
                if "vave" in name.lower():
                    continue
                candidates.append((name, win))

            picked = _pick_matching_window(needle, candidates)
            if picked is None:
                return WindowProbeSnapshot(present=False)
            title, matched = picked
            chunks: list[str] = [title]
            busy = False
            busy_reason = ""
            count = 0

            # Nudge Chromium/Electron hosts once if controls are initially sparse
            cls_name = str(getattr(matched, "ClassName", "") or "")
            if "chrome" in cls_name.lower():
                try:
                    from assistant.system_tasks import _nudge_accessibility
                    _nudge_accessibility(matched)
                except Exception:
                    pass

            for ctrl, _depth in auto.WalkControl(matched, maxDepth=10):
                count += 1
                if count > 220:
                    break
                cname = str(getattr(ctrl, "Name", "") or "").strip()
                ctype = str(getattr(ctrl, "ControlTypeName", "") or "")
                if cname:
                    if len(chunks) < 40:
                        chunks.append(cname[:120])
                    lower_c = cname.lower()
                    if ctype in ("ButtonControl", "ProgressBarControl", "StatusBarControl", "TextControl"):
                        if any(k in lower_c for k in _BUSY_KEYWORDS) or (
                            ctype == "ButtonControl" and _BUSY_CONTROL_RE.search(cname)
                        ):
                            busy = True
                            busy_reason = cname[:60]

            raw = "\n".join(chunks)
            sig = hashlib.sha1(raw.encode("utf-8", errors="ignore")).hexdigest()[:16]
            preview = " · ".join(chunks[1:4])[:140] if len(chunks) > 1 else ""
            return WindowProbeSnapshot(
                present=True,
                title=title,
                busy=busy,
                busy_reason=busy_reason,
                signature=sig,
                preview=preview,
            )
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
            target=self._run_watch,
            args=(watch_id, snap, stop_evt),
            daemon=True,
            name=f"vave-watch-{watch_id[:6]}",
        )
        thread.start()
        return dict(record)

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
