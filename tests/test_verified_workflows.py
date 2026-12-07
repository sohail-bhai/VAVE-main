import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from assistant import audit, call_context, files, guard
from assistant.control.executor import CancelToken
from assistant.desktop_outcome_eval import SCENARIOS, run_profile_case, score_profile_case
from assistant.file_summary import run_summary, summary_source


class DesktopOutcomeTests(unittest.TestCase):
    def test_profile_outcomes_follow_desktop_state(self):
        for scenario in SCENARIOS:
            with self.subTest(scenario=scenario):
                result = run_profile_case(scenario)
                self.assertTrue(result["passed"], result)

    def test_launch_alone_cannot_pass(self):
        self.assertFalse(score_profile_case("profile_opened", "picker", [], [
            {"name": "open 'Netflix'", "status": "verified"},
        ], ""))


class FileSummaryTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.shared = self.folder / "Shared"
        self.shared.mkdir()
        self.source = self.shared / "Meeting Notes.md"
        self.source.write_text("Mira will bring the draft on Friday.", encoding="utf-8")
        self.destination = self.shared / "Meeting Notes - summary.md"
        original = files.get_setting
        self.enterContext(patch.object(
            files, "get_setting",
            side_effect=lambda key, default=None: [str(self.shared)]
            if key == "file_shares" else original(key, default)))
        self.ledger = self.folder / "audit.jsonl"
        self.enterContext(patch.object(audit, "_audit_path", self.ledger))
        self.enterContext(patch.object(guard, "_evaluate_policy", return_value=True))
        self.model = self.enterContext(patch("assistant.file_summary._summarize",
                                             return_value="Mira brings the draft Friday."))

    def test_file_workflow_recognizes_the_spoken_chain(self):
        for request in (
            "Find Meeting Notes.md, summarize it, and save the summary.",
            "Find Meeting Notes.md and then summarize it and save it",
            "Find Meeting Notes.md then summarise it then save the summary",
            "Summarize the file Meeting Notes.md and save the summary",
        ):
            with self.subTest(request=request):
                self.assertEqual("Meeting Notes.md", summary_source(request))

    def test_desktop_handler_verifies_file_and_preserves_existing_summary(self):
        from assistant import commands
        from assistant.controller import AssistantController

        controller = AssistantController(configure_speech_hooks=False, speech_enabled=False)
        with patch.object(commands, "speak") as speak:
            controller.handle_text_command('Summarize "Shared/Meeting Notes.md" and save the summary',
                                           origin="desktop")
            self.assertIn("Verified summary saved", speak.call_args.args[0])
            written = self.destination.read_text(encoding="utf-8")
            self.assertIn("Mira brings the draft Friday.", written)
            controller.handle_text_command("summarize Meeting Notes.md and save it",
                                           origin="desktop")
            self.assertIn("already exists", speak.call_args.args[0])
        self.assertEqual(written, self.destination.read_text(encoding="utf-8"))
        self.model.assert_called_once_with("Mira will bring the draft on Friday.")

    def test_cancelled_after_model_reply_never_publishes_file(self):
        token = CancelToken()

        def finish_late(_):
            token.cancel()
            return "A late summary"

        self.model.side_effect = finish_late
        with call_context.cancellation_scope(token), self.assertRaises(call_context.Cancelled):
            run_summary(self.source.name)
        self.assertFalse(self.destination.exists())

    def test_ambiguous_name_and_outside_share_never_reach_model(self):
        other = self.shared / "Other"
        other.mkdir()
        (other / self.source.name).write_text("Another copy", encoding="utf-8")
        outside = self.folder / "Private.txt"
        outside.write_text("Outside the share", encoding="utf-8")
        self.assertIn("More than one file", run_summary(self.source.name)["output"])
        self.assertIn("outside the folders", run_summary(str(outside))["output"])
        self.model.assert_not_called()
        self.assertFalse(self.destination.exists())


class StopTaskTests(unittest.TestCase):
    def test_spoken_stop_prevents_approved_click_and_retains_completed_action(self):
        from assistant.controller import AssistantController

        with tempfile.TemporaryDirectory() as directory:
            ledger = Path(directory) / "audit.jsonl"
            controller = AssistantController(configure_speech_hooks=False, speech_enabled=False)
            deciding = threading.Event()
            decided = threading.Event()
            effects = []

            def approval(tool, args, origin):
                if tool == "click_at":
                    deciding.set()
                    if not decided.wait(4):
                        raise RuntimeError("Test never released approval")
                return True

            def chain(command):
                guard.call(lambda: effects.append("open"), _tool_name="open_app")
                guard.call(lambda: effects.append("click"), _tool_name="click_at")
                return True

            with patch.object(audit, "_audit_path", ledger), \
                 patch.object(guard, "_evaluate_policy", side_effect=approval), \
                 patch("assistant.controller.execute_command", side_effect=chain):
                worker = threading.Thread(
                    target=controller.handle_text_command, args=("open example and click",))
                worker.start()
                try:
                    self.assertTrue(deciding.wait(4))
                    controller.process_command("stop this task")
                finally:
                    decided.set()
                    worker.join(5)
                self.assertFalse(worker.is_alive())
                self.assertEqual(effects, ["open"])
                records = [json.loads(line) for line in ledger.read_text(encoding="utf-8").splitlines()]
                self.assertTrue(any(row.get("event") == "tool_call_success"
                                    and row.get("tool") == "open_app" for row in records))
                self.assertTrue(any(row.get("outcome") == "cancelled" for row in records))

    def test_late_agent_reply_cannot_dispatch_keypress(self):
        from assistant import ai_brain

        token = CancelToken()

        def late_reply(*args, **kwargs):
            token.cancel()
            return {"content": "", "tool_calls": [
                {"function": {"name": "press_key", "arguments": {"key": "enter"}}},
            ]}

        with patch.object(ai_brain, "chat_with_fallback", side_effect=late_reply), \
             patch.object(ai_brain, "select_model", return_value="fixture"), \
             patch.object(guard, "call") as tool, call_context.cancellation_scope(token):
            with self.assertRaises(call_context.Cancelled):
                ai_brain._agent_loop(
                    [{"role": "user", "content": "press enter"}], tools=None)
        tool.assert_not_called()


class InventoryTests(unittest.TestCase):
    def test_outage_is_reused_and_explicit_refresh_recovers(self):
        from assistant import model_selection as selection

        with patch.object(selection, "_inventory_retry_after", {}), \
             patch.object(selection, "_installed_models", None), \
             patch.object(selection.urllib.request, "urlopen") as fetch:
            fetch.side_effect = OSError("Unavailable")
            self.assertIsNone(selection.installed_models())
            self.assertIsNone(selection.installed_models())
            self.assertEqual(1, fetch.call_count)
            fetch.side_effect = None
            fetch.return_value.__enter__.return_value.read.return_value = (
                b'{"models":[{"name":"fixture:latest"}]}')
            self.assertEqual({"fixture:latest"}, selection.installed_models(refresh=True))
            self.assertEqual({"fixture:latest"}, selection.installed_models())
            self.assertEqual(2, fetch.call_count)
