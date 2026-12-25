"""The VAVE desktop presence orb (Nūs Desktop inspired).

A compact, borderless floating 3D talisman that stays visible when the dashboard
is hidden behind other windows or minimised to the tray. When no command is
running (`idle` / `stopped`), the 3D knot stays calm and stationary. When a
command is active, each state renders distinct motion inside the circular lens:
an amber audio-reactive ripple when listening, counter-rotating celestial arcs
when thinking, symmetric vocal resonance brackets when speaking, and a coral
pulse when attention is needed.
"""
from __future__ import annotations

from assistant.identity import PRODUCT
import logging
import math
import sys
import time
import tkinter as tk
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set, Tuple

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
HOVER_WIDTH = 220
EXPANDED_WIDTH = 286
QUICK_ASK_WIDTH = 396
HEIGHT = 68
TEXT_X = ORB_SIZE + 10
# The pill's own controls: ask by voice, Focus Mode, snap the orb away.
PILL_ACTIONS: Tuple[Tuple[str, str], ...] = (
    ("mic", "Mic"),
    ("focus", "25m"),
    ("snap", "Snap"),
)
PILL_ACTION_WIDTH = 34
PILL_ACTION_GAP = 4
TITLE_FONT = theme.font(11, "bold")
SUBTITLE_FONT = theme.font(9)

KEY_COLOUR = "#010204"
CARD_OUTER = "#3B2C21"
CARD_INNER = "#181310"
BUBBLE_BG = "#1C1611"
TITLE_COLOUR = "#FDF1E3"
SUBTITLE_COLOUR = "#C2AE9A"
MUTED_RING = "#8A6A49"
QUICK_ASK_PLACEHOLDER = f"Ask {PRODUCT}\u2026"

TICK_MS = 35  # ~28-30 FPS for fluid 3D kinetic motion during active commands
IDLE_TICK_MS = 250  # Calm stationary poll rate when standing by
_CORNER_LABELS: Tuple[Tuple[str, str], ...] = (
    ("tl", "Top Left"),
    ("tr", "Top Right"),
    ("bl", "Bottom Left"),
    ("br", "Bottom Right"),
)
# The same four corners under a public name, so the tray can offer them too.
CORNER_LABELS = _CORNER_LABELS
_ALL_ANIM_STATES: Tuple[str, ...] = ("idle", "listening", "thinking", "speaking")

_STATE_LOOK = {
    "idle": (PRODUCT, "Standing by", MUTED_RING, 0.0),
    "calibrating": (PRODUCT, "Calibrating", "#FFD4A1", 1.5),
    "listening": ("Listening", "Go ahead", "#FFB454", 1.8),
    "recognizing": ("Listening", "Got it", "#FFB454", 2.2),
    "processing": ("Thinking", "Working on it", "#8CC8FF", 2.6),
    "speaking": ("Speaking", "", "#7BD9AE", 2.0),
    "error": ("Attention", "", "#E2705F", 1.6),
    "stopped": (PRODUCT, "Stopped", MUTED_RING, 0.0),
}

SETTLE_DURATION_MS = 200
DRAG_THRESHOLD_PX = 4
_ATTENTION_COLOUR = "#FF785A"
_FOCUS_COLOUR = "#9B8AE6"
_TOOL_CATEGORY_STYLE: Dict[str, Tuple[str, str, str, float]] = {
    "browser": ("Browsing", "#62D6FF", "#B8EEFF", 210.0),
    "code": ("Running code", "#C29DFF", "#E2D0FF", 245.0),
    "files": ("Working on files", "#79DFC1", "#C2F5E7", 175.0),
    "tool": ("Running tool", "#8CC8FF", "#CBE7FF", 160.0),
}


def _tool_category(tool_name: str) -> str:
    """Map an executor tool name into a visual category for the orb lens."""
    name = str(tool_name or "").strip().lower()
    if not name:
        return ""
    if any(k in name for k in ("browser", "url", "web", "search", "youtube",
                               "wikipedia", "weather", "news", "bookmark")):
        return "browser"
    if any(k in name for k in ("shell", "cmd", "powershell", "terminal",
                               "python", "code", "git", "test", "build", "script")):
        return "code"
    if any(k in name for k in ("file", "folder", "dir", "note", "journal",
                               "screenshot", "clipboard", "window", "app",
                               "volume", "brightness")):
        return "files"
    return "tool"


def _round_rect_points(x1: float, y1: float, x2: float, y2: float, radius: float) -> List[float]:
    """Compute smoothed polygon vertices for a rounded glass pill."""
    r = radius
    return [
        x1 + r, y1, x2 - r, y1,
        x2, y1, x2, y1 + r,
        x2, y2 - r, x2, y2,
        x2 - r, y2, x1 + r, y2,
        x1, y2, x1, y2 - r,
        x1, y1 + r, x1, y1,
    ]


def _round_rect(canvas: tk.Canvas, x1, y1, x2, y2, radius, **kwargs):
    """Draw a rounded rectangle polygon for glass bubbles."""
    return canvas.create_polygon(
        _round_rect_points(x1, y1, x2, y2, radius),
        smooth=True, splinesteps=32, **kwargs)


def _shorten(text: str, limit: int = 50) -> str:
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "\u2026"


class PresenceOverlay:
    """The Living 3D Knot Presence Orb."""

    def __init__(self, master: tk.Misc,
                 on_open: Optional[Callable[[], None]] = None,
                 on_quit: Optional[Callable[[], None]] = None,
                 on_submit: Optional[Callable[[str], None]] = None,
                 on_mic_trigger: Optional[Callable[[], None]] = None,
                 on_toggle_focus: Optional[Callable[[], None]] = None,
                 on_interrupt: Optional[Callable[[], None]] = None):
        self.master = master
        self.on_open = on_open
        self.on_quit = on_quit
        self.on_submit = on_submit
        self.on_mic_trigger = on_mic_trigger
        self.on_toggle_focus = on_toggle_focus
        self.on_interrupt = on_interrupt

        self.window: Optional[tk.Toplevel] = None
        self.canvas: Optional[tk.Canvas] = None

        # 3D Knot animation frames
        self._frames: Dict[str, List[tk.PhotoImage]] = {}
        self._loaded_states: Set[str] = set()
        self._frame_idx = 0
        self._frame_cursor = 0.0
        self._active_frame_state = ""
        self._fallback_logo = None
        self._settling = False
        self._settle_from_idx = 0
        self._settle_from_state = "idle"
        self._settle_step = 0
        self._settle_total_steps = max(1, round(SETTLE_DURATION_MS / TICK_MS))

        # Canvas element IDs & Quick-Ask widget
        self._lens_id = None
        self._rim_id = None
        self._fx_inner_id = None
        self._fx_arc_a_id = None
        self._fx_arc_b_id = None
        self._fx_badge_id = None
        self._logo_id = None
        self._bubble_id = None
        self._title_id = None
        self._subtitle_id = None
        self._entry_window_id = None
        self._ask_entry: Optional[tk.Entry] = None
        self._pill_button_ids: List[int] = []
        self._pill_buttons: List[tk.Widget] = []
        self._corner_menu = None
        self._menu = None
        self._reduced_motion_var = None

        self._state = "idle"
        self._message = ""
        self._message_until = 0.0
        self._phase = 0.0
        self._audio_level = 0.0
        self._target_audio_level = 0.0
        self._attention_active = False
        self._attention_label = ""
        self._focus_active = False
        self._activity_tool = ""
        self._activity_category = ""
        self._visible = False
        self._hidden_by_user = False
        self._hovered = False
        self._quick_ask_open = False
        self._placeholder_active = False
        self._history: List[str] = []
        self._history_idx = -1
        self._history_draft = ""
        self._reduced_motion = bool(get_setting("presence_reduced_motion", False))
        self._drag_offset = None
        self._drag_start_pos = None
        self._did_drag = False
        self._tick_job = None
        self._preload_job = None
        self._is_expanded = False
        self._pill_on_left_active = False
        self._anchor_x: Optional[int] = None
        self._pointing = False

    # -- lifecycle ---------------------------------------------------------

    def start(self) -> bool:
        if not get_setting("presence_enabled", True):
            logger.info("[VAVE] Presence orb disabled in config.")
            return False
        try:
            self._load_frames(states=("idle",))
            self._build()
        except Exception:
            logger.exception("Presence orb could not start")
            return False
        self._schedule_tick()
        self._schedule_preload()
        return True

    def _cancel_jobs(self) -> None:
        for attr in ("_tick_job", "_preload_job"):
            job = getattr(self, attr, None)
            if job is not None:
                try:
                    self.master.after_cancel(job)
                except Exception:
                    logger.debug("Best-effort step failed; continuing.", exc_info=True)
                setattr(self, attr, None)

    def stop(self) -> None:
        self._cancel_jobs()
        if self.window is not None:
            try:
                self.window.destroy()
            except Exception:
                logger.debug("Best-effort step failed; continuing.", exc_info=True)
            self.window = None
        self._ask_entry = None
        self._fx_inner_id = None
        self._fx_arc_a_id = None
        self._fx_arc_b_id = None
        self._fx_badge_id = None
        self._pill_button_ids = []
        self._pill_buttons = []
        self._corner_menu = None
        self._entry_window_id = None
        self._visible = False

    # -- frame loading -----------------------------------------------------

    def _load_frames(self, states: Tuple[str, ...] = _ALL_ANIM_STATES) -> None:
        """Load 3D knot frames for the given states without leaking PIL handles."""
        try:
            from PIL import Image, ImageTk

            for st in states:
                if st in self._loaded_states:
                    continue
                loaded = []
                for i in range(36):
                    p = FRAMES_DIR / f"{st}_{i:02d}.png"
                    if p.exists():
                        with Image.open(p) as im:
                            im.load()
                            loaded.append(ImageTk.PhotoImage(im))
                self._frames[st] = loaded
                self._loaded_states.add(st)

            if self._fallback_logo is None and MARK_PATH.exists():
                with Image.open(MARK_PATH) as src:
                    raw = src.convert("RGBA").resize((60, 60), Image.LANCZOS)
                    self._fallback_logo = ImageTk.PhotoImage(raw)
        except Exception:
            logger.debug("Could not preload 3D knot frames", exc_info=True)

    def _ensure_state_frames(self, state_key: str) -> List[tk.PhotoImage]:
        """Return frames for `state_key`, decoding lazily on first transition."""
        existing = self._frames.get(state_key)
        if existing:
            return existing
        if state_key not in self._loaded_states and self.window is not None:
            self._load_frames(states=(state_key,))
        return self._frames.get(state_key, [])

    def _schedule_preload(self) -> None:
        pending = [s for s in _ALL_ANIM_STATES if s not in self._loaded_states]
        if not pending or self.window is None:
            self._preload_job = None
            return
        try:
            self._preload_job = self.master.after(150, self._preload_next)
        except Exception:
            self._preload_job = None

    def _preload_next(self) -> None:
        self._preload_job = None
        if self.window is None:
            return
        for st in _ALL_ANIM_STATES:
            if st not in self._loaded_states:
                self._load_frames(states=(st,))
                break
        if any(st not in self._loaded_states for st in _ALL_ANIM_STATES):
            self._schedule_preload()

    # -- public controls ---------------------------------------------------

    def _is_stationary(self) -> bool:
        """Keep the orb calm and still when no command is running."""
        return self._state in ("idle", "stopped") or self._reduced_motion

    def set_state(self, state: str) -> None:
        state = (state or "idle").lower()
        if state not in _STATE_LOOK:
            state = "idle"
        if state == self._state:
            return
        was_stationary = self._is_stationary()
        prev_idx = self._frame_idx
        prev_anim_state = self._active_frame_state
        self._state = state

        if state in ("idle", "stopped", "error"):
            self._audio_level = 0.0
            self._target_audio_level = 0.0
            self._activity_tool = ""
            self._activity_category = ""

        can_settle = (
            state == "idle"
            and not was_stationary
            and not self._reduced_motion
            and prev_idx != 0
            and prev_anim_state in ("listening", "thinking", "speaking")
        )
        if can_settle:
            self._settling = True
            self._settle_from_idx = prev_idx
            self._settle_from_state = prev_anim_state
            self._settle_step = 0
        else:
            self._settling = False
            if self._is_stationary() or state == "error":
                self._frame_idx = 0
                self._frame_cursor = 0.0
                self._phase = 0.0

        self._paint_static()
        if (was_stationary or can_settle) and self.window is not None:
            if not self._is_stationary() or self._settling:
                if self._tick_job is not None:
                    try:
                        self.master.after_cancel(self._tick_job)
                    except Exception:
                        logger.debug("Best-effort timer cancel skipped.", exc_info=True)
                    self._tick_job = None
                self._schedule_tick()

    def set_attention(self, active: bool, label: str = "") -> None:
        """Show or clear an approval/attention badge on the orb perimeter."""
        self._attention_active = bool(active)
        self._attention_label = _shorten(label) if (active and label) else ""
        self._paint_static()

    def set_focus_mode(self, active: bool) -> None:
        """Display or clear a calm Focus Mode halo while the orb stands by."""
        self._focus_active = bool(active)
        self._paint_static()

    def set_activity_detail(self, tool_name: str = "") -> None:
        """Annotate active processing animation with the current tool category."""
        cleaned = str(tool_name or "").strip()
        self._activity_tool = cleaned
        self._activity_category = _tool_category(cleaned)
        if self._state == "processing":
            self._paint_static()

    def set_audio_level(self, level: float) -> None:
        """Update normalised [0.0, 1.0] vocal/mic energy for reactive knot motion."""
        try:
            clamped = min(1.0, max(0.0, float(level)))
        except (TypeError, ValueError):
            clamped = 0.0
        self._target_audio_level = clamped
        if clamped >= self._audio_level:
            self._audio_level = clamped

    def set_reduced_motion(self, enabled: bool, persist: bool = False) -> None:
        """Toggle frozen frame mode for reduced motion preference."""
        self._reduced_motion = bool(enabled)
        if self._reduced_motion_var is not None:
            try:
                self._reduced_motion_var.set(self._reduced_motion)
            except Exception:
                logger.debug("Best-effort step failed; continuing.", exc_info=True)
        if persist:
            try:
                update_setting("presence_reduced_motion", self._reduced_motion)
            except Exception:
                logger.debug("Presence reduced motion setting not saved", exc_info=True)
        self._paint_static()

    def set_message(self, text: str, seconds: Optional[float] = None) -> None:
        """Show a message in a transient glass bubble beside the orb."""
        self._message = _shorten(text)
        if seconds is not None:
            self._message_until = time.monotonic() + max(1.0, float(seconds))
        else:
            hold = float(get_setting("presence_hold_seconds", 6) or 6)
            self._message_until = time.monotonic() + max(2.0, hold)
        self._update_expansion()
        self._paint_static()
        if not self._visible and not self._hidden_by_user:
            self.show()

    def dismiss_message(self) -> None:
        """Hide any active transient message bubble immediately."""
        if not self._message and not self._message_until:
            return
        self._message = ""
        self._message_until = 0.0
        self._update_expansion()
        self._paint_static()

    def open_quick_ask(self) -> None:
        """Expand the orb into the floating single-line Quick-Ask input bar."""
        self._quick_ask_open = True
        self._message = ""
        self._message_until = 0.0
        self._history_idx = -1
        self._history_draft = ""
        self._update_expansion()
        self._paint_static()
        if not self._visible and not self._hidden_by_user:
            self.show()
        if self._ask_entry is not None:
            self._set_entry_placeholder(active=True)
            try:
                if self.window is not None:
                    self.window.focus_force()
                self._ask_entry.focus_set()
            except Exception:
                logger.debug("Best-effort step failed; continuing.", exc_info=True)

    def close_quick_ask(self) -> None:
        """Collapse Quick-Ask back into the pure 68x68 orb (or hover chip)."""
        if not self._quick_ask_open:
            return
        self._quick_ask_open = False
        if self._ask_entry is not None:
            try:
                self._ask_entry.delete(0, tk.END)
            except Exception:
                logger.debug("Best-effort step failed; continuing.", exc_info=True)
        self._placeholder_active = False
        self._update_expansion()
        self._paint_static()

    def toggle_quick_ask(self) -> bool:
        if self._quick_ask_open:
            self.close_quick_ask()
        else:
            self.open_quick_ask()
        return self._quick_ask_open

    def _on_pill_action(self, key: str) -> None:
        """One of the pill's controls: mic, Focus Mode, or snap to a corner."""
        if key == "mic":
            self.close_quick_ask()
            if self.on_mic_trigger is not None:
                self.on_mic_trigger()
            return
        if key == "focus":
            self.close_quick_ask()
            if self.on_toggle_focus is not None:
                self.on_toggle_focus()
            return
        if key == "snap":
            self._show_corner_menu()

    def _show_corner_menu(self) -> None:
        """Open the corner choices where the pointer is."""
        menu = self._corner_menu or self._menu
        if menu is None or self.window is None:
            return
        try:
            menu.tk_popup(self.window.winfo_pointerx(),
                          self.window.winfo_pointery())
        except Exception:
            logger.debug("Corner menu could not be opened", exc_info=True)

    def snap_to_corner(self, corner: str) -> Optional[List[int]]:
        """Snap orb cleanly to a screen corner ('tl', 'tr', 'bl', 'br') and persist."""
        if self.window is None:
            return None
        _sw, screen_h = self._primary_size()
        try:
            cur_x = int(self.window.winfo_x())
        except Exception:
            cur_x = 0
        mon_left, mon_right = self._monitor_x_span(cur_x)
        _vx_min, vy_min, _vx_max, vy_max = self._virtual_bounds()
        mon_height = max(240, min(screen_h, vy_max - vy_min))
        key = (corner or "br").lower()
        margin_x = 28
        top_y = vy_min + 28
        bottom_y = max(top_y, vy_min + mon_height - HEIGHT - 84)
        left_x = mon_left + margin_x
        right_x = max(left_x, mon_right - ORB_SIZE - margin_x)
        targets = {
            "tl": (left_x, top_y),
            "tr": (right_x, top_y),
            "bl": (left_x, bottom_y),
            "br": (right_x, bottom_y),
        }
        x, y = targets.get(key, targets["br"])
        self._anchor_x = None
        w = self._current_width()
        pill_left = self._pill_on_left(x, mon_left, mon_right) if w > ORB_SIZE else False
        self._pill_on_left_active = pill_left
        if w > ORB_SIZE:
            raw_x = (x + ORB_SIZE - w) if pill_left else x
            eff_x = max(mon_left + 10, min(raw_x, mon_right - w - 10))
            self._anchor_x = x
        else:
            eff_x = x
        try:
            self.window.geometry(f"{w}x{HEIGHT}+{eff_x}+{y}")
            if self.canvas is not None:
                self._reposition_canvas_items(w, pill_left)
        except Exception:
            return None
        pos = [x, y]
        try:
            update_setting("presence_position", pos)
        except Exception:
            logger.debug("Presence corner position not saved", exc_info=True)
        return pos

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
        self.close_quick_ask()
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

        canvas = tk.Canvas(window, width=QUICK_ASK_WIDTH, height=HEIGHT, bd=0,
                           highlightthickness=0, bg=KEY_COLOUR,
                           cursor="fleur")
        canvas.pack(fill="both", expand=True)

        # 1. Transient speech / quick-ask glass pill (hidden by default)
        self._bubble_id = _round_rect(
            canvas, TEXT_X - 6, 8, EXPANDED_WIDTH - 6, HEIGHT - 8, 16,
            fill=BUBBLE_BG, outline=CARD_OUTER, width=1, state="hidden")
        self._title_id = canvas.create_text(
            TEXT_X + 6, 25, anchor="w", text=PRODUCT, fill=TITLE_COLOUR,
            font=TITLE_FONT, state="hidden")
        self._subtitle_id = canvas.create_text(
            TEXT_X + 6, 44, anchor="w", text="", fill=SUBTITLE_COLOUR,
            font=SUBTITLE_FONT, state="hidden")

        # 1b. Quick-Ask compact single-line Entry inside glass pill
        entry = tk.Entry(
            window,
            bg=BUBBLE_BG,
            fg=SUBTITLE_COLOUR,
            insertbackground=TITLE_COLOUR,
            relief="flat",
            bd=0,
            highlightthickness=0,
            font=SUBTITLE_FONT,
        )
        entry.bind("<KeyPress>", self._on_entry_key)
        entry.bind("<Return>", self._on_entry_submit)
        entry.bind("<Up>", lambda _e: self._on_entry_history(-1))
        entry.bind("<Down>", lambda _e: self._on_entry_history(1))
        entry.bind("<Escape>", lambda _e: self._on_escape())
        window.bind("<Escape>", lambda _e: self._on_escape())
        window.bind("<Destroy>", lambda _e: self._cancel_jobs())
        self._ask_entry = entry
        buttons_width = len(PILL_ACTIONS) * (PILL_ACTION_WIDTH + PILL_ACTION_GAP)
        entry_width = QUICK_ASK_WIDTH - TEXT_X - 24 - buttons_width
        self._entry_window_id = canvas.create_window(
            TEXT_X + 6, HEIGHT / 2, anchor="w",
            width=entry_width,
            height=24,
            window=entry,
            state="hidden",
        )

        # 1c. The pill's own controls: ask by voice, Focus Mode for 25
        # minutes, and snapping the orb out of the way. They live inside the
        # pill and appear and vanish with it.
        self._pill_button_ids = []
        self._pill_buttons = []
        button_x = TEXT_X + 6 + entry_width + PILL_ACTION_GAP
        for key, label in PILL_ACTIONS:
            button = tk.Button(
                window, text=label,
                command=lambda k=key: self._on_pill_action(k),
                bg=BUBBLE_BG, fg=SUBTITLE_COLOUR,
                activebackground=CARD_OUTER, activeforeground=TITLE_COLOUR,
                relief="flat", bd=0, highlightthickness=0,
                font=SUBTITLE_FONT, cursor="hand2", takefocus=0)
            self._pill_buttons.append(button)
            self._pill_button_ids.append(canvas.create_window(
                button_x, HEIGHT / 2, anchor="w",
                width=PILL_ACTION_WIDTH, height=24,
                window=button, state="hidden"))
            button_x += PILL_ACTION_WIDTH + PILL_ACTION_GAP

        # 2. Dark glass orb lens
        self._lens_id = canvas.create_oval(
            3, 3, ORB_SIZE - 3, HEIGHT - 3,
            fill=CARD_INNER, outline="", width=0)

        # 2b. Concentric pulse ring for listening / alert states
        self._fx_inner_id = canvas.create_oval(
            12, 12, ORB_SIZE - 12, HEIGHT - 12,
            outline="#FFB454", width=1, state="hidden")

        # 3. Ambient state rim
        self._rim_id = canvas.create_oval(
            2, 2, ORB_SIZE - 2, HEIGHT - 2,
            outline=MUTED_RING, width=1)

        # 3b. Orbital (thinking) & vocal cadence (speaking) perimeter arcs
        self._fx_arc_a_id = canvas.create_arc(
            4, 4, ORB_SIZE - 4, HEIGHT - 4,
            start=0, extent=110, style=tk.ARC,
            outline="#8CC8FF", width=2, state="hidden")
        self._fx_arc_b_id = canvas.create_arc(
            8, 8, ORB_SIZE - 8, HEIGHT - 8,
            start=180, extent=72, style=tk.ARC,
            outline="#CBE7FF", width=2, state="hidden")

        # 4. Animated 3D Knot emblem & perimeter attention dot
        idle_frames = self._frames.get("idle", [])
        initial_frame = idle_frames[0] if idle_frames else self._fallback_logo
        cx, cy = ORB_SIZE / 2, HEIGHT / 2
        self._logo_id = canvas.create_image(cx, cy, image=initial_frame)
        self._fx_badge_id = canvas.create_oval(
            cx + 16, cy - 28, cx + 26, cy - 18,
            fill="#FF6B57", outline="#FFF0D6", width=1.5, state="hidden")

        self.window = window
        self.canvas = canvas
        self._visible = True
        self._is_expanded = False

        canvas.bind("<ButtonPress-1>", self._drag_start)
        canvas.bind("<B1-Motion>", self._drag_move)
        canvas.bind("<ButtonRelease-1>", self._drag_end)
        canvas.bind("<Double-Button-1>", lambda _e: self._open())
        canvas.bind("<Button-3>", self._popup_menu)
        canvas.bind("<Enter>", self._on_enter)
        canvas.bind("<Leave>", self._on_leave)

        menu = tk.Menu(window, tearoff=0)
        menu.add_command(label=f"Ask {PRODUCT}\u2026", command=self.open_quick_ask)
        if self.on_mic_trigger is not None:
            menu.add_command(label=f"Talk to {PRODUCT} (mic)",
                             command=self.on_mic_trigger)

        corner_menu = tk.Menu(menu, tearoff=0)
        for corner_code, corner_label in _CORNER_LABELS:
            corner_menu.add_command(
                label=corner_label,
                command=lambda c=corner_code: self.snap_to_corner(c),
            )
        menu.add_cascade(label="Snap to Corner", menu=corner_menu)
        self._corner_menu = corner_menu

        self._reduced_motion_var = tk.BooleanVar(
            master=window, value=self._reduced_motion)
        menu.add_checkbutton(
            label="Reduced Motion",
            variable=self._reduced_motion_var,
            command=lambda: self.set_reduced_motion(
                bool(self._reduced_motion_var.get()), persist=True),
        )
        if self.on_toggle_focus is not None:
            menu.add_command(label="Focus Mode (25 min)",
                             command=self.on_toggle_focus)
        menu.add_separator()
        menu.add_command(label=f"Open {PRODUCT}", command=self._open)
        menu.add_command(label="Hide Orb", command=self.hide)
        menu.add_separator()
        menu.add_command(label=f"Quit {PRODUCT}", command=self._quit_from_menu)
        self._menu = menu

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
        return screen_w - ORB_SIZE - 28, screen_h - HEIGHT - 84

    # -- painting & state --------------------------------------------------

    def _has_active_message(self) -> bool:
        return bool(self._message and time.monotonic() < self._message_until)

    def _expansion_mode(self) -> str:
        if self._pointing:
            return "orb"
        if self._quick_ask_open:
            return "quick_ask"
        if self._has_active_message():
            return "message"
        if self._hovered:
            return "hover"
        return "orb"

    def set_pointing(self, active: bool) -> None:
        self._pointing = active
        self._hovered = False
        if active:
            self.close_quick_ask()
        self._update_expansion()

    def _current_width(self, mode: Optional[str] = None) -> int:
        active = mode or self._expansion_mode()
        return {
            "quick_ask": QUICK_ASK_WIDTH,
            "message": EXPANDED_WIDTH,
            "hover": HOVER_WIDTH,
            "orb": ORB_SIZE,
        }[active]

    def _primary_size(self) -> Tuple[int, int]:
        try:
            sw = int(self.master.winfo_screenwidth()) or 1920
            sh = int(self.master.winfo_screenheight()) or 1080
            return max(320, sw), max(240, sh)
        except Exception:
            logger.debug("Falling back to default display bounds.", exc_info=True)
            return 1920, 1080

    def _virtual_bounds(self) -> Tuple[int, int, int, int]:
        sw, sh = self._primary_size()
        try:
            vx = int(self.master.winfo_vrootx())
            vy = int(self.master.winfo_vrooty())
            vw = int(self.master.winfo_vrootwidth())
            vh = int(self.master.winfo_vrootheight())
            if vw >= sw and vh >= sh:
                return vx, vy, vx + vw, vy + vh
        except Exception:
            logger.debug("Virtual root metrics unavailable; using primary bounds.", exc_info=True)
        return 0, 0, sw, sh

    def _monitor_x_span(self, x: int) -> Tuple[int, int]:
        sw, _sh = self._primary_size()
        vx_min, _vy_min, vx_max, _vy_max = self._virtual_bounds()
        if (vx_max - vx_min) > sw and sw > 0:
            idx = (x - vx_min) // sw
            mon_left = max(vx_min, vx_min + idx * sw)
            mon_right = min(vx_max, mon_left + sw)
            if (mon_right - mon_left) >= EXPANDED_WIDTH:
                return mon_left, mon_right
        return vx_min, vx_max

    @staticmethod
    def _pill_on_left(base_x: int, min_x: int, max_x: Optional[int] = None) -> bool:
        if max_x is None:
            min_x, max_x = 0, min_x
        return (base_x + ORB_SIZE / 2.0) > ((min_x + max_x) / 2.0)

    def _orb_center(self, width: Optional[int] = None) -> Tuple[float, float]:
        w = width if width is not None else self._current_width()
        if self._pill_on_left_active and w > ORB_SIZE:
            return w - ORB_SIZE / 2.0, HEIGHT / 2.0
        return ORB_SIZE / 2.0, HEIGHT / 2.0

    def _reposition_canvas_items(self, width: int, pill_left: bool) -> None:
        if self.canvas is None:
            return
        if pill_left and width > ORB_SIZE:
            pill_x1 = 6
            pill_x2 = max(pill_x1 + 26, width - ORB_SIZE - 4)
            text_left = 18
        else:
            pill_x1 = TEXT_X - 6
            pill_x2 = max(TEXT_X + 20, width - 6)
            text_left = TEXT_X + 6

        self.canvas.coords(
            self._bubble_id,
            *_round_rect_points(pill_x1, 8, pill_x2, HEIGHT - 8, 16),
        )
        self.canvas.coords(self._title_id, text_left, 25)
        self.canvas.coords(self._subtitle_id, text_left, 44)
        if self._entry_window_id is not None:
            self.canvas.coords(self._entry_window_id, text_left, HEIGHT / 2)
        if self._pill_button_ids:
            buttons_width = len(PILL_ACTIONS) * (PILL_ACTION_WIDTH + PILL_ACTION_GAP)
            entry_width = QUICK_ASK_WIDTH - TEXT_X - 24 - buttons_width
            button_x = text_left + entry_width + PILL_ACTION_GAP
            for button_id in self._pill_button_ids:
                self.canvas.coords(button_id, button_x, HEIGHT / 2)
                button_x += PILL_ACTION_WIDTH + PILL_ACTION_GAP

        cx, cy = self._orb_center(width)
        if self._logo_id is not None:
            self.canvas.coords(self._logo_id, cx, cy)
        if self._lens_id is not None:
            r_lens = ORB_SIZE / 2.0 - 3.0
            self.canvas.coords(self._lens_id, cx - r_lens, cy - r_lens, cx + r_lens, cy + r_lens)
        r_rim = ORB_SIZE / 2.0 - 2.0
        if self._rim_id is not None:
            self.canvas.coords(self._rim_id, cx - r_rim, cy - r_rim, cx + r_rim, cy + r_rim)
        self._update_badge(cx, cy)

    def _current_look(self):
        title, idle_subtitle, colour, speed = _STATE_LOOK.get(
            self._state, _STATE_LOOK["idle"])
        if self._attention_active and self._state in ("idle", "stopped"):
            title = "Attention"
            colour = _ATTENTION_COLOUR
            idle_subtitle = self._attention_label or "Needs approval"
        elif self._focus_active and self._state == "idle":
            colour = _FOCUS_COLOUR
            idle_subtitle = "Focus mode"
        elif self._state == "processing" and self._activity_category in _TOOL_CATEGORY_STYLE:
            idle_subtitle = _TOOL_CATEGORY_STYLE[self._activity_category][0]

        if self._has_active_message():
            subtitle = self._message
        elif self._hovered and self._state == "speaking" and self.on_interrupt is not None:
            subtitle = "Click orb to stop"
        elif self._hovered and self._attention_active and self._state == "idle":
            subtitle = f"{self._attention_label or 'Needs approval'} \u00b7 Click"
        elif self._hovered and self._focus_active and self._state == "idle":
            subtitle = "Focus \u00b7 Click to ask"
        elif self._hovered and self._state == "idle":
            subtitle = "Standing by \u00b7 Click to ask"
        else:
            subtitle = idle_subtitle
        return title, subtitle, colour, speed

    def _update_expansion(self) -> None:
        """Expand window for Quick-Ask/bubble/hover chip, shrink to 68x68 when idle."""
        if self.window is None or self.canvas is None:
            return
        mode = self._expansion_mode()
        expanded = mode != "orb"
        w = self._current_width(mode)

        try:
            bubble_state = "normal" if expanded else "hidden"
            text_state = "normal" if mode in ("message", "hover") else "hidden"
            entry_state = "normal" if mode == "quick_ask" else "hidden"

            cur_x = self.window.winfo_x()
            cur_y = self.window.winfo_y()
            pill_left = False

            if expanded:
                # Preserve pre-expansion orb x once across hover/message/quick_ask transitions.
                base_x = self._anchor_x if self._anchor_x is not None else cur_x
                self._anchor_x = base_x
                mon_left, mon_right = self._monitor_x_span(base_x)
                pill_left = self._pill_on_left(base_x, mon_left, mon_right)
                if pill_left:
                    cur_x = max(mon_left + 10, min(mon_right - w - 10, base_x + ORB_SIZE - w))
                else:
                    cur_x = base_x
                    if cur_x + w > mon_right:
                        cur_x = max(mon_left + 10, mon_right - w - 10)
            elif self._anchor_x is not None:
                cur_x = self._anchor_x
                self._anchor_x = None

            self._pill_on_left_active = pill_left
            self._reposition_canvas_items(w, pill_left)

            self.canvas.itemconfigure(self._bubble_id, state=bubble_state)
            self.canvas.itemconfigure(self._title_id, state=text_state)
            self.canvas.itemconfigure(self._subtitle_id, state=text_state)
            if self._entry_window_id is not None:
                self.canvas.itemconfigure(self._entry_window_id, state=entry_state)
            for button_id in self._pill_button_ids:
                self.canvas.itemconfigure(button_id, state=entry_state)

            self._is_expanded = expanded
            self.window.geometry(f"{w}x{HEIGHT}+{cur_x}+{cur_y}")
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)

    def _paint_static(self) -> None:
        if self.canvas is None:
            return
        title, subtitle, colour, _speed = self._current_look()
        w = self._current_width()
        try:
            self.canvas.itemconfigure(self._title_id, text=title)
            self.canvas.itemconfigure(
                self._subtitle_id,
                text=self._fit(subtitle, SUBTITLE_FONT, max(40, w - TEXT_X - 24)))
            self.canvas.itemconfigure(self._rim_id, outline=colour)
            if self._is_stationary():
                self._reset_to_resting_orb(colour, preserve_frame=self._settling)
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
        delay = (
            IDLE_TICK_MS
            if (self._is_stationary() and not self._settling and not self._has_active_message())
            else TICK_MS
        )
        try:
            self._tick_job = self.master.after(delay, self._tick)
        except Exception:
            self._tick_job = None

    def _state_anim_key(self) -> str:
        if self._state in ("processing", "recognizing"):
            return "thinking"
        if self._state in ("listening", "calibrating"):
            return "listening"
        if self._state == "speaking":
            return "speaking"
        return "idle"

    def _update_badge(self, cx: float, cy: float) -> None:
        if self._fx_badge_id is None or self.canvas is None:
            return
        try:
            if self._attention_active:
                self.canvas.coords(
                    self._fx_badge_id, cx + 16, cy - 28, cx + 26, cy - 18
                )
                self.canvas.itemconfigure(
                    self._fx_badge_id,
                    fill="#FF6B57", outline="#FFF0D6", state="normal",
                )
            else:
                self.canvas.itemconfigure(self._fx_badge_id, state="hidden")
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)

    def _hide_fx(self) -> None:
        for item_id in (self._fx_inner_id, self._fx_arc_a_id, self._fx_arc_b_id):
            if item_id is not None and self.canvas is not None:
                try:
                    self.canvas.itemconfigure(item_id, state="hidden")
                except Exception:
                    logger.debug("Best-effort step failed; continuing.", exc_info=True)

    def _reset_to_resting_orb(self, colour: str, preserve_frame: bool = False) -> None:
        if self.canvas is None:
            return
        cx, cy = self._orb_center()
        state_key = self._state_anim_key()
        if not preserve_frame:
            frame_list = self._ensure_state_frames(state_key)
            self._frame_cursor = 0.0
            self._phase = 0.0
            if frame_list and (self._frame_idx != 0 or state_key != self._active_frame_state):
                self._frame_idx = 0
                self._active_frame_state = state_key
                try:
                    self.canvas.itemconfigure(self._logo_id, image=frame_list[0])
                except Exception:
                    logger.debug("Best-effort step failed; continuing.", exc_info=True)
            else:
                self._frame_idx = 0
        self._hide_fx()
        self._update_badge(cx, cy)
        try:
            r = ORB_SIZE / 2 - 2
            self.canvas.coords(self._rim_id, cx - r, cy - r, cx + r, cy + r)
            rim_w = 2 if (self._attention_active or (self._focus_active and self._state == "idle")) else 1
            self.canvas.itemconfigure(self._rim_id, outline=colour, width=rim_w)
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)

    def _step_settle_back(self, colour: str) -> None:
        """Ease the 3D knot back to resting frame 0 over ~200 ms."""
        if self.canvas is None:
            self._settling = False
            return
        frame_list = self._ensure_state_frames(self._settle_from_state)
        total = len(frame_list)
        self._settle_step += 1
        t = min(1.0, self._settle_step / max(1, self._settle_total_steps))
        if t >= 1.0 or not total:
            self._settling = False
            self._reset_to_resting_orb(colour, preserve_frame=False)
            return
        eased = 1.0 - (1.0 - t) ** 3
        start_idx = self._settle_from_idx % total
        delta = (-start_idx) if start_idx <= total // 2 else (total - start_idx)
        idx = int(round(start_idx + delta * eased)) % total
        self._frame_idx = idx
        self._frame_cursor = float(idx)
        try:
            self.canvas.itemconfigure(self._logo_id, image=frame_list[idx])
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)
        cx, cy = self._orb_center()
        self._hide_fx()
        self._update_badge(cx, cy)

    def _advance_knot_frame(self, state_key: str, eff_speed: float) -> None:
        frame_list = self._ensure_state_frames(state_key)
        if not frame_list or self.canvas is None:
            return
        self._frame_cursor = (
            self._frame_cursor + max(0.5, eff_speed * 0.7)
        ) % len(frame_list)
        next_idx = int(self._frame_cursor) % len(frame_list)
        if next_idx != self._frame_idx or state_key != self._active_frame_state:
            self._frame_idx = next_idx
            self._active_frame_state = state_key
            try:
                self.canvas.itemconfigure(
                    self._logo_id, image=frame_list[self._frame_idx])
            except Exception:
                logger.debug("Best-effort step failed; continuing.", exc_info=True)

    def _set_ring(self, item_id, cx: float, cy: float, r: float, **kwargs) -> None:
        if item_id is None or self.canvas is None:
            return
        try:
            self.canvas.coords(item_id, cx - r, cy - r, cx + r, cy + r)
            self.canvas.itemconfigure(item_id, **kwargs)
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)

    def _animate_fx(self, cx: float, cy: float, colour: str) -> None:
        if self.canvas is None:
            return
        self._update_badge(cx, cy)
        if self._state in ("listening", "calibrating", "recognizing"):
            pulse_prog = (self._phase * 0.85) % 1.0
            inner_r = 16.0 + pulse_prog * 14.5
            inner_w = 2 if self._audio_level > 0.25 else 1
            self._set_ring(
                self._fx_inner_id, cx, cy, inner_r,
                outline=colour, width=inner_w, state="normal",
            )
            if self._state == "recognizing":
                self._set_ring(
                    self._fx_arc_a_id, cx, cy, ORB_SIZE / 2 - 4,
                    start=-(self._phase * 260.0) % 360.0, extent=135.0,
                    outline="#FFE0B2", width=2, state="normal",
                )
            else:
                self._set_ring(self._fx_arc_a_id, cx, cy, ORB_SIZE / 2 - 4, state="hidden")
            self._set_ring(self._fx_arc_b_id, cx, cy, ORB_SIZE / 2 - 8, state="hidden")
            swell = math.sin(self._phase * 2.2) * 0.7 + self._audio_level * 2.4
            rim_w = 2 if (self._audio_level > 0.25 or self._attention_active) else 1
            self._set_ring(
                self._rim_id, cx, cy, (ORB_SIZE / 2 - 2) + swell,
                outline=colour, width=rim_w,
            )
            return

        if self._state == "processing":
            style = _TOOL_CATEGORY_STYLE.get(self._activity_category)
            arc_a_colour = style[1] if style else "#8CC8FF"
            arc_b_colour = style[2] if style else "#CBE7FF"
            ang_speed = style[3] if style else 155.0
            if self._activity_category == "browser":
                self._set_ring(
                    self._fx_inner_id, cx, cy,
                    18.0 + (self._phase * 0.9 % 1.0) * 9.0,
                    outline=arc_a_colour, width=1, state="normal",
                )
            else:
                self._set_ring(self._fx_inner_id, cx, cy, 20.0, state="hidden")
            self._set_ring(
                self._fx_arc_a_id, cx, cy, ORB_SIZE / 2 - 3.5,
                start=-(self._phase * ang_speed) % 360.0,
                extent=88.0 if self._activity_category == "code" else 112.0,
                outline=arc_a_colour, width=2, state="normal",
            )
            self._set_ring(
                self._fx_arc_b_id, cx, cy, ORB_SIZE / 2 - 7.5,
                start=(self._phase * (ang_speed + 65.0)) % 360.0,
                extent=96.0 if self._activity_category == "code" else 72.0,
                outline=arc_b_colour, width=2, state="normal",
            )
            swell = math.sin(self._phase * 1.8) * 0.45
            self._set_ring(
                self._rim_id, cx, cy, (ORB_SIZE / 2 - 2) + swell,
                outline=colour, width=2 if self._attention_active else 1,
            )
            return

        if self._state == "speaking":
            self._set_ring(self._fx_inner_id, cx, cy, 20.0, state="hidden")
            cadence = 0.35 + 0.65 * max(
                self._audio_level, 0.25 + 0.25 * abs(math.sin(self._phase * 3.1))
            )
            span = 34.0 + 62.0 * min(1.0, cadence)
            arc_r = ORB_SIZE / 2 - 4.5 + self._audio_level * 1.6
            self._set_ring(
                self._fx_arc_a_id, cx, cy, arc_r,
                start=180.0 - span / 2.0, extent=span,
                outline="#7BD9AE", width=2, state="normal",
            )
            self._set_ring(
                self._fx_arc_b_id, cx, cy, arc_r,
                start=-span / 2.0, extent=span,
                outline="#A5EBD0", width=2, state="normal",
            )
            swell = math.sin(self._phase * 2.6) * 0.6 + self._audio_level * 2.2
            rim_w = 2 if (self._audio_level > 0.2 or self._attention_active) else 1
            self._set_ring(
                self._rim_id, cx, cy, (ORB_SIZE / 2 - 2) + swell,
                outline=colour, width=rim_w,
            )
            return

        if self._state == "error":
            self._set_ring(self._fx_arc_a_id, cx, cy, ORB_SIZE / 2 - 4, state="hidden")
            self._set_ring(self._fx_arc_b_id, cx, cy, ORB_SIZE / 2 - 8, state="hidden")
            beat = abs(math.sin(self._phase * 3.0))
            self._set_ring(
                self._fx_inner_id, cx, cy, 21.0 + beat * 8.5,
                outline="#E2705F", width=2, state="normal",
            )
            self._set_ring(
                self._rim_id, cx, cy, (ORB_SIZE / 2 - 2) + beat * 1.4,
                outline=colour, width=2,
            )

    def _tick(self) -> None:
        self._tick_job = None
        if self.window is None:
            return

        if self._message and time.monotonic() >= self._message_until:
            self._message = ""
            self._update_expansion()
            self._paint_static()

        # Smooth vocal envelope decay so audio-reactive pulses settle softly.
        if self._target_audio_level > 0.0:
            self._audio_level = max(self._target_audio_level, self._audio_level * 0.85)
        else:
            self._audio_level = self._audio_level * 0.80
        if self._audio_level < 0.01:
            self._audio_level = 0.0

        if self._visible and self.canvas is not None:
            _title, _subtitle, colour, speed = self._current_look()
            cx, cy = self._orb_center()
            state_key = self._state_anim_key()

            if self._settling and self._state == "idle" and not self._reduced_motion:
                self._step_settle_back(colour)
            elif self._is_stationary():
                self._reset_to_resting_orb(colour)
            elif self._state == "error":
                self._phase += TICK_MS / 1000.0 * speed
                # Keep knot grounded on resting frame while pulsing alert ring.
                frame_list = self._ensure_state_frames(state_key)
                if frame_list and self._frame_idx != 0:
                    self._frame_idx = 0
                    self._frame_cursor = 0.0
                    try:
                        self.canvas.itemconfigure(self._logo_id, image=frame_list[0])
                    except Exception:
                        logger.debug("Best-effort step failed; continuing.", exc_info=True)
                self._animate_fx(cx, cy, colour)
            else:
                reactive_boost = (
                    1.0 + self._audio_level * 1.4
                    if self._state in ("listening", "calibrating", "recognizing", "speaking")
                    else 1.0
                )
                eff_speed = speed * reactive_boost
                self._phase += TICK_MS / 1000.0 * eff_speed
                self._advance_knot_frame(state_key, eff_speed)
                self._animate_fx(cx, cy, colour)

        self._schedule_tick()

    # -- Quick-Ask helpers -------------------------------------------------

    def _set_entry_placeholder(self, active: bool) -> None:
        if self._ask_entry is None:
            return
        try:
            self._ask_entry.delete(0, tk.END)
            if active:
                self._ask_entry.insert(0, QUICK_ASK_PLACEHOLDER)
                self._ask_entry.configure(fg=SUBTITLE_COLOUR)
            else:
                self._ask_entry.configure(fg=TITLE_COLOUR)
            self._placeholder_active = active
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)

    def _on_entry_key(self, event=None) -> None:
        if not self._placeholder_active:
            return
        if event is not None and not (getattr(event, "char", "") and event.char.isprintable()):
            return
        self._set_entry_placeholder(active=False)

    def _on_escape(self) -> None:
        if self._quick_ask_open:
            self.close_quick_ask()
        elif self._has_active_message():
            self.dismiss_message()

    def _on_entry_history(self, delta: int) -> str:
        if self._ask_entry is None or not self._history:
            return "break"
        if delta < 0:
            if self._history_idx == -1:
                self._history_draft = "" if self._placeholder_active else (self._ask_entry.get() or "")
                next_idx = len(self._history) - 1
            else:
                next_idx = max(0, self._history_idx - 1)
        else:
            if self._history_idx == -1:
                return "break"
            next_idx = self._history_idx + 1
            if next_idx >= len(self._history):
                self._history_idx = -1
                draft = self._history_draft
                self._history_draft = ""
                if draft:
                    self._set_entry_placeholder(active=False)
                    self._ask_entry.delete(0, tk.END)
                    self._ask_entry.insert(0, draft)
                    self._ask_entry.icursor(tk.END)
                else:
                    self._set_entry_placeholder(active=True)
                return "break"
        self._history_idx = next_idx
        self._set_entry_placeholder(active=False)
        self._ask_entry.delete(0, tk.END)
        self._ask_entry.insert(0, self._history[next_idx])
        self._ask_entry.icursor(tk.END)
        return "break"

    def _on_entry_submit(self, _event=None) -> str:
        text = ""
        if self._ask_entry is not None and not self._placeholder_active:
            try:
                text = self._ask_entry.get()
            except Exception:
                text = ""
        self._submit_quick_ask(text)
        return "break"

    def _submit_quick_ask(self, text: str) -> None:
        cmd = (text or "").strip()
        self.close_quick_ask()
        if not cmd:
            return
        if not self._history or self._history[-1] != cmd:
            self._history.append(cmd)
            if len(self._history) > 25:
                del self._history[0]
        self._history_idx = -1
        self._history_draft = ""
        if self.on_submit:
            try:
                self.on_submit(cmd)
            except Exception:
                logger.debug("Presence orb Quick-Ask submit failed", exc_info=True)

    # -- interaction -------------------------------------------------------

    def _on_enter(self, _event=None) -> None:
        if self._hovered:
            return
        self._hovered = True
        self._update_expansion()
        self._paint_static()

    def _on_leave(self, event=None) -> None:
        if not self._hovered:
            return
        # Ignore pointer transitions moving into child widgets inside the pill.
        if event is not None and hasattr(self.window, "winfo_containing"):
            try:
                target = self.window.winfo_containing(event.x_root, event.y_root)
                if target is not None and (
                    target is self.canvas
                    or target is self._ask_entry
                    or target is self.window
                    or target in self._pill_buttons
                ):
                    return
            except Exception:
                logger.debug("Best-effort step failed; continuing.", exc_info=True)
        self._hovered = False
        self._update_expansion()
        self._paint_static()

    def _drag_start(self, event) -> None:
        self._drag_offset = (event.x_root - self.window.winfo_x(),
                             event.y_root - self.window.winfo_y())
        self._drag_start_pos = (event.x_root, event.y_root)
        self._did_drag = False

    def _drag_move(self, event) -> None:
        if not self._drag_offset:
            return
        if not self._did_drag:
            if self._drag_start_pos:
                delta_px = abs(event.x_root - self._drag_start_pos[0]) + abs(
                    event.y_root - self._drag_start_pos[1]
                )
                if delta_px < DRAG_THRESHOLD_PX:
                    return
            self._did_drag = True
            self._anchor_x = None
        dx, dy = self._drag_offset
        w = self._current_width()
        try:
            self.window.geometry(f"{w}x{HEIGHT}+{event.x_root - dx}+{event.y_root - dy}")
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)

    def _drag_end(self, _event) -> None:
        if not self._drag_offset or self.window is None:
            return
        moved = self._did_drag
        self._drag_offset = None
        self._drag_start_pos = None
        self._did_drag = False
        if not moved:
            if self._state == "speaking" and self.on_interrupt is not None:
                try:
                    self.on_interrupt()
                except Exception:
                    logger.debug("Presence orb interrupt callback failed", exc_info=True)
                self.set_message("Stopped", seconds=1.5)
                return
            if self._attention_active and self.on_open is not None:
                self._open()
                return
            self.toggle_quick_ask()
            return
        try:
            orb_x = self.window.winfo_x()
            if self._is_expanded and self._pill_on_left_active:
                orb_x += self._current_width() - ORB_SIZE
            self._anchor_x = orb_x if self._is_expanded else None
            position = [orb_x, self.window.winfo_y()]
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
        self.close_quick_ask()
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
                logger.debug(f"Presence orb could not quit {PRODUCT}", exc_info=True)
