"""Wake-word engine must cost nothing while it is off.

Its model load pulls in openwakeword and scikit-learn (~1.5s of CPU). The
dashboard starts with hands-free off, so that work has to wait until the user
turns it on.
"""

import time
import unittest
from unittest import mock

from assistant import wakeword
from tests.support import VaveTestCase


class EngineStartPolicyTests(unittest.TestCase):
    def setUp(self):
        wakeword.pause_wakeword()
        wakeword._wakeword_thread = None
        wakeword._wakeword_callback = None

    def tearDown(self):
        wakeword.pause_wakeword()
        wakeword._wakeword_thread = None
        wakeword._wakeword_callback = None

    def test_ensure_started_needs_a_callback(self):
        self.assertFalse(wakeword.ensure_started())
        self.assertFalse(wakeword.is_running())

    def test_a_registered_callback_can_start_it_later(self):
        wakeword.set_callback(lambda: None)
        with mock.patch.object(wakeword, "_wakeword_worker",
                               side_effect=lambda: time.sleep(0.5)):
            self.assertTrue(wakeword.ensure_started())
            self.assertTrue(wakeword.is_running())

    def test_starting_twice_keeps_one_thread(self):
        with mock.patch.object(wakeword, "_wakeword_worker",
                               side_effect=lambda: time.sleep(0.5)):
            wakeword.start_wakeword_engine(lambda: None)
            first = wakeword._wakeword_thread
            wakeword.start_wakeword_engine(lambda: None)
            self.assertIs(first, wakeword._wakeword_thread)


class ControllerPolicyTests(VaveTestCase):
    """Isolated data dir: a real controller would otherwise open the real
    control database in its auto-resume thread."""
    def _controller(self, enabled, background_services=True, **options):
        from assistant.controller import AssistantController

        def setting(key, default=None):
            if key == "wake_word_enabled":
                return enabled
            return default

        with mock.patch("assistant.controller.get_setting", side_effect=setting), \
                mock.patch("assistant.config.get_setting", side_effect=setting), \
                mock.patch("assistant.wakeword.ensure_started") as ensure, \
                mock.patch("assistant.wakeword.pause_wakeword") as pause, \
                mock.patch("assistant.interrupter.setup_interrupter"), \
                mock.patch("assistant.telegram_sync.start_telegram_sync"):
            AssistantController(configure_speech_hooks=False,
                                start_background_services=background_services,
                                **options)
        return ensure, pause

    def test_disabled_hands_free_does_not_start_the_engine(self):
        ensure, pause = self._controller(enabled=False)
        ensure.assert_not_called()
        pause.assert_called_once()

    def test_enabled_hands_free_starts_the_engine(self):
        ensure, _pause = self._controller(enabled=True)
        ensure.assert_called_once()

    def test_dashboard_background_services_leave_hands_free_off(self):
        ensure, pause = self._controller(enabled=True, start_wakeword=False)
        ensure.assert_not_called()
        pause.assert_not_called()

    def test_a_short_lived_run_never_starts_the_engine(self):
        """`--text`, `--approve` and the smoke test pass background_services=False.

        Starting the worker there would take the microphone from the instance
        that owns it, and there is no listening loop to hand a detection to.
        """
        ensure, pause = self._controller(enabled=True, background_services=False)
        ensure.assert_not_called()
        pause.assert_not_called()


if __name__ == "__main__":
    unittest.main()
