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


def _post_wm_close_for_pids(pids: set[int]) -> None:
    """Send WM_CLOSE cleanly to visible windows of spawned test apps."""
    if not pids:
        return
    try:
        import ctypes
        import win32gui
        import win32process
    except Exception:
        return
    user32 = ctypes.windll.user32

    def _close_match(hwnd, _):
        try:
            if not win32gui.IsWindowVisible(hwnd):
                return True
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            if pid in pids:
                user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
        except Exception:
            pass
        return True

    try:
        win32gui.EnumWindows(_close_match, None)
    except Exception:
        pass


def _close_apps_opened_by_the_run() -> None:
    if os.name != "nt":
        return
    closed = []
    try:
        import psutil
    except ImportError:
        return
    candidates = []
    for process in psutil.process_iter(["name", "create_time"]):
        try:
            name = (process.info.get("name") or "")
            if name not in _APPS_CLOSED_AT_EXIT:
                continue
            created = process.info.get("create_time") or 0
            if created < _RUN_STARTED - 1.0:
                continue  # open before the run: not ours to close
            candidates.append(process)
            closed.append(name)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    if not candidates:
        return

    pids = {getattr(proc, "pid", None) for proc in candidates}
    pids.discard(None)
    _post_wm_close_for_pids(pids)
    if pids:
        try:
            _, alive = psutil.wait_procs(candidates, timeout=2.0)
        except Exception:
            alive = candidates
    else:
        alive = candidates
    for process in alive:
        try:
            process.terminate()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    if closed:
        print(f"\n[test harness] closed apps opened during the run: "
              f"{sorted(set(closed))}", flush=True)


def _report_and_stop_managed_threads() -> None:
    """Catch managed worker threads leaked past test teardown (and stop them).

    Registered at package-import time so atexit (LIFO) runs this *after* any
    runtime shutdown_runtime hook registered during tests. Non-bootstrap unit
    tests that start a managed worker (e.g. Notifier/LocalServer) without
    closing it surface here for `scripts/run_tests.py`.
    """
    if not os.environ.get("VAVE_TEST_UNDER_RUNNER"):
        return
    try:
        from assistant.reliability import lifecycle
    except Exception:
        return
    leftover = lifecycle.active_names()
    if not leftover:
        return
    print(f"\nLeftover managed threads: {', '.join(leftover)}", flush=True)
    try:
        lifecycle.shutdown_all(join_timeout=2.0)
    except Exception:
        pass


# Registered first so atexit LIFO executes it last (after bootstrap.shutdown_runtime).
atexit.register(_report_and_stop_managed_threads)
# Isolated gates use a non-input desktop. Never close apps on the user's desktop.
if os.environ.get("ALINA_ISOLATED_TEST_DESKTOP") != "1":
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
