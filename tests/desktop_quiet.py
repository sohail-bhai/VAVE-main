"""Real-window tests need the desktop, and only one suite can have it.

Two suites on one desktop close each other's windows, so the test that loses
the race fails for a reason that has nothing to do with the code. The runner
takes a machine-wide lock before it starts one; a module started directly, as
`python -m unittest tests.test_notepad_workflow`, knows nothing about it.

These helpers let a real-window test ask, and skip with a clear reason instead
of failing. A skip here is honest: the same test runs in the gate.

`VAVE_TEST_UNDER_RUNNER=1` means this process was started by a run that
already holds the lock, so the desktop is ours.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

REASON = "another test run is using this desktop right now"


def another_run_holds_the_desktop() -> bool:
    """True when a different suite process holds the machine-wide run lock."""
    if os.environ.get("VAVE_TEST_UNDER_RUNNER") == "1":
        return False
    override = os.environ.get("VAVE_TEST_RUN_LOCK", "").strip()
    path = Path(override) if override else (
        Path(tempfile.gettempdir()) / "vave-test-run.lock")
    try:
        from assistant.filelock import hold
    except Exception:
        return False
    try:
        with hold(path, timeout=0):
            return False
    except TimeoutError:
        return True
    except OSError:
        return False


def require_free_desktop(case) -> None:
    """Skip the calling test when another suite holds this desktop."""
    if another_run_holds_the_desktop():
        case.skipTest(REASON)
