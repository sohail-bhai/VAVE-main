"""Ask once when a how-to names something ALINA can do anyway.

"point to how i can open notepad" is two requests in one sentence: show me
where it is, or open it for me. Guessing picks the wrong one half the time;
a model round trip is slower than one short question. So the question is
asked, and both answers are real:

- "point it out" moves the orb to the on-screen label for it.
- "do it" carries out the request through the same guard-checked path a
  spoken command uses, or hands a longer sentence back to the normal route.

The offer covers opening a known app - the whole request when that is all it
is, and its leading "open <app>" clause when the sentence goes on ("open
netflix and watch a movie"). It also covers the few atomic things VAVE really
does (a screenshot, the battery, the clipboard), where it says plainly that
there is nothing to point at.

After the pointer lands on a label it remembers the spot, so "click it" can
press exactly what was pointed at instead of making the person hunt for it -
and "okay", or a click on the dashboard, is how the arrow is sent away.

A point that missed is not a dead end: the near names the pointer found are
kept, and "/point 2" points at the second one.

The offer is not limited to apps and screenshots. Anything VAVE carries out by
itself with nothing to point at - the volume, the lock screen, playback, a
window - is offered the same way, and says so plainly.

Only one question is asked at a time (`assistant.questions`): while an
approval is waiting, "do it" belongs to the approval, not to this.
"""
from __future__ import annotations

import re
import sys
import threading
import time

from assistant import questions
from assistant.speech import speak

# How long the question stays answerable. Long enough to read the orb, short
# enough that a later "do it" is about the current request, not this one.
CHOICE_SECONDS = 120.0
# How long a pointed-at spot can still be clicked.
FOUND_SECONDS = 90.0

_POINTED_HOW_TO = re.compile(
    r"^(?:please\s+)?(?:"
    r"(?:point|show)\s+(?:me\s+)?(?:to|at)\s+how\s+"
    r"(?:(?:do|can|could|should)\s+i|i\s+(?:can|could|should|do))\s+"
    r"|show\s+me\s+how\s+(?:to|(?:(?:do|can|could|should)\s+i"
    r"|i\s+(?:can|could|should|do)))\s+"
    r"|how\s+(?:(?:do|can|could|should)\s+i|i\s+(?:can|could|should|do))\s+"
    r")(?P<task>.+)$",
    re.IGNORECASE,
)

# A request that keeps going after the app name: "open netflix and watch a
# movie", "open chrome, then download it". Only the clause boundary matters;
# the rest is left to the normal route.
_CLAUSE = re.compile(r"\s*[,;]\s*|\s+(?:and|then)\s+", re.IGNORECASE)

_POINT_ANSWERS = frozenset({
    "point it out", "point it", "point", "show me", "show it",
    "point it for me", "where",
})
_DO_ANSWERS = frozenset({
    "do it", "do it yourself", "do it myself", "you do it", "just do it",
    "open it", "you open it", "run it", "do that", "go ahead",
})
_CLICK_ANSWERS = frozenset({"click it", "press it", "click that", "press that"})
# "Seen it": clears a live arrow without pressing anything.
_ACK_ANSWERS = frozenset({
    "okay", "ok", "got it", "seen it", "thanks", "clear it", "dismiss",
    "dismiss the pointer", "acknowledged",
})
_CANCEL_ANSWERS = frozenset({
    "cancel", "never mind", "forget it", "no", "nothing", "stop",
})

# The atomic fast-path requests with nothing on screen to point at.
_NO_LABEL_TOOLS = frozenset({"take_screenshot", "tell_battery", "read_clipboard"})

# Requests VAVE carries out itself that have no button to point at either.
# Same offer, same plain answer; only the route that runs them differs.
_DIRECT_TASKS = (
    re.compile(r"^(?:please\s+)?(?:"
               r"turn\s+(?:the\s+)?volume\s+(?:up|down)|"
               r"volume\s+(?:up|down)|increase\s+(?:the\s+)?volume|"
               r"decrease\s+(?:the\s+)?volume|mute|unmute|louder|quieter)\s*$"),
    re.compile(r"^(?:please\s+)?(?:lock|lock\s+the\s+(?:computer|pc|screen))\s*$"),
    re.compile(r"^(?:please\s+)?(?:"
               r"play|pause|resume\s+playback|stop\s+the\s+music|"
               r"next\s+track|previous\s+track)\s*$"),
    re.compile(r"^(?:please\s+)?(?:minimi[sz]e|maximi[sz]e)\s+(?:the\s+)?window\s*$"),
    re.compile(r"^(?:please\s+)?(?:shut\s+down|restart)\s+(?:the\s+)?"
               r"(?:computer|pc)\s*$"),
)

# How long the near names from a miss stay usable as "/point 2".
SUGGESTION_SECONDS = 90.0

_lock = threading.Lock()
_pending = None  # {"task", "whole", "label", "pointable", "at"}
_found = None  # {"label", "point", "at"}
_point_version = 0
_suggestions = None  # {"names": [...], "at"}

questions.register(
    "point choice", lambda: _pending_is_live(_pending, time.monotonic()))


def _speak(text: str) -> None:
    """Speak through commands' `speak` so tests and callers patch one name."""
    commands = sys.modules.get("assistant.commands")
    fn = getattr(commands, "speak", speak) if commands is not None else speak
    fn(text)


def _clean(text) -> str:
    return " ".join(str(text or "").lower().split()).strip(" ?.!")


def _pending_is_live(entry, now) -> bool:
    return entry is not None and now - entry["at"] <= CHOICE_SECONDS


def _found_is_live(entry, now) -> bool:
    return entry is not None and now - entry["at"] <= FOUND_SECONDS


def reset() -> None:
    """Forget a pending question and any pointed-at spot (tests, "stop")."""
    global _pending, _found, _suggestions, _point_version
    with _lock:
        _pending = None
        _found = None
        _point_version += 1
        _suggestions = None


def remember_suggestions(names) -> None:
    """Keep the near names a miss offered, for "/point 1", "/point 2".

    A miss that only says "not found" leaves nothing to do next; the names
    it printed are the next step, and a number is easier to say than a label
    that was just mis-heard.
    """
    global _suggestions
    cleaned = [" ".join(str(name).split()) for name in (names or [])]
    cleaned = [name for name in cleaned if name][:5]
    with _lock:
        _suggestions = ({"names": cleaned, "at": time.monotonic()}
                        if cleaned else None)


def suggestions():
    """The names still offered by a recent miss, or [] when stale."""
    with _lock:
        entry = _suggestions
    if entry is None or time.monotonic() - entry["at"] > SUGGESTION_SECONDS:
        return []
    return list(entry["names"])


def suggestion_at(number):
    """The name at a 1-based position in that list, or "" when there is none."""
    try:
        index = int(number)
    except (TypeError, ValueError):
        return ""
    names = suggestions()
    if 1 <= index <= len(names):
        return names[index - 1]
    return ""


def clear_point() -> None:
    global _found, _point_version
    with _lock:
        _found = None
        _point_version += 1


def remember_point(label, point, *, foreground=None) -> None:
    """The pointer found `label` at `point`: "click it" can press that spot."""
    global _found, _point_version
    if not label or not point:
        return
    try:
        x, y = int(point[0]), int(point[1])
    except (TypeError, ValueError, IndexError):
        return
    from assistant import screen_target

    window = screen_target.active_window()
    if not window or (foreground is not None and window.handle != foreground):
        return
    if not screen_target.owns_point(window, (x, y)):
        return
    with _lock:
        _point_version += 1
        _found = {"label": str(label), "point": (x, y), "window": window,
                  "at": time.monotonic(), "version": _point_version}


def last_point():
    """The spot the pointer last landed on, or None when it is stale."""
    with _lock:
        entry = _found
    return dict(entry) if _found_is_live(entry, time.monotonic()) else None


def _app_to_open(task):
    """The app a request opens, or None. Takes the leading clause too.

    "open netflix and watch a movie" opens netflix; the rest of the sentence
    is a separate request, so only the first clause is read here.
    """
    from assistant import fast_path

    def opened(text):
        found = fast_path.match(text)
        if not found:
            return None
        tool, args = found
        # Only an app has a label on screen to point at; "take a screenshot"
        # has nothing to point to, so it is not worth a question.
        if tool != "open_app":
            return None
        return str(args.get("app_name") or "").strip() or None

    whole = opened(task)
    if whole:
        return whole, task
    first = _CLAUSE.split(task, maxsplit=1)[0].strip()
    if first and first != task:
        label = opened(first)
        if label:
            return label, first
    return None


def _eligible(command):
    """The offer for this request: {label, task, whole, pointable}, or None."""
    match = _POINTED_HOW_TO.match(str(command or "").strip())
    if not match:
        return None
    task = " ".join(match.group("task").split()).rstrip(" .?!")
    if not task:
        return None
    target = _app_to_open(task)
    if target is not None:
        label, open_task = target
        return {"label": label, "task": open_task, "whole": task,
                "pointable": True}
    from assistant import fast_path

    found = fast_path.match(task)
    if found and found[0] in _NO_LABEL_TOOLS:
        return {"label": "", "task": task, "whole": task, "pointable": False}
    if any(pattern.match(task) for pattern in _DIRECT_TASKS):
        # Nothing on screen to point at, but VAVE does it itself, so the same
        # question is worth asking instead of a model round trip.
        return {"label": "", "task": task, "whole": task, "pointable": False}
    return None


def offer_point_choice(command) -> bool:
    """Ask "point it out, or shall I do it?" - True when the question was asked."""
    global _pending
    if questions.busy(except_owner="point choice"):
        # An approval or a walkthrough question is already waiting; a second
        # question would make "do it" ambiguous.
        return False
    eligible = _eligible(command)
    if eligible is None:
        return False
    with _lock:
        _pending = dict(eligible, at=time.monotonic())
    if not eligible["pointable"]:
        _speak(f"I can {eligible['task']}. There is nothing on screen to point "
               "at. Say 'do it' or 'never mind'.")
    elif eligible["task"] == eligible["whole"]:
        _speak(f"I can point out where {eligible['label']} is, or open it for "
               "you. Say 'point it out' or 'do it'.")
    else:
        _speak(f"I can point out where {eligible['label']} is, or take on the "
               "whole request. Say 'point it out' or 'do it'.")
    return True


def _click_at(spot) -> str:
    from assistant import call_context, guard, screen_target

    def still_requested():
        with _lock:
            return spot["version"] == _point_version

    try:
        return str(screen_target.click_pointed(spot, still_requested=still_requested))
    except call_context.Cancelled:
        raise
    except guard.ToolDenied:
        return "That click needs your approval, so I left it for you."
    except Exception:
        return "That click did not work, so please do it yourself."


def answer_point_choice(command) -> bool:
    """Answer the pending question. True when this command was the answer."""
    global _pending, _found
    text = _clean(command)

    if text in _CLICK_ANSWERS:
        with _lock:
            spot = _found if _found_is_live(_found, time.monotonic()) else None
            if spot is not None:
                _found = None
        if spot is not None:
            _speak(_click_at(spot))
            return True
        _speak("Point to a control first, then ask me to click it.")
        return True

    if text in _ACK_ANSWERS:
        # Only an arrow that is actually up: "okay" must not become a
        # command just because something was pointed at a minute ago.
        with _lock:
            entry = _pending
            still_asking = _pending_is_live(entry, time.monotonic())
        if not still_asking and last_point() is not None:
            with _lock:
                _found = None
            from assistant.events import EVENT_SCREEN_POINT, get_global_event_bus

            bus = get_global_event_bus()
            if bus is not None:
                bus.emit(EVENT_SCREEN_POINT, target="")
            _speak("Okay.")
            return True

    with _lock:
        entry = _pending
        if not _pending_is_live(entry, time.monotonic()):
            _pending = None
            return False
        if text in _CANCEL_ANSWERS:
            _pending = None
            _speak("Okay.")
            return True

    if text in _POINT_ANSWERS:
        if not entry["pointable"]:
            _speak("There is nothing on screen to point at for that one. Say "
                   "'do it' if you want me to.")
            return True
        with _lock:
            _pending = None
        from assistant.events import EVENT_SCREEN_POINT, get_global_event_bus

        bus = get_global_event_bus()
        if bus is None:
            _speak("Open the ALINA dashboard to use the on-screen pointer.")
        else:
            bus.emit(EVENT_SCREEN_POINT, target=entry["label"])
        return True

    if text in _DO_ANSWERS:
        if questions.is_open("approval"):
            # The approval is the question that owns "do it" right now.
            return False
        with _lock:
            _pending = None
        if entry["task"] == entry["whole"]:
            from assistant import fast_path

            result = fast_path.run(entry["task"])
            if result:
                _speak(result)
                return True
        # A longer request, or a fast path that declined: the rest of the
        # sentence goes back through the route it would have used anyway.
        from assistant import commands

        commands.execute_command(entry["whole"])
        return True

    return False
