"""The VAVE desktop presence orb (Nūs Desktop inspired).

A compact, borderless floating 3D talisman that stays visible when the dashboard
is hidden behind other windows or minimised to the tray. Unlike static cards,
the 3D liquid knot lives directly inside the orb and animates in true 3D space:
tumbling serenely at rest, accelerating with amber waves when listening,
spinning in dual-axis celestial orbit when thinking, and undulating with vocal
cadence when speaking.

When a message or answer arrives, a transient glass speech bubble unfolds
beside the orb, and softly dissolves back into the pure 68x68 talisman once
the message expires.
"""
from __future__ import annotations

import logging
import math
import sys
import time
import tkinter as tk
from pathlib import Path
from typing import Callable, Dict, List, Optional

from assistant.config import get_setting, update_setting
from gui import theme

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _find_frames_dir() -> Path:
    """Locate pre-rendered 3D knot frames across dev and packaged builds."""
    candidates = [PROJECT_ROOT / "assets" / "branding" / "knot_frames"]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "assets" / "branding" / "knot_frames")
    for cand in candidates:
        try:
            if cand.exists() and any(cand.iterdir()):
                return cand
        except OSError:
            pass
    return candidates[0]


FRAMES_DIR = _find_frames_dir()
MARK_PATH = PROJECT_ROOT / "assets" / "branding" / "vave_mark.png"

ORB_SIZE = 68
EXPANDED_WIDTH = 286
HEIGHT = 68
TEXT_X = ORB_SIZE + 10
TITLE_FONT = theme.font(11, "bold")
SUBTITLE_FONT = theme.font(9)

KEY_COLOUR = "#010204"
CARD_OUTER = "#3B2C21"
CARD_INNER = "#181310"
BUBBLE_BG = "#1C1611"
TITLE_COLOUR = "#FDF1E3"
SUBTITLE_COLOUR = "#C2AE9A"
MUTED_RING = "#8A6A49"

TICK_MS = 35  # ~28-30 FPS for fluid 3D kinetic motion

_STATE_LOOK = {
    "idle": ("VAVE", "Standing by", MUTED_RING, 1.0),
    "calibrating": ("VAVE", "Calibrating", "#FFD4A1", 1.5),
    "listening": ("Listening", "Go ahead", "#FFB454", 1.8),
    "recognizing": ("Listening", "Got it", "#FFB454", 2.0),
    "processing": ("Thinking", "Working on it", "#8CC8FF", 2.5),
    "speaking": ("Speaking", "", "#7BD9AE", 2.0),
    "error": ("Attention", "", "#E2705F", 2.0),
    "stopped": ("VAVE", "Stopped", MUTED_RING, 0.5),
}


def _round_rect(canvas: tk.Canvas, x1, y1, x2, y2, radius, **kwargs):
    """A rounded rectangle polygon for glass bubbles."""
    r = radius
    points = [
        x1 + r, y1, x2 - r, y1,
        x2, y1, x2, y1 + r,
        x2, y2 - r, x2, y2,
        x2 - r, y2, x1 + r, y2,
        x1, y2, x1, y2 - r,
        x1, y1 + r, x1, y1,
    ]
    return canvas.create_polygon(points, smooth=True, splinesteps=32, **kwargs)


def _shorten(text: str, limit: int = 50) -> str:
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "\u2026"


class PresenceOverlay:
    """The Living 3D Knot Presence Orb."""

    def __init__(self, master: tk.Misc,
                 on_open: Optional[Callable[[], None]] = None,
                 on_quit: Optional[Callable[[], None]] = None):
        self.master = master
        self.on_open = on_open
        self.on_quit = on_quit

        self.window: Optional[tk.Toplevel] = None
        self.canvas: Optional[tk.Canvas] = None

        # 3D Knot animation frames
        self._frames: Dict[str, List[tk.PhotoImage]] = {}
        self._frame_idx = 0
        self._frame_cursor = 0.0
        self._active_frame_state = ""
        self._fallback_logo = None

        # Canvas element IDs
        self._lens_id = None
        self._rim_id = None
        self._logo_id = None
        self._bubble_id = None
        self._title_id = None
        self._subtitle_id = None
        self._menu = None

        self._state = "idle"
        self._message = ""
        self._message_until = 0.0
        self._phase = 0.0
        self._visible = False
        self._hidden_by_user = False
        self._drag_offset = None
        self._drag_start_pos = None
        self._did_drag = False
        self._tick_job = None
        self._is_expanded = False
        self._anchor_x: Optional[int] = None

    # -- lifecycle ---------------------------------------------------------

    def start(self) -> bool:
        if not get_setting("presence_enabled", True):
            logger.info("[VAVE] Presence orb disabled in config.")
            return False
        try:
            self._load_frames()
            self._build()
        except Exception:
            logger.exception("Presence orb could not start")
            return False
        self._schedule_tick()
        return True

    def stop(self) -> None:
        if self._tick_job is not None:
            try:
                self.master.after_cancel(self._tick_job)
            except Exception:
                pass
            self._tick_job = None
        if self.window is not None:
            try:
                self.window.destroy()
            except Exception:
                pass
            self.window = None
        self._visible = False

    # -- frame loading -----------------------------------------------------

    def _load_frames(self) -> None:
        """Preload 3D knot frames for instant 0ms animation swapping."""
        try:
            from PIL import Image, ImageTk

            for st in ("idle", "listening", "thinking", "speaking"):
                self._frames[st] = []
                for i in range(36):
                    p = FRAMES_DIR / f"{st}_{i:02d}.png"
                    if p.exists():
                        with Image.open(p) as im:
                            im.load()
                            self._frames[st].append(ImageTk.PhotoImage(im))

            # Fallback static mark
            if MARK_PATH.exists():
                with Image.open(MARK_PATH) as src:
                    raw = src.convert("RGBA").resize((60, 60), Image.LANCZOS)
                    self._fallback_logo = ImageTk.PhotoImage(raw)
        except Exception:
            logger.debug("Could not preload 3D knot frames", exc_info=True)

    # -- public controls ---------------------------------------------------

    def set_state(self, state: str) -> None:
        state = (state or "idle").lower()
        if state not in _STATE_LOOK:
            state = "idle"
        if state == self._state:
            return
        self._state = state
        self._paint_static()

    def set_message(self, text: str, seconds: Optional[float] = None) -> None:
        """Show a message in a transient glass bubble beside the orb."""
        self._message = _shorten(text)
        hold = seconds if seconds is not None else float(
            get_setting("presence_hold_seconds", 6) or 6)
        self._message_until = time.monotonic() + max(2.0, hold)
        self._update_expansion()
        self._paint_static()
        if not self._visible and not self._hidden_by_user:
            self.show()

    def show(self) -> None:
        if self.window is None:
            return
        try:
            self.window.deiconify()
            self.window.attributes("-topmost", True)
            self.window.lift()
        except Exception:
            logger.debug("Presence orb could not be shown")
            return
        self._visible = True
        self._hidden_by_user = False

    def hide(self, by_user: bool = True) -> None:
        if self.window is None:
            return
        try:
            self.window.withdraw()
        except Exception:
            logger.debug("Presence orb could not be hidden")
        self._visible = False
        self._hidden_by_user = by_user

    def toggle(self) -> bool:
        if self._visible:
            self.hide()
        else:
            self.show()
        return self._visible

    @property
    def visible(self) -> bool:
        return self._visible

    # -- building ----------------------------------------------------------

    def _build(self) -> None:
        window = tk.Toplevel(self.master)
        window.withdraw()
        window.overrideredirect(True)
        window.attributes("-topmost", True)
        try:
            window.attributes("-transparentcolor", KEY_COLOUR)
        except tk.TclError:
            pass
        window.configure(bg=KEY_COLOUR)

        x, y = self._initial_position()
        window.geometry(f"{ORB_SIZE}x{HEIGHT}+{x}+{y}")

        canvas = tk.Canvas(window, width=EXPANDED_WIDTH, height=HEIGHT, bd=0,
                           highlightthickness=0, bg=KEY_COLOUR,
                           cursor="fleur")
        canvas.pack(fill="both", expand=True)

        # 1. Transient speech bubble (hidden by default)
        self._bubble_id = _round_rect(
            canvas, TEXT_X - 6, 8, EXPANDED_WIDTH - 6, HEIGHT - 8, 16,
            fill=BUBBLE_BG, outline=CARD_OUTER, width=1, state="hidden")
        self._title_id = canvas.create_text(
            TEXT_X + 6, 25, anchor="w", text="VAVE", fill=TITLE_COLOUR,
            font=TITLE_FONT, state="hidden")
        self._subtitle_id = canvas.create_text(
            TEXT_X + 6, 44, anchor="w", text="", fill=SUBTITLE_COLOUR,
            font=SUBTITLE_FONT, state="hidden")

        # 2. Dark glass orb lens
        self._lens_id = canvas.create_oval(
            3, 3, ORB_SIZE - 3, HEIGHT - 3,
            fill=CARD_INNER, outline="", width=0)

        # 3. Ambient state rim
        self._rim_id = canvas.create_oval(
            2, 2, ORB_SIZE - 2, HEIGHT - 2,
            outline=MUTED_RING, width=1)

        # 4. Animated 3D Knot emblem
        idle_frames = self._frames.get("idle", [])
        initial_frame = idle_frames[0] if idle_frames else self._fallback_logo
        cx, cy = ORB_SIZE / 2, HEIGHT / 2
        self._logo_id = canvas.create_image(cx, cy, image=initial_frame)

        self.window = window
        self.canvas = canvas
        self._visible = True
        self._is_expanded = False

        canvas.bind("<ButtonPress-1>", self._drag_start)
        canvas.bind("<B1-Motion>", self._drag_move)
        canvas.bind("<ButtonRelease-1>", self._drag_end)
        canvas.bind("<Double-Button-1>", lambda _e: self._open())
        canvas.bind("<Button-3>", self._popup_menu)

        self._menu = tk.Menu(window, tearoff=0)
        self._menu.add_command(label="Open VAVE", command=self._open)
        self._menu.add_command(label="Hide Orb", command=self.hide)
        self._menu.add_separator()
        self._menu.add_command(label="Quit VAVE", command=self._quit_from_menu)

        self._paint_static()
        self.show()

    def _initial_position(self):
        try:
            screen_w = self.master.winfo_screenwidth()
            screen_h = self.master.winfo_screenheight()
        except Exception:
            screen_w, screen_h = 1920, 1080
        saved = get_setting("presence_position", []) or []
        if isinstance(saved, (list, tuple)) and len(saved) == 2:
            try:
                return int(saved[0]), int(saved[1])
            except (TypeError, ValueError):
                pass
        # Bottom right, tucked neatly near the corner
        return screen_w - ORB_SIZE - 28, screen_h - HEIGHT - 84

    # -- painting & state --------------------------------------------------

    def _current_look(self):
        title, idle_subtitle, colour, speed = _STATE_LOOK.get(
            self._state, _STATE_LOOK["idle"])
        if self._message and time.monotonic() < self._message_until:
            subtitle = self._message
        else:
            subtitle = idle_subtitle
        return title, subtitle, colour, speed

    def _update_expansion(self) -> None:
        """Expand window when a message is active, shrink to pure orb when idle."""
        if self.window is None or self.canvas is None:
            return
        has_msg = bool(self._message and time.monotonic() < self._message_until)
        if has_msg == self._is_expanded:
            return

        self._is_expanded = has_msg
        state_mode = "normal" if has_msg else "hidden"
        try:
            self.canvas.itemconfigure(self._bubble_id, state=state_mode)
            self.canvas.itemconfigure(self._title_id, state=state_mode)
            self.canvas.itemconfigure(self._subtitle_id, state=state_mode)

            w = EXPANDED_WIDTH if has_msg else ORB_SIZE
            cur_x = self.window.winfo_x()
            cur_y = self.window.winfo_y()

            if has_msg:
                # Remember pre-expansion x so edge-clamping never walks the orb left.
                self._anchor_x = cur_x
                try:
                    screen_w = self.master.winfo_screenwidth()
                    if cur_x + w > screen_w:
                        cur_x = max(10, screen_w - w - 10)
                except Exception:
                    pass
            elif self._anchor_x is not None:
                cur_x = self._anchor_x
                self._anchor_x = None

            self.window.geometry(f"{w}x{HEIGHT}+{cur_x}+{cur_y}")
        except Exception:
            pass

    def _paint_static(self) -> None:
        if self.canvas is None:
            return
        title, subtitle, colour, _speed = self._current_look()
        try:
            self.canvas.itemconfigure(self._title_id, text=title)
            self.canvas.itemconfigure(
                self._subtitle_id,
                text=self._fit(subtitle, SUBTITLE_FONT, EXPANDED_WIDTH - TEXT_X - 24))
            self.canvas.itemconfigure(self._rim_id, outline=colour)
        except Exception:
            logger.debug("Presence orb could not be repainted")

    @staticmethod
    def _fit(text: str, font, max_width: int) -> str:
        try:
            from tkinter import font as tkfont
            measurer = tkfont.Font(family=font[0], size=font[1], weight=font[2])
            if measurer.measure(text) <= max_width:
                return text
            while text and measurer.measure(text + "\u2026") > max_width:
                text = text[:-1]
            return text.rstrip() + "\u2026"
        except Exception:
            return text

    # -- 3D animation loop -------------------------------------------------

    def _schedule_tick(self) -> None:
        try:
            self._tick_job = self.master.after(TICK_MS, self._tick)
        except Exception:
            self._tick_job = None

    def _tick(self) -> None:
        self._tick_job = None
        if self.window is None:
            return

        # Check for message expiration
        if self._message and time.monotonic() >= self._message_until:
            self._message = ""
            self._update_expansion()
            self._paint_static()

        if self._visible and self.canvas is not None:
            _title, _subtitle, colour, speed = self._current_look()
            cx, cy = ORB_SIZE / 2, HEIGHT / 2

            if self._state == "stopped":
                # Keep stopped orb still instead of spinning at 30 FPS.
                try:
                    r = ORB_SIZE / 2 - 2
                    self.canvas.coords(self._rim_id, cx - r, cy - r, cx + r, cy + r)
                    self.canvas.itemconfigure(self._rim_id, outline=colour)
                except Exception:
                    pass
            else:
                self._phase += TICK_MS / 1000.0 * speed

                if self._state in ("processing", "recognizing"):
                    state_key = "thinking"
                elif self._state in ("listening", "calibrating"):
                    state_key = "listening"
                elif self._state == "speaking":
                    state_key = "speaking"
                else:
                    state_key = "idle"

                frame_list = self._frames.get(state_key, [])
                if frame_list:
                    self._frame_cursor = (self._frame_cursor + max(0.5, speed * 0.7)) % len(frame_list)
                    next_idx = int(self._frame_cursor) % len(frame_list)
                    if next_idx != self._frame_idx or state_key != self._active_frame_state:
                        self._frame_idx = next_idx
                        self._active_frame_state = state_key
                        try:
                            self.canvas.itemconfigure(
                                self._logo_id, image=frame_list[self._frame_idx])
                        except Exception:
                            pass

                # Subtle rim breathing pulse (alert pulse on error)
                try:
                    if self._state == "error":
                        swell = abs(math.sin(self._phase * 2.5)) * 1.4
                    else:
                        swell = math.sin(self._phase * 2.0) * 0.8
                    r = (ORB_SIZE / 2 - 2) + swell
                    self.canvas.coords(self._rim_id, cx - r, cy - r, cx + r, cy + r)
                    self.canvas.itemconfigure(self._rim_id, outline=colour)
                except Exception:
                    pass

        self._schedule_tick()

    # -- interaction -------------------------------------------------------

    def _drag_start(self, event) -> None:
        self._drag_offset = (event.x_root - self.window.winfo_x(),
                             event.y_root - self.window.winfo_y())
        self._drag_start_pos = (event.x_root, event.y_root)
        self._did_drag = False

    def _drag_move(self, event) -> None:
        if not self._drag_offset:
            return
        if self._drag_start_pos and (event.x_root, event.y_root) != self._drag_start_pos:
            self._did_drag = True
            self._anchor_x = None
        dx, dy = self._drag_offset
        w = EXPANDED_WIDTH if self._is_expanded else ORB_SIZE
        try:
            self.window.geometry(f"{w}x{HEIGHT}+{event.x_root - dx}+{event.y_root - dy}")
        except Exception:
            pass

    def _drag_end(self, _event) -> None:
        if not self._drag_offset or self.window is None:
            return
        moved = self._did_drag
        self._drag_offset = None
        self._drag_start_pos = None
        self._did_drag = False
        if not moved:
            return
        try:
            position = [self.window.winfo_x(), self.window.winfo_y()]
            update_setting("presence_position", position)
        except Exception:
            logger.debug("Presence orb position not saved", exc_info=True)

    def _popup_menu(self, event) -> None:
        if not self._menu:
            return
        try:
            self._menu.tk_popup(event.x_root, event.y_root)
        finally:
            self._menu.grab_release()

    def _open(self) -> None:
        if self.on_open:
            try:
                self.on_open()
            except Exception:
                logger.debug("Presence orb could not open dashboard", exc_info=True)

    def _quit_from_menu(self) -> None:
        if self.on_quit:
            try:
                self.on_quit()
            except Exception:
                logger.debug("Presence orb could not quit VAVE", exc_info=True)
