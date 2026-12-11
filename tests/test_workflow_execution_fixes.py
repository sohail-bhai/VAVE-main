"""TDD coverage for chained File Explorer -> Zip -> Open Browser Tab workflows."""

import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock


class PlannerSequentialChainTests(unittest.TestCase):
    def test_file_to_browser_chain_repairs_parallel_branches(self):
        from assistant.control.planner import Planner

        goal = (
            'Open file explorer and there is a folder "AFTERIF" compress that '
            'into a zip and then open brave in brave there is a tab with '
            'chatgpt open paste the zip there and ask chatgpt wht next'
        )
        broken_model_plan = (
            '[{"label": "Open file explorer", "depends_on": []},'
            ' {"label": "Locate the folder \'AFTERIF\'", "depends_on": [0]},'
            ' {"label": "Compress the folder \'AFTERIF\' into a zip", "depends_on": [1]},'
            ' {"label": "Open Brave browser", "depends_on": []},'
            ' {"label": "Navigate to the Brave browser chatGPT tab", "depends_on": [3]},'
            ' {"label": "Upload the compressed zip to the Brave browser chatGPT tab", "depends_on": [4]},'
            ' {"label": "Ask chatGPT what the next step should be", "depends_on": [5]}]'
        )
        steps = Planner(ask=lambda _p: broken_model_plan).plan(goal)

        self.assertEqual([], steps[0]["depends_on"])
        self.assertIn(0, steps[1]["depends_on"])
        self.assertIn(1, steps[2]["depends_on"])
        # Open Brave must wait for Compress step [2] rather than racing File Explorer!
        self.assertEqual([2], steps[3]["depends_on"])
        self.assertEqual([3], steps[4]["depends_on"])
        self.assertEqual([4], steps[5]["depends_on"])
        self.assertEqual([5], steps[6]["depends_on"])

    def test_explicit_parallel_non_ui_plan_stays_parallel(self):
        from assistant.control.planner import Planner

        goal = "Check the weather and tell me my schedule in parallel"
        plan = (
            '[{"label": "Check weather", "depends_on": []},'
            ' {"label": "Check schedule", "depends_on": []}]'
        )
        steps = Planner(ask=lambda _p: plan).plan(goal)
        self.assertEqual([], steps[0]["depends_on"])
        self.assertEqual([], steps[1]["depends_on"])


class AgentLoopHonestyTests(unittest.TestCase):
    def _run_loop(self, replies, request, fakes):
        from assistant import ai_brain

        queue = list(replies)

        def fake_model(_msgs, **_kwargs):
            item = queue.pop(0) if len(queue) > 1 else queue[0]
            if isinstance(item, dict):
                return item
            return {"role": "assistant", "content": item}

        convo = [{"role": "system", "content": "system"}, {"role": "user", "content": request}]
        with mock.patch.object(ai_brain, "query_local_llm_chat", fake_model), \
             mock.patch.dict(ai_brain.AVAILABLE_FUNCTIONS, fakes, clear=False):
            return ai_brain._agent_loop(
                convo,
                max_steps=6,
                tools=ai_brain.select_tools(request),
                return_details=True,
            )

    def test_login_timeout_returns_failed_dict_with_return_details(self):
        fakes = {
            "browse": lambda url="": "Sign in to continue",
            "browser_wait_for_login": lambda seconds=60: (
                "Still on the sign-in page. Tell the user to sign in in the "
                "browser window, then ask me to continue."
            ),
        }
        res = self._run_loop(
            [
                '{"name": "browse", "arguments": {"url": "https://chatgpt.com"}}',
                '{"name": "browser_wait_for_login", "arguments": {"seconds": 5}}',
            ],
            "Open https://chatgpt.com in browser and log in",
            fakes,
        )
        self.assertIsInstance(res, dict)
        self.assertEqual("failed", res["outcome"])

    def test_login_blocker_prose_returns_failed_dict_with_return_details(self):
        fakes = {"browser_elements": lambda: "[1] button: Log in"}
        res = self._run_loop(
            [
                '{"name": "browser_elements", "arguments": {}}',
                'Since we need to log in, please sign in directly and I\'ll click the "Log in" button.',
            ],
            "Navigate to website chatgpt.com",
            fakes,
        )
        self.assertIsInstance(res, dict)
        self.assertEqual("failed", res["outcome"])

    def test_missing_target_or_uncalled_tool_prose_marks_step_failed(self):
        fakes = {"list_directory": lambda path=".": "README.md\nmain.py"}
        res = self._run_loop(
            [
                '{"name": "list_directory", "arguments": {"path": "."}}',
                "The 'AFTERIF' folder is not found in the current directory. I'll use the `list_directory` function to check elsewhere.",
            ],
            "Locate the folder 'AFTERIF'",
            fakes,
        )
        self.assertIsInstance(res, dict)
        self.assertEqual("failed", res["outcome"])


class ToolSelectionTests(unittest.TestCase):
    def _names(self, instruction):
        from assistant.tool_registry import select_tools

        return [t["function"]["name"] for t in select_tools(instruction)]

    def test_locate_folder_prioritizes_find_local_path(self):
        names = self._names("Locate the folder 'AFTERIF'")
        self.assertIn("find_local_path", names[:4])

    def test_compress_folder_prioritizes_compress_to_zip_and_finder(self):
        names = self._names("Compress the folder 'AFTERIF' into a zip")
        self.assertIn("compress_to_zip", names[:4])
        self.assertIn("find_local_path", names[:6])

    def test_open_brave_chatgpt_tab_and_paste_zip_keeps_desktop_tools(self):
        for step in (
            "Navigate to the Brave browser chatGPT tab",
            "Upload the compressed zip to the Brave browser chatGPT tab",
            "in brave there is a tab with chatgpt open paste the zip there",
            "Ask chatGPT what the next step should be Upload the compressed zip to the Brave browser chatGPT tab: pasted F:\\sohail\\AfterIF.zip",
        ):
            with self.subTest(step=step):
                names = self._names(step)
                self.assertIn("focus_window", names)
                self.assertIn("list_windows", names)
                self.assertIn("find_and_click_text", names)
                self.assertIn("press_key", names)
                self.assertIn("type_text", names)
                if "zip" in step or "upload" in step or "paste" in step:
                    self.assertIn("copy_file_to_clipboard", names)


class WindowMatchingTests(unittest.TestCase):
    def _pick(self, wanted, windows_specs):
        from assistant import tasks_windows

        mock_wins = [
            SimpleNamespace(
                Name=spec["name"],
                ClassName=spec.get("class_name", ""),
                NativeWindowHandle=spec.get("hwnd", idx + 100),
                ProcessId=spec.get("pid", 500 + idx),
            )
            for idx, spec in enumerate(windows_specs)
        ]
        proc_map = {spec.get("hwnd", idx + 100): spec.get("proc", "") for idx, spec in enumerate(windows_specs)}

        with mock.patch.object(
            tasks_windows, "_process_name", side_effect=lambda w: proc_map.get(w.NativeWindowHandle, "")
        ):
            alias_titles = {wanted.lower(), *tasks_windows._WINDOW_ALIASES.get(wanted.lower(), set())}
            return tasks_windows._pick_window(wanted.lower(), mock_wins, alias_titles)

    def test_file_explorer_matches_folder_window_and_ignores_taskbar(self):
        win = self._pick(
            "file explorer",
            [
                {"name": "", "class_name": "Shell_TrayWnd", "proc": "explorer.exe", "hwnd": 1},
                {"name": "sohail", "class_name": "CabinetWClass", "proc": "explorer.exe", "hwnd": 2},
            ],
        )
        self.assertIsNotNone(win)
        self.assertEqual(2, win.NativeWindowHandle)

    def test_brave_and_chatgpt_tab_windows_match_cleanly(self):
        specs = [
            {"name": "Brainstorm - Brave", "class_name": "Chrome_WidgetWin_1", "proc": "brave.exe", "hwnd": 10},
        ]
        self.assertEqual(10, self._pick("brave", specs).NativeWindowHandle)

        chatgpt_specs = [
            {"name": "ChatGPT - Brave", "class_name": "Chrome_WidgetWin_1", "proc": "brave.exe", "hwnd": 20},
            {"name": "ChatGPT Pricing - Brave", "class_name": "Chrome_WidgetWin_1", "proc": "brave.exe", "hwnd": 21},
        ]
        self.assertEqual(20, self._pick("chatgpt", chatgpt_specs).NativeWindowHandle)


class FileAndZipToolTests(unittest.TestCase):
    def test_find_local_path_checks_open_explorer_folder_first(self):
        from assistant import tasks_files

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "AfterIF"
            target.mkdir()
            (target / "hello.txt").write_text("hi", encoding="utf-8")
            with mock.patch.object(tasks_files, "_open_explorer_folders", return_value=[str(root)]):
                out = tasks_files.find_local_path("AFTERIF")
            self.assertIn(str(target), out)
            self.assertIn("[dir]", out)

    def test_compress_to_zip_creates_real_archive_and_skips_protected_paths(self):
        from assistant import guard, tasks_files

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "AfterIF"
            src.mkdir()
            (src / "note.txt").write_text("content", encoding="utf-8")

            res = tasks_files.compress_to_zip(str(src))
            zip_path = root / "AfterIF.zip"
            self.assertTrue(zip_path.exists())
            self.assertIn(str(zip_path), res)
            with zipfile.ZipFile(zip_path, "r") as zf:
                names = zf.namelist()
            self.assertTrue(any(n.endswith("note.txt") for n in names), names)

            denied, _reason = guard._is_hard_denied("compress_to_zip", {"source_path": "data/control.db"})
            self.assertTrue(denied)

    def test_copy_file_to_clipboard_uses_env_and_sta_powershell(self):
        from assistant import tasks_files

        if os.name != "nt":
            self.skipTest("Windows clipboard test")
        with tempfile.TemporaryDirectory() as tmp:
            zip_file = Path(tmp) / "AfterIF.zip"
            zip_file.write_bytes(b"PK\x05\x06" + b"\x00" * 18)

            recorded = {}

            def fake_run(cmd, env=None, **_kwargs):
                recorded["cmd"] = cmd
                recorded["env_path"] = (env or {}).get("VAVE_CLIP_PATH")
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            with mock.patch("subprocess.run", side_effect=fake_run):
                res = tasks_files.copy_file_to_clipboard(str(zip_file))

            self.assertIn(str(zip_file.resolve()), res)
            self.assertEqual(str(zip_file.resolve()), recorded.get("env_path"))
            self.assertIn("-STA", recorded.get("cmd", []))

            missing = tasks_files.copy_file_to_clipboard(str(Path(tmp) / "missing.zip"))
            self.assertTrue(missing.startswith("FAILED:"))


if __name__ == "__main__":
    unittest.main()
