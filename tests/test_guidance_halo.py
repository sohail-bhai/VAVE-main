"""Placement tests for the walkthrough halo (`gui/guidance_halo.py`).

No window is created: `_place_ring` is the pure calculation that decides where
the ring sits inside the virtual desktop.
"""

import importlib.util
import unittest

HAS_TKINTER = importlib.util.find_spec("tkinter") is not None

if HAS_TKINTER:
    from gui import guidance_halo


@unittest.skipUnless(HAS_TKINTER, "tkinter is not installed on this machine")
class PlaceRingTests(unittest.TestCase):
    def test_ring_is_centred_on_the_point(self):
        left, top = guidance_halo._place_ring(
            (960, 540), (0, 0, 1920, 1080))
        self.assertEqual((left, top),
                         (960 - guidance_halo.WIDTH / 2,
                          540 - guidance_halo.HEIGHT / 2))

    def test_ring_follows_a_point_on_a_monitor_to_the_right(self):
        left, _top = guidance_halo._place_ring(
            (2880, 500), (1920, 0, 1920, 1080))
        self.assertEqual(left, 960 - guidance_halo.WIDTH / 2)

    def test_ring_follows_a_monitor_left_of_the_primary(self):
        left, _top = guidance_halo._place_ring(
            (-960, 500), (-1920, 0, 3840, 1080))
        self.assertEqual(left, 960 - guidance_halo.WIDTH / 2)

    def test_ring_is_kept_inside_the_virtual_desktop(self):
        left, top = guidance_halo._place_ring((5, 5), (0, 0, 1920, 1080))
        self.assertEqual((left, top),
                         (guidance_halo.PAD_X, guidance_halo.PAD_Y))

    def test_ring_is_kept_inside_a_second_monitors_edge(self):
        left, _top = guidance_halo._place_ring(
            (1915, 500), (1920, 0, 1920, 1080))
        self.assertEqual(left, guidance_halo.PAD_X)


if __name__ == "__main__":
    unittest.main()
