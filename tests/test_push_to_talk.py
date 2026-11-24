"""Push-to-talk (B1): a global hotkey that starts one listen cycle."""
import unittest
from unittest import mock


class SetupTests(unittest.TestCase):
    def test_registers_combination_from_setting(self):
        from assistant import interrupter
        with mock.patch("assistant.config.get_setting",
                        return_value="ctrl+alt+space"), \
                mock.patch("assistant.interrupter.keyboard.add_hotkey") as hk:
            interrupter.setup_push_to_talk(lambda: None)
        hk.assert_called_once()
        self.assertEqual("ctrl+alt+space", hk.call_args[0][0])

    def test_combination_follows_config(self):
        from assistant import interrupter
        with mock.patch("assistant.config.get_setting",
                        return_value="ctrl+shift+p"), \
                mock.patch("assistant.interrupter.keyboard.add_hotkey") as hk:
            interrupter.setup_push_to_talk(lambda: None)
        self.assertEqual("ctrl+shift+p", hk.call_args[0][0])

    def test_registration_failure_is_honest_not_fatal(self):
        from assistant import interrupter
        with mock.patch("assistant.config.get_setting",
                        return_value="ctrl+alt+space"), \
                mock.patch("assistant.interrupter.keyboard.add_hotkey",
                           side_effect=Exception("no keyboard hook")):
            interrupter.setup_push_to_talk(lambda: None)  # must not raise

    def test_empty_setting_disables_registration(self):
        from assistant import interrupter
        with mock.patch("assistant.config.get_setting", return_value=""), \
                mock.patch("assistant.interrupter.keyboard.add_hotkey") as hk:
            interrupter.setup_push_to_talk(lambda: None)
        hk.assert_not_called()


class GuiWiringTests(unittest.TestCase):
    def test_press_runs_one_controller_cycle_in_a_worker(self):
        from gui import app as app_module
        instance = object.__new__(app_module.VaveDashboardApp)
        instance.controller = mock.Mock()
        instance._push_to_talk_running = False
        with mock.patch("gui.app.threading.Thread") as thread:
            instance._on_push_to_talk()
            thread.assert_called_once()
            self.assertEqual(True, thread.call_args.kwargs["daemon"])
            thread.call_args.kwargs["target"]()  # the worker calls run_once
        instance.controller.run_once.assert_called_once_with()

    def test_repeat_press_while_running_is_dropped(self):
        from gui import app as app_module
        instance = object.__new__(app_module.VaveDashboardApp)
        instance.controller = mock.Mock()
        instance._push_to_talk_running = True
        with mock.patch("gui.app.threading.Thread") as thread:
            instance._on_push_to_talk()
        thread.assert_not_called()
        instance.controller.run_once.assert_not_called()

    def test_register_is_skipped_when_setting_empty(self):
        from gui import app as app_module
        instance = object.__new__(app_module.VaveDashboardApp)
        with mock.patch("gui.app.get_setting", return_value=""), \
                mock.patch("assistant.interrupter.setup_push_to_talk") as setup:
            instance._register_push_to_talk()
        setup.assert_not_called()


class ConfigTests(unittest.TestCase):
    def test_default_hotkey_is_ctrl_alt_space(self):
        from assistant.config import DEFAULT_CONFIG
        self.assertEqual("ctrl+alt+space",
                         DEFAULT_CONFIG["push_to_talk_hotkey"])


if __name__ == "__main__":
    unittest.main()


class TransientRetryTests(unittest.TestCase):
    """A4: one connection blip does not become 'couldn't reach my brain'."""

    def _call(self, urlopen_side_effect, retries=1):
        import urllib.error
        from assistant import ai_brain
        with mock.patch("assistant.config.get_setting",
                        side_effect=lambda k, d=None:
                            retries if k == "llm_transient_retries" else d), \
                mock.patch("assistant.ai_brain.urllib.request.urlopen",
                           side_effect=urlopen_side_effect), \
                mock.patch("time.sleep") as sleeper:
            result = ai_brain.query_local_llm_chat(
                [{"role": "user", "content": "hi"}],
                model="qwen2.5:3b", tools=False)
        return result, sleeper

    def test_blip_is_retried_and_answered(self):
        import urllib.error
        calls = []

        class Resp:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return b'{"message": {"role":"assistant","content":"hi"}}'

        def flaky(req, timeout):
            calls.append(1)
            if len(calls) == 1:
                raise urllib.error.URLError("Connection reset by peer")
            return Resp()
        result, sleeper = self._call(flaky)
        self.assertEqual("hi", result["content"])
        self.assertEqual(2, len(calls))
        sleeper.assert_called_once_with(2.0)

    def test_dead_endpoint_gives_up_after_budget(self):
        import urllib.error
        calls = []
        def dead(req, timeout):
            calls.append(1)
            raise urllib.error.URLError("refused")
        result, _ = self._call(dead, retries=1)
        self.assertIsNone(result)
        self.assertEqual(2, len(calls))

    def test_http_error_is_never_retried(self):
        import urllib.error
        calls = []
        def http500(req, timeout):
            calls.append(1)
            raise urllib.error.HTTPError("url", 500, "boom", {}, None)
        with mock.patch("assistant.ai_brain._looks_like_a_load_failure",
                        return_value=False), \
                mock.patch("assistant.ai_brain._write_off_model"):
            result, _ = self._call(http500)
        self.assertIsNone(result)
        self.assertEqual(1, len(calls))
