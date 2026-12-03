"""The tool-usage report: counts, unused tools, and names the schema lost."""

import json
import time
import unittest
from pathlib import Path

from scripts.tool_usage_report import build_report, read_attempts, summarize
from tests.support import VaveTestCase


def _line(event, tool, stamp):
    return json.dumps({"event": event, "tool": tool, "ts": stamp})


class SummarizeTests(unittest.TestCase):
    def test_counts_and_unused_names(self):
        report = summarize(["read_notes", "read_notes", "open_app"],
                           ["read_notes", "open_app", "tell_time"])

        self.assertEqual(3, report["calls"])
        self.assertEqual(2, report["distinct"])
        self.assertEqual(["tell_time"], report["unused"])
        self.assertEqual({"read_notes": 2, "open_app": 1}, report["counts"])

    def test_a_tool_the_schema_no_longer_offers_is_reported(self):
        report = summarize(["old_name"], ["read_notes"])

        self.assertEqual(["old_name"], report["off_schema"])
        self.assertEqual(["read_notes"], report["unused"])

    def test_nothing_called_is_not_an_error(self):
        report = summarize([], ["read_notes"])

        self.assertEqual(0, report["calls"])
        self.assertEqual(["read_notes"], report["unused"])


class LedgerTests(VaveTestCase):
    def _write(self, lines):
        path = Path(self.temp_dir) / "audit.jsonl"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def test_only_attempts_inside_the_window_are_counted(self):
        now = time.time()
        path = self._write([
            _line("tool_call_attempt", "read_notes", now - 10),
            _line("tool_call_attempt", "open_app", now - 40 * 86400),
            _line("tool_call_success", "read_notes", now),
            "not json at all",
        ])

        attempts = read_attempts([path], since=now - 86400)

        self.assertEqual(["read_notes"], attempts)

    def test_the_report_reads_the_ledger_it_is_given(self):
        now = time.time()
        path = self._write([
            _line("tool_call_attempt", "read_notes", now),
            _line("tool_call_attempt", "read_notes", now),
        ])

        report = build_report(days=1, explicit_ledger=path,
                              tools=["read_notes", "tell_time"], now=now)

        self.assertEqual(2, report["calls"])
        self.assertEqual(["tell_time"], report["unused"])

    def test_a_missing_ledger_reports_zero(self):
        report = build_report(days=1,
                              explicit_ledger=Path(self.temp_dir) / "nope.jsonl",
                              tools=["read_notes"])

        self.assertEqual(0, report["calls"])
        self.assertEqual(["read_notes"], report["unused"])


if __name__ == "__main__":
    unittest.main()
