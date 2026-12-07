"""Walkthrough matching is strict, near misses ask, and a pause can resume.

The bug behind the strictness: one shared word in a longer title used to be
enough. "open notepad" matched "Save a file in Notepad" and started it, whose
first step opened Notepad - the wrong procedure, performed.
"""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from assistant import guidance


def _library():
    return [
        {
            "id": "save-file",
            "title": "Save a file in Notepad",
            "aliases": ["save a text file"],
            "tags": ["save", "file", "notepad"],
            "steps": [
                {"say": "Open the app."},
                {"say": "Press save.", "target": "Save"},
                {"say": "Pick a folder."},
            ],
        },
        {
            "id": "chrome-download",
            "title": "Download a file in Chrome",
            "aliases": ["open my downloads"],
            "tags": ["chrome", "download"],
            "steps": [{"say": "Click the download link."}],
        },
    ]


class StrictMatchingTests(unittest.TestCase):
    def test_opening_an_app_is_not_a_walkthrough(self):
        self.assertIsNone(guidance.find_walkthrough("open notepad", _library()))

    def test_a_movie_request_is_not_a_download_walkthrough(self):
        self.assertIsNone(guidance.find_walkthrough(
            "open netflix and watch a movie", _library()))

    def test_a_real_request_still_matches(self):
        found = guidance.find_walkthrough("save a text file", _library())
        self.assertEqual(found["id"], "save-file")

    def test_bundled_library_keeps_its_natural_match(self):
        found = guidance.find_walkthrough("how do I save a text file")
        self.assertIsNotNone(found)
        self.assertIn("save", found["title"].lower())

    def test_a_near_miss_is_below_the_confident_threshold(self):
        found, score = guidance.best_match("sort a spreadsheet quickly",
                                           _library())
        self.assertTrue(score < guidance.CONFIDENT_SCORE)


class NearMissQuestionTests(unittest.TestCase):
    def setUp(self):
        guidance._reset_for_tests()
        self.spoken = []
        patcher = mock.patch.object(guidance, "_speak", self.spoken.append)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(guidance._reset_for_tests)

    def test_a_near_miss_is_named_and_not_started(self):
        with mock.patch.object(guidance, "best_match",
                               return_value=(_library()[0], 1.5)), \
             mock.patch.object(guidance, "_teach_procedure") as teach:
            self.assertTrue(guidance.handle_guide_request(
                "walk me through saving"))
        teach.assert_not_called()
        self.assertIsNone(guidance.active_session())
        self.assertIn("Say 'start it' or 'no'", self.spoken[-1])

    def test_start_it_starts_that_walkthrough(self):
        with mock.patch.object(guidance, "best_match",
                               return_value=(_library()[0], 1.5)):
            guidance.handle_guide_request("walk me through saving")
        self.assertTrue(guidance.handle_guide_request("start it"))
        session = guidance.active_session()
        self.assertIsNotNone(session)
        self.assertEqual(session.walkthrough["id"], "save-file")

    def test_no_declines_and_forgets_it(self):
        with mock.patch.object(guidance, "best_match",
                               return_value=(_library()[0], 1.5)):
            guidance.handle_guide_request("walk me through saving")
        self.assertTrue(guidance.handle_guide_request("no"))
        self.assertIsNone(guidance.active_session())
        # The question is gone, so a later "yes" is not an answer to it.
        self.assertFalse(guidance.handle_guide_request("yes"))


class ResumeTests(unittest.TestCase):
    def setUp(self):
        guidance._reset_for_tests()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.object(
            guidance, "STATE_PATH", Path(self.tmp.name) / "state.json")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.spoken = []
        patcher = mock.patch.object(guidance, "_speak", self.spoken.append)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(guidance._reset_for_tests)

    def _start(self):
        with mock.patch.object(guidance, "load_walkthroughs",
                               return_value=_library()):
            start = guidance.GuidanceSession(_library()[0],
                                             speak=self.spoken.append,
                                             call_tool=lambda tool, args: "ok")
            guidance._set_active(start)
            start.start()
            start.next()
            start.stop()
            return start

    def test_stopping_keeps_the_place(self):
        start = self._start()
        self.assertEqual(start.index, 1)
        self.assertIsNotNone(guidance.saved_state())

    def test_resume_picks_up_at_the_saved_step(self):
        self._start()
        with mock.patch.object(guidance, "load_walkthroughs",
                               return_value=_library()), \
             mock.patch.object(guidance, "GuidanceSession") as session_cls:
            guidance.resume_walkthrough()
        self.assertEqual(session_cls.call_args.kwargs["start_index"], 1)

    def test_finishing_clears_the_place(self):
        session = guidance.GuidanceSession(_library()[0],
                                           speak=self.spoken.append,
                                           call_tool=lambda tool, args: "ok")
        session.start()
        session.next()
        session.next()
        session.next()  # past the last step: finished
        self.assertIsNone(guidance.saved_state())

    def test_resume_with_nothing_saved_says_so(self):
        with mock.patch.object(guidance, "load_walkthroughs",
                               return_value=_library()):
            self.assertTrue(guidance.handle_guide_request("resume"))
        self.assertIn("no paused walkthrough", self.spoken[-1])


if __name__ == "__main__":
    unittest.main()
