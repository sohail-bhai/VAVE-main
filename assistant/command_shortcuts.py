"""Shortcuts: the owner's own phrases, and what they run.

Moved out of commands.py as-is: creating, listing and deleting shortcuts and
applying one when its trigger is heard. A trigger may not shadow a phrase the
dispatcher already owns, so this reads the dispatcher's pattern table through
the commands namespace at call time - the same way it reaches the settings,
the speaker and the dispatcher itself. Tests patching
assistant.commands.<name> see exactly the calls they always did; commands
re-exports every name here so its callers do not change at all.
"""
from __future__ import annotations

import contextvars
import logging
logger = logging.getLogger(__name__)

import re

_shortcut_depth = contextvars.ContextVar("alina_shortcut_replay_depth", default=0)
MAX_SHORTCUT_DEPTH = 3

# commands re-exports these names at the bottom of its module, so the
# import must be lazy (deferred to first attribute access) to avoid a
# circular dependency at module load time. Calls into it go through this
# namespace at call time, so tests patching assistant.commands.<name> keep
# working.
class _LazyModule:
    def __init__(self, module_name):
        self._module_name = module_name
        self._mod = None
    def __getattr__(self, name):
        if self._mod is None:
            import importlib
            self._mod = importlib.import_module(self._module_name)
        return getattr(self._mod, name)


commands = _LazyModule("assistant.commands")

_SHORTCUT_CREATE_PATTERN = re.compile(
    r"^\s*(?:please\s+)?when\s+(?:i|we)\s+(?:say|ask)\s+(?P<trigger>.+?)\s+"
    r"(?:do|run|execute|open|say)\s+(?P<expansion>.+?)\s*[.!]?\s*$",
    re.IGNORECASE,
)
_SHORTCUT_CREATE2_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:create|make|add)\s+(?:a\s+)?shortcut\s+(?:called\s+|named\s+)?"
    r"(?P<trigger>.+?)\s+(?:for|that\s+(?:does|runs)|to\s+(?:do|run))\s+"
    r"(?P<expansion>.+?)\s*[.!]?\s*$",
    re.IGNORECASE,
)
_SHORTCUT_DELETE_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:delete|remove|forget)\s+(?:the\s+)?shortcut\s+"
    r"(?:called\s+|named\s+)?(?P<trigger>.+?)\s*[.!]?\s*$",
    re.IGNORECASE,
)
_SHORTCUT_LIST_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:list|show)\s+(?:my\s+)?shortcuts\s*[.!]?\s*$"
    r"|^\s*(?:please\s+)?what\s+are\s+my\s+shortcuts\s*[.!]?\s*$",
    re.IGNORECASE,
)


def _shortcut_store():
    """The control plane's store when shortcut tables are reachable."""
    try:
        from assistant.control.service import get_control_plane
        plane = get_control_plane()
        if plane is not None and hasattr(plane.store, "save_command_shortcut"):
            return plane.store
    except Exception:
        logger.debug("Best-effort step failed; continuing.", exc_info=True)
    return None


def _shortcut_trigger_reserved(trigger, ignore_workspace=None):
    """A description of the built-in a trigger may not shadow, or None."""
    checks = (
        ("the stop and goodbye words", commands._QUIT_PATTERN),
        ("asking for the time", commands._TIME_PATTERN),
        ("asking for the date", commands._DATE_PATTERN),
        ("the battery check", commands._BATTERY_PATTERN),
        ("taking a screenshot", commands._SCREENSHOT_PATTERN),
        ("locking the laptop", commands._LOCK_PATTERN),
        ("shutting down", commands._SYSTEM_SHUTDOWN_PATTERN),
        ("restarting", commands._SYSTEM_RESTART_PATTERN),
        ("adding a note", commands._ADD_NOTE_PATTERN),
        ("reading notes", commands._READ_NOTES_PATTERN),
        ("clearing notes", commands._CLEAR_NOTES_PATTERN),
        ("checking weather", commands._WEATHER_PATTERN),
        ("listing windows", commands._LIST_WINDOWS_PATTERN),
    )
    for description, pattern in checks:
        if pattern.match(trigger):
            return description
    for pattern, keys, spoken in commands._ATOMIC_PATTERNS:
        if pattern.match(trigger):
            return "a built-in desktop action"
    for pattern, name, spoken in commands._MEDIA_PATTERNS:
        if pattern.match(trigger):
            return "a media command"
    if "volume" in trigger or "mute" in trigger:
        return "a volume command"
    if "shortcut" in trigger:
        return "the shortcut commands"
    for routine_name in commands.get_setting("routines", {}):
        r_name = routine_name.lower().strip()
        if trigger == r_name or trigger in (
                f"run {r_name}", f"start {r_name}", f"activate {r_name}",
                f"routine {r_name}", f"run routine {r_name}"):
            return f"the '{routine_name}' routine"
    for workspace_name in commands.get_setting("workspaces", {}) or {}:
        w_name = str(workspace_name or "").strip().lower()
        if (w_name and w_name != str(ignore_workspace or "").strip().lower()
                and trigger == f"start {w_name}"):
            return f"the '{workspace_name}' workspace"
    return None


def handle_shortcut_command(command):
    """Create, delete or list personal shortcuts: 'when I say X do Y'."""
    command = str(command or "").strip()

    if _SHORTCUT_LIST_PATTERN.match(command):
        store = _shortcut_store()
        if store is None:
            commands.speak("My shortcut store is not available right now.")
            return True
        shortcuts = store.list_command_shortcuts()
        if not shortcuts:
            commands.speak("You have no shortcuts yet. Say: when I say something, do something.")
        else:
            names = ", ".join(s["trigger"] for s in shortcuts[:10])
            commands.speak(f"You have {len(shortcuts)} shortcuts: {names}.")
        return True

    match = _SHORTCUT_DELETE_PATTERN.match(command)
    if match:
        store = _shortcut_store()
        if store is None:
            commands.speak("My shortcut store is not available right now.")
            return True
        trigger = match.group("trigger").strip().lower()
        if store.delete_command_shortcut(trigger):
            commands.speak(f"Removed the shortcut {trigger}.")
        else:
            commands.speak(f"There is no shortcut called {trigger}.")
        return True

    match = _SHORTCUT_CREATE_PATTERN.match(command) or _SHORTCUT_CREATE2_PATTERN.match(command)
    if match:
        store = _shortcut_store()
        if store is None:
            commands.speak("My shortcut store is not available right now.")
            return True
        trigger = match.group("trigger").strip().lower()
        expansion = match.group("expansion").strip().lower()
        if not trigger or not expansion:
            return True
        if trigger == expansion:
            commands.speak("A shortcut has to do something different from its trigger.")
            return True
        reserved = _shortcut_trigger_reserved(trigger)
        if reserved:
            commands.speak(f"'{trigger}' is already {reserved}, so it cannot be a shortcut.")
            return True
        if store.get_command_shortcut(expansion) is not None:
            commands.speak("That would point one shortcut at another, so I left it alone.")
            return True
        store.save_command_shortcut(trigger, expansion)
        commands.speak(f"Okay. From now on, saying {trigger} means {expansion}.")
        return True

    return False


def shortcut_rows(limit=None):
    """[(trigger, expansion)] for the owner's own shortcuts, newest first.

    The Ctrl+/ sheet lists these beside the hotkeys: a phrase the person
    created is the easiest one to forget, and a shortcut nobody can find is a
    shortcut that does not exist. Read-only, and quiet by design - the sheet
    opens often, so a missing store shows an empty section, never an error.
    """
    store = _shortcut_store()
    if store is None:
        return []
    try:
        shortcuts = store.list_command_shortcuts() or []
    except Exception:
        logger.info("Could not list shortcuts for the sheet", exc_info=True)
        return []
    rows = []
    for entry in shortcuts:
        if not isinstance(entry, dict):
            continue
        trigger = str(entry.get("trigger") or "").strip()
        expansion = str(entry.get("expansion") or "").strip()
        if trigger and expansion:
            rows.append((trigger, expansion))
    return rows[:limit] if limit else rows


def apply_shortcut(command):
    """Expand an exact shortcut match. Returns False when it is not a shortcut."""
    clean = str(command or "").strip().lower()
    if not clean:
        return False
    store = _shortcut_store()
    if store is None:
        return False
    shortcut = store.get_command_shortcut(clean)
    if shortcut is None:
        return False
    store.record_command_shortcut_use(clean)
    commands._record_usage(f"shortcut:{clean}", category="shortcut")
    expansion = str(shortcut.get("expansion", "")).strip()
    if _shortcut_depth.get() >= MAX_SHORTCUT_DEPTH:
        commands.speak("That shortcut loops back into shortcuts, so I stopped.")
        return True
    commands.speak(f"Shortcut: {expansion}.")
    depth_token = _shortcut_depth.set(_shortcut_depth.get() + 1)
    try:
        outcome = commands.execute_command_detailed(expansion)
        if not outcome.should_continue:
            from assistant.command_routines import _QuitRoutine
            raise _QuitRoutine()
    finally:
        _shortcut_depth.reset(depth_token)
    return True
