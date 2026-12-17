"""Build a walkthrough from a demonstration.

The bundled library covers fifteen procedures. Everything else - the invoice
tool, the bank's website, the app nobody wrote steps for - is learned here:

    /teach Send an invoice
    open the invoice page
    click New invoice
    fill in the customer and press Send
    /teach done

Each line becomes a spoken step in a new walkthrough saved to
``data/walkthroughs.json``, so it replays like any bundled one: "walk me
through send an invoice", "next", "back", "stop".

Nothing is executed while recording. The lines are what the person did, so a
step written down by hand never starts pressing keys by itself.

Clicks are the exception, and they are opt-in (`teach_record_clicks`). A
button with no label cannot be described in words, so while a recording runs,
a small watcher notes each left click with its spot and the name of the
control under it, and saves it as a step carrying a `click_at` action. That
step replays through the same guard a model-chosen click uses, so a denied
click stays denied.

The trap this avoids is silent teaching: the assistant says plainly that it
is noting steps, and the dashboard shows each one, so nobody thinks "open the
invoice page" was carried out.
"""
from __future__ import annotations

import json
import logging
import re
import threading
from assistant.reliability import lifecycle
import time

logger = logging.getLogger(__name__)

# None means the bundled library; a test points this at a temporary file.
TEACH_PATH = None

# Recorded steps older than this are dropped rather than half-saved: a title
# with no steps would replay as an empty walkthrough.
RECORD_SECONDS = 15 * 60.0

# Left mouse button, as GetAsyncKeyState reports it.
VK_LBUTTON = 0x01

_lock = threading.Lock()
_session = None  # {"title", "steps": [], "at"}
_watcher = None


def _clicks_enabled() -> bool:
    try:
        from assistant.config import get_setting
        return bool(get_setting("teach_record_clicks", True))
    except Exception:
        return True


def _button_down() -> bool:
    try:
        import ctypes
        return bool(ctypes.windll.user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000)
    except Exception:
        return False


def _click_position():
    """Where the mouse is right now, or None. No dependency on a hook."""
    try:
        import ctypes

        class _Point(ctypes.Structure):
            _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

        spot = _Point()
        if not ctypes.windll.user32.GetCursorPos(ctypes.byref(spot)):
            return None
        return int(spot.x), int(spot.y)
    except Exception:
        return None


class _ClickWatcher:
    """Notes a left click as it happens, without a mouse hook library.

    Polling is the whole trick: `GetAsyncKeyState` is cheap, needs no
    permission, and cannot wedge itself into the system's input path the way
    a global hook can. A 40ms poll can miss a click shorter than that, which
    is the price of not installing a hook for a recording.
    """

    POLL_SECONDS = 0.04

    def __init__(self, on_click):
        self._on_click = on_click
        self._stop = threading.Event()
        self._thread = None
        self._was_down = False

    @lifecycle.serialized
    def start(self):
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._loop,
                                        name="vave-teach-clicks", daemon=True)
        lifecycle.start_thread(f"walkthrough_teach:{id(self)}", self._thread, self._stop.set)

    def stop(self):
        self._stop.set()
        self._thread = None

    def poll_once(self) -> None:
        """One sample. Separated so a test can drive it without a mouse."""
        down = _button_down()
        if down and not self._was_down:
            spot = _click_position()
            if spot is not None:
                try:
                    self._on_click(spot)
                except Exception:
                    logger.debug("[Teach] Click could not be noted",
                                 exc_info=True)
        self._was_down = down

    def _loop(self):
        while not self._stop.wait(self.POLL_SECONDS):
            self.poll_once()


def _start_watcher() -> None:
    global _watcher
    if not _clicks_enabled():
        return
    _stop_watcher()
    _watcher = _ClickWatcher(_note_click)
    try:
        _watcher.start()
    except Exception:
        logger.debug("[Teach] Click watcher could not start", exc_info=True)
        _watcher = None


def _stop_watcher() -> None:
    global _watcher
    watcher, _watcher = _watcher, None
    if watcher is not None:
        watcher.stop()


def _click_step(spot) -> dict:
    """Record the window and named control for a demonstrated click."""
    from assistant import screen_target

    window = screen_target.active_window()
    name = ""
    try:
        from assistant.vision import control_at
        control = control_at(*spot) or {}
        name = " ".join(str(control.get("name") or "").split())
    except Exception:
        name = ""
    locator = screen_target.locator_for(window, name) if screen_target.owns_point(window, spot) else {}
    say = f"Click '{name}'" if name else "Repeat the click shown in the demonstration."
    return {
        "say": say,
        "target": name,
        "action": {"tool": "click_at", "args": locator} if locator else None,
    }


def _note_click(spot) -> None:
    """Record a click while a demonstration is running."""
    global _session
    with _lock:
        if _session is None:
            return
        step = _click_step(spot)
        _session["steps"].append(step)
        _session["at"] = time.monotonic()
        count = len(_session["steps"])
    _speak(f"Step {count} noted: {step['say'].lower()}.")

_TEACH = re.compile(r"^/\s*teach\b\s*(?P<rest>.*)$", re.IGNORECASE)
_FINISH_WORDS = frozenset({"done", "finish", "save", "end"})
_CANCEL_WORDS = frozenset({"cancel", "discard", "stop"})


def _speak(text: str) -> None:
    try:
        from assistant.speech import speak
        speak(text)
    except Exception:
        logger.debug("[Teach] Could not speak", exc_info=True)


def _path():
    if TEACH_PATH:
        return TEACH_PATH
    from assistant import guidance
    return guidance.WALKTHROUGHS_PATH


def _slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(title).strip().lower()).strip("-") or "walkthrough"


def recording() -> dict | None:
    """The walkthrough being recorded, for the dashboard and diagnostics."""
    with _lock:
        return dict(_session) if _session else None


def start(title: str) -> bool:
    global _session
    title = " ".join(str(title or "").split())
    if not title:
        _speak("What should this walkthrough be called? Say: /teach and a "
               "title, then the steps one at a time.")
        return True
    with _lock:
        _session = {"title": title, "steps": [], "at": time.monotonic()}
    _start_watcher()
    _speak(f"Recording '{title}'. Say each step in order, then '/teach done' "
           "to save it.")
    return True


def cancel() -> bool:
    global _session
    _stop_watcher()
    with _lock:
        _session = None
    _speak("Recording cancelled. Nothing was saved.")
    return True


def record(command: str) -> bool:
    """Note one spoken or typed step. True when it was recorded."""
    global _session
    step = " ".join(str(command or "").split())
    if not step:
        return False
    with _lock:
        if _session is None:
            return False
        if time.monotonic() - _session["at"] > RECORD_SECONDS:
            _session = None
            _stop_watcher()
            _speak("That recording went quiet, so I dropped it. Say /teach "
                   "again when you are ready.")
            return True
        _session["steps"].append({"say": step, "target": ""})
        _session["at"] = time.monotonic()
        count = len(_session["steps"])
    _speak(f"Step {count} noted.")
    return True


def finish():
    """Save the recording as a walkthrough. Returns the saved entry or None."""
    global _session
    _stop_watcher()
    with _lock:
        entry = _session
        _session = None
    if entry is None:
        _speak("Nothing is being recorded.")
        return None
    steps = [dict(step) for step in (entry.get("steps") or [])
             if str(step.get("say") or "").strip()]
    if not steps:
        _speak("I have no steps for that, so nothing was saved.")
        return None

    walkthrough = {
        "id": _slug(entry["title"]),
        "title": entry["title"],
        "intro": f"Here is the walkthrough you showed me: {entry['title']}.",
        "aliases": [],
        "tags": [],
        "steps": steps,
    }
    if not _save(walkthrough):
        _speak("I could not save that walkthrough. It is still in the system "
               "log.")
        return None
    _speak(f"Saved '{walkthrough['title']}' with {len(steps)} steps. Ask me to "
           "walk you through it any time.")
    return walkthrough


def _save(walkthrough: dict) -> bool:
    """Append to the library atomically; a broken file is never left behind."""
    from pathlib import Path

    path = Path(_path())
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        data = {"walkthroughs": []}
    except Exception as error:
        logger.info("[Teach] Library could not be read: %s", error)
        return False
    items = data.get("walkthroughs") if isinstance(data, dict) else data
    if not isinstance(items, list):
        items = []
        data = {"walkthroughs": items}

    taken = {str(item.get("id") or "") for item in items if isinstance(item, dict)}
    base, suffix = walkthrough["id"], 2
    while walkthrough["id"] in taken:
        walkthrough["id"] = f"{base}-{suffix}"
        suffix += 1
    items.append(walkthrough)

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(data, indent=4, ensure_ascii=False) + "\n",
                       encoding="utf-8")
        tmp.replace(path)
        return True
    except Exception as error:
        logger.info("[Teach] Could not save the walkthrough: %s", error)
        return False


def reset() -> None:
    """Drop a recording without saving (tests, and quitting)."""
    global _session
    _stop_watcher()
    with _lock:
        _session = None


def handle_teach_command(command) -> bool:
    """Route `/teach ...` and, while recording, every step. True when handled."""
    text = " ".join(str(command or "").split()).rstrip(" .")
    match = _TEACH.match(text)
    if match:
        rest = match.group("rest").strip()
        lowered = rest.lower()
        if lowered in _FINISH_WORDS:
            finish()
            return True
        if lowered in _CANCEL_WORDS:
            return cancel()
        return start(rest)

    with _lock:
        active = _session is not None
    if not active:
        return False
    if text.lower() in _CANCEL_WORDS:
        # "stop" while recording means stop recording, not record the word
        # and not quit the assistant out from under a demonstration.
        return cancel()
    return record(text)
