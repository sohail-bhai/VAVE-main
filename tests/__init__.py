"""Harness-level cleanup: nothing a test run opens is left open.

Discovery imports this package first, which is what makes the exit hook
reliable. During a test run a few paths can legitimately start a real
GUI app (window-automation fixtures on Windows, a manual GUI smoke
pass); before this module existed those apps stayed open after the run.
The hook closes only processes that appeared DURING the run - a
Calculator the user had open for an hour is not touched - and says
plainly what it closed.

`os.system` needs no tracking: it blocks until the child exits, so an
app launched through it is already closed by the time the call returns.
The leak vector is detached GUI processes (`start` style launches), and
those are recognised by name at exit.
"""
import atexit
import os
import shutil
import tempfile
import time

_RUN_STARTED = time.time()

# Every runtime store honours VAVE_DATA_DIR. Setting it before any test
# module imports its writers means a plain unittest.TestCase that starts a
# daemon cannot rewrite the user's real data/ folder either. VaveTestCase
# still narrows it per test; this is the floor underneath that.
if not os.environ.get("VAVE_DATA_DIR"):
    _RUN_DATA_DIR = tempfile.mkdtemp(prefix="vave-tests-")
    os.environ["VAVE_DATA_DIR"] = _RUN_DATA_DIR
    atexit.register(shutil.rmtree, _RUN_DATA_DIR, True)

# A stored approval is announced on the desktop as a toast with buttons, and
# announcing it from a test would put a real notification - and register the
# vave:// handler - on the desktop of whoever ran the suite. This is the same
# bargain as VAVE_DATA_DIR above: the harness is quiet by default, and the
# tests that exercise the announcement clear this for one test.
os.environ["VAVE_TEST_QUIET"] = "1"

# The apps the window-automation tests exercise. Deliberately narrow:
# closing an editor the user was writing in would be worse than the bug.
# Windows 11's Calculator runs as CalculatorApp.exe - the hook missed it
# for months because it only matched Calculator.exe.
_APPS_CLOSED_AT_EXIT = {"Calculator.exe", "CalculatorApp.exe",
                        "Notepad.exe", "calc.exe", "notepad.exe"}


def _close_apps_opened_by_the_run() -> None:
    if os.name != "nt":
        return
    closed = []
    try:
        import psutil
    except ImportError:
        return
    for process in psutil.process_iter(["name", "create_time"]):
        try:
            name = (process.info.get("name") or "")
            if name not in _APPS_CLOSED_AT_EXIT:
                continue
            created = process.info.get("create_time") or 0
            if created < _RUN_STARTED - 1.0:
                continue  # open before the run: not ours to close
            process.terminate()
            closed.append(name)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    if closed:
        print(f"\n[test harness] closed apps opened during the run: "
              f"{sorted(set(closed))}", flush=True)


atexit.register(_close_apps_opened_by_the_run)


# Tcl objects (StringVar, after callbacks) must be finalized in the same
# thread that created the Tk interpreter.  A worker thread that triggers a
# GC cycle can otherwise collect them and crash with Tcl_AsyncDelete.
# Wrapping destroy() to run gc.collect() in the main thread right after
# teardown forces any orphaned Tcl objects to finalize here, not later.
import gc as _gc  # noqa: E402


def _patch_destroy_with_gc(cls):
    _orig_destroy = cls.destroy

    def _destroy_and_collect(self, *_args, **_kwargs):
        try:
            return _orig_destroy(self, *_args, **_kwargs)
        finally:
            _gc.collect()

    cls.destroy = _destroy_and_collect


try:
    import tkinter  # noqa: E402
    _patch_destroy_with_gc(tkinter.Tk)
    _patch_destroy_with_gc(tkinter.Toplevel)
except ImportError:
    pass

try:
    import customtkinter  # noqa: E402
    _patch_destroy_with_gc(customtkinter.CTk)
    _patch_destroy_with_gc(customtkinter.CTkToplevel)
except (ImportError, AttributeError):
    pass
