"""Regression tests for chained-task quality.

These pin the failures found by running real requests through the app:

- a website request offered no browser tools, so it tried to drive a web page
  through the desktop;
- a native app request was given browser tools, so the model left the app
  and drove the website instead;
- a file request offered no file tools;
- every acting call counted as a finished step, so blind clicks read as done;
- OCR clicking fell back to the whole desktop rather than the window in use;
- "create a spreadsheet" had no tool that could actually create one.
"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import assistant.ai_brain as ai_brain
import assistant.tool_registry as tool_registry
import assistant.guidance as guidance
import assistant.system_tasks as system_tasks


def _offered(instruction):
    return [tool["function"]["name"]
            for tool in ai_brain.select_tools(instruction)]


class ToolSelectionForRealRequestsTests(unittest.TestCase):
    def test_website_request_offers_the_browser(self):
        names = _offered("open youtube and play lofi hip hop")
        self.assertIn("browse", names)
        self.assertIn("browser_click", names)

    def test_an_installed_app_is_the_only_route_offered(self):
        with mock.patch.object(tool_registry, "_has_installed_desktop_app",
                               return_value=True):
            names = _offered("open netflix and open sohail profile")
        self.assertIn("open_app", names)
        self.assertIn("find_and_click_text", names)
        self.assertIn("get_clickable_elements", names)
        self.assertNotIn("browse", names)
        self.assertNotIn("browser_click", names)

    def test_the_hint_for_an_installed_app_forbids_the_browser(self):
        with mock.patch.object(tool_registry, "_has_installed_desktop_app",
                               return_value=True):
            hint = tool_registry._site_hint("open netflix and play a movie")
        self.assertIsNotNone(hint)
        content = hint["content"]
        self.assertIn("DESKTOP APP ONLY", content)
        self.assertIn("open_app", content)
        self.assertIn("find_and_click_text", content)
        self.assertNotIn("browse(", content)

    def test_a_multiword_service_counts_as_one_installed_app(self):
        # "prime video" used to be checked word by word, so it could never be
        # detected as installed and the request quietly went to the browser.
        with mock.patch.object(tool_registry, "_has_installed_desktop_app",
                               side_effect=lambda name: name == "prime video"):
            names = _offered("open prime video and play something")
            hint = tool_registry._site_hint("open prime video and play something")
        self.assertNotIn("browse", names)
        self.assertIn("DESKTOP APP ONLY", hint["content"])

    def test_no_installed_app_keeps_the_browser_route(self):
        # The desktop-only rule is conditional: without the app, the site is
        # the only route the request has and it must still be offered.
        with mock.patch.object(tool_registry, "_has_installed_desktop_app",
                               return_value=False):
            names = _offered("open netflix and play a movie")
            hint = tool_registry._site_hint("open netflix and play a movie")
        self.assertIn("browse", names)
        self.assertNotIn("DESKTOP APP ONLY", hint["content"])
        self.assertIn("browse(", hint["content"])

    def test_services_are_taken_in_the_order_they_were_said(self):
        self.assertEqual(
            tool_registry._named_web_services("open youtube then netflix"),
            ["youtube", "netflix"])

    def test_a_chooser_click_is_offered_for_a_click_request(self):
        self.assertIn("choose_from_list", _offered("click the profile"))

    def test_file_lookup_offers_a_file_tool(self):
        names = _offered("find the file named budget.xlsx and open it")
        self.assertIn("find_shared_file", names)
        self.assertIn("list_directory", names)

    def test_spreadsheet_request_offers_the_spreadsheet_tool(self):
        names = _offered("create an excel sheet with random data")
        self.assertIn("create_spreadsheet", names)

    def test_desktop_primitives_survive_every_desktop_request(self):
        names = _offered("open excel and create a table with random data")
        for tool in ("click_at", "type_text", "press_key", "focus_window",
                     "list_windows", "get_clickable_elements"):
            self.assertIn(tool, names)


class ResultHonestyTests(unittest.TestCase):
    def test_a_false_result_reads_as_failure(self):
        self.assertFalse(ai_brain._result_ok(False))
        self.assertIn("FAILED", ai_brain._tool_result_text(False))

    def test_prose_failures_are_not_successes(self):
        for text in ("Failed to write file: denied",
                     "I could not find the text Save",
                     "No open window matches 'Netflix'"):
            with self.subTest(text=text):
                self.assertFalse(ai_brain._result_ok(text))

    def test_normal_prose_and_none_are_successes(self):
        self.assertTrue(ai_brain._result_ok("Clicked at (10, 20)."))
        self.assertTrue(ai_brain._result_ok(None))

    def test_a_failed_action_is_not_a_completed_step(self):
        performed = [("open_app", {"app_name": "netflix"}),
                     ("click_element", {"name": "Sohail"})]
        remaining = ai_brain._remaining_work(
            "open netflix and open a profile", performed,
            verified=[True, False])
        self.assertIsNotNone(remaining)

    def test_successful_actions_complete_the_steps(self):
        performed = [("open_app", {"app_name": "notepad"}),
                     ("type_text", {"text": "hi"})]
        self.assertIsNone(ai_brain._remaining_work(
            "open notepad and type hi", performed, verified=[True, True]))


class ScopedClickTests(unittest.TestCase):
    @mock.patch("assistant.system_tasks.speak")
    @mock.patch("assistant.system_tasks.click_at", return_value="Clicked at (10, 20).")
    @mock.patch("assistant.vision.find_text_on_screen", return_value=(10, 20))
    @mock.patch("assistant.system_tasks._foreground_window_bounds",
                return_value=(0, 0, 640, 480))
    def test_unnamed_click_is_scoped_to_the_window_in_focus(
            self, mock_bounds, mock_ocr, _click, _speak):
        auto = mock.MagicMock()
        miss = mock.MagicMock()
        miss.Exists.return_value = False
        auto.Control.return_value = miss

        with mock.patch.dict("sys.modules", {"uiautomation": auto}), \
                mock.patch("assistant.system_tasks._ensure_com"):
            system_tasks.find_and_click_text("Horror")

        mock_ocr.assert_called_once_with("Horror", within=(0, 0, 640, 480))


class CreateSpreadsheetTests(unittest.TestCase):
    def test_writes_a_real_csv_with_headers_and_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "scores.csv"
            message = system_tasks.create_spreadsheet(
                str(path), [[1, "a"], [2, "b"]], ["id", "name"])
            self.assertIn("2 rows", message)
            text = path.read_text(encoding="utf-8")
            self.assertEqual(text.splitlines(),
                             ["id,name", "1,a", "2,b"])

    def test_a_missing_extension_becomes_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report"
            system_tasks.create_spreadsheet(str(path), [[1]])
            self.assertTrue((Path(tmp) / "report.csv").exists())

    def test_xlsx_is_a_real_workbook(self):
        try:
            import openpyxl
        except ImportError:
            self.skipTest("openpyxl is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "scores.xlsx"
            message = system_tasks.create_spreadsheet(
                str(path), [[1, "a"]], ["id", "name"])
            self.assertIn("1 rows", message)
            sheet = openpyxl.load_workbook(path).active
            self.assertEqual([cell.value for cell in sheet[1]], ["id", "name"])
            self.assertEqual(sheet["A2"].value, 1)

    def test_no_rows_is_an_honest_failure(self):
        self.assertTrue(system_tasks.create_spreadsheet("x.csv", [])
                        .startswith("FAILED"))


class ChooseFromListTests(unittest.TestCase):
    def test_exact_label_beats_a_longer_one(self):
        self.assertGreater(
            system_tasks._label_match_score("Sohail", "sohail"),
            system_tasks._label_match_score("Sohail Khan", "sohail"))

    def test_punctuation_and_case_do_not_matter(self):
        self.assertEqual(system_tasks._label_match_score("Prime-Video", "prime video"), 100)

    def test_unrelated_label_scores_zero(self):
        self.assertEqual(system_tasks._label_match_score("Settings", "sohail"), 0)

    def test_a_chooser_click_is_wired_up(self):
        self.assertIn("choose_from_list", ai_brain.AVAILABLE_FUNCTIONS)
        from assistant.control.capabilities import capability_for_tool
        self.assertEqual(capability_for_tool("choose_from_list"),
                         "system.input.control")


class SpreadsheetWalkthroughTests(unittest.TestCase):
    def test_the_library_teaches_excel(self):
        titles = guidance.list_titles()
        self.assertTrue(any("spreadsheet" in title.lower() for title in titles))
        self.assertTrue(any("sort" in title.lower() for title in titles))

    def test_a_sort_request_matches_the_sort_walkthrough(self):
        found = guidance.find_walkthrough("sort a column in excel descending")
        self.assertIsNotNone(found)
        self.assertIn("Sort", found["title"])

    def test_a_create_request_matches_the_create_walkthrough(self):
        found = guidance.find_walkthrough("creating an excel sheet with random data")
        self.assertIsNotNone(found)
        self.assertIn("spreadsheet", found["title"].lower())

    def test_every_walkthrough_step_says_something(self):
        for item in guidance.load_walkthroughs():
            for step in item["steps"]:
                with self.subTest(walkthrough=item["title"], step=step):
                    self.assertTrue(step["say"] or step["target"] or step["action"])

    def test_walkthrough_file_stays_valid_json(self):
        data = json.loads((Path(__file__).resolve().parent.parent
                           / "data" / "walkthroughs.json").read_text(encoding="utf-8"))
        self.assertIsInstance(data["walkthroughs"], list)
        self.assertGreaterEqual(len(data["walkthroughs"]), 11)


if __name__ == "__main__":
    unittest.main()
