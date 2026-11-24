"""Tests for the point-and-ask region selector (`gui/region_select.py`).

The selector is a real Toplevel, so these tests need a display. They drive it
with plain event objects instead of a mouse, which exercises the same press /
drag / release path the user does.
"""

import importlib.util
import unittest
from types import SimpleNamespace

HAS_TKINTER = importlib.util.find_spec("tkinter") is not None

if HAS_TKINTER:
    import tkinter as tk

    from gui.region_select import RegionSelector


def _event(x, y):
    return SimpleNamespace(x=x, y=y, x_root=x, y_root=y)


@unittest.skipUnless(HAS_TKINTER, "tkinter is not installed on this machine")
class RegionSelectorTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"no display for Tk: {error}")
        self.root.withdraw()
        self.done = []
        self.cancelled = []

    def tearDown(self):
        try:
            self.root.destroy()
        except Exception:
            pass

    def _selector(self):
        selector = RegionSelector(
            self.root,
            on_done=lambda bbox: self.done.append(bbox),
            on_cancel=lambda: self.cancelled.append(True),
        )
        # Keep the test's full-screen sheet off the user's display; the drag
        # logic under test does not need it to be mapped.
        selector.window.withdraw()
        return selector

    def test_dragging_a_box_reports_it_and_removes_the_sheet(self):
        selector = self._selector()
        selector._press(_event(100, 100))
        selector._drag(_event(260, 210))

        destroyed_before_callback = []

        def on_done(bbox):
            self.done.append(bbox)
            destroyed_before_callback.append(selector.window is None)

        selector.on_done = on_done
        selector._release(_event(300, 220))

        self.assertEqual(self.done, [(100, 100, 300, 220)])
        self.assertEqual(destroyed_before_callback, [True])

    def test_dragging_up_and_left_still_gives_an_ordered_box(self):
        selector = self._selector()
        selector._press(_event(400, 300))
        selector._release(_event(150, 120))
        self.assertEqual(self.done, [(150, 120, 400, 300)])

    def test_tiny_box_cancels_instead_of_reading_a_sliver(self):
        selector = self._selector()
        selector._press(_event(50, 50))
        selector._release(_event(53, 54))
        self.assertEqual(self.done, [])
        self.assertEqual(self.cancelled, [True])
        self.assertIsNone(selector.window)

    def test_cancel_runs_once_even_if_called_twice(self):
        selector = self._selector()
        selector.cancel()
        selector.cancel()
        self.assertEqual(self.cancelled, [True])

    def test_finishing_twice_reports_once(self):
        selector = self._selector()
        selector._finish((0, 0, 50, 50))
        selector._finish((0, 0, 60, 60))
        self.assertEqual(self.done, [(0, 0, 50, 50)])

    def test_release_without_press_does_nothing(self):
        selector = self._selector()
        selector._release(_event(200, 200))
        self.assertEqual(self.done, [])
        self.assertEqual(self.cancelled, [])
        self.assertIsNotNone(selector.window)

    def test_handler_error_does_not_escape(self):
        selector = self._selector()

        def explode(_bbox):
            raise RuntimeError("handler bug")

        selector.on_done = explode
        selector._finish((0, 0, 40, 40))   # must not raise
        self.assertIsNone(selector.window)


if __name__ == "__main__":
    unittest.main()
