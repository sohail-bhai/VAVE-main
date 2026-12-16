"""Regressions for closing the dashboard and desktop follow-ups.

The orb's own motion and the /point command live in tests/test_screen_pointer.py.
"""
import unittest
from types import SimpleNamespace
from unittest import mock


class DesktopFollowthroughTests(unittest.TestCase):
    def setUp(self):
        from assistant import call_context
        # Phase 2D: netflix/local-origin checks need an explicit local
        # principal; ambient origin is missing (deny-safe) by default.
        self._origin_token = call_context.set_origin("voice")

    def tearDown(self):
        from assistant import call_context
        call_context.reset_origin(self._origin_token)

    def test_close_hides_overlays_and_delayed_reply_cannot_show_the_orb(self):
        from gui import app
        from gui.overlay import PresenceOverlay

        with mock.patch("gui.overlay.get_setting", return_value=False):
            presence = PresenceOverlay(mock.Mock())
        presence.window = mock.Mock()
        presence._visible = True
        presence.show = mock.Mock()
        dashboard = SimpleNamespace(
            tray=object(), listening_active=False, presence=presence,
            withdraw=mock.Mock(), _screen_pointer=mock.Mock(),
            _hide_guidance=mock.Mock(), _selector=mock.Mock())
        dashboard._dismiss_desktop_overlays = (
            lambda: app.VaveDashboardApp._dismiss_desktop_overlays(dashboard))

        with mock.patch.object(app, "get_setting", return_value=True), \
             mock.patch.object(app, "store"), \
             mock.patch.object(app.a11y, "_hide_tooltip") as hide_tooltip:
            app.VaveDashboardApp._on_close(dashboard)
            presence.set_message("Reply finished after the window closed.", seconds=2)

        self.assertTrue(dashboard._closed_to_tray)
        self.assertTrue(dashboard._restore_presence)
        self.assertFalse(presence.visible)
        dashboard.withdraw.assert_called_once()
        dashboard._screen_pointer.cancel.assert_called_once()
        dashboard._hide_guidance.assert_called_once()
        dashboard._selector.cancel.assert_called_once()
        presence.window.withdraw.assert_called_once()
        presence.show.assert_not_called()
        hide_tooltip.assert_called_once()

    def test_playback_returns_to_current_work_state(self):
        from assistant.controller import AssistantController, AssistantState

        with mock.patch("assistant.controller.set_speech_enabled"), \
             mock.patch("assistant.latency.record_speak"):
            controller = AssistantController(configure_speech_hooks=False, start_wakeword=False)
            controller.set_state(AssistantState.PROCESSING)
            controller._on_speech_started("Opening Netflix.")
            self.assertEqual(controller.state, AssistantState.SPEAKING)
            controller._on_speech_finished("Opening Netflix.")
            self.assertEqual(controller.state, AssistantState.PROCESSING)
            controller._on_speech_started("I selected your profile.")
            controller.set_state(AssistantState.IDLE)
            self.assertEqual(controller.state, AssistantState.SPEAKING)
            controller._on_speech_finished("I selected your profile.")
            self.assertEqual(controller.state, AssistantState.IDLE)

    def test_my_netflix_profile_uses_the_saved_name_in_the_netflix_window(self):
        from assistant import commands_desktop
        from tests.test_netflix_playback import NetflixFixture

        with NetflixFixture() as fixture, mock.patch.object(commands_desktop, "_speak") as speak:
            self.assertTrue(commands_desktop.handle_netflix_profile_command(
                "open netflix and open my profile"))

        self.assertEqual(fixture.actions, [("profiles", "Sohail")])
        self.assertEqual(fixture.state, "home")
        speak.assert_called_once_with("I opened the 'Sohail' profile in Netflix.")
