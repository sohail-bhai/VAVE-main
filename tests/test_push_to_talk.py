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
        with mock.patch("gui.app.threading.Thread") as thread:
            instance._on_push_to_talk()
        thread.assert_called_once()
        self.assertEqual(True, thread.call_args.kwargs["daemon"])
        thread.call_args.kwargs["target"]()  # the worker calls run_once
        instance.controller.run_once.assert_called_once_with()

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
