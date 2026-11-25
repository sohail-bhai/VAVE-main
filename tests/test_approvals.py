"""The headless approval broker: pending questions and one-shot grants."""

import os
import tempfile
import time
import unittest

from assistant import approvals, confirm


class StoreTestCase(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self._old = os.environ.get("TEJAS_DATA_DIR")
        os.environ["TEJAS_DATA_DIR"] = self._dir.name

    def tearDown(self):
        if self._old is None:
            os.environ.pop("TEJAS_DATA_DIR", None)
        else:
            os.environ["TEJAS_DATA_DIR"] = self._old
        self._dir.cleanup()
        confirm.set_interactive(True)
        confirm.set_instruction("")


class RecordTests(StoreTestCase):
    def test_an_empty_store_says_so(self):
        self.assertEqual(approvals.entries(), [])
        self.assertIn("No approvals", approvals.format_pending())

    def test_a_question_is_stored_with_its_request(self):
        entry = approvals.record("write_file with {'path': 'data/x.txt'}",
                                 "voice", "write hello into data/x.txt")
        self.assertEqual(len(entry["id"]), 6)
        self.assertEqual(entry["instruction"], "write hello into data/x.txt")
        self.assertEqual(len(approvals.entries()), 1)
        self.assertIn(entry["id"], approvals.format_pending())
        self.assertIn("--approve", approvals.format_pending())

    def test_ids_are_unique(self):
        ids = {approvals.record(f"action {index}")["id"] for index in range(10)}
        self.assertEqual(len(ids), 10)

    def test_an_expired_question_disappears(self):
        entry = approvals.record("write_file")
        data = approvals._load()
        data["entries"][0]["expires"] = time.time() - 1
        approvals._save(data)
        self.assertEqual(approvals.entries(), [])
        self.assertIsNone(approvals.get(entry["id"]))

    def test_the_store_is_capped(self):
        for index in range(approvals.MAX_ENTRIES + 5):
            approvals.record(f"action {index}")
        self.assertEqual(len(approvals.entries()), approvals.MAX_ENTRIES)

    def test_a_corrupt_file_reads_as_empty(self):
        approvals._path().write_text("{not json", encoding="utf-8")
        self.assertEqual(approvals.entries(), [])


class GrantTests(StoreTestCase):
    def test_approving_grants_that_exact_action_once(self):
        message = "voice wants to run write_file (destructive) with {'path': 'a'}. Proceed?"
        entry = approvals.record(message, "voice", "write a")
        approved = approvals.approve(entry["id"])
        self.assertEqual(approved["action"], message)
        self.assertEqual(approvals.entries(), [])
        self.assertTrue(approvals.consume_grant(message))
        self.assertFalse(approvals.consume_grant(message))

    def test_a_different_action_is_not_granted(self):
        entry = approvals.record("voice wants to run write_file with {'path': 'a'}.")
        approvals.approve(entry["id"])
        self.assertFalse(approvals.consume_grant("voice wants to run write_file with {'path': 'b'}."))

    def test_a_grant_expires(self):
        entry = approvals.record("run it")
        approvals.approve(entry["id"])
        data = approvals._load()
        data["grants"] = {key: time.time() - 1 for key in data["grants"]}
        approvals._save(data)
        self.assertFalse(approvals.consume_grant("run it"))

    def test_denying_grants_nothing(self):
        entry = approvals.record("run it")
        self.assertEqual(approvals.deny(entry["id"])["action"], "run it")
        self.assertEqual(approvals.entries(), [])
        self.assertFalse(approvals.consume_grant("run it"))

    def test_an_unknown_id_is_none(self):
        self.assertIsNone(approvals.approve("nope"))
        self.assertIsNone(approvals.deny("nope"))


class ConfirmTests(StoreTestCase):
    MESSAGE = ("voice wants to run write_file (destructive) with "
               "{'path': 'data/x.txt'}. Proceed?")

    def test_a_headless_run_records_instead_of_losing_the_question(self):
        confirm.set_interactive(False)
        self.assertFalse(confirm.ask(self.MESSAGE, "voice"))
        waiting = approvals.entries()
        self.assertEqual(len(waiting), 1)
        self.assertEqual(waiting[0]["action"], self.MESSAGE)
        self.assertEqual(waiting[0]["origin"], "voice")

    def test_the_instruction_travels_with_the_question(self):
        confirm.set_interactive(False)
        confirm.set_instruction("write hello into data/x.txt")
        confirm.ask(self.MESSAGE, "voice")
        self.assertEqual(approvals.entries()[0]["instruction"],
                         "write hello into data/x.txt")

    def test_an_approved_action_runs_once(self):
        confirm.set_interactive(False)
        confirm.ask(self.MESSAGE, "voice")
        approvals.approve(approvals.entries()[0]["id"])
        self.assertTrue(confirm.ask(self.MESSAGE, "voice"))
        self.assertFalse(confirm.ask(self.MESSAGE, "voice"))


class CliWiringTests(unittest.TestCase):
    def test_the_parser_accepts_the_approval_flags(self):
        from main import build_parser

        args = build_parser().parse_args(["--approvals"])
        self.assertTrue(args.approvals)
        self.assertEqual(build_parser().parse_args(["--approve", "abc123"]).approve,
                         "abc123")
        self.assertEqual(build_parser().parse_args(["--deny", "abc123"]).deny, "abc123")

    def test_short_subcommands_expand(self):
        from main import _expand_subcommand

        self.assertEqual(_expand_subcommand(["approvals"]), ["--approvals"])
        self.assertEqual(_expand_subcommand(["approve", "abc123"]),
                         ["--approve", "abc123"])


if __name__ == "__main__":
    unittest.main()
