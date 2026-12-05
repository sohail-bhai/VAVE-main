"""Drive a real Win32 fixture on an isolated Windows desktop."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import uuid


def launch(desktop_name, mode, folder):
    import win32process

    executable = sys._base_executable
    startup = win32process.STARTUPINFO()
    startup.lpDesktop = "winsta0\\" + desktop_name
    command = subprocess.list2cmdline([
        executable, str(Path(__file__).resolve()), mode, desktop_name, str(folder),
    ])
    root = Path(__file__).resolve().parents[1]
    python_path = [str(root), *(path for path in sys.path if path)]
    environment = dict(os.environ, PYTHONPATH=os.pathsep.join(python_path))
    process, thread, _, _ = win32process.CreateProcess(
        executable, command, None, None, False, subprocess.CREATE_NO_WINDOW,
        environment, str(root), startup,
    )
    thread.Close()
    return process


def close_process(process):
    import win32api
    import win32event

    if win32event.WaitForSingleObject(process, 0) != win32event.WAIT_OBJECT_0:
        win32api.TerminateProcess(process, 1)
        win32event.WaitForSingleObject(process, 5000)
    process.Close()


def run_fixture(folder, title):
    import win32api
    import win32con
    import win32gui

    handles = []

    def on_message(hwnd, message, wparam, lparam):
        if message == win32con.WM_COMMAND and wparam & 0xffff == 100:
            if hwnd != handles[0]:
                (folder / "unexpected-input.txt").write_text("decoy", encoding="utf-8")
            win32gui.SetWindowText(lparam, "Review confirmed")
            return 0
        return win32gui.DefWindowProc(hwnd, message, wparam, lparam)

    module = win32api.GetModuleHandle(None)
    window_class = win32gui.WNDCLASS()
    window_class.hInstance = module
    window_class.lpszClassName = "VaveGateFixture"
    window_class.lpfnWndProc = on_message
    win32gui.RegisterClass(window_class)
    for index, name in enumerate((title, "Unrelated " + title)):
        handle = win32gui.CreateWindowEx(
            win32con.WS_EX_TOPMOST if index else 0, window_class.lpszClassName, name,
            win32con.WS_OVERLAPPEDWINDOW | win32con.WS_VISIBLE,
            80 + index * 500, 85, 450, 280, 0, 0, module, None,
        )
        handles.append(handle)
        win32gui.CreateWindow(
            "Button", "Continue", win32con.WS_CHILD | win32con.WS_VISIBLE,
            35, 55, 215, 45, handle, 100, module, None,
        )
        win32gui.UpdateWindow(handle)
    (folder / "handles.json").write_text(json.dumps(handles), encoding="utf-8")
    win32gui.PumpMessages()


def run_probe(desktop_name, folder):
    from assistant import desktop_execution as desktop, guard, system_tasks

    fixture = launch(desktop_name, "fixture", folder)
    try:
        handles_file = folder / "handles.json"
        deadline = time.monotonic() + 8
        while not handles_file.exists() and time.monotonic() < deadline:
            time.sleep(.1)
        target, decoy = json.loads(handles_file.read_text(encoding="utf-8"))
        focus = target

        def select(title):
            window = system_tasks._find_window(title)
            assert window and window.NativeWindowHandle == target, (window, target)
            desktop.record_activation(window.NativeWindowHandle)
            return "Focused the test window."

        def approve(function, _tool_name=None, **args):
            return function(**args)

        execution = desktop.DesktopExecution()
        # The test desktop never becomes the user's input desktop. Supply
        # its two real HWNDs and foreground state. Windows' desktop-root APIs
        # still expose the input desktop here. Name matching, observation
        # and InvokePattern use the fixture's real native controls.
        with patch.object(desktop, "foreground_handle", side_effect=lambda: focus), \
             patch("assistant.tasks_windows.desktop_window_handles", return_value=[decoy, target]), \
             patch.object(guard, "call", side_effect=approve), \
             patch.object(system_tasks, "_get_pyautogui",
                          side_effect=AssertionError("Only native UIA input is allowed here")):
            execution.dispatch("focus_window", select, {"title": desktop_name})
            before = execution.observe()
            assert "Continue" in {control.label for control in before}, before
            receipt = execution.choose(
                "Continue", lambda after: desktop.find_control(after, "Review confirmed"), before,
            )
            assert receipt.status == "verified", receipt
            focus = decoy
            try:
                execution.observe()
            except desktop.DesktopBlocked:
                pass
            else:
                raise AssertionError("Losing focus did not invalidate the task window")
        assert not (folder / "unexpected-input.txt").exists()
    finally:
        close_process(fixture)


@unittest.skipUnless(os.name == "nt", "native Windows fixture")
class NativeDesktopGate(unittest.TestCase):
    def test_native_window_transition_and_focus_change(self):
        import win32event
        import win32process
        import win32service

        name = "VaveGate_" + uuid.uuid4().hex[:9]
        with tempfile.TemporaryDirectory(prefix="vave-desktop-gate-") as raw:
            folder = Path(raw)
            desk = win32service.CreateDesktop(name, 0, 0x01ff, None)
            process = None
            try:
                process = launch(name, "probe", folder)
                self.assertEqual(win32event.WaitForSingleObject(process, 25000), win32event.WAIT_OBJECT_0)
                error = folder / "error.txt"
                self.assertEqual(win32process.GetExitCodeProcess(process), 0,
                                 error.read_text(encoding="utf-8") if error.exists() else "")
            finally:
                if process:
                    close_process(process)
                desk.CloseDesktop()


if __name__ == "__main__":
    mode, name, destination = sys.argv[1:]
    work = Path(destination)
    if mode == "fixture":
        run_fixture(work, name)
    else:
        try:
            run_probe(name, work)
        except Exception:
            import traceback

            (work / "error.txt").write_text(traceback.format_exc(), encoding="utf-8")
            raise
