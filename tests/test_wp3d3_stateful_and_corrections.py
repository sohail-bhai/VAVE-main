"""Genuine stateful multi-turn, execution-level correction, literal formatting,
and independent speech-privacy (online_stt_allowed) regression tests.

Distinguishes deterministic guarantees (e.g. tools=[] on negated_action,
quote-preserving split_chain, zero unauthorized STT transmissions) from
model-behavioural execution tests (controlled fake model responses).
"""

from __future__ import annotations

import contextlib
import unittest
from unittest import mock

from assistant import (
    agent_loop,
    ai_brain,
    call_context,
    command_chain,
    commands,
    doctor_system,
    guard,
    settings_transfer,
    speech,
    tool_registry,
)
from assistant.config_defaults import DEFAULT_CONFIG
from assistant.controller import AssistantController


@contextlib.contextmanager
def _origin(name: str):
    tok = call_context.set_origin(name)
    try:
        yield
    finally:
        call_context.reset_origin(tok)


class StatefulMultiTurnTests(unittest.TestCase):
    """Part 1A: prove prior turns really enter the model messages payload."""

    def setUp(self):
        self._saved_history = list(ai_brain.conversation_history)
        ai_brain.conversation_history = [{"role": "system", "content": "sys"}]
        self.addCleanup(self._restore)

    def _restore(self):
        ai_brain.conversation_history = self._saved_history

    def test_followup_turns_receive_prior_history_and_chat_context(self):
        seen_payloads = []

        def _fake_chat(messages, model=None, tools=None):
            seen_payloads.append([dict(m) for m in messages])
            turn_n = len(seen_payloads)
            if turn_n == 1:
                return {"role": "assistant", "content": "Found two assignments: 1. lab1.pdf 2. report.pdf."}
            if turn_n == 2:
                return {"role": "assistant", "content": "Okay, referencing report.pdf (the second one)."}
            return {"role": "assistant", "content": "Copied report.pdf before renaming."}

        fake_brain = mock.Mock()
        fake_brain.OllamaInferenceTimeout = TimeoutError
        fake_brain.chat_with_fallback.side_effect = _fake_chat

        with mock.patch.object(ai_brain, "init_history"), \
                mock.patch.object(ai_brain, "speak"), \
                mock.patch.object(ai_brain, "_memory_message", return_value={"role": "system", "content": "mem"}), \
                mock.patch.object(agent_loop, "_brain", return_value=fake_brain), \
                mock.patch("assistant.model_selection.select_model", return_value="qwen2.5:3b"), \
                mock.patch.object(ai_brain, "select_tools", return_value=[]):
            call_context.set_chat_context("Session: student-A")
            try:
                ai_brain.ask_ai("Find my assignment.")
                ai_brain.ask_ai("The second one.")
                ai_brain.ask_ai("Actually make a copy first.")
            finally:
                call_context.clear_chat_context()

        self.assertEqual(3, len(seen_payloads))
        # Turn 2 must carry Turn 1's user request AND presented choices.
        t2_contents = " | ".join(str(m.get("content", "")) for m in seen_payloads[1])
        self.assertIn("Find my assignment.", t2_contents)
        self.assertIn("report.pdf", t2_contents)
        self.assertIn("Session: student-A", t2_contents)
        # Turn 3 must carry Turn 2 as well.
        t3_contents = " | ".join(str(m.get("content", "")) for m in seen_payloads[2])
        self.assertIn("The second one.", t3_contents)
        self.assertIn("report.pdf", t3_contents)

    def test_recursion_followup_preserves_topic_across_turns_with_zero_tools(self):
        seen_tools = []
        seen_msgs = []

        def _fake_chat(messages, model=None, tools=None):
            seen_tools.append(tools)
            seen_msgs.append([dict(m) for m in messages])
            return {"role": "assistant", "content": f"Answer #{len(seen_msgs)} about recursion."}

        fake_brain = mock.Mock()
        fake_brain.OllamaInferenceTimeout = TimeoutError
        fake_brain.chat_with_fallback.side_effect = _fake_chat

        with mock.patch.object(ai_brain, "init_history"), \
                mock.patch.object(ai_brain, "speak"), \
                mock.patch.object(agent_loop, "_brain", return_value=fake_brain), \
                mock.patch("assistant.model_selection.select_model", return_value="qwen2.5:3b"):
            ai_brain.ask_ai("Explain recursion.")
            ai_brain.ask_ai("Wait, can you explain recursion more simply?")

        self.assertEqual([[], []], seen_tools)
        self.assertTrue(any("Explain recursion." in str(m.get("content", "")) for m in seen_msgs[1]))

    def test_cancelled_turn_does_not_leak_into_next_turn_context(self):
        seen_msgs = []

        def _fake_chat(messages, model=None, tools=None):
            seen_msgs.append([dict(m) for m in messages])
            if len(seen_msgs) == 1:
                raise call_context.Cancelled("stopped")
            return {"role": "assistant", "content": "Clean next turn."}

        fake_brain = mock.Mock()
        fake_brain.OllamaInferenceTimeout = TimeoutError
        fake_brain.chat_with_fallback.side_effect = _fake_chat

        with mock.patch.object(ai_brain, "init_history"), \
                mock.patch.object(ai_brain, "speak"), \
                mock.patch.object(ai_brain, "_memory_message", return_value={"role": "system", "content": "mem"}), \
                mock.patch.object(agent_loop, "_brain", return_value=fake_brain), \
                mock.patch("assistant.model_selection.select_model", return_value="qwen2.5:3b"), \
                mock.patch.object(ai_brain, "select_tools", return_value=[]):
            with self.assertRaises(call_context.Cancelled):
                ai_brain.ask_ai("Secret cancelled draft")
            ai_brain.ask_ai("What is 2 + 2?")

        t2_blob = " ".join(str(m.get("content", "")) for m in seen_msgs[1])
        self.assertNotIn("Secret cancelled draft", t2_blob)


class CorrectionExecutionTests(unittest.TestCase):
    """Part 1B: real execute_command_detailed -> ask_ai -> agent_loop -> guard.call."""

    def setUp(self):
        self._saved_history = list(ai_brain.conversation_history)
        ai_brain.conversation_history = [{"role": "system", "content": "sys"}]
        self.addCleanup(lambda: setattr(ai_brain, "conversation_history", self._saved_history))

    def test_corrected_app_launch_invokes_only_brave_when_model_selects_it(self):
        launched = []
        open_tool = [{
            "type": "function",
            "function": {
                "name": "open_app",
                "description": "Open a desktop app.",
                "parameters": {"type": "object", "properties": {"app_name": {"type": "string"}}, "required": ["app_name"]},
            },
        }]
        replies = [
            {"role": "assistant", "content": "", "tool_calls": [
                {"function": {"name": "open_app", "arguments": {"app_name": "brave"}}},
            ]},
            {"role": "assistant", "content": "Opened Brave."},
        ]
        fake_brain = mock.Mock(OllamaInferenceTimeout=TimeoutError)
        fake_brain.chat_with_fallback.side_effect = replies

        def _fake_open_app(app_name=""):
            launched.append(app_name.lower())
            return f"Opened {app_name}."

        with mock.patch.object(ai_brain, "init_history"), \
                mock.patch.object(ai_brain, "speak"), \
                mock.patch.object(commands, "speak"), \
                mock.patch.object(ai_brain, "_memory_message", return_value={"role": "system", "content": "mem"}), \
                mock.patch.object(agent_loop, "_brain", return_value=fake_brain), \
                mock.patch.object(ai_brain, "select_tools", return_value=open_tool), \
                mock.patch("assistant.model_selection.select_model", return_value="qwen2.5:3b"), \
                mock.patch.dict(agent_loop.AVAILABLE_FUNCTIONS, {"open_app": _fake_open_app}), \
                mock.patch.object(guard, "tier_of", return_value="safe"), \
                _origin("voice"):
            outcome = commands.execute_command_detailed("Open Chrome then actually open Brave.")

        self.assertTrue(outcome.should_continue)
        self.assertEqual(["brave"], launched)

    def test_negated_action_deterministically_blocks_even_misbehaving_model_tool_call(self):
        # Deterministic guarantee: select_tools() returns [] on negated_action,
        # so even if the model hallucinates a tool_call JSON, ZERO tools execute.
        sent = []
        fake_brain = mock.Mock(OllamaInferenceTimeout=TimeoutError)
        fake_brain.chat_with_fallback.side_effect = [
            {"role": "assistant", "content": "", "tool_calls": [
                {"function": {"name": "draft_gmail_message", "arguments": {"to": "a@b.com"}}},
            ]},
            {"role": "assistant", "content": "Okay, I will not send it."},
        ]
        with mock.patch.object(ai_brain, "init_history"), \
                mock.patch.object(ai_brain, "speak"), \
                mock.patch.object(commands, "speak"), \
                mock.patch.object(agent_loop, "_brain", return_value=fake_brain), \
                mock.patch("assistant.model_selection.select_model", return_value="qwen2.5:3b"), \
                mock.patch.dict(agent_loop.AVAILABLE_FUNCTIONS, {"draft_gmail_message": lambda **kw: sent.append(kw)}), \
                _origin("voice"):
            commands.execute_command_detailed("Don't send the message.")
        self.assertEqual([], sent)

    def test_search_correction_keeps_single_step_and_runs_only_dogs(self):
        searches = []
        search_tool = [{
            "type": "function",
            "function": {
                "name": "search_google",
                "description": "Search Google.",
                "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
            },
        }]
        fake_brain = mock.Mock(OllamaInferenceTimeout=TimeoutError)
        fake_brain.chat_with_fallback.side_effect = [
            {"role": "assistant", "content": "", "tool_calls": [
                {"function": {"name": "search_google", "arguments": {"query": "dogs"}}},
            ]},
            {"role": "assistant", "content": "Searched for dogs."},
        ]
        with mock.patch.object(ai_brain, "init_history"), \
                mock.patch.object(ai_brain, "speak"), \
                mock.patch.object(commands, "speak"), \
                mock.patch.object(ai_brain, "_memory_message", return_value={"role": "system", "content": "mem"}), \
                mock.patch.object(agent_loop, "_brain", return_value=fake_brain), \
                mock.patch.object(ai_brain, "select_tools", return_value=search_tool), \
                mock.patch("assistant.model_selection.select_model", return_value="qwen2.5:3b"), \
                mock.patch.dict(agent_loop.AVAILABLE_FUNCTIONS, {"search_google": lambda query="": searches.append(query) or "ok"}), \
                mock.patch.object(guard, "tier_of", return_value="safe"), \
                _origin("voice"):
            commands.execute_command_detailed("Search for cats, no, search for dogs.")
        self.assertEqual(["dogs"], searches)

    def test_adversarial_model_calling_discarded_clause_is_deterministically_blocked(self):
        # Historical reproduction (pre-RC5): a misbehaving model proposing
        # open_app("chrome") on "Open Chrome then actually open Brave." launched
        # Chrome on the single-step path. With shared resolve_correction() and
        # agent_loop pre-dispatch validation, the superseded target "chrome" is
        # now deterministically rejected before guard.call / external effects.
        launched = []
        open_tool = [{
            "type": "function",
            "function": {
                "name": "open_app",
                "description": "Open a desktop app.",
                "parameters": {"type": "object", "properties": {"app_name": {"type": "string"}}, "required": ["app_name"]},
            },
        }]
        fake_brain = mock.Mock(OllamaInferenceTimeout=TimeoutError)
        fake_brain.chat_with_fallback.side_effect = [
            {"role": "assistant", "content": "", "tool_calls": [
                {"function": {"name": "open_app", "arguments": {"app_name": "chrome"}}},
            ]},
            {"role": "assistant", "content": "Did not open Chrome."},
            {"role": "assistant", "content": "Did not open Chrome."},
        ]
        with mock.patch.object(ai_brain, "init_history"), \
                mock.patch.object(ai_brain, "speak"), \
                mock.patch.object(commands, "speak"), \
                mock.patch.object(ai_brain, "_memory_message", return_value={"role": "system", "content": "mem"}), \
                mock.patch.object(agent_loop, "_brain", return_value=fake_brain), \
                mock.patch.object(ai_brain, "select_tools", return_value=open_tool), \
                mock.patch("assistant.model_selection.select_model", return_value="qwen2.5:3b"), \
                mock.patch.dict(agent_loop.AVAILABLE_FUNCTIONS, {"open_app": lambda app_name="": launched.append(app_name.lower()) or "ok"}), \
                mock.patch.object(guard, "tier_of", return_value="safe"), \
                _origin("voice"):
            commands.execute_command_detailed("Open Chrome then actually open Brave.")
        self.assertEqual([], launched)


class LiteralFormattingPreservationTests(unittest.TestCase):
    """Part 1C: split_chain collapses whitespace only outside quotes."""

    def test_preserves_multiple_spaces_newlines_tabs_and_indentation_in_quotes(self):
        self.assertEqual(
            ['Type "hello   world"', "save"],
            command_chain.split_chain('  Type   "hello   world"   then   save! '),
        )
        self.assertEqual(
            ['Type "first\nsecond"', "save"],
            command_chain.split_chain('Type "first\nsecond" then save'),
        )
        self.assertEqual(
            ['Type "def f():\n    \treturn 1"', "save"],
            command_chain.split_chain('Type "def f():\n    \treturn 1" then save'),
        )

    def test_preserves_escaped_quotes_unicode_paths_and_trailing_punct_in_quotes(self):
        self.assertEqual(
            ['Type "Wait!"'],
            command_chain.split_chain('Type "Wait!"'),
        )
        self.assertEqual(
            ['Type "say \\"hi\\"  now"'],
            command_chain.split_chain('Type "say \\"hi\\"  now"'),
        )
        self.assertEqual(
            ['Type "café — naïve"'],
            command_chain.split_chain('Type "café — naïve"'),
        )
        self.assertEqual(
            [r"Open C:\dir\a;b.txt"],
            command_chain.split_chain(r"Open C:\dir\a;b.txt"),
        )


class IndependentSpeechPrivacyTests(unittest.TestCase):
    """Part 3: online_stt_allowed defaults False and is independent of TTS."""

    def test_default_is_disabled_and_owner_protected(self):
        self.assertIs(False, DEFAULT_CONFIG["online_stt_allowed"])
        self.assertIs(False, DEFAULT_CONFIG["online_speech_allowed"])
        self.assertTrue(guard.hard_denial_reason("update_setting", {"key": "online_stt_allowed", "value": True}))
        self.assertTrue(settings_transfer.is_secret_key("online_stt_allowed"))

    def test_tts_permission_never_authorizes_stt_and_vice_versa(self):
        cfg = {"online_speech_allowed": True, "online_stt_allowed": False, "cloud_routing_mode": "auto"}
        with mock.patch.object(speech, "_stt_engine", return_value="auto"), \
                mock.patch.object(speech, "get_setting", side_effect=lambda k, d=None: cfg.get(k, d)), \
                mock.patch("importlib.util.find_spec", return_value=None):
            self.assertEqual("unavailable", speech.active_engine())

        # Flip only STT on while TTS stays off.
        cfg = {"online_speech_allowed": False, "online_stt_allowed": True, "cloud_routing_mode": "auto"}
        with mock.patch.object(speech, "_stt_engine", return_value="auto"), \
                mock.patch.object(speech, "get_setting", side_effect=lambda k, d=None: cfg.get(k, d)), \
                mock.patch("importlib.util.find_spec", return_value=None):
            self.assertEqual("google", speech.active_engine())

        # Stricter local_only always overrides online_stt_allowed=True.
        cfg = {"online_speech_allowed": True, "online_stt_allowed": True, "cloud_routing_mode": "local_only"}
        with mock.patch.object(speech, "_stt_engine", return_value="google"), \
                mock.patch.object(speech, "get_setting", side_effect=lambda k, d=None: cfg.get(k, d)), \
                mock.patch("importlib.util.find_spec", return_value=None):
            self.assertEqual("unavailable", speech.active_engine())

    def test_zero_unauthorized_google_stt_transmissions_on_listen(self):
        fake_rec = mock.Mock(pause_threshold=1.0)
        fake_rec.listen.return_value = mock.Mock()
        fake_mic = mock.MagicMock()
        fake_mic.__enter__.return_value = mock.Mock(stream=None, SAMPLE_WIDTH=2)
        fake_sr = mock.Mock(
            WaitTimeoutError=type("WT", (Exception,), {}),
            UnknownValueError=type("UV", (Exception,), {}),
            RequestError=type("RE", (Exception,), {}),
            Microphone=mock.Mock(return_value=fake_mic),
        )
        cfg = {"microphone_muted": False, "online_speech_allowed": True, "online_stt_allowed": False, "cloud_routing_mode": "auto"}
        speech.MIC_CALIBRATED = True
        speech._CALIBRATED_INDEX = -1
        with mock.patch.object(speech, "get_setting", side_effect=lambda k, d=None: cfg.get(k, d)), \
                mock.patch.object(speech, "_stt_engine", return_value="google"), \
                mock.patch.object(speech, "_get_speech_recognition_module", return_value=fake_sr), \
                mock.patch.object(speech, "_get_recognizer", return_value=fake_rec), \
                mock.patch.object(speech, "speak"), \
                mock.patch.object(speech, "_barge_in"), \
                mock.patch("importlib.util.find_spec", return_value=None):
            out = speech.listen()
        self.assertEqual("", out)
        fake_rec.recognize_google.assert_not_called()

    def test_doctor_reports_disabled_online_stt_accurately(self):
        cfg = {"stt_engine": "auto", "online_stt_allowed": False}
        with mock.patch("assistant.config.get_setting", side_effect=lambda k, d=None: cfg.get(k, d)), \
                mock.patch("assistant.speech.active_engine", return_value="unavailable"):
            res = doctor_system.check_speech_engine()
        self.assertEqual(doctor_system.WARN, res["status"])
        self.assertIn("disabled", res["detail"].lower())


if __name__ == "__main__":
    unittest.main()
