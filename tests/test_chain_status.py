"""A desktop chain shows where it stopped, step by step.

The ticket these pin: surface each step's verified, attempted, or blocked
status in the dashboard and journal, with the reason and the elapsed time,
so a failed chain still reads "the profile selection succeeded and the
playback remains unverified" instead of one red "failed".

The window identity is faked here; the chain machinery, the journal, and the
timeline shaping underneath are the real modules.
"""
from __future__ import annotations

import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

from assistant import activity, audit, commands_desktop, desktop_execution, system_tasks, task_journal
from assistant.desktop_execution import (
    DesktopBlocked, DesktopExecution, Window, controls_from_listing,
)

LISTING = (
    "- 'Sohail' (list item): click_element(id=1)\n"
    "- 'Play' (button): click_element(id=2)\n"
)
CONTROLS = controls_from_listing(LISTING)
WINDOW = Window(100, 1, "Netflix")


class DesktopChainCase(unittest.TestCase):
    """Window identity faked; everything about the chain is real."""

    def setUp(self):
        ledger_dir = tempfile.mkdtemp(prefix="vave-chain-")
        audit.configure(Path(ledger_dir) / "audit.jsonl",
                        max_bytes=100000, backup_count=1)
        self.addCleanup(setattr, audit, "_audit_path", None)
        for target, replacement in (
                ("window_identity", lambda handle: WINDOW),
                ("foreground_handle", lambda: 100)):
            patcher = mock.patch.object(desktop_execution, target, replacement)
            patcher.start()
            self.addCleanup(patcher.stop)

    def execution(self):
        execution = DesktopExecution()
        execution.bind(100)
        return execution

    @contextmanager
    def screen(self):
        """A screen whose click always lands and whose listing never moves."""
        with mock.patch.object(system_tasks, "choose_from_list",
                               lambda name, exact=False: f"Clicked '{name}'"), \
             mock.patch.object(system_tasks, "get_clickable_elements",
                               lambda: LISTING):
            yield


class ChainStepTests(DesktopChainCase):
    def test_a_completed_action_records_a_verified_step_with_elapsed(self):
        execution = self.execution()
        execution.dispatch("type_text", lambda text: f"Typed {text}",
                           {"text": "hello"})
        step = execution.steps[-1]
        self.assertEqual(step.name, "type 'hello'")
        self.assertEqual(step.status, "verified")
        self.assertEqual(step.reason, "")
        self.assertGreaterEqual(step.elapsed, 0.0)

    def test_a_blocked_action_records_the_reason_it_stopped(self):
        execution = self.execution()

        def boom(text):
            raise DesktopBlocked("'Netflix' lost focus. I stopped before typing.")

        with self.assertRaises(DesktopBlocked):
            execution.dispatch("type_text", boom, {"text": "hello"})
        step = execution.steps[-1]
        self.assertEqual(step.name, "type 'hello'")
        self.assertEqual(step.status, "blocked")
        self.assertIn("lost focus", step.reason)

    def test_a_flow_abort_is_recorded_where_the_chain_stopped(self):
        execution = self.execution()
        execution.dispatch("type_text", lambda text: "Typed", {"text": "hello"})
        with self.assertRaises(DesktopBlocked):
            raise DesktopBlocked("I could not verify that Netflix started 'The Crown'.")
        step = execution.steps[-1]
        self.assertEqual(step.name, "the task stopped")
        self.assertEqual(step.status, "blocked")
        self.assertIn("could not verify", step.reason)

    def test_a_verification_failure_is_attempted_not_verified(self):
        execution = self.execution()
        with self.screen():
            change = execution.choose("Play", lambda after: False, CONTROLS)
        self.assertEqual(change.status, "attempted")
        step = execution.steps[-1]
        self.assertEqual(step.name, "click 'Play'")
        self.assertEqual(step.status, "attempted")
        self.assertIn("expected change was not seen", step.reason)

    def test_a_seen_change_records_verified(self):
        execution = self.execution()
        with self.screen():
            change = execution.choose(
                "Play", lambda after: any(c.label == "Play" for c in after), CONTROLS)
        self.assertEqual(change.status, "verified")
        step = execution.steps[-1]
        self.assertEqual(step.name, "click 'Play'")
        self.assertEqual(step.status, "verified")
        self.assertEqual(step.reason, "")

    def test_a_label_that_is_not_there_is_blocked_with_a_reason(self):
        execution = self.execution()
        change = execution.choose("Movies", lambda after: True, CONTROLS)
        self.assertEqual(change.status, "blocked")
        step = execution.steps[-1]
        self.assertEqual(step.name, "click 'Movies'")
        self.assertEqual(step.status, "blocked")
        self.assertIn("no such control", step.reason)


class JournalSurfaceTests(DesktopChainCase):
    def test_the_journal_carries_each_step_with_status_reason_and_elapsed(self):
        execution = self.execution()
        execution.dispatch("type_text", lambda text: "Typed", {"text": "hello"})
        mine = [r for r in task_journal.recent_chain_steps(20)
                if r["chain"] == execution.chain_id]
        self.assertTrue(mine)
        record = mine[0]
        self.assertEqual(record["name"], "type 'hello'")
        self.assertEqual(record["status"], "verified")
        self.assertIn("elapsed", record)
        self.assertGreaterEqual(record["elapsed"], 0.0)


class DashboardSurfaceTests(DesktopChainCase):
    def test_a_chain_card_lists_every_step_status_reason_and_elapsed(self):
        execution = self.execution()
        with self.screen():
            execution.choose("Sohail", lambda after: True, CONTROLS)
            execution.choose("Play", lambda after: False, CONTROLS)
        with self.assertRaises(DesktopBlocked):
            raise DesktopBlocked("I could not verify that Netflix started 'The Crown'.")
        card = next(item for item in activity.chain_items()
                    if any(s.get("chain") == execution.chain_id
                           for s in item["steps"]))
        detail = card["detail"]
        self.assertIn("click 'Sohail' \u2014 verified", detail)
        self.assertIn("click 'Play' \u2014 attempted, unverified", detail)
        self.assertIn("expected change was not seen", detail)
        self.assertIn("I could not verify that Netflix started 'The Crown'", detail)
        self.assertRegex(detail, r"\(\d+(\.\d+)?s\)")
        self.assertEqual(card["tone"], "danger")

    def test_a_fully_verified_chain_reads_as_success(self):
        execution = self.execution()
        with self.screen():
            execution.choose("Sohail", lambda after: True, CONTROLS)
        card = next(item for item in activity.chain_items()
                    if any(s.get("chain") == execution.chain_id
                           for s in item["steps"]))
        self.assertEqual(card["tone"], "success")
        self.assertIn("verified", card["detail"])
        self.assertNotIn("unverified", card["detail"])


class PlaybackChainTests(DesktopChainCase):
    """Done case: profile selection verified, playback unverified."""

    def test_a_failed_playback_step_shows_the_profile_step_succeeded(self):
        seen = {}

        def fake_open_app(app_name):
            # The launch hands back the window it opened, like the real one.
            desktop_execution.record_activation(100)
            return f"Opened {app_name}"

        def fake_open_profile(execution, profile):
            seen["execution"] = execution
            controls = controls_from_listing(LISTING)
            execution.choose(profile, lambda after: True, controls)
            return controls

        def fake_play(execution, controls, request):
            execution.choose("Play", lambda after: False, controls)
            raise DesktopBlocked("I could not verify that Netflix started 'The Crown'.")

        said = []
        with mock.patch.object(system_tasks, "open_app", fake_open_app), \
             mock.patch.object(system_tasks, "choose_from_list",
                               lambda name, exact=False: f"Clicked '{name}'"), \
             mock.patch.object(system_tasks, "get_clickable_elements",
                               lambda: LISTING), \
             mock.patch("assistant.netflix_playback.open_profile", fake_open_profile), \
             mock.patch("assistant.netflix_playback.play_after_profile", fake_play), \
             mock.patch.object(commands_desktop, "_speak", said.append):
            handled = commands_desktop.handle_netflix_profile_command(
                "open netflix, select Sohail profile, and play The Crown")
        self.assertTrue(handled)

        chain_id = seen["execution"].chain_id
        mine = [r for r in task_journal.recent_chain_steps(50)
                if r["chain"] == chain_id]
        self.assertTrue(mine)
        by_name = {r["name"]: r for r in mine}

        # Profile selection succeeded and says so.
        profile_step = by_name.get("click 'Sohail'")
        self.assertIsNotNone(profile_step, mine)
        self.assertEqual(profile_step["status"], "verified")

        # Playback remains unverified, with the reason and the elapsed time.
        playback_step = by_name.get("click 'Play'")
        self.assertIsNotNone(playback_step, mine)
        self.assertNotEqual(playback_step["status"], "verified")
        self.assertIn("expected change was not seen", playback_step["reason"])
        for record in mine:
            self.assertIn("elapsed", record)
            self.assertGreaterEqual(record["elapsed"], 0.0)

        # Where the chain stopped carries the reason it stopped there.
        stop = by_name.get("the task stopped")
        self.assertIsNotNone(stop, mine)
        self.assertIn("could not verify that Netflix started 'The Crown'",
                      stop["reason"])

        # The dashboard card shows the same, both steps on one card.
        card = next(item for item in activity.chain_items()
                    if any(s.get("chain") == chain_id for s in item["steps"]))
        detail = card["detail"]
        self.assertIn("click 'Sohail' \u2014 verified", detail)
        self.assertIn("unverified", detail)
        self.assertIn("I could not verify that Netflix started 'The Crown'", detail)
        self.assertRegex(detail, r"\(\d+(\.\d+)?s\)")

        # And what VAVE said about it matches the record.
        self.assertTrue(said)
        self.assertIn("Sohail", said[0])
        self.assertIn("could not verify", said[0])


if __name__ == "__main__":
    unittest.main()