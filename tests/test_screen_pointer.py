"""The orb's own motion: it glides there, points, and comes back home.

Separate from `tests/test_desktop_followthrough.py` because that file also
covers tray-close behaviour, whose code is not part of this change.
"""
import unittest
from types import SimpleNamespace
from unittest import mock


class ScreenPointerTests(unittest.TestCase):
    def test_point_on_screen_command_delivers_the_label(self):
        from assistant import guidance
        from assistant.events import EVENT_SCREEN_POINT

        with mock.patch.object(guidance, "get_global_event_bus") as get_bus:
            self.assertTrue(guidance.handle_point_request(
                "point on the screen where it says Send"))
            self.assertTrue(guidance.handle_point_request("cancel pointing"))

        self.assertEqual(get_bus.return_value.emit.call_args_list, [
            mock.call(EVENT_SCREEN_POINT, target="Send"),
            mock.call(EVENT_SCREEN_POINT, target=""),
        ])

    def test_orb_moves_through_an_intermediate_frame_and_returns(self):
        from gui import screen_pointing as pointing

        dashboard = mock.Mock()
        presence = SimpleNamespace(
            window=mock.Mock(), visible=True, _anchor_x=None,
            _reduced_motion=False, set_pointing=mock.Mock())
        presence.window.winfo_x.return_value = 30
        presence.window.winfo_y.return_value = 50
        pointer = pointing.ScreenPointer(dashboard, presence, mock.Mock())
        pointer.arrow = mock.Mock()
        bounds, point = (0, 0, 1024, 768), (700, 300)
        destination = pointing._orb_destination(point, bounds)
        epoch = 10.0

        with mock.patch.object(pointing, "_foreground_handle", return_value=99), \
             mock.patch.object(pointing, "_virtual_bounds", return_value=bounds), \
             mock.patch.object(pointing.time, "monotonic", side_effect=lambda: epoch):
            pointer._show("Send", point, 99, pointer._generation)
            start_geometry = presence.window.geometry.call_args
            epoch += pointing.GLIDE_SECONDS / 2
            dashboard.after.call_args.args[1]()
            middle_geometry = presence.window.geometry.call_args
            pointer.arrow.show_arrow.assert_not_called()
            epoch += pointing.GLIDE_SECONDS
            dashboard.after.call_args.args[1]()
            self.assertEqual(presence.window.geometry.call_args, mock.call(
                f"{pointing.ORB_SIZE}x{pointing.HEIGHT}+{destination[0]}+{destination[1]}"))
            self.assertNotEqual(middle_geometry, start_geometry)
            self.assertNotEqual(middle_geometry, presence.window.geometry.call_args)
            self.assertEqual(pointer.arrow.show_arrow.call_args.args[1], point)
            hold, leave = dashboard.after.call_args.args
            # The arrow now waits for a click or key; the timer is the
            # backstop for walking away, not the normal way it ends.
            self.assertTrue(pointer._holding)
            self.assertEqual(hold, pointing._backstop_ms())
            leave()
            epoch += pointing.GLIDE_SECONDS * 2
            dashboard.after.call_args.args[1]()

        pointer.arrow.hide.assert_called()
        self.assertEqual(presence.window.geometry.call_args, start_geometry)
        presence.set_pointing.assert_called_with(False)

    def test_a_click_on_the_dashboard_clears_the_arrow(self):
        from gui import screen_pointing as pointing

        dashboard = mock.Mock()
        presence = SimpleNamespace(
            window=mock.Mock(), visible=True, _anchor_x=None,
            _reduced_motion=False, set_pointing=mock.Mock())
        pointer = pointing.ScreenPointer(dashboard, presence, mock.Mock())
        pointer.arrow = mock.Mock()
        pointer._holding = True
        # A point in progress has a home to return the orb to.
        pointer._home = (30, 50)

        pointer._on_user_input()

        self.assertFalse(pointer._holding)
        pointer.arrow.hide.assert_called_once()
        presence.set_pointing.assert_called_with(False)


if __name__ == "__main__":
    unittest.main()
