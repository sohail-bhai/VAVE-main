"""Unit tests for the Living 3D Knot Presence Orb (gui/overlay.py) and audio reactivity."""

import importlib.util
import inspect
import struct
import unittest
from unittest import mock

from assistant import events, speech, wakeword
from assistant.controller import AssistantController
from gui.overlay import (
    EXPANDED_WIDTH,
    HOVER_WIDTH,
    ORB_SIZE,
    QUICK_ASK_WIDTH,
    PresenceOverlay,
    _find_frames_dir,
)

HAS_TKINTER = importlib.util.find_spec("tkinter") is not None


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
        self.last_coords = {}

    def itemconfigure(self, item_id, **kwargs):
        self.items.setdefault(item_id, {}).update(kwargs)

    def coords(self, item_id, *args):
        self.last_coords[item_id] = args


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
    def _make_orb(self, x=1824, y=928, on_submit=None, reduced_motion=False,
                  on_mic_trigger=None, on_toggle_focus=None,
                  on_interrupt=None, on_open=None):
        with mock.patch("gui.overlay.get_setting", return_value=reduced_motion):
            orb = PresenceOverlay(_FakeMaster(), on_submit=on_submit,
                                  on_mic_trigger=on_mic_trigger,
                                  on_toggle_focus=on_toggle_focus,
                                  on_interrupt=on_interrupt,
                                  on_open=on_open)
        orb.window = _FakeWindow(x=x, y=y)
        orb.canvas = _FakeCanvas()
        orb._lens_id = "lens"
        orb._bubble_id = "bubble"
        orb._title_id = "title"
        orb._subtitle_id = "sub"
        orb._rim_id = "rim"
        orb._fx_inner_id = "fx_inner"
        orb._fx_arc_a_id = "fx_arc_a"
        orb._fx_arc_b_id = "fx_arc_b"
        orb._fx_badge_id = "fx_badge"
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

    def test_clicking_without_dragging_toggles_quick_ask_and_does_not_save_position(self):
        submitted = []
        orb = self._make_orb(x=500, y=500, on_submit=submitted.append)
        press = mock.Mock(x_root=510, y_root=510)
        release = mock.Mock(x_root=510, y_root=510)

        with mock.patch("gui.overlay.update_setting") as save_setting:
            orb._drag_start(press)
            orb._drag_end(release)

        save_setting.assert_not_called()
        self.assertTrue(orb._quick_ask_open)
        self.assertEqual(QUICK_ASK_WIDTH, orb.window.w)

        orb._submit_quick_ask("what time is it")
        self.assertEqual(["what time is it"], submitted)
        self.assertFalse(orb._quick_ask_open)
        self.assertEqual(ORB_SIZE, orb.window.w)

    def test_stopped_and_reduced_motion_freeze_knot_animation(self):
        for mode in ("stopped", "reduced"):
            with self.subTest(mode=mode):
                orb = self._make_orb(reduced_motion=(mode == "reduced"))
                if mode == "stopped":
                    orb.set_state("stopped")
                else:
                    orb.set_state("listening")
                orb._frame_idx = 12
                orb._frame_cursor = 12.0
                phase_before = orb._phase
                with mock.patch.object(orb, "_schedule_tick"):
                    orb._tick()
                    idx_after_first = orb._frame_idx
                    orb._tick()
                self.assertEqual(phase_before, orb._phase)
                self.assertEqual(0, idx_after_first)
                self.assertEqual(0, orb._frame_idx)

    def test_reduced_motion_persistence(self):
        orb = self._make_orb()
        with mock.patch("gui.overlay.update_setting") as save_setting:
            orb.set_reduced_motion(True, persist=True)
        save_setting.assert_called_once_with("presence_reduced_motion", True)
        self.assertTrue(orb._reduced_motion)

    def test_frames_dir_has_no_hardcoded_personal_drive_paths(self):
        src = inspect.getsource(_find_frames_dir)
        self.assertNotIn("F drive Backup", src)
        self.assertNotIn("F:\\sohail", src)

    def test_dragging_does_save_new_position_and_does_not_open_quick_ask(self):
        orb = self._make_orb(x=500, y=500)
        press = mock.Mock(x_root=510, y_root=510)
        move = mock.Mock(x_root=540, y_root=560)
        release = mock.Mock(x_root=540, y_root=560)

        with mock.patch("gui.overlay.update_setting") as save_setting:
            orb._drag_start(press)
            orb._drag_move(move)
            orb._drag_end(release)

        save_setting.assert_called_once_with("presence_position", [530, 550])
        self.assertFalse(orb._quick_ask_open)

    def test_hover_status_chip_expands_and_collapses_cleanly(self):
        orb = self._make_orb(x=500, y=500)
        orb._on_enter()
        self.assertEqual(HOVER_WIDTH, orb.window.w)
        self.assertIn("Click to ask", orb.canvas.items["sub"]["text"])
        orb._on_leave()
        self.assertEqual(ORB_SIZE, orb.window.w)

    def test_snap_to_corner_moves_and_persists_all_four_corners(self):
        orb = self._make_orb(x=500, y=500)
        expected = {
            "tl": [28, 28],
            "tr": [1920 - ORB_SIZE - 28, 28],
            "bl": [28, 1080 - 68 - 84],
            "br": [1920 - ORB_SIZE - 28, 1080 - 68 - 84],
        }
        for corner, pos in expected.items():
            with mock.patch("gui.overlay.update_setting") as save_setting:
                result = orb.snap_to_corner(corner)
            self.assertEqual(pos, result)
            save_setting.assert_called_once_with("presence_position", pos)

    def test_audio_level_clamps_and_accelerates_listening_frames(self):
        orb_quiet = self._make_orb()
        orb_loud = self._make_orb()
        orb_quiet.set_state("listening")
        orb_loud.set_state("listening")
        orb_quiet.set_audio_level(-0.5)
        orb_loud.set_audio_level(2.5)
        self.assertEqual(0.0, orb_quiet._target_audio_level)
        self.assertEqual(1.0, orb_loud._target_audio_level)

        with mock.patch.object(orb_quiet, "_schedule_tick"), \
                mock.patch.object(orb_loud, "_schedule_tick"):
            for _ in range(5):
                orb_quiet._tick()
                orb_loud._tick()
        self.assertGreater(orb_loud._frame_cursor, orb_quiet._frame_cursor)
        self.assertEqual(2, orb_loud.canvas.items["rim"]["width"])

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

    def test_speech_pcm_rms_and_controller_audio_level_throttling(self):
        silence = struct.pack("<8h", *([0] * 8))
        tone = struct.pack("<8h", *([12000, -12000] * 4))
        self.assertEqual(0.0, speech.compute_pcm_rms(silence))
        self.assertGreater(speech.compute_pcm_rms(tone), 0.8)

        bus = events.EventBus()
        with mock.patch.object(wakeword, "ensure_started"), \
                mock.patch.object(wakeword, "pause_wakeword"):
            ctrl = AssistantController(event_bus=bus, configure_speech_hooks=False)

        ctrl._on_audio_level(0.7)
        ctrl._on_audio_level(0.8)  # throttled inside 45ms window
        ctrl._on_audio_level(0.0)  # silence resets bypass throttle
        drained = [e for e in bus.drain() if e.event_type == events.EVENT_AUDIO_LEVEL]
        self.assertEqual([0.7, 0.0], [e.payload["level"] for e in drained])

    def test_idle_keeps_orb_and_effects_completely_stationary(self):
        orb = self._make_orb()
        orb.set_state("idle")
        orb._frame_idx = 5
        orb._frame_cursor = 5.0
        orb._phase = 1.25
        with mock.patch.object(orb, "_schedule_tick"):
            for _ in range(5):
                orb._tick()
        self.assertEqual(0, orb._frame_idx)
        self.assertEqual(0.0, orb._frame_cursor)
        self.assertEqual(0.0, orb._phase)
        self.assertEqual("hidden", orb.canvas.items["fx_inner"]["state"])
        self.assertEqual("hidden", orb.canvas.items["fx_arc_a"]["state"])
        self.assertEqual("hidden", orb.canvas.items["fx_arc_b"]["state"])
        self.assertEqual(1, orb.canvas.items["rim"]["width"])

    def test_each_active_state_drives_distinct_visual_fx(self):
        with mock.patch.object(PresenceOverlay, "_schedule_tick"):
            orb_listen = self._make_orb()
            orb_listen.set_state("listening")
            orb_listen.set_audio_level(0.75)
            for _ in range(4):
                orb_listen._tick()
            self.assertEqual("normal", orb_listen.canvas.items["fx_inner"]["state"])
            self.assertEqual("hidden", orb_listen.canvas.items["fx_arc_a"]["state"])

            orb_think = self._make_orb()
            orb_think.set_state("processing")
            orb_think._tick()
            start_a1 = orb_think.canvas.items["fx_arc_a"]["start"]
            start_b1 = orb_think.canvas.items["fx_arc_b"]["start"]
            orb_think._tick()
            start_a2 = orb_think.canvas.items["fx_arc_a"]["start"]
            start_b2 = orb_think.canvas.items["fx_arc_b"]["start"]
            self.assertEqual("normal", orb_think.canvas.items["fx_arc_a"]["state"])
            self.assertEqual("normal", orb_think.canvas.items["fx_arc_b"]["state"])
            self.assertEqual("hidden", orb_think.canvas.items["fx_inner"]["state"])
            self.assertNotEqual(start_a1, start_a2)
            self.assertNotEqual(start_b1, start_b2)
            self.assertGreater(abs(orb_think.canvas.items["fx_arc_a"]["extent"]), 80)

            orb_speak_quiet = self._make_orb()
            orb_speak_loud = self._make_orb()
            orb_speak_quiet.set_state("speaking")
            orb_speak_loud.set_state("speaking")
            orb_speak_quiet.set_audio_level(0.05)
            orb_speak_loud.set_audio_level(0.95)
            for _ in range(3):
                orb_speak_quiet._tick()
                orb_speak_loud._tick()
            self.assertEqual("normal", orb_speak_loud.canvas.items["fx_arc_a"]["state"])
            self.assertEqual("normal", orb_speak_loud.canvas.items["fx_arc_b"]["state"])
            self.assertGreater(
                orb_speak_loud.canvas.items["fx_arc_a"]["extent"],
                orb_speak_quiet.canvas.items["fx_arc_a"]["extent"],
            )

            orb_err = self._make_orb()
            orb_err.set_state("error")
            orb_err._frame_idx = 4
            for _ in range(3):
                orb_err._tick()
            self.assertEqual(0, orb_err._frame_idx)
            self.assertEqual("normal", orb_err.canvas.items["fx_inner"]["state"])
            self.assertEqual("#E2705F", orb_err.canvas.items["fx_inner"]["outline"])

    def test_transition_from_speaking_to_idle_resets_caption_audio_and_animation(self):
        orb = self._make_orb()
        with mock.patch.object(orb, "_schedule_tick"):
            orb.set_state("speaking")
            orb.set_audio_level(0.85)
            orb._tick()
            self.assertEqual("Speaking", orb.canvas.items["title"]["text"])
            self.assertGreater(orb._frame_cursor, 0.0)

            orb.set_state("idle")
            # Caption, audio, and vector FX clear immediately on return to idle.
            self.assertEqual("ALINA", orb.canvas.items["title"]["text"])
            self.assertEqual("Standing by", orb.canvas.items["sub"]["text"])
            self.assertEqual(0.0, orb._audio_level)
            self.assertEqual(0.0, orb._target_audio_level)
            self.assertEqual("hidden", orb.canvas.items["fx_arc_a"]["state"])
            self.assertEqual("hidden", orb.canvas.items["fx_inner"]["state"])
            self.assertTrue(orb._settling)

            for _ in range(7):
                orb._tick()
        self.assertFalse(orb._settling)
        self.assertEqual(0, orb._frame_idx)
        self.assertEqual(0.0, orb._frame_cursor)
        self.assertEqual("idle_0", orb.canvas.items["logo"]["image"])

    def test_click_while_speaking_calls_on_interrupt_instead_of_quick_ask(self):
        interrupted = []
        orb = self._make_orb(x=500, y=500, on_interrupt=lambda: interrupted.append(True))
        orb.set_state("speaking")
        orb._on_enter()
        self.assertEqual("Click orb to stop", orb.canvas.items["sub"]["text"])

        press = mock.Mock(x_root=510, y_root=510)
        release = mock.Mock(x_root=510, y_root=510)
        with mock.patch("gui.overlay.update_setting"):
            orb._drag_start(press)
            orb._drag_end(release)

        self.assertEqual([True], interrupted)
        self.assertFalse(orb._quick_ask_open)
        self.assertNotEqual(QUICK_ASK_WIDTH, orb.window.w)

    def test_right_edge_expansion_anchors_orb_on_right_and_flips_pill_left(self):
        orb = self._make_orb(x=1824, y=928)
        with mock.patch("gui.overlay.update_setting"):
            orb.set_message("Done saving notes", seconds=3.0)

        self.assertEqual(EXPANDED_WIDTH, orb.window.w)
        self.assertEqual(1824 + ORB_SIZE - EXPANDED_WIDTH, orb.window.x)
        logo_cx, _logo_cy = orb.canvas.last_coords["logo"]
        self.assertEqual(EXPANDED_WIDTH - ORB_SIZE / 2, logo_cx)
        title_x, _title_y = orb.canvas.last_coords["title"]
        self.assertLess(title_x, EXPANDED_WIDTH - ORB_SIZE)

        orb._message = ""
        orb._message_until = 0.0
        orb._update_expansion()
        self.assertEqual(ORB_SIZE, orb.window.w)
        self.assertEqual(1824, orb.window.x)
        collapsed_cx, _ = orb.canvas.last_coords["logo"]
        self.assertEqual(ORB_SIZE / 2, collapsed_cx)

    def test_attention_badge_alerts_in_idle_and_clears_when_resolved(self):
        orb = self._make_orb()
        orb.set_state("idle")
        orb.set_attention(True, "Approve run_shell")
        self.assertEqual("normal", orb.canvas.items["fx_badge"]["state"])
        self.assertEqual("Attention", orb.canvas.items["title"]["text"])
        self.assertIn("Approve run_shell", orb.canvas.items["sub"]["text"])
        self.assertEqual(2, orb.canvas.items["rim"]["width"])

        with mock.patch.object(orb, "_schedule_tick"):
            orb._tick()
        self.assertEqual(0, orb._frame_idx)

        orb.set_attention(False)
        self.assertEqual("hidden", orb.canvas.items["fx_badge"]["state"])
        self.assertEqual("ALINA", orb.canvas.items["title"]["text"])
        self.assertEqual("Standing by", orb.canvas.items["sub"]["text"])
        self.assertEqual(1, orb.canvas.items["rim"]["width"])

    def test_tool_category_sub_animations_in_processing_state(self):
        with mock.patch.object(PresenceOverlay, "_schedule_tick"):
            orb_web = self._make_orb()
            orb_web.set_state("processing")
            orb_web.set_activity_detail("open_url")
            orb_web._tick()
            self.assertEqual("Browsing", orb_web.canvas.items["sub"]["text"])
            web_color = orb_web.canvas.items["fx_arc_a"]["outline"]

            orb_code = self._make_orb()
            orb_code.set_state("processing")
            orb_code.set_activity_detail("run_terminal")
            orb_code._tick()
            self.assertEqual("Running code", orb_code.canvas.items["sub"]["text"])
            code_color = orb_code.canvas.items["fx_arc_a"]["outline"]

            self.assertNotEqual(web_color, code_color)

    def test_micro_drag_under_threshold_counts_as_click_not_drag(self):
        orb = self._make_orb(x=500, y=500)
        press = mock.Mock(x_root=510, y_root=510)
        jitter = mock.Mock(x_root=512, y_root=511)
        release = mock.Mock(x_root=512, y_root=511)

        with mock.patch("gui.overlay.update_setting") as save_setting:
            orb._drag_start(press)
            orb._drag_move(jitter)
            orb._drag_end(release)

        save_setting.assert_not_called()
        self.assertEqual(500, orb.window.x)
        self.assertTrue(orb._quick_ask_open)

    def test_click_on_pending_attention_opens_dashboard_instead_of_quick_ask(self):
        opened = []
        orb = self._make_orb(x=500, y=500, on_open=lambda: opened.append(True))
        orb.set_state("idle")
        orb.set_attention(True, "Needs approval")

        press = mock.Mock(x_root=510, y_root=510)
        release = mock.Mock(x_root=510, y_root=510)
        orb._drag_start(press)
        orb._drag_end(release)

        self.assertEqual([True], opened)
        self.assertFalse(orb._quick_ask_open)

    def test_focus_mode_shows_calm_focus_cue_while_idle(self):
        orb = self._make_orb(x=500, y=500)
        orb.set_state("idle")
        orb.set_focus_mode(True)
        self.assertEqual("ALINA", orb.canvas.items["title"]["text"])
        self.assertEqual("Focus mode", orb.canvas.items["sub"]["text"])
        self.assertEqual(2, orb.canvas.items["rim"]["width"])
        with mock.patch.object(orb, "_schedule_tick"):
            orb._tick()
        self.assertEqual(0, orb._frame_idx)

        orb.set_focus_mode(False)
        self.assertEqual("Standing by", orb.canvas.items["sub"]["text"])
        self.assertEqual(1, orb.canvas.items["rim"]["width"])

    def test_quick_ask_history_cycles_with_up_and_down(self):
        class _FakeEntry:
            def __init__(self):
                self.text = ""
                self.fg = None

            def delete(self, _a, _b=None):
                self.text = ""

            def insert(self, _idx, value):
                self.text = value

            def get(self):
                return self.text

            def configure(self, **kwargs):
                if "fg" in kwargs:
                    self.fg = kwargs["fg"]

            def icursor(self, _pos):
                pass

            def focus_set(self):
                pass

        orb = self._make_orb(x=500, y=500)
        orb._ask_entry = _FakeEntry()
        orb._submit_quick_ask("open notepad")
        orb._submit_quick_ask("what time is it")

        with mock.patch("gui.overlay.update_setting"):
            orb.open_quick_ask()
        self.assertEqual("break", orb._on_entry_history(-1))
        self.assertEqual("what time is it", orb._ask_entry.get())
        self.assertFalse(orb._placeholder_active)

        orb._on_entry_history(-1)
        self.assertEqual("open notepad", orb._ask_entry.get())

        orb._on_entry_history(1)
        self.assertEqual("what time is it", orb._ask_entry.get())

        orb._on_entry_history(1)
        self.assertTrue(orb._placeholder_active)

    def test_click_interrupt_flashes_stopped_toast_and_dismiss_clears(self):
        interrupted = []
        orb = self._make_orb(x=500, y=500, on_interrupt=lambda: interrupted.append(True))
        orb.set_state("speaking")

        press = mock.Mock(x_root=510, y_root=510)
        release = mock.Mock(x_root=510, y_root=510)
        orb._drag_start(press)
        orb._drag_end(release)

        self.assertEqual([True], interrupted)
        self.assertTrue(orb._has_active_message())
        self.assertEqual("Stopped", orb.canvas.items["sub"]["text"])

        orb.dismiss_message()
        self.assertFalse(orb._has_active_message())
        self.assertEqual(ORB_SIZE, orb.window.w)

    def test_secondary_monitor_virtual_bounds_keeps_pill_on_second_screen(self):
        class _DualMonitorMaster(_FakeMaster):
            def winfo_vrootx(self):
                return 0

            def winfo_vrooty(self):
                return 0

            def winfo_vrootwidth(self):
                return 3840

            def winfo_vrootheight(self):
                return 1080

        orb_right = self._make_orb(x=3744, y=928)
        orb_right.master = _DualMonitorMaster()
        orb_right.set_message("Second monitor right")
        self.assertEqual(3744 + ORB_SIZE - EXPANDED_WIDTH, orb_right.window.x)
        self.assertGreater(orb_right.window.x, 1920)

        orb_left = self._make_orb(x=1948, y=928)
        orb_left.master = _DualMonitorMaster()
        orb_left.set_message("Second monitor left")
        self.assertEqual(1948, orb_left.window.x)


class PillControlsTests(unittest.TestCase):
    """The Quick-Ask pill can be answered by voice, quieted, or moved."""

    def _orb(self, **kwargs):
        return OverlayOrbBehaviorTests()._make_orb(**kwargs)

    def test_the_pill_buttons_call_their_callbacks(self):
        mic, focus = [], []
        orb = self._orb(on_mic_trigger=lambda: mic.append(True),
                        on_toggle_focus=lambda: focus.append(True))

        orb._on_pill_action("mic")
        orb._on_pill_action("focus")

        self.assertEqual([True], mic)
        self.assertEqual([True], focus)
        with mock.patch.object(orb, "_show_corner_menu") as corner:
            orb._on_pill_action("snap")
            corner.assert_called_once()

    def test_a_pill_button_with_no_callback_does_nothing(self):
        orb = self._orb()
        orb._on_pill_action("mic")
        orb._on_pill_action("focus")
        # And a key nobody handles reaches nothing at all, even with
        # callbacks wired: "does nothing" is the assertion, not just
        # "did not crash".
        mic = mock.MagicMock()
        focus = mock.MagicMock()
        orb.on_mic_trigger = mic
        orb.on_toggle_focus = focus
        with mock.patch.object(orb, "_show_corner_menu") as corner:
            orb._on_pill_action("nonsense")
        mic.assert_not_called()
        focus.assert_not_called()
        corner.assert_not_called()

    def test_the_pill_buttons_appear_with_the_quick_ask(self):
        orb = self._orb()
        orb._pill_button_ids = ["mic", "focus", "snap"]

        with mock.patch("gui.overlay.update_setting"):
            orb.open_quick_ask()
        self.assertEqual(["normal"] * 3,
                         [orb.canvas.items[key].get("state")
                          for key in orb._pill_button_ids])

        orb.close_quick_ask()
        self.assertEqual(["hidden"] * 3,
                         [orb.canvas.items[key].get("state")
                          for key in orb._pill_button_ids])

    def test_hover_leave_does_not_collapse_when_moving_onto_pill_button(self):
        orb = self._orb()
        pill_button = object()
        orb._pill_buttons = [pill_button]
        orb._hovered = True
        orb.window.winfo_containing = lambda _x, _y: pill_button
        event = mock.Mock(x_root=10, y_root=10)

        orb._on_leave(event)

        self.assertTrue(orb._hovered)

    def test_mic_and_focus_pill_actions_close_quick_ask(self):
        mic, focus = [], []
        orb = self._orb(on_mic_trigger=lambda: mic.append(True),
                        on_toggle_focus=lambda: focus.append(True))

        with mock.patch("gui.overlay.update_setting"):
            orb.open_quick_ask()
            self.assertTrue(orb._quick_ask_open)
            orb._on_pill_action("mic")
            self.assertFalse(orb._quick_ask_open)
            self.assertEqual([True], mic)

            orb.open_quick_ask()
            self.assertTrue(orb._quick_ask_open)
            orb._on_pill_action("focus")
            self.assertFalse(orb._quick_ask_open)
            self.assertEqual([True], focus)

class TrayMenuTests(unittest.TestCase):
    """The tray carries the same controls, for when the orb is out of sight."""

    def _start(self, **callbacks):
        import inspect
        import sys
        import types
        from gui import tray

        class FakeMenu:
            SEPARATOR = "separator"

            def __init__(self, *items):
                self.items = list(items)

        class FakeMenuItem:
            def __init__(self, text, action=None, default=False):
                if inspect.isfunction(action) and action.__code__.co_argcount > 2:
                    raise ValueError(action)
                self.text = text
                self.action = action
                self.default = default

        class FakeIcon:
            last = None

            def __init__(self, name, image, tooltip, menu):
                self.menu = menu
                FakeIcon.last = self

            def run(self):
                pass

            def stop(self):
                pass

        fake = types.SimpleNamespace(Menu=FakeMenu, MenuItem=FakeMenuItem,
                                     Icon=FakeIcon)
        with mock.patch.dict(sys.modules, {"pystray": fake}), \
                mock.patch("gui.tray._load_image", return_value=None):
            icon = tray.start_tray(
                on_show=lambda: None,
                on_toggle_presence=lambda: None,
                on_quit=lambda: None,
                **callbacks)
        self.assertIsNotNone(icon)
        return FakeIcon.last.menu

    def test_the_tray_offers_mic_corners_and_focus_when_the_app_can(self):
        calls = []
        menu = self._start(
            on_mic_trigger=lambda: calls.append("mic"),
            on_snap_corner=lambda corner: calls.append(corner),
            on_toggle_focus=lambda: calls.append("focus"))

        labels = [item if isinstance(item, str) else getattr(item, "text", "")
                  for item in menu.items]
        self.assertIn("Talk to ALINA (mic)", labels)
        self.assertIn("Snap to Corner", labels)
        self.assertIn("Focus Mode (25 min)", labels)

        snap = next(item for item in menu.items
                    if getattr(item, "text", "") == "Snap to Corner")
        self.assertEqual(["Top Left", "Top Right", "Bottom Left",
                          "Bottom Right"],
                         [item.text for item in snap.action.items])

        next(item for item in menu.items
             if getattr(item, "text", "") == "Talk to ALINA (mic)").action()
        next(item for item in menu.items
             if getattr(item, "text", "") == "Focus Mode (25 min)").action()
        for item in snap.action.items:
            item.action()
        self.assertEqual(["mic", "focus", "tl", "tr", "bl", "br"], calls)

    def test_an_app_with_no_callbacks_keeps_the_old_menu(self):
        menu = self._start()
        labels = [item if isinstance(item, str) else getattr(item, "text", "")
                  for item in menu.items]
        self.assertEqual(["Open ALINA", "Show or hide the pill", "separator",
                          "Quit ALINA"], labels)

    @unittest.skipUnless(importlib.util.find_spec("pystray") is not None,
                         "pystray not installed")
    def test_real_pystray_menu_accepts_snap_corner_callbacks(self):
        from gui import tray

        calls = []
        with mock.patch("gui.tray._load_image", return_value=mock.MagicMock()), \
                mock.patch("pystray.Icon", return_value=mock.MagicMock()):
            icon = tray.start_tray(
                on_show=lambda: None,
                on_toggle_presence=lambda: None,
                on_quit=lambda: None,
                on_snap_corner=calls.append,
            )
        self.assertIsNotNone(icon)


if __name__ == "__main__":
    unittest.main()
