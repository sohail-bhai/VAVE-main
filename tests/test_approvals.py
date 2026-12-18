"""The headless approval broker: pending questions and one-shot grants."""

import os
import queue
import tempfile
import threading
import time
import unittest
from unittest import mock

from assistant import approvals, confirm, events


class StoreTestCase(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self._old = os.environ.get("VAVE_DATA_DIR")
        os.environ["VAVE_DATA_DIR"] = self._dir.name

    def tearDown(self):
        if self._old is None:
            os.environ.pop("VAVE_DATA_DIR", None)
        else:
            os.environ["VAVE_DATA_DIR"] = self._old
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


class LinkAnswerTests(StoreTestCase):
    """A notification link answers the question it was made for, no other."""

    def test_a_question_carries_a_link_nonce(self):
        entry = approvals.record("write_file with {'path': 'data/x.txt'}")
        self.assertTrue(entry["nonce"])
        self.assertNotEqual(entry["nonce"], entry["id"])

    def test_the_link_with_the_nonce_answers(self):
        entry = approvals.record("write_file with {'path': 'data/x.txt'}")
        answered = approvals.approve(entry["id"], via="toast",
                                     nonce=entry["nonce"])
        self.assertIsNotNone(answered)
        self.assertEqual([], approvals.entries())

    def test_a_guessed_id_is_not_an_answer(self):
        # What a page firing vave:// links at random ids, or a screenshot of
        # a toast, has to work with: the id and no nonce.
        entry = approvals.record("write_file with {'path': 'data/x.txt'}")
        self.assertIsNone(approvals.approve(entry["id"], via="toast"))
        self.assertIsNone(approvals.approve(entry["id"], via="toast",
                                            nonce="wrong-nonce"))
        self.assertIsNone(approvals.deny(entry["id"], via="toast"))
        self.assertEqual([entry["id"]], [e["id"] for e in approvals.entries()])

    def test_the_owner_at_the_terminal_needs_no_nonce(self):
        entry = approvals.record("write_file with {'path': 'data/x.txt'}")
        self.assertIsNotNone(approvals.approve(entry["id"], via="cli"))

    def test_the_answer_records_where_it_came_from(self):
        import json
        from pathlib import Path
        from assistant import audit

        with tempfile.TemporaryDirectory() as folder:
            ledger = Path(folder) / "audit.jsonl"
            audit.configure(ledger, max_bytes=100000, backup_count=1)
            self.addCleanup(setattr, audit, "_audit_path", None)
            entry = approvals.record("write_file with {'path': 'data/x.txt'}",
                                     tool="write_file", tier="destructive")
            approvals.approve(entry["id"], via="toast", nonce=entry["nonce"])
            lines = [json.loads(line)
                     for line in ledger.read_text(encoding="utf-8").splitlines()]

        answered = [row for row in lines
                    if row.get("event") == "approval.answered"]
        self.assertEqual(1, len(answered))
        self.assertEqual("toast", answered[0]["via"])
        self.assertEqual(entry["id"], answered[0]["approval_id"])
        self.assertEqual("write_file", answered[0]["tool"])
        # The question text stays out of the ledger.
        self.assertNotIn("action", answered[0])

    def test_a_refused_link_is_recorded_too(self):
        import json
        from pathlib import Path
        from assistant import audit

        with tempfile.TemporaryDirectory() as folder:
            ledger = Path(folder) / "audit.jsonl"
            audit.configure(ledger, max_bytes=100000, backup_count=1)
            self.addCleanup(setattr, audit, "_audit_path", None)
            entry = approvals.record("write_file with {'path': 'data/x.txt'}")
            approvals.approve(entry["id"], via="toast", nonce="nope")
            lines = [json.loads(line)
                     for line in ledger.read_text(encoding="utf-8").splitlines()]

        refused = [row for row in lines if row.get("event") == "approval.refused"]
        self.assertEqual(1, len(refused))
        self.assertEqual("toast", refused[0]["via"])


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


class ConfirmationRacePhase2HTests(StoreTestCase):
    @staticmethod
    def _next_confirm_request(bus, timeout=2.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            evt = bus.get_nowait()
            if evt is not None and evt.event_type == events.EVENT_CONFIRM_REQUEST:
                return evt
            if evt is None:
                time.sleep(0.005)
        return None

    def test_timeout_prevents_subsequent_resolve_from_reporting_success(self):
        bus = events.EventBus()
        broker = confirm.ConfirmationBroker()
        broker.configure(bus)

        entered_record = threading.Event()
        allow_record_exit = threading.Event()
        self.addCleanup(allow_record_exit.set)
        real_record = approvals.record
        recorded_ids = []

        def slow_record(*args, **kwargs):
            entered_record.set()
            allow_record_exit.wait(timeout=2.0)
            entry = real_record(*args, **kwargs)
            recorded_ids.append(entry["id"])
            return entry

        results = []
        with mock.patch.object(confirm, "WAIT_SECONDS", 0.02), \
                mock.patch("assistant.approvals.record", side_effect=slow_record):
            worker = threading.Thread(
                target=lambda: results.append(
                    broker.request_confirmation("Run write_file?", "desktop", tool="write_file", tier="destructive")
                ),
            )
            worker.start()
            self.addCleanup(worker.join, 2.0)

            req_evt = self._next_confirm_request(bus)
            self.assertIsNotNone(req_evt)
            req_id = req_evt.payload["req_id"]

            self.assertTrue(entered_record.wait(timeout=2.0))
            try:
                # Timeout already claimed the confirmation; resolve() must NOT report True.
                self.assertFalse(broker.resolve(req_id, True))
            finally:
                allow_record_exit.set()
            worker.join(timeout=2.0)

        self.assertEqual([False], results)
        self.assertEqual(1, len(recorded_ids))
        # No spurious EVENT_CONFIRM_RESOLVED was emitted after timeout.
        emitted_types = []
        while not bus.empty():
            emitted_types.append(bus.get_nowait().event_type)
        self.assertNotIn(events.EVENT_CONFIRM_RESOLVED, emitted_types)

    def test_late_resolve_winning_lock_prevents_timeout_duplicate_record(self):
        bus = events.EventBus()
        broker = confirm.ConfirmationBroker()
        broker.configure(bus)

        real_get = queue.Queue.get
        get_timed_out = threading.Event()
        resolve_done = threading.Event()
        self.addCleanup(resolve_done.set)

        def racy_get(self_q, block=True, timeout=None):
            if timeout is not None:
                get_timed_out.set()
                resolve_done.wait(timeout=2.0)
                raise queue.Empty
            return real_get(self_q, block=block, timeout=timeout)

        results = []
        resolved_ok = []
        with mock.patch.object(queue.Queue, "get", racy_get):
            worker = threading.Thread(
                target=lambda: results.append(
                    broker.request_confirmation("Delete file?", "desktop", tool="delete_file", tier="destructive")
                ),
            )
            worker.start()
            self.addCleanup(worker.join, 2.0)

            req_evt = self._next_confirm_request(bus)
            self.assertIsNotNone(req_evt)
            req_id = req_evt.payload["req_id"]

            self.assertTrue(get_timed_out.wait(timeout=2.0))
            try:
                resolved_ok.append(broker.resolve(req_id, True))
            finally:
                resolve_done.set()
            worker.join(timeout=2.0)

        self.assertEqual([True], resolved_ok)
        self.assertEqual([True], results)
        self.assertEqual([], approvals.entries())

    def test_concurrent_resolve_allows_exactly_one_winner(self):
        bus = events.EventBus()
        broker = confirm.ConfirmationBroker()
        broker.configure(bus)

        ask_result = []
        worker = threading.Thread(
            target=lambda: ask_result.append(
                broker.request_confirmation("Approve action?", "desktop", tool="write_file", tier="destructive")
            ),
        )
        worker.start()
        self.addCleanup(worker.join, 2.0)
        req_evt = self._next_confirm_request(bus)
        self.assertIsNotNone(req_evt)
        req_id = req_evt.payload["req_id"]

        barrier = threading.Barrier(2)
        outcomes = []
        out_lock = threading.Lock()

        def race(ans):
            barrier.wait(timeout=2.0)
            ok = broker.resolve(req_id, ans)
            with out_lock:
                outcomes.append((ans, ok))

        t1 = threading.Thread(target=race, args=(True,))
        t2 = threading.Thread(target=race, args=(False,))
        t1.start()
        t2.start()
        t1.join(timeout=2.0)
        t2.join(timeout=2.0)
        worker.join(timeout=2.0)

        winners = [ans for ans, ok in outcomes if ok]
        self.assertEqual(1, len(winners))
        self.assertEqual(winners, ask_result)


if __name__ == "__main__":
    unittest.main()
