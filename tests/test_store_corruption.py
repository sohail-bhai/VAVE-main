"""A corrupt JSON store never crashes a load, and is kept, not overwritten.

Each store that TEJAS reads at startup gets one test: write invalid JSON into
its file, run the real load path, and check three things. The load returns an
empty value instead of raising; the bad bytes are kept under ``<name>.bad``;
and the original path is free for the next save. The journal ledger is line
based, so the test there is that one bad line is skipped and the rest read.
"""

import json
import os
from pathlib import Path
from unittest import mock

from tests.support import TejasTestCase

BAD = "{this is not json"


class CorruptStoreTests(TejasTestCase):
    def _data(self, name):
        return Path(os.environ["TEJAS_DATA_DIR"]) / name

    def _corrupt(self, name):
        path = self._data(name)
        path.write_text(BAD, encoding="utf-8")
        return path

    def _assert_set_aside(self, name):
        path = self._data(name)
        self.assertFalse(path.exists(), f"{name} should have moved aside")
        kept = path.with_name(name + ".bad")
        self.assertTrue(kept.exists(), f"{name}.bad was not written")
        self.assertEqual(BAD, kept.read_text(encoding="utf-8"))

    def test_routine_state_is_set_aside(self):
        from assistant import routines

        self._corrupt("routine_state.json")

        self.assertEqual({}, routines._load_state())
        self._assert_set_aside("routine_state.json")

    def test_latency_store_is_set_aside(self):
        from assistant import latency

        self._corrupt("latency.json")

        self.assertEqual({}, latency._load())
        self._assert_set_aside("latency.json")

    def test_cloud_usage_is_set_aside(self):
        from assistant import cloud_brain

        self._corrupt("cloud_usage.json")

        self.assertEqual({}, cloud_brain._load_usage())
        self._assert_set_aside("cloud_usage.json")

    def test_model_stats_is_set_aside(self):
        from assistant import model_stats

        self._corrupt("model_stats.json")

        self.assertEqual({}, model_stats._load())
        self._assert_set_aside("model_stats.json")

    def test_site_notes_are_set_aside(self):
        from assistant.site_memory import SiteMemory

        path = self._corrupt("site_notes.json")

        self.assertEqual({}, SiteMemory(path)._load())
        self._assert_set_aside("site_notes.json")

    def test_pending_approvals_are_set_aside_and_reported(self):
        from assistant import approvals

        self._corrupt("pending_approvals.json")

        self.assertEqual([], approvals.entries())
        self._assert_set_aside("pending_approvals.json")
        problem = approvals.load_error()
        self.assertIn("could not be read", problem)
        self.assertIn("pending_approvals.json.bad", problem)

    def test_a_bad_journal_line_is_skipped_not_fatal(self):
        from assistant import audit, task_journal

        ledger = self._data("audit.jsonl")
        good = {"event": "task_journal", "ts": 1e10, "request": "open notes",
                "origin": "voice", "tools_run": [], "step_count": 1,
                "outcome": "completed"}
        ledger.write_text(
            json.dumps(good) + "\n" + '{"event": "task_journal", "ts": 1' + "\n"
            + json.dumps(dict(good, request="send report")) + "\n",
            encoding="utf-8")

        with mock.patch.object(audit, "_audit_path", ledger):
            entries = task_journal.recent_entries(limit=10)

        self.assertEqual(["send report", "open notes"],
                         [entry["request"] for entry in entries])

    def test_missing_store_is_not_set_aside(self):
        from assistant import routines

        self.assertEqual({}, routines._load_state())
        self.assertEqual([], [p.name for p in self._data("").parent.iterdir()
                              if p.name.endswith(".bad")])

    def test_a_second_corruption_does_not_replace_the_first_copy(self):
        from assistant import cloud_brain

        self._corrupt("cloud_usage.json")
        cloud_brain._load_usage()
        self._data("cloud_usage.json").write_text("second bad", encoding="utf-8")

        cloud_brain._load_usage()

        self.assertEqual(BAD, self._data("cloud_usage.json.bad").read_text(encoding="utf-8"))
        self.assertEqual("second bad",
                         self._data("cloud_usage.json.bad-2").read_text(encoding="utf-8"))

    def test_a_save_after_set_aside_writes_a_fresh_store(self):
        from assistant import cloud_brain

        self._corrupt("cloud_usage.json")
        cloud_brain._load_usage()

        cloud_brain._save_usage({"day": {"groq": 3}})

        self.assertEqual({"day": {"groq": 3}}, cloud_brain._load_usage())
        self.assertEqual(BAD, self._data("cloud_usage.json.bad").read_text(encoding="utf-8"))
