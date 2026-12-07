"""Teach-by-demonstration: /teach <title> ... /teach done saves a walkthrough.

Nothing is executed while recording, and a spoken step carries no action: a
procedure written down by hand must not start pressing keys by itself. A
recorded click is the one exception, and it is covered separately.
"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from assistant import walkthrough_teach as teach


class TeachTests(unittest.TestCase):
    def setUp(self):
        teach.reset()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "walkthroughs.json"
        self.path.write_text(json.dumps({"walkthroughs": []}), encoding="utf-8")
        patcher = mock.patch.object(teach, "TEACH_PATH", self.path)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.spoken = []
        patcher = mock.patch.object(teach, "_speak", self.spoken.append)
        patcher.start()
        self.addCleanup(patcher.stop)
        # A recording starts a click watcher; the suite must not poll (or
        # click) the real desktop because a test left it running.
        for name in ("_start_watcher", "_stop_watcher"):
            patcher = mock.patch.object(teach, name)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(teach.reset)

    def _library(self):
        return json.loads(self.path.read_text(encoding="utf-8"))["walkthroughs"]

    def test_a_recording_saves_a_replayable_walkthrough(self):
        self.assertTrue(teach.handle_teach_command("/teach Send an invoice"))
        self.assertTrue(teach.handle_teach_command("open the invoice page"))
        self.assertTrue(teach.handle_teach_command("click New invoice"))
        self.assertIn("Step 2 noted.", self.spoken)
        self.assertTrue(teach.handle_teach_command("/teach done"))

        saved = self._library()
        self.assertEqual(len(saved), 1)
        entry = saved[0]
        self.assertEqual(entry["title"], "Send an invoice")
        self.assertEqual(entry["id"], "send-an-invoice")
        self.assertEqual([step["say"] for step in entry["steps"]],
                         ["open the invoice page", "click New invoice"])
        self.assertTrue(all(step.get("target") == "" for step in entry["steps"]))
        self.assertNotIn("action", entry["steps"][0])

    def test_a_saved_walkthrough_replays_through_guidance(self):
        teach.handle_teach_command("/teach Send an invoice")
        teach.handle_teach_command("open the invoice page")
        teach.handle_teach_command("/teach done")

        from assistant import guidance
        with mock.patch.object(guidance, "WALKTHROUGHS_PATH", self.path):
            found = guidance.find_walkthrough("walk me through send an invoice")
        self.assertIsNotNone(found)
        self.assertEqual(found["steps"][0]["say"], "open the invoice page")

    def test_commands_are_recorded_not_run(self):
        teach.handle_teach_command("/teach Sort my files")
        from assistant import commands

        with mock.patch.object(commands, "ask_ai") as brain, \
             mock.patch("assistant.fast_path.run") as run:
            self.assertTrue(commands.execute_command("open notepad"))
        brain.assert_not_called()
        run.assert_not_called()
        self.assertEqual([step["say"] for step in teach.recording()["steps"]],
                         ["open notepad"])

    def test_an_empty_recording_saves_nothing(self):
        teach.handle_teach_command("/teach Nothing here")
        teach.handle_teach_command("/teach done")
        self.assertEqual(self._library(), [])
        self.assertIn("nothing was saved", self.spoken[-1])

    def test_cancel_discards(self):
        teach.handle_teach_command("/teach Pointless")
        teach.handle_teach_command("do a thing")
        teach.handle_teach_command("/teach cancel")
        self.assertIsNone(teach.recording())
        self.assertEqual(self._library(), [])

    def test_a_duplicate_title_gets_its_own_id(self):
        for title in ("Same title", "Same title"):
            teach.handle_teach_command(f"/teach {title}")
            teach.handle_teach_command("a step")
            teach.handle_teach_command("/teach done")
        self.assertEqual([entry["id"] for entry in self._library()],
                         ["same-title", "same-title-2"])

    def test_stop_while_recording_cancels_instead_of_recording_the_word(self):
        teach.handle_teach_command("/teach Half a procedure")
        teach.handle_teach_command("open the page")
        self.assertTrue(teach.handle_teach_command("stop"))
        self.assertIsNone(teach.recording())
        self.assertEqual(self._library(), [])

    def test_ordinary_commands_pass_through_when_not_recording(self):
        self.assertFalse(teach.handle_teach_command("open notepad"))


if __name__ == "__main__":
    unittest.main()
