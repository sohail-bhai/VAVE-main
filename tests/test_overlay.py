"""Unit tests for the Living 3D Knot Presence Orb (gui/overlay.py)."""

import time
import unittest
from unittest import mock

from gui.overlay import EXPANDED_WIDTH, ORB_SIZE, PresenceOverlay, _find_frames_dir


class _FakeWindow:
    def __init__(self, x=1824, y=928):
        self.x = x
        self.y = y
        self.w = ORB_SIZE
        self.h = 68

    def winfo_x(self):
        return self.x

    def winfo_y(self):
        return self.y

    def geometry(self, spec):
        if "+" in spec and "x" not in spec:
            _, x, y = spec.split("+")
            self.x, self.y = int(x), int(y)
            return
        size, x, y = spec.split("+")
        w, h = size.split("x")
        self.w, self.h = int(w), int(h)
        self.x, self.y = int(x), int(y)

    def deiconify(self):
        pass

    def withdraw(self):
        pass

    def attributes(self, *args, **kwargs):
        pass

    def lift(self):
        pass

    def destroy(self):
        pass


class _FakeCanvas:
    def __init__(self):
        self.items = {}

    def itemconfigure(self, item_id, **kwargs):
        self.items.setdefault(item_id, {}).update(kwargs)

    def coords(self, *args):
        pass


class _FakeMaster:
    def winfo_screenwidth(self):
        return 1920

    def winfo_screenheight(self):
        return 1080

    def after(self, ms, cb):
        return "job-1"

    def after_cancel(self, job):
        pass


class OverlayOrbBehaviorTests(unittest.TestCase):
    def _make_orb(self, x=1824, y=928):
        orb = PresenceOverlay(_FakeMaster())
        orb.window = _FakeWindow(x=x, y=y)
        orb.canvas = _FakeCanvas()
        orb._bubble_id = "bubble"
        orb._title_id = "title"
        orb._subtitle_id = "sub"
        orb._rim_id = "rim"
        orb._logo_id = "logo"
        orb._visible = True
        orb._frames = {
            "idle": [f"idle_{i}" for i in range(36)],
            "thinking": [f"think_{i}" for i in range(36)],
            "listening": [f"listen_{i}" for i in range(36)],
            "speaking": [f"speak_{i}" for i in range(36)],
        }
        return orb

    def test_expanding_near_right_edge_restores_original_x_on_collapse(self):
        orb = self._make_orb(x=1824, y=928)
        with mock.patch("gui.overlay.update_setting"):
            orb.set_message("Hello world", seconds=2.0)

        self.assertLess(orb.window.x, 1824)
        self.assertEqual(EXPANDED_WIDTH, orb.window.w)

        orb._message = ""
        orb._message_until = 0.0
        orb._update_expansion()

        self.assertEqual(ORB_SIZE, orb.window.w)
        self.assertEqual(1824, orb.window.x)

    def test_clicking_without_dragging_does_not_persist_position(self):
        orb = self._make_orb(x=500, y=500)
        press = mock.Mock(x_root=510, y_root=510)
        release = mock.Mock(x_root=510, y_root=510)

        with mock.patch("gui.overlay.update_setting") as save_setting:
            orb._drag_start(press)
            orb._drag_end(release)

        save_setting.assert_not_called()

    def test_stopped_state_freezes_knot_animation(self):
        orb = self._make_orb()
        orb.set_state("stopped")
        idx_before = orb._frame_idx
        phase_before = orb._phase
        with mock.patch.object(orb, "_schedule_tick"):
            orb._tick()
            orb._tick()
        self.assertEqual(idx_before, orb._frame_idx)
        self.assertEqual(phase_before, orb._phase)

    def test_frames_dir_has_no_hardcoded_personal_drive_paths(self):
        import inspect
        src = inspect.getsource(_find_frames_dir)
        self.assertNotIn("F drive Backup", src)
        self.assertNotIn("F:\\sohail", src)

    def test_dragging_does_save_new_position(self):
        orb = self._make_orb(x=500, y=500)
        press = mock.Mock(x_root=510, y_root=510)
        move = mock.Mock(x_root=540, y_root=560)
        release = mock.Mock(x_root=540, y_root=560)

        with mock.patch("gui.overlay.update_setting") as save_setting:
            orb._drag_start(press)
            orb._drag_move(move)
            orb._drag_end(release)

        save_setting.assert_called_once_with("presence_position", [530, 550])

    def test_processing_state_advances_frames_faster_than_idle(self):
        orb_idle = self._make_orb()
        orb_proc = self._make_orb()
        orb_idle.set_state("idle")
        orb_proc.set_state("processing")
        with mock.patch.object(orb_idle, "_schedule_tick"), \
                mock.patch.object(orb_proc, "_schedule_tick"):
            for _ in range(10):
                orb_idle._tick()
                orb_proc._tick()
        self.assertGreater(orb_proc._frame_cursor, orb_idle._frame_cursor)


if __name__ == "__main__":
    unittest.main()
