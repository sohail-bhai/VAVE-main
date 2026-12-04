"""The doctor's vocabulary: what a result is, and what the machine owes.

Moved out of doctor.py as-is: the three verdicts, the shape of one result,
the Python floor and the package lists the environment checks read. Nothing
here looks at the machine; doctor re-exports every name so its callers and
tests do not change at all.
"""
from __future__ import annotations

from pathlib import Path
from typing import Dict

OK = "ok"
WARN = "warn"
FAIL = "fail"

MIN_PYTHON = (3, 10)

# Checks must not depend on the shell's working directory: `vave doctor` run
# from anywhere still has to find the project's own files.
PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Packages the assistant cannot do its job without, and what each one powers.
CORE_PACKAGES = [
    ("customtkinter", "desktop dashboard"),
    ("pyttsx3", "spoken replies"),
    ("speech_recognition", "microphone input"),
    ("pyautogui", "keyboard and mouse actions"),
    ("psutil", "battery and system state"),
]

OPTIONAL_PACKAGES = [
    ("pyaudio", "microphone capture", "pipwin install pyaudio"),
    ("playwright", "browser automation", "pip install playwright"),
    ("chromadb", "semantic memory", "pip install chromadb"),
    ("pycaw", "exact Windows volume", "pip install pycaw comtypes"),
]


def _result(name: str, status: str, detail: str, fix: str = "") -> Dict[str, str]:
    return {"name": name, "status": status, "detail": detail, "fix": fix}
