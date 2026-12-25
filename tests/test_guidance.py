"""Tests for guided walkthroughs (`assistant/guidance.py`).

The library is read from the bundled JSON, but every test that speaks or runs
a step injects its own callables, so nothing here needs a model, a speaker or
a real button.
"""

import unittest
from unittest import mock

from assistant import guidance


def _library():
    return [
        {
            "id": "save-file",
            "title": "Save a file",
            "aliases": ["save a document"],
            "tags": ["save", "file"],
            "steps": [
                {"say": "Open the app."},
                {"say": "Press save.", "target": "Save",
                 "action": {"tool": "press_hotkey",
                            "args": {"keys": "ctrl+s"}}},
                {"say": "Pick a folder."},
            ],
        },
        {
            "id": "wifi",
            "title": "Connect to Wi-Fi",
            "aliases": ["join a wireless network"],
            "tags": ["wifi"],
            "steps": [{"say": "Click the network icon."}],
        },
    ]


class LibraryTests(unittest.TestCase):
    def test_bundled_library_loads_and_is_usable(self):
        walkthroughs = guidance.load_walkthroughs()
        self.assertGreaterEqual(len(walkthroughs), 4)
        for walkthrough in walkthroughs:
            self.assertTrue(walkthrough["title"])
            self.assertTrue(walkthrough["steps"])

    def test_bad_entries_are_dropped_not_raised(self):
        raw = [None, {}, {"title": "Empty"}, {"title": "Ok",
                                             "steps": [{"say": "Hi"}]}]
        cleaned = [guidance._clean_walkthrough(item) for item in raw]
        self.assertEqual([item for item in cleaned if item],
                         [{"id": "ok", "title": "Ok", "intro": "",
                           "aliases": [], "tags": [],
                           "steps": [{"say": "Hi", "target": "", "action": None}]}])

    def test_action_without_tool_is_ignored(self):
        cleaned = guidance._clean_walkthrough(
            {"title": "X", "steps": [{"action": {"args": {}}},
                                     {"say": "still here"}]})
        self.assertEqual(cleaned["steps"],
                         [{"say": "still here", "target": "", "action": None}])

    def test_missing_file_means_no_walkthroughs(self):
        self.assertEqual(guidance.load_walkthroughs("does-not-exist.json"), [])


class MatchingTests(unittest.TestCase):
    def test_alias_matches(self):
        match = guidance.find_walkthrough("walk me through saving a document",
                                          _library())
        self.assertEqual(match["id"], "save-file")

    def test_unrelated_goal_does_not_match(self):
        self.assertIsNone(guidance.find_walkthrough(
            "explain quantum tunnelling", _library()))

    def test_bundled_save_walkthrough_matches_natural_request(self):
        match = guidance.find_walkthrough("how do I save a text file")
        self.assertIsNotNone(match)
        self.assertIn("save", match["title"].lower())


class SessionTests(unittest.TestCase):
    def setUp(self):
        guidance._reset_for_tests()
        self.spoken = []
        self.actions = []
        self.steps = []
        self.finished = []

    def _session(self, call_tool=None):
        return guidance.GuidanceSession(
            _library()[0],
            speak=self.spoken.append,
            call_tool=call_tool or (lambda tool, args: self.actions.append(
                (tool, args)) or "done"),
            on_step=self.steps.append,
            on_finish=self.finished.append,
        )

    def test_start_speaks_the_intro_and_the_first_step(self):
        session = self._session()
        info = session.start()
        self.assertEqual(info["number"], 1)
        self.assertEqual(info["total"], 3)
        self.assertIn("Open the app.", self.spoken)

    def test_next_runs_the_step_action_once(self):
        session = self._session()
        session.start()
        session.next()
        self.assertEqual(self.actions, [("press_hotkey", {"keys": "ctrl+s"})])
        self.assertIn("Press save. done", self.spoken)

    def test_back_does_not_replay_an_action(self):
        session = self._session()
        session.start()
        session.next()
        session.back()
        self.assertEqual(len(self.actions), 1)
        self.assertEqual(session.status()["number"], 1)

    def test_repeat_does_not_replay_an_action(self):
        session = self._session()
        session.start()
        step = session.repeat()
        self.assertEqual(self.actions, [])
        self.assertEqual(step["number"], 1)

    def test_after_the_last_step_the_session_finishes(self):
        session = self._session()
        session.start()
        session.next()
        session.next()
        result = session.next()
        self.assertTrue(result["finished"])
        self.assertTrue(session.finished)
        self.assertEqual(len(self.finished), 1)
        self.assertIsNone(guidance.active_session())

    def test_failing_action_is_reported_and_the_step_continues(self):
        def explode(_tool, _args):
            raise RuntimeError("tool broke")

        session = self._session(call_tool=explode)
        session.start()
        info = session.next()
        self.assertIn("Press save.", info["say"])
        self.assertIn("did not work", info["say"])

    def test_stop_finishes_without_running_more_steps(self):
        session = self._session()
        session.start()
        session.stop("cancelled")
        self.assertTrue(session.finished)
        self.assertIsNone(session.next())
        self.assertEqual(self.finished, ["cancelled"])

    def test_stop_through_the_object_clears_the_active_session(self):
        session = self._session()
        guidance._set_active(session)
        session.start()
        session.stop()
        self.assertIsNone(guidance.active_session())


class CommandRoutingTests(unittest.TestCase):
    def setUp(self):
        guidance._reset_for_tests()
        self.spoken = []
        patcher = mock.patch.object(guidance, "_speak", self.spoken.append)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(guidance._reset_for_tests)

    def _start(self, command="walk me through saving a file"):
        with mock.patch.object(guidance, "load_walkthroughs",
                               return_value=_library()):
            return guidance.handle_guide_request(command)

    def test_start_command_opens_a_session(self):
        self.assertTrue(self._start())
        session = guidance.active_session()
        self.assertIsNotNone(session)
        self.assertEqual(session.walkthrough["id"], "save-file")

    def test_next_and_stop_route_to_the_running_session(self):
        with mock.patch.object(guidance, "_default_call_tool", return_value="") as action:
            self._start()
            self.assertTrue(guidance.handle_guide_request("next"))
            action.assert_called_once_with("press_hotkey", {"keys": "ctrl+s"})
        self.assertEqual(guidance.active_session().index, 1)
        self.assertTrue(guidance.handle_guide_request("stop"))
        self.assertIsNone(guidance.active_session())
        self.assertIn("Walkthrough stopped.", self.spoken)

    def test_unknown_walkthrough_says_what_it_knows(self):
        # With no model available there is nothing to teach, so the honest
        # list of what is actually curated is the right answer.
        with mock.patch.object(guidance, "load_walkthroughs",
                               return_value=_library()), \
             mock.patch.object(guidance, "_teach_procedure",
                               return_value=None):
            self.assertTrue(guidance.handle_guide_request(
                "walk me through defusing a bomb"))
        self.assertTrue(any("do not have a walkthrough" in line
                            for line in self.spoken))

    def test_unknown_walkthrough_is_taught_when_the_model_answers(self):
        with mock.patch.object(guidance, "load_walkthroughs",
                               return_value=_library()), \
             mock.patch.object(guidance, "_teach_procedure",
                               return_value="1. Open Excel.\n2. Pick a cell."):
            self.assertTrue(guidance.handle_guide_request(
                "walk me through defusing a bomb"))
        self.assertIn("1. Open Excel.", " ".join(self.spoken))

    def test_ordinary_question_falls_through(self):
        with mock.patch.object(guidance, "load_walkthroughs",
                               return_value=_library()):
            self.assertFalse(guidance.handle_guide_request(
                "how do i write a for loop"))
        self.assertIsNone(guidance.active_session())

    def test_list_request_reads_the_titles(self):
        with mock.patch.object(guidance, "load_walkthroughs",
                               return_value=_library()):
            self.assertTrue(guidance.handle_guide_request(
                "what walkthroughs do you have"))
        self.assertTrue(any("Save a file" in line for line in self.spoken))

    def test_disabled_setting_does_nothing(self):
        with mock.patch.object(guidance, "get_setting", return_value=False):
            self.assertFalse(self._start())

    def test_hotkey_with_no_session_explains(self):
        self.assertFalse(guidance.advance_active())
        self.assertTrue(any("No walkthrough" in line for line in self.spoken))


if __name__ == "__main__":
    unittest.main()
