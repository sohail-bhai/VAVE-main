import os
from datetime import datetime
from pathlib import Path

from assistant.speech import speak, listen
from assistant.config import (get_float_setting, get_int_setting,
                             get_setting)
from assistant import paths as _paths

PROJECT_ROOT = Path(__file__).resolve().parent.parent
# Writable by a standard user on an installed copy (see assistant/paths).
NOTES_FILE = _paths.data_root() / "notes.txt"

def _notes_path():
    data_dir = os.environ.get("VAVE_DATA_DIR") or get_setting("vave_data_dir", "")
    return Path(data_dir) / "notes.txt" if data_dir else NOTES_FILE


def _writable_notes_path():
    path = _notes_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def add_note(text=None):
    """Write a note to the notes file.

    With `text` given - the brain's tool route - the user's words are
    written as said, with no second listen. Without it the flow is spoken:
    ask, listen, save. "Note that the wifi password is falcon9" must land
    in the same file "read my notes back" reads from, whichever path said
    it, so both routes end here.
    """
    if text is None:
        speak("What should I write?")
        note = listen(
            timeout=10,
            max_phrase_time=get_int_setting("notes_max_phrase_time", 60),
            pause_seconds=get_float_setting("notes_pause_seconds", 3.0)
        )
        if not note:
            speak("No note was added.")
            return
    else:
        note = str(text).strip()
        if not note:
            speak("No note was added.")
            return

    timestamp = datetime.now().strftime("%d %B %Y, %I:%M %p")

    # Receipt first, write second: the previous contents are what an undo
    # needs, and they are gone once the append lands.
    from assistant import receipts
    receipts.record_restore_file(_notes_path(), "the note I added",
                                 directory=_notes_path().parent)

    with open(_writable_notes_path(), "a", encoding="utf-8") as file:
        file.write(f"[{timestamp}] {note}\n")

    speak("Note saved.")

def read_notes():
    try:
        with open(_notes_path(), "r", encoding="utf-8") as file:
            notes = [line.strip() for line in file if line.strip()]
    except FileNotFoundError:
        notes = []

    if not notes:
        speak("You have no notes.")
        return

    speak("Reading your notes.")

    for note in notes[-5:]:
        speak(note)

def clear_notes():
    from assistant import receipts
    receipts.record_restore_file(_notes_path(), "clearing your notes",
                                 directory=_notes_path().parent)
    _writable_notes_path().write_text("", encoding="utf-8")
    speak("All notes cleared.")
