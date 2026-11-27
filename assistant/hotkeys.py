"""The global hotkey strings, in one place.

`assistant/interrupter.py` registers these with the keyboard hook, and the
dashboard's Ctrl+/ shortcut sheet is built from the same names, so the sheet
cannot list a combination the app does not actually register. This module
does not import the keyboard library, so the GUI can use it on any machine.
"""

POINT_AT = "ctrl+shift+t"
PRESENCE = "ctrl+shift+h"
GUIDANCE = "ctrl+shift+g"
INTERRUPT = "ctrl+shift+space"
KILL_SWITCH = "ctrl+alt+shift+k"
PUSH_TO_TALK_DEFAULT = "ctrl+alt+space"


def push_to_talk_combo() -> str:
    """The push-to-talk combination from settings, as interrupter registers it."""
    from assistant.config import get_setting
    return str(get_setting("push_to_talk_hotkey", PUSH_TO_TALK_DEFAULT)
               ).strip().lower()


def shortcut_rows() -> list:
    """[(combo, what it does)] for every global hotkey, with live settings applied."""
    push = push_to_talk_combo()
    rows = [
        (POINT_AT, "Point at part of the screen and ask about it"),
        (PRESENCE, "Show or hide the desktop presence pill"),
        (GUIDANCE, "Next step of a running walkthrough"),
        (INTERRUPT, "Stop TEJAS speaking"),
        (KILL_SWITCH, "Hard stop: halt everything TEJAS is doing"),
    ]
    if push:
        rows.insert(0, (push, "Push to talk: say one command from any app"))
    else:
        rows.insert(0, ("(off)", "Push to talk is disabled in settings"))
    return rows
