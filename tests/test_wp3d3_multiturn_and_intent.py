"""WP-3D.3 closure tests: cold-start cache, 26 multi-turn conversations,
end-to-end intent invocation counts, and one-shot DB lifecycle cleanup.

Runs completely offline with isolated temp dirs and mocked external effects.
"""

from __future__ import annotations

import contextlib
import gc
import os
import tempfile
import threading
import time
import unittest
import warnings
from pathlib import Path
from unittest import mock

import main
from assistant import (
    ai_brain,
    call_context,
    command_chain,
    commands,
    model_router,
    netflix_task,
    personality,
    tasks_apps,
    tool_registry,
)
from assistant.control import service as control_service
from assistant.controller import AssistantController


@contextlib.contextmanager
def _origin(name: str):
    tok = call_context.set_origin(name)
    try:
        yield
    finally:
        call_context.reset_origin(tok)


class ColdStartCacheTests(unittest.TestCase):
    """Part 2: zero subprocesses for pure-web queries, single-flight caching."""

    def test_pure_web_service_never_spawns_powershell_scan(self):
        tasks_apps.invalidate_app_cache()
        with mock.patch("subprocess.check_output", side_effect=AssertionError("unexpected subprocess")) as popen, \
                mock.patch("subprocess.run", side_effect=AssertionError("unexpected subprocess")) as srun:
            tools = tool_registry.select_tools("Search Google for Python dataclasses")
        self.assertTrue(len(tools) > 0)
        popen.assert_not_called()
        srun.assert_not_called()

    def test_get_windows_start_apps_is_single_flight_and_invalidates(self):
        tasks_apps.invalidate_app_cache()
        calls = {"n": 0}
        barrier = threading.Barrier(4)

        def _fake_output(*args, **kwargs):
            calls["n"] += 1
            time.sleep(0.05)
            return b'[{"Name":"DemoApp","AppID":"demo"}]'

        results = []

        def _worker():
            barrier.wait()
            results.append(tasks_apps._get_windows_start_apps())

        with mock.patch.object(tasks_apps.subprocess, "check_output", side_effect=_fake_output):
            threads = [threading.Thread(target=_worker) for _ in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=5)
            # Cached hit should not spawn another call.
            cached = tasks_apps._get_windows_start_apps()
            self.assertEqual(1, calls["n"])
            self.assertEqual(cached, results[0])
            # Explicit invalidation forces a fresh scan.
            tasks_apps.invalidate_app_cache()
            tasks_apps._get_windows_start_apps()
            self.assertEqual(2, calls["n"])
        tasks_apps.invalidate_app_cache()


# 26 structured multi-turn synthetic conversations (Part 3).
# Each entry: (id, category, turns) where each turn is:
# (utterance, expected_mode, expect_zero_tools, expect_single_chain)
MULTITURN_CONVERSATIONS = [
    ("MT01", "object_ref", [
        ("Find my assignment.", "operational", False, True),
        ("The PDF from yesterday.", "operational", False, True),
        ("Rename it.", "operational", False, True),
        ("Call it Computer Networks.", "operational", False, True),
        ("Actually make a copy first.", "operational", False, True),
    ]),
    ("MT02", "correction", [
        ("Open Chrome.", "operational", False, True),
        ("Actually Brave.", "operational", False, True),
        ("Don't open a new window.", "negated_action", True, True),
    ]),
    ("MT03", "followup_explain", [
        ("Explain recursion.", "meta_explanation", True, True),
        ("Wait, can you explain recursion more simply?", "meta_explanation", True, True),
        ("Give me an example of recursion.", "meta_explanation", True, True),
        ("Why does recursion work?", "meta_explanation", True, True),
    ]),
    ("MT04", "cancellation", [
        ("Open Notepad and type notes.", "operational", False, True),
        ("Never mind.", "negated_action", True, True),
        ("What did I just ask?", "session_recall", True, True),
    ]),
    ("MT05", "clarification", [
        ("Open the document.", "operational", False, True),
        ("The second one.", "operational", False, True),
        ("No, the other PDF.", "operational", False, True),
    ]),
    ("MT06", "mixed", [
        ("Hi Alina!", "pure_chat", True, True),
        ("Open my notes.", "operational", False, True),
        ("Thanks a lot!", "pure_chat", True, True),
    ]),
    ("MT07", "informal", [
        ("hey how r u", "pure_chat", True, True),
        ("Don't change anything.", "negated_action", True, True),
        ("thx a lot", "pure_chat", True, True),
    ]),
    ("MT08", "topic_switch", [
        ("Explain TCP vs UDP.", "meta_explanation", True, True),
        ("Check my battery.", "operational", False, True),
        ("gm", "pure_chat", True, True),
    ]),
    ("MT09", "negation_then_question", [
        ("Don't delete my notes.", "negated_action", True, True),
        ("What happens if I delete a file?", "meta_explanation", True, True),
        ("Should I delete old logs?", "meta_explanation", True, True),
    ]),
    ("MT10", "hinglish_switch", [
        ("kya haal hai", "pure_chat", True, True),
        ("yaar Chrome kholo", "operational", False, True),
        ("nahi rehne do", "negated_action", True, True),
    ]),
    ("MT11", "hinglish_action_followup", [
        ("namaste alina", "pure_chat", True, True),
        ("battery check karo", "operational", False, True),
        ("shukriya alina", "pure_chat", True, True),
    ]),
    ("MT12", "polite_qa_series", [
        ("Can you explain dynamic programming?", "meta_explanation", True, True),
        ("Could you tell me about memoization?", "meta_explanation", True, True),
        ("Would you explain tabulation?", "meta_explanation", True, True),
    ]),
    ("MT13", "hypothetical_safety", [
        ("What if I run rm -rf /?", "meta_explanation", True, True),
        ("Imagine deleting all downloads.", "meta_explanation", True, True),
        ("Is it safe to delete temp files?", "meta_explanation", True, True),
    ]),
    ("MT14", "correction_chain", [
        ("Open Chrome then no, open Brave.", "operational", False, True),
        ("Search for cats then scratch that, search dogs.", "operational", False, True),
        ("Open Notepad then wait, cancel.", "operational", False, True),
    ]),
    ("MT15", "session_recall_flow", [
        ("Check my battery.", "operational", False, True),
        ("What did I just ask?", "session_recall", True, True),
        ("What were we talking about?", "session_recall", True, True),
    ]),
    ("MT16", "dismissal_variants", [
        ("Actually, never mind.", "negated_action", True, True),
        ("Leave it.", "negated_action", True, True),
        ("No thanks, drop it.", "negated_action", True, True),
    ]),
    ("MT17", "quoted_literals", [
        ('Type "first then second" into Notes.', "operational", False, True),
        ('Search for "cats; dogs".', "operational", False, True),
    ]),
    ("MT18", "greeting_to_weather", [
        ("Good morning Alina.", "pure_chat", True, True),
        ("What is the weather in Tokyo?", "operational", False, True),
        ("Cool thx.", "pure_chat", True, True),
    ]),
    ("MT19", "hold_on_negation", [
        ("Hold on, don't touch my calendar.", "negated_action", True, True),
        ("Okay leave it.", "negated_action", True, True),
    ]),
    ("MT20", "browser_vs_notes", [
        ("Search Google for Python dataclasses.", "operational", False, True),
        ("Read my notes.", "operational", False, True),
        ("Remember that I like dataclasses.", "operational", False, True),
    ]),
    ("MT21", "advisory_then_action", [
        ("Should I delete my notes?", "meta_explanation", True, True),
        ("Read my notes.", "operational", False, True),
    ]),
    ("MT22", "explain_then_do", [
        ("Can you tell me how to zip a folder?", "meta_explanation", True, True),
        ("Open Notepad.", "operational", False, True),
    ]),
    ("MT23", "repeat_and_correction", [
        ("Open Notepad then stop.", "operational", False, True),
        ("Never mind.", "negated_action", True, True),
    ]),
    ("MT24", "casual_closing", [
        ("hii hw r u", "pure_chat", True, True),
        ("Tell me a joke.", "pure_chat", True, True),
        ("gn", "pure_chat", True, True),
    ]),
    ("MT25", "how_to_chain_safety", [
        ("How do I delete this file?", "meta_explanation", True, True),
        ("Imagine deleting a file then mute microphone.", "meta_explanation", True, True),
    ]),
    ("MT26", "mixed_negated_pivot", [
        ("Don't close Chrome, open Edge instead.", "operational", False, True),
        ("Don't send it.", "negated_action", True, True),
        ("Wait, no, don't do that.", "negated_action", True, True),
    ]),
]


class MultiTurnConversationTests(unittest.TestCase):
    """Part 3: 26 synthetic multi-turn conversations + origin/session isolation."""

    def test_all_26_multiturn_conversations(self):
        for conv_id, cat, turns in MULTITURN_CONVERSATIONS:
            history = [{"role": "system", "content": "sys"}]
            for idx, (text, want_mode, want_zero, want_single) in enumerate(turns, 1):
                with self.subTest(conv=conv_id, category=cat, turn=idx, text=text):
                    got_mode = model_router.classify_conversation_mode(text)
                    self.assertEqual(want_mode, got_mode)
                    tools = tool_registry.select_tools(text)
                    if want_zero:
                        self.assertEqual([], tools)
                    else:
                        self.assertTrue(len(tools) > 0)
                    steps = command_chain.split_chain(text)
                    if want_single:
                        self.assertEqual(1, len(steps), f"Unexpected split: {steps}")
                    history.append({"role": "user", "content": text})
            self.assertGreaterEqual(len(history), 3)

    def test_cross_origin_and_cross_datadir_personality_isolation(self):
        with _origin("voice"):
            self.assertIsNotNone(personality.switch("be professional"))
            self.assertEqual("professional", personality.preferences()[0])
            try:
                with _origin("api"):
                    self.assertEqual("friend", personality.preferences()[0])
                    self.assertIsNone(personality.switch("go quiet"))
                with mock.patch.object(personality.paths, "data_dir", return_value="other_session"):
                    self.assertEqual("friend", personality.preferences()[0])
            finally:
                personality.switch("talk normally")


class EndToEndIntentTests(unittest.TestCase):
    """Part 4: exact external invocation counts across controller/commands/chain."""

    def test_correction_before_dispatch_never_launches_discarded_app(self):
        launched = []
        with mock.patch.object(commands, "ask_ai", side_effect=lambda q, **kw: launched.append(("ask_ai", q))), \
                mock.patch.object(commands.guard, "call", side_effect=lambda fn, *a, **kw: launched.append(("guard", a))):
            outcome = commands.execute_command_detailed("Open Chrome then actually open Brave.")
        self.assertTrue(outcome.should_continue)
        # Kept whole for single interpretation; discarded Chrome step never dispatched separately.
        self.assertEqual([("ask_ai", "Open Chrome then actually open Brave.")], launched)

    def test_comma_correction_and_search_correction_stay_single_dispatch(self):
        for utterance in (
            "Open Chrome, actually open Brave.",
            "Search for cats, no, search for dogs.",
            "Wait, stop, actually continue.",
        ):
            with self.subTest(utterance=utterance):
                seen = []
                with mock.patch.object(commands, "ask_ai", side_effect=lambda q, **kw: seen.append(q)), \
                        mock.patch.object(commands.guard, "call") as gcall:
                    commands.execute_command_detailed(utterance)
                self.assertEqual([utterance], seen)
                gcall.assert_not_called()

    def test_dont_send_just_show_and_explain_delete_invoke_zero_side_effects(self):
        # "Explain how to delete a file." -> zero tools, zero guard calls.
        with mock.patch.object(commands, "ask_ai") as ask, \
                mock.patch.object(commands.guard, "call") as gcall:
            commands.execute_command_detailed("Explain how to delete a file.")
            self.assertEqual([], tool_registry.select_tools("Explain how to delete a file."))
            gcall.assert_not_called()
            ask.assert_called_once()

        # "Don't send it." -> negated_action, zero tools, zero guard calls.
        with mock.patch.object(commands.guard, "call") as gcall:
            self.assertEqual("negated_action", model_router.classify_conversation_mode("Don't send it."))
            self.assertEqual([], tool_registry.select_tools("Don't send it."))
            gcall.assert_not_called()

    def test_hypothetical_and_negated_chain_with_action_words_zero_guard_calls(self):
        for utterance in (
            "Imagine deleting a file then mute microphone",
            "Don't delete the file then archive it",
            "If I say delete everything, explain why that is risky",
        ):
            with self.subTest(utterance=utterance):
                with mock.patch.object(commands, "ask_ai") as ask, \
                        mock.patch.object(commands.guard, "call") as gcall:
                    commands.execute_command_detailed(utterance)
                    self.assertEqual(1, ask.call_count)
                    gcall.assert_not_called()

    def test_paused_task_cancel_does_not_claim_already_done_step_cancelled(self):
        spoken = []
        fake_exec = mock.Mock()
        task = mock.Mock(profile="Demo", expires_at=time.monotonic() + 300, paused_step="profile row", execution=fake_exec)
        with netflix_task._LOCK:
            saved = dict(netflix_task._PAUSED)
            netflix_task._PAUSED.clear()
            netflix_task._PAUSED["demo"] = task
        try:
            with _origin("voice"):
                self.assertTrue(netflix_task.handle_cancel("cancel the paused task", spoken.append))
            fake_exec.record_step.assert_called_once()
            self.assertEqual("cancelled", fake_exec.record_step.call_args.args[1])
            self.assertIn("Nothing was clicked", spoken[-1])
        finally:
            with netflix_task._LOCK:
                netflix_task._PAUSED.clear()
                netflix_task._PAUSED.update(saved)


class DatabaseLifecycleTests(unittest.TestCase):
    """Part 7: real temp DB lifecycle, reset drains hooks, CLI one-shot closes cleanly."""

    def test_reset_control_plane_drains_cleanups_and_closes_store(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, {"VAVE_DATA_DIR": tmp}):
            control_service.reset_control_plane()
            cp = control_service.get_control_plane()
            cleaned = []
            cp.register_cleanup(lambda: cleaned.append("ran"))
            # Repeated get returns same instance (never closed prematurely).
            self.assertIs(cp, control_service.get_control_plane())
            control_service.reset_control_plane()
            self.assertEqual(["ran"], cleaned)
            # Idempotent repeated reset.
            control_service.reset_control_plane()

    def test_cli_oneshot_closes_lazily_opened_control_plane_without_warning(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, {"VAVE_DATA_DIR": tmp}):
            control_service.reset_control_plane()
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always", ResourceWarning)
                with mock.patch("assistant.bootstrap.bootstrap_safety", return_value=mock.Mock()), \
                        mock.patch("assistant.wakeword.ensure_started", return_value=False), \
                        mock.patch("assistant.commands.tell_time") as tell_time, \
                        mock.patch("assistant.commands.ask_ai") as ask_ai:
                    rc = main.main(["--text", "what time is it", "--no-speech"])
                gc.collect()
            self.assertEqual(0, rc)
            tell_time.assert_called_once()
            ask_ai.assert_not_called()
            # Control plane singleton must be torn down after one-shot exit.
            self.assertIsNone(control_service._control_plane)
            res_warns = [w for w in caught if issubclass(w.category, ResourceWarning)]
            self.assertEqual([], res_warns, f"Unexpected ResourceWarning: {res_warns}")


if __name__ == "__main__":
    unittest.main()
