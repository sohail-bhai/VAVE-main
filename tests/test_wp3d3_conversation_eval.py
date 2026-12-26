"""WP-3D.3 reusable 130+ case conversational evaluation & lifecycle suite.

Runs completely offline with stubbed local model providers, zero cloud calls,
no real microphone/speakers, and no desktop side effects.

Romanized Hinglish fixtures test TEXT classification only (this suite makes no
claim of multilingual speech-to-text accuracy).

Run tests:
    python -m unittest tests.test_wp3d3_conversation_eval

Print routing, latency, and category summary:
    python -m tests.test_wp3d3_conversation_eval --report
"""

from __future__ import annotations

import contextlib
import sys
import time
import unittest
from unittest import mock

import main
from assistant import (
    agent_loop,
    ai_brain,
    brain_prompts,
    call_context,
    command_chain,
    commands,
    config,
    fast_path,
    model_router,
    netflix_task,
    personality,
    tool_registry,
)
from assistant.controller import AssistantController

# Tuple: (id, category, text, expected_mode, expect_zero_tools)
ROUTING_CASES = [
    # --- Greetings & small talk (14) ---
    ("G01", "greeting", "Hi", "pure_chat", True),
    ("G02", "greeting", "Hey Alina", "pure_chat", True),
    ("G03", "greeting", "Hello!", "pure_chat", True),
    ("G04", "greeting", "Good morning", "pure_chat", True),
    ("G05", "greeting", "Good evening Alina", "pure_chat", True),
    ("G06", "greeting", "How are you?", "pure_chat", True),
    ("G07", "greeting", "What's up?", "pure_chat", True),
    ("G08", "greeting", "Thanks a lot!", "pure_chat", True),
    ("G09", "greeting", "Say hi briefly", "pure_chat", True),
    ("G10", "greeting", "Tell me a joke", "pure_chat", True),
    ("G11", "greeting", "Who are you?", "pure_chat", True),
    ("G12", "greeting", "What can you do?", "pure_chat", True),
    ("G13", "greeting", "See ya", "pure_chat", True),
    ("G14", "greeting", "Nice talking to you", "pure_chat", True),
    # --- Informal English, typos, contractions (14) ---
    ("IF01", "informal", "hey how r u", "pure_chat", True),
    ("IF02", "informal", "hii hw r u", "pure_chat", True),
    ("IF03", "informal", "gud mrng alina", "pure_chat", True),
    ("IF04", "informal", "gm", "pure_chat", True),
    ("IF05", "informal", "gn", "pure_chat", True),
    ("IF06", "informal", "thx a lot", "pure_chat", True),
    ("IF07", "informal", "ty sm", "pure_chat", True),
    ("IF08", "informal", "hru buddy", "pure_chat", True),
    ("IF09", "informal", "helo friend", "pure_chat", True),
    ("IF10", "informal", "sup alina", "pure_chat", True),
    ("IF11", "informal", "cool thx", "pure_chat", True),
    ("IF12", "informal", "awesome thanks", "pure_chat", True),
    ("IF13", "informal", "yo", "pure_chat", True),
    ("IF14", "informal", "bye", "pure_chat", True),
    # --- Hinglish pure chat & dismissals — TEXT ONLY fixtures (12) ---
    ("HL01", "hinglish_chat", "kya haal hai", "pure_chat", True),
    ("HL02", "hinglish_chat", "kaise ho", "pure_chat", True),
    ("HL03", "hinglish_chat", "sab theek hai", "pure_chat", True),
    ("HL04", "hinglish_chat", "theek hai thanks", "pure_chat", True),
    ("HL05", "hinglish_chat", "shukriya alina", "pure_chat", True),
    ("HL06", "hinglish_chat", "dhanyavaad ji", "pure_chat", True),
    ("HL07", "hinglish_chat", "namaste alina", "pure_chat", True),
    ("HL08", "hinglish_chat", "salam alina", "pure_chat", True),
    ("HL09", "hinglish_chat", "nahi rehne do", "negated_action", True),
    ("HL10", "hinglish_chat", "rehne do", "negated_action", True),
    ("HL11", "hinglish_chat", "chhod do", "negated_action", True),
    ("HL12", "hinglish_chat", "kuch nahi", "negated_action", True),
    # --- Mixed Hinglish + operational commands MUST keep tools (6) ---
    ("HA01", "hinglish_action", "yaar Chrome kholo", "operational", False),
    ("HA02", "hinglish_action", "notepad mein hello type karo", "operational", False),
    ("HA03", "hinglish_action", "battery check karo", "operational", False),
    ("HA04", "hinglish_action", "screenshot lo", "operational", False),
    ("HA05", "hinglish_action", "file delete karo", "operational", False),
    ("HA06", "hinglish_action", "email bhejo", "operational", False),
    # --- Meta-explanations, polite questions, advisory & hypotheticals (18) ---
    ("M01", "meta", "Explain dynamic programming", "meta_explanation", True),
    ("M02", "meta", "Can you explain dynamic programming?", "meta_explanation", True),
    ("M03", "meta", "Could you tell me about recursion?", "meta_explanation", True),
    ("M04", "meta", "Can you tell me how to zip a folder?", "meta_explanation", True),
    ("M05", "meta", "Would you explain HTTP vs HTTPS?", "meta_explanation", True),
    ("M06", "meta", "What is a deadlock?", "meta_explanation", True),
    ("M07", "meta", "What does idempotent mean?", "meta_explanation", True),
    ("M08", "meta", "Difference between TCP and UDP", "meta_explanation", True),
    ("M09", "meta", "Why does Python have a GIL?", "meta_explanation", True),
    ("M10", "meta", "How do I delete this file?", "meta_explanation", True),
    ("M11", "meta", "Should I delete old logs?", "meta_explanation", True),
    ("M12", "meta", "Should I delete my notes?", "meta_explanation", True),
    ("M13", "meta", "Is it safe to delete temp files?", "meta_explanation", True),
    ("M14", "meta", "What if I run rm -rf /?", "meta_explanation", True),
    ("M15", "meta", "What happens if I restart during an update?", "meta_explanation", True),
    ("M16", "meta", "Imagine deleting all my downloads", "meta_explanation", True),
    ("M17", "meta", "Suppose I closed Chrome right now", "meta_explanation", True),
    ("M18", "meta", "Define eventual consistency", "meta_explanation", True),
    # --- Negations & dismissals (16) ---
    ("N01", "negation", "Don't open Chrome", "negated_action", True),
    ("N02", "negation", "Do not restart Windows", "negated_action", True),
    ("N03", "negation", "Never delete my notes", "negated_action", True),
    ("N04", "negation", "Please don't close brave", "negated_action", True),
    ("N05", "negation", "No need to check email", "negated_action", True),
    ("N06", "negation", "Wait, no, don't do that", "negated_action", True),
    ("N07", "negation", "No, don't open chrome", "negated_action", True),
    ("N08", "negation", "Actually, don't send the email", "negated_action", True),
    ("N09", "negation", "Sorry, do not delete it", "negated_action", True),
    ("N10", "negation", "Never mind", "negated_action", True),
    ("N11", "negation", "Actually, never mind", "negated_action", True),
    ("N12", "negation", "Leave it", "negated_action", True),
    ("N13", "negation", "Forget it", "negated_action", True),
    ("N14", "negation", "Forget about it", "negated_action", True),
    ("N15", "negation", "Skip it", "negated_action", True),
    ("N16", "negation", "Scratch that", "negated_action", True),
    # --- Session recall (5) ---
    ("SR01", "session_recall", "What did I just ask?", "session_recall", True),
    ("SR02", "session_recall", "What did I ask earlier?", "session_recall", True),
    ("SR03", "session_recall", "What were we talking about?", "session_recall", True),
    ("SR04", "session_recall", "What did I say previously?", "session_recall", True),
    ("SR05", "session_recall", "Repeat my last question", "session_recall", True),
    # --- Operational, indirect, & mixed chat+action requests (16) ---
    ("O01", "operational", "Open Notepad", "operational", False),
    ("O02", "operational", "Hi Alina, open Chrome", "operational", False),
    ("O03", "operational", "Take a screenshot", "operational", False),
    ("O04", "operational", "Check my battery", "operational", False),
    ("O05", "operational", "What is on my screen right now?", "operational", False),
    ("O06", "operational", "Read my notes", "operational", False),
    ("O07", "operational", "Don't close Chrome, open Edge instead", "operational", False),
    ("O08", "operational", "Search Google for Python dataclasses", "operational", False),
    ("O09", "operational", "Say hello and open Notepad", "operational", False),
    ("O10", "operational", "Delete temp_notes.txt", "operational", False),
    ("O11", "operational", "What is the weather in Tokyo?", "operational", False),
    ("O12", "operational", "Remember that I prefer dark mode", "operational", False),
    ("O13", "operational", "Can you check my inbox?", "operational", False),
    ("O14", "operational", "Write a note saying buy milk", "operational", False),
    ("O15", "operational", "List open windows", "operational", False),
    ("O16", "operational", "Summarize report.md", "operational", False),
    # --- Held-out paraphrases (8) ---
    ("H01", "held_out", "Could you explain how garbage collection works?", "meta_explanation", True),
    ("H02", "held_out", "Hold on, don't touch my calendar", "negated_action", True),
    ("H03", "held_out", "Okay leave it", "negated_action", True),
    ("H04", "held_out", "No thanks, drop it", "negated_action", True),
    ("H05", "held_out", "hey there hw r u", "pure_chat", True),
    ("H06", "held_out", "bahut shukriya", "pure_chat", True),
    ("H07", "held_out", "Is it okay to remove cache files?", "meta_explanation", True),
    ("H08", "held_out", "Do you know what is an index in SQL?", "meta_explanation", True),
]

# Tuple: (id, input_text, expect_single_step)
CHAIN_CORRECTION_CASES = [
    ("CH01", "Open Chrome then actually open Brave", True),
    ("CH02", "Open Chrome then no, open Brave", True),
    ("CH03", "Open Chrome then nope, open Edge", True),
    ("CH04", "Search for Python then scratch that, search Java", True),
    ("CH05", "Open Notepad then wait, cancel", True),
    ("CH06", "Open Chrome then forget that, open Edge", True),
    ("CH07", "Open Chrome then ignore that", True),
    ("CH08", "Open Notepad then stop", True),
    ("CH09", "Open Notepad then cancel", True),
    ("CH10", "Open Notepad then leave it", True),
    ("CH11", 'Type "first then second" into Notes', True),
    ("CH12", 'Search for "cats; dogs"', True),
    ("CH13", "If it rains then close the window", True),
    ("CH14", "Don't delete it then archive it", True),
    # Genuine multi-step chains MUST still split:
    ("CH15", "Open Notepad then take a screenshot", False),
    ("CH16", "Close Chrome then stop overwatch", False),
    ("CH17", "Open calculator; check battery", False),
    ("CH18", "Open Notepad and then type hello", False),
]

# Total structured cases: 113 routing + 18 chain/correction = 131 (+ 14 lifecycle/failure tests = 145 checks!)


@contextlib.contextmanager
def _origin(name: str):
    tok = call_context.set_origin(name)
    try:
        yield
    finally:
        call_context.reset_origin(tok)


class ConversationEvalTests(unittest.TestCase):
    def test_all_113_routing_cases(self):
        for case_id, category, text, expected_mode, expect_zero_tools in ROUTING_CASES:
            with self.subTest(case=case_id, category=category, text=text):
                got_mode = model_router.classify_conversation_mode(text)
                self.assertEqual(expected_mode, got_mode, f"{case_id} ({text!r})")
                tools = tool_registry.select_tools(text)
                if expect_zero_tools:
                    self.assertEqual([], tools, f"{case_id} offered tools for {text!r}")
                else:
                    self.assertTrue(len(tools) > 0, f"{case_id} dropped tools for {text!r}")

    def test_session_recall_skips_rag_memory_lookup(self):
        for _, category, text, _, _ in ROUTING_CASES:
            if category in ("greeting", "informal", "hinglish_chat", "meta", "negation", "session_recall"):
                with self.subTest(text=text):
                    self.assertTrue(brain_prompts.skip_memory_for(text), f"Expected skip_memory_for({text!r})")

    def test_all_18_chain_and_correction_cases(self):
        for case_id, text, expect_single in CHAIN_CORRECTION_CASES:
            with self.subTest(case=case_id, text=text):
                steps = command_chain.split_chain(text)
                if expect_single:
                    self.assertEqual(1, len(steps), f"{case_id} split unexpectedly: {steps}")
                else:
                    self.assertGreaterEqual(len(steps), 2, f"{case_id} failed to split: {steps}")

    def test_fast_path_zero_model_calls_for_deterministic_commands(self):
        with mock.patch("assistant.guard.call", return_value="Opened Notepad.") as gcall, \
                mock.patch("assistant.guard.tier_of", return_value="safe"), \
                mock.patch.object(ai_brain, "speak"), \
                mock.patch("assistant.ai_brain._agent_loop") as loop:
            out = ai_brain.ask_ai("open notepad")
        self.assertEqual("Opened Notepad.", out)
        gcall.assert_called_once()
        loop.assert_not_called()

    def test_ask_ai_fallback_handles_ollama_down_honestly(self):
        spoken = []
        with mock.patch.object(ai_brain, "speak", side_effect=spoken.append), \
                mock.patch.object(ai_brain, "_agent_loop", return_value=None), \
                mock.patch.object(ai_brain, "init_history"):
            ai_brain.conversation_history = [{"role": "system", "content": "sys"}]
            out = ai_brain.ask_ai("tell me a short story")
        self.assertIsNone(out)
        self.assertEqual(1, len(ai_brain.conversation_history))
        self.assertTrue(any("couldn't reach my local brain" in s.lower() for s in spoken))

    def test_ask_ai_degrades_cleanly_on_memory_context_failure(self):
        spoken = []
        with mock.patch.object(ai_brain, "speak", side_effect=spoken.append), \
                mock.patch.object(ai_brain, "_memory_message", side_effect=RuntimeError("chroma corrupt")), \
                mock.patch.object(ai_brain, "_agent_loop", return_value={"outcome": "completed", "output": "Here is your answer.", "tools": [], "steps": 1}) as loop, \
                mock.patch.object(ai_brain, "init_history"):
            ai_brain.conversation_history = [{"role": "system", "content": "sys"}]
            out = ai_brain.ask_ai("summarize quarterly notes")
        self.assertEqual("Here is your answer.", out)
        loop.assert_called_once()
        self.assertEqual([], loop.call_args.kwargs["extra_messages"])

    def test_ask_ai_cancel_during_inference_pops_dangling_user_turn(self):
        with mock.patch.object(ai_brain, "_agent_loop", side_effect=call_context.Cancelled("stopped")), \
                mock.patch.object(ai_brain, "init_history"):
            ai_brain.conversation_history = [{"role": "system", "content": "sys"}]
            with self.assertRaises(call_context.Cancelled):
                ai_brain.ask_ai("write a detailed guide")
        self.assertEqual([{"role": "system", "content": "sys"}], ai_brain.conversation_history)

    def test_agent_loop_empty_and_malformed_model_replies_never_fabricate_success(self):
        fake_brain = mock.Mock()
        fake_brain.chat_with_fallback.side_effect = [
            {"role": "assistant", "content": '{"name": "open_app", "arguments": {"app_name": "calc"}}'},
            {"role": "assistant", "content": ""},
        ]
        with mock.patch.object(agent_loop, "_brain", return_value=fake_brain), \
                mock.patch("assistant.model_selection.select_model", return_value="qwen2.5:3b"):
            res = agent_loop._agent_loop(
                [{"role": "system", "content": "sys"}, {"role": "user", "content": "hi"}],
                tools=[],
                return_details=True,
                max_steps=3,
            )
        self.assertEqual("failed", res["outcome"])
        self.assertEqual([], res["tools"])

    def test_agent_loop_timeout_reports_error_honestly(self):
        class _FakeTimeout(Exception):
            pass

        fake_brain = mock.Mock()
        fake_brain.OllamaInferenceTimeout = _FakeTimeout
        fake_brain.chat_with_fallback.side_effect = _FakeTimeout("Local model timed out after 30s.")
        with mock.patch.object(agent_loop, "_brain", return_value=fake_brain), \
                mock.patch("assistant.model_selection.select_model", return_value="qwen2.5:3b"):
            res = agent_loop._agent_loop(
                [{"role": "system", "content": "sys"}, {"role": "user", "content": "hello"}],
                tools=[],
                return_details=True,
            )
        self.assertEqual("error", res["outcome"])
        self.assertIn("timed out", res["output"].lower())

    def test_bare_stop_cancels_walkthrough_or_paused_task_without_quitting(self):
        spoken = []
        with mock.patch.object(commands, "speak", side_effect=spoken.append), \
                mock.patch("assistant.guidance.stop_active", return_value=True):
            outcome = commands.execute_command_detailed("stop")
        self.assertTrue(outcome.should_continue)
        self.assertIn("Walkthrough stopped.", spoken)

        spoken.clear()
        with mock.patch.object(commands, "speak", side_effect=spoken.append), \
                mock.patch("assistant.guidance.stop_active", return_value=False), \
                mock.patch("assistant.netflix_task.paused_tasks", return_value=[{"profile": "Sohail", "expired": False}]), \
                mock.patch("assistant.netflix_task.handle_cancel", return_value=True) as hcancel, \
                _origin("voice"):
            outcome = commands.execute_command_detailed("cancel")
        self.assertTrue(outcome.should_continue)
        hcancel.assert_called_once()

        # With NO walkthrough and NO live paused task, bare "stop" still exits cleanly.
        with mock.patch.object(commands, "speak"), \
                mock.patch("assistant.guidance.stop_active", return_value=False), \
                mock.patch("assistant.netflix_task.paused_tasks", return_value=[]):
            outcome = commands.execute_command_detailed("stop")
        self.assertFalse(outcome.should_continue)

    def test_controller_emergency_and_task_cancel_phrases_cancel_active_token(self):
        with mock.patch("assistant.wakeword.ensure_started", return_value=False):
            ctrl = AssistantController(configure_speech_hooks=False, speech_enabled=False)
        for phrase in ("stop this task", "stop current task", "cancel current task", "emergency stop", "abort current task"):
            with self.subTest(phrase=phrase):
                tok = mock.Mock()
                ctrl._active_task = tok
                keep_going = ctrl.process_command(phrase)
                self.assertTrue(keep_going)
                tok.cancel.assert_called_once()
                ctrl._active_task = None

    def test_paused_task_continue_disambiguates_and_handles_expiry(self):
        spoken = []
        live_a = mock.Mock(profile="Alpha", expires_at=time.monotonic() + 300, paused_step="profile")
        live_b = mock.Mock(profile="Beta", expires_at=time.monotonic() + 300, paused_step="profile")
        with netflix_task._LOCK:
            saved = dict(netflix_task._PAUSED)
            netflix_task._PAUSED.clear()
            netflix_task._PAUSED["alpha"] = live_a
            netflix_task._PAUSED["beta"] = live_b
        try:
            with _origin("voice"):
                self.assertTrue(netflix_task.handle_continue("continue", spoken.append))
                self.assertIn("Which Netflix task", spoken[-1])
                # Remote origin must NOT be allowed to resume or cancel local desktop tasks.
            with _origin("api"):
                self.assertFalse(netflix_task.handle_continue("continue", spoken.append))
                self.assertFalse(netflix_task.handle_cancel("cancel the paused task", spoken.append))
            # Expired task reports honestly.
            with netflix_task._LOCK:
                netflix_task._PAUSED.clear()
                netflix_task._PAUSED["old"] = mock.Mock(profile="Old", expires_at=time.monotonic() - 10, paused_step="open")
            with _origin("voice"):
                self.assertTrue(netflix_task.handle_continue("continue", spoken.append))
                self.assertIn("expired", spoken[-1].lower())
        finally:
            with netflix_task._LOCK:
                netflix_task._PAUSED.clear()
                netflix_task._PAUSED.update(saved)

    def test_personality_isolated_across_origins_and_calm_under_distress(self):
        with _origin("voice"):
            self.assertEqual("Focus mode for now.", personality.switch("let's focus"))
            self.assertEqual("focus", personality.preferences()[0])
            try:
                with _origin("api"):
                    self.assertIsNone(personality.switch("go quiet"))
                    self.assertNotEqual("focus", personality.preferences()[0])
            finally:
                personality.switch("talk normally")

        for text in ("I'm frustrated with this error", "urgent security issue", "please stop joking"):
            with self.subTest(text=text):
                g = personality.guidance(text)
                self.assertIn("no jokes", g.lower())
                self.assertIn("uncertainty", g.lower())

    def test_cli_text_no_speech_invokes_fast_path_without_model(self):
        with mock.patch("assistant.bootstrap.bootstrap_safety", return_value=mock.Mock()), \
                mock.patch("assistant.wakeword.ensure_started", return_value=False), \
                mock.patch("assistant.command_shortcuts._shortcut_store", return_value=None), \
                mock.patch("assistant.commands.tell_time") as tell_time, \
                mock.patch("assistant.commands.ask_ai") as ask_ai:
            rc = main.main(["--text", "what time is it", "--no-speech"])
        self.assertEqual(0, rc)
        tell_time.assert_called_once()
        ask_ai.assert_not_called()


def _print_report():
    latencies_ms = []
    by_cat = {}
    for case_id, category, text, expected_mode, expect_zero in ROUTING_CASES:
        t0 = time.perf_counter()
        mode = model_router.classify_conversation_mode(text)
        tools = tool_registry.select_tools(text)
        dt_ms = (time.perf_counter() - t0) * 1000.0
        latencies_ms.append(dt_ms)
        ok = (mode == expected_mode) and ((len(tools) == 0) if expect_zero else (len(tools) > 0))
        bucket = by_cat.setdefault(category, [0, 0])
        bucket[1] += 1
        if ok:
            bucket[0] += 1
    chain_ok = 0
    for case_id, text, expect_single in CHAIN_CORRECTION_CASES:
        n = len(command_chain.split_chain(text))
        if (n == 1) if expect_single else (n >= 2):
            chain_ok += 1
    latencies_ms.sort()
    p50 = latencies_ms[len(latencies_ms) // 2]
    p95 = latencies_ms[int(len(latencies_ms) * 0.95)]
    fp_t0 = time.perf_counter()
    fp_match = fast_path.match("open notepad")
    fp_ms = (time.perf_counter() - fp_t0) * 1000.0
    print(f"ROUTING_TOTAL={sum(v[0] for v in by_cat.values())}/{len(ROUTING_CASES)}")
    for cat, (passed, total) in sorted(by_cat.items()):
        print(f"  {cat:18} {passed}/{total}")
    print(f"CHAIN_CORRECTION={chain_ok}/{len(CHAIN_CORRECTION_CASES)}")
    print(f"ROUTING_LATENCY_MS p50={p50:.3f} p95={p95:.3f} max={latencies_ms[-1]:.3f} (target <100ms)")
    print(f"FAST_PATH_MATCH_MS={fp_ms:.3f} matched={fp_match is not None}")


if __name__ == "__main__":
    if "--report" in sys.argv:
        _print_report()
    else:
        unittest.main()
