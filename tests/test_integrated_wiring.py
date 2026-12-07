"""End-to-end integration tests for integrated feature tracks, splits, and wiring."""
from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock

from assistant import clipboard_history, commands, config, focus_mode
from assistant.control import capabilities
from assistant.tool_registry import AVAILABLE_FUNCTIONS, select_tools
from assistant.tool_schemas import LLM_TOOLS
from assistant.tool_tiers import SAFE_TOOLS


class IntegratedCommandRoutingTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self._env = mock.patch.dict(os.environ, {"VAVE_DATA_DIR": self._tmp.name})
        self._env.start()
        focus_mode.stop_focus()
        clipboard_history.clear_clipboard_history()

    def tearDown(self):
        clipboard_history.clear_clipboard_history()
        focus_mode.stop_focus()
        self._env.stop()
        self._tmp.cleanup()

    def test_focus_mode_voice_lifecycle(self):
        spoken = []
        with mock.patch("assistant.commands.speak", side_effect=spoken.append):
            self.assertTrue(commands.execute_command("turn on focus mode for 15 minutes"))
            self.assertTrue(focus_mode.is_focus_active())
            self.assertTrue(commands.execute_command("focus mode status"))
            self.assertTrue(commands.execute_command("turn off focus mode"))
            self.assertFalse(focus_mode.is_focus_active())
        self.assertTrue(any("15" in msg for msg in spoken))
        self.assertTrue(any("turned off" in msg.lower() for msg in spoken))

    def test_clipboard_history_voice_recall_and_clear(self):
        clipboard_history.record_clipboard_entry("Invoice #402 total $95")
        clipboard_history.record_clipboard_entry("OPENAI_API_KEY=sk-test-secret-1234567890abcdef")
        spoken = []
        with mock.patch("assistant.commands.speak", side_effect=spoken.append):
            self.assertTrue(commands.execute_command("show clipboard history"))
            self.assertTrue(commands.execute_command("recall clipboard invoice"))
            self.assertTrue(commands.execute_command("clear clipboard history"))
        joined = "\n".join(spoken)
        self.assertIn("Invoice #402", joined)
        self.assertNotIn("sk-test-secret", joined)
        self.assertEqual([], clipboard_history.list_clipboard_history())

    def test_daily_digest_vs_daily_brief_routing(self):
        spoken = []
        with mock.patch("assistant.commands.speak", side_effect=spoken.append), \
                mock.patch("assistant.daily_brief.build_digest", return_value="DIGEST_OK") as d_fn, \
                mock.patch("assistant.daily_brief.build_brief", return_value="BRIEF_OK") as b_fn:
            self.assertTrue(commands.execute_command("give me the daily digest"))
            self.assertTrue(commands.execute_command("daily brief"))
        d_fn.assert_called_once()
        b_fn.assert_called_once()
        self.assertEqual(["DIGEST_OK", "BRIEF_OK"], spoken)


class ConfigAndToolParityTests(unittest.TestCase):
    def test_new_default_config_keys_present_and_validated(self):
        for key in (
            "presence_reduced_motion",
            "ollama_idle_unload_minutes",
            "api_tls_enabled",
            "clipboard_history_enabled",
        ):
            self.assertIn(key, config.DEFAULT_CONFIG)
            self.assertNotIn(key, config.SECRET_KEYS)
        cleaned, problems = config.validate_config({"ollama_idle_unload_minutes": 99999})
        self.assertTrue(problems)
        self.assertLessEqual(cleaned["ollama_idle_unload_minutes"], 1440)

    def test_round2_tools_registered_across_all_registries(self):
        new_tools = (
            "start_focus_mode",
            "stop_focus_mode",
            "recall_clipboard_history",
            "daily_digest",
        )
        schema_names = {entry["function"]["name"] for entry in LLM_TOOLS}
        for name in new_tools:
            self.assertIn(name, AVAILABLE_FUNCTIONS)
            self.assertIn(name, schema_names)
            self.assertIn(name, SAFE_TOOLS)
            self.assertIn(name, capabilities.TOOL_CAPABILITIES)

    def test_semantic_aliases_surface_round2_tools_within_budget(self):
        for prompt, expected_tool in (
            ("turn on focus mode for 20 minutes", "start_focus_mode"),
            ("what is in my clipboard history", "recall_clipboard_history"),
            ("give me the daily digest", "daily_digest"),
        ):
            picked = select_tools(prompt)
            names = [t["function"]["name"] for t in picked]
            self.assertLessEqual(len(picked), 16)
            self.assertIn(expected_tool, names)


class SettingsMixinAndTeardownTests(unittest.TestCase):
    def test_settings_page_mixin_methods_toggle_settings(self):
        import gui.pages.settings_page as sp

        page = object.__new__(sp.SettingsPage)
        stored = {}

        def fake_get(k, d=None):
            return stored.get(k, d)

        def fake_update(k, v):
            stored[k] = v

        with mock.patch.object(sp, "get_setting", side_effect=fake_get), \
                mock.patch.object(sp, "update_setting", side_effect=fake_update), \
                mock.patch("gui.pages.settings_general.store"), \
                mock.patch("gui.pages.settings_security.store"):
            page._toggle_reduced_motion()
            self.assertTrue(stored["presence_reduced_motion"])
            page._save_idle_unload("15 min")
            self.assertEqual(15, stored["ollama_idle_unload_minutes"])
            page._toggle_api_tls()
            self.assertTrue(stored["api_tls_enabled"])

            with tempfile.TemporaryDirectory() as tmp:
                with mock.patch.dict(os.environ, {"VAVE_DATA_DIR": tmp}), \
                        mock.patch.object(page, "_render_content"):
                    page._toggle_focus_mode()
                    self.assertTrue(focus_mode.is_focus_active())
                    page._toggle_focus_mode()
                    self.assertFalse(focus_mode.is_focus_active())

    def test_controller_stop_shuts_down_watchers(self):
        from assistant.controller import AssistantController

        with mock.patch("assistant.controller.set_speech_enabled"), \
             mock.patch("assistant.wakeword.set_callback"):
            ctrl = AssistantController(configure_speech_hooks=False, speech_enabled=False)
        ctrl._running = True
        ctrl._background_services_started = True
        watcher = mock.Mock()
        ctrl._clipboard_watcher = watcher
        ctrl.set_state = mock.Mock()

        with mock.patch("assistant.wakeword.stop_wakeword_engine"), \
                mock.patch("assistant.telegram_sync.stop_telegram_sync"), \
                mock.patch("assistant.idle_unload.stop_idle_watcher") as stop_idle:
            ctrl.stop()

        stop_idle.assert_called_once()
        watcher.stop.assert_called_once()
        self.assertIsNone(ctrl._clipboard_watcher)


if __name__ == "__main__":
    unittest.main()
