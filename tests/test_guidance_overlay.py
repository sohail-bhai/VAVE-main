"""The walkthrough ring must not outlive the step that drew it.

It used to have no lifetime: a step whose end event never arrived left a
top-most colour-key window on the desktop (usually pinned to the screen's
left edge, because that is where an out-of-window point clamps to), and that
kind of window does not appear in a screenshot.
"""
import unittest
from types import SimpleNamespace
from unittest import mock


class GuidanceHoldTests(unittest.TestCase):
    def test_the_ring_has_a_bounded_lifetime(self):
        from gui import app

        with mock.patch("assistant.config.get_setting", return_value=4000):
            self.assertEqual(app._guidance_hold_ms(), 4000)
        with mock.patch("assistant.config.get_setting", return_value=10):
            self.assertEqual(app._guidance_hold_ms(), 3000)
        with mock.patch("assistant.config.get_setting", return_value=10 ** 9):
            self.assertEqual(app._guidance_hold_ms(), 60000)
        with mock.patch("assistant.config.get_setting", return_value="soon"):
            self.assertEqual(app._guidance_hold_ms(), app.GUIDANCE_HOLD_MS)

    def test_drawing_a_ring_starts_its_timer(self):
        from gui import app

        hide = mock.Mock()
        dashboard = SimpleNamespace(_guide_halo=mock.Mock(), _guide_job=None,
                                    _hide_guidance=hide,
                                    after=mock.Mock(return_value="job"))
        with mock.patch.object(app, "_guidance_hold_ms", return_value=4000):
            app.VaveDashboardApp._hold_guidance(dashboard)

        dashboard.after.assert_called_once_with(4000, hide)
        dashboard._guide_halo.hide.assert_not_called()

    def test_hiding_the_ring_cancels_its_timer(self):
        from gui import app

        dashboard = SimpleNamespace(_guide_generation=0, _guide_job="job",
                                    _guide_halo=mock.Mock(),
                                    after_cancel=mock.Mock())

        app.VaveDashboardApp._hide_guidance(dashboard)

        dashboard.after_cancel.assert_called_once_with("job")
        dashboard._guide_halo.hide.assert_called_once()
        self.assertIsNone(dashboard._guide_job)

    def test_hiding_a_ring_that_was_never_drawn_is_safe(self):
        from gui import app

        app.VaveDashboardApp._hide_guidance(SimpleNamespace())


if __name__ == "__main__":
    unittest.main()
