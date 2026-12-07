"""The highlight ring a walkthrough draws around a control.

A walkthrough step can name a button ("Save", "File") and VAVE finds it with
the same OCR/UIA search the click tools use, then draws a ring around it. The
window is a full-screen, top-most Toplevel whose background is a colour key,
so the ring floats over the desktop and the empty part passes clicks through.

It never takes focus and never clicks: a walkthrough shows, it does not act on
the control it is pointing at.
"""
from __future__ import annotations

import logging
import tkinter as tk
from typing import Optional

from gui import theme
from gui.overlay import _round_rect

logger = logging.getLogger(__name__)

KEY_COLOUR = "#010204"
RING_COLOUR = "#FFB454"
TEXT_COLOUR = "#FFE9CC"
WIDTH = 248
HEIGHT = 62
PAD_X = 10
PAD_Y = 8

GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000


def _virtual_bounds(window: tk.Toplevel):
    """Origin and size of the whole desktop, all monitors included."""
    try:
        import ctypes
        metric = ctypes.windll.user32.GetSystemMetrics
        bounds = tuple(metric(index) for index in (76, 77, 78, 79))
        if bounds[2] > 0 and bounds[3] > 0:
            return bounds
    except (AttributeError, OSError):
        pass
    try:
        return (window.winfo_vrootx(), window.winfo_vrooty(),
                window.winfo_vrootwidth(), window.winfo_vrootheight())
    except Exception:
        return (0, 0, window.winfo_screenwidth(), window.winfo_screenheight())


def _place_ring(point, origin, size=(WIDTH, HEIGHT)):
    """Window-local top-left for a ring centred on a screen point.

    ``origin`` is (x, y, width, height) of the virtual desktop. Without the
    offset, a control on a monitor left or above the primary one would be
    clamped onto the primary screen.
    """
    x, y = float(point[0]), float(point[1])
    origin_x, origin_y, width, height = origin
    ring_w, ring_h = size
    left = x - origin_x - ring_w / 2
    top = y - origin_y - ring_h / 2
    left = max(PAD_X, min(left, width - ring_w - PAD_X))
    top = max(PAD_Y, min(top, height - ring_h - PAD_Y))
    return left, top


def _make_click_through(window: tk.Toplevel) -> None:
    """Never swallow a click, even on the ring itself.

    A colour-key window is only click-through where the key colour is, and
    the ring is not that colour. WS_EX_TRANSPARENT makes the whole overlay
    pass the mouse to whatever is underneath; WS_EX_TOOLWINDOW keeps a
    full-screen helper out of Alt-Tab.
    """
    try:
        import ctypes
        user32 = ctypes.windll.user32
        hwnd = user32.GetParent(window.winfo_id()) or window.winfo_id()
        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE,
                              style | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)
    except Exception:
        logger.debug("Halo click-through unavailable", exc_info=True)


class GuidanceHalo:
    """One reusable ring per dashboard."""

    def __init__(self, master: tk.Misc):
        self.master = master
        self.window: Optional[tk.Toplevel] = None
        self.canvas: Optional[tk.Canvas] = None
        self._bounds = None

    # -- lifecycle ---------------------------------------------------------

    def _build(self) -> bool:
        try:
            window = tk.Toplevel(self.master)
            # Never mapped while it is being configured.
            window.withdraw()
            window.overrideredirect(True)
            window.attributes("-topmost", True)
            try:
                window.attributes("-transparentcolor", KEY_COLOUR)
            except tk.TclError:
                pass
            # Cover the whole virtual desktop, not just the primary screen.
            self._bounds = _virtual_bounds(window)
            origin_x, origin_y, width, height = self._bounds
            window.geometry(f"{width}x{height}+{origin_x}+{origin_y}")
            window.configure(bg=KEY_COLOUR)

            canvas = tk.Canvas(window, bg=KEY_COLOUR, bd=0,
                               highlightthickness=0)
            canvas.pack(fill="both", expand=True)
            _make_click_through(window)

            self.window = window
            self.canvas = canvas
            return True
        except Exception:
            logger.exception("Guidance highlight could not be created")
            self.window = None
            self.canvas = None
            return False

    def hide(self) -> None:
        if self.window is None:
            return
        try:
            self.window.withdraw()
        except Exception:
            logger.debug("Guidance highlight could not be hidden",
                         exc_info=True)

    def stop(self) -> None:
        if self.window is not None:
            try:
                self.window.destroy()
            except Exception:
                logger.debug("Best-effort step failed; continuing.", exc_info=True)
            self.window = None
            self.canvas = None

    # -- drawing -----------------------------------------------------------

    def show_arrow(self, start, point) -> None:
        if self.window is None and not self._build():
            return
        x, y = self._bounds[:2]
        line = (start[0] - x, start[1] - y, point[0] - x, point[1] - y)
        self.canvas.delete("all")
        self.canvas.create_line(*line, fill="#241C14", width=10,
                                arrow=tk.LAST, arrowshape=(18, 22, 9))
        self.canvas.create_line(*line, fill=RING_COLOUR, width=5,
                                arrow=tk.LAST, arrowshape=(15, 19, 7))
        self.window.deiconify()
        self.window.lift()

    def show(self, text: str, point) -> None:
        """Ring the control at ``point`` (a screen coordinate pair)."""
        if self.window is None and not self._build():
            return
        try:
            x, y = float(point[0]), float(point[1])
        except (TypeError, ValueError, IndexError):
            self.hide()
            return

        canvas = self.canvas
        canvas.delete("all")

        if self._bounds is None:
            self._bounds = _virtual_bounds(self.window)
        left, top = _place_ring((x, y), self._bounds)

        _round_rect(canvas, left, top, left + WIDTH, top + HEIGHT, 18,
                    fill=KEY_COLOUR, outline=RING_COLOUR, width=3)
        label_y = top - 8
        anchor = "s"
        if label_y < 18:
            label_y = top + 16
            anchor = "n"
        label = canvas.create_text(left + WIDTH / 2, label_y, text=text,
                                   fill=TEXT_COLOUR, anchor=anchor,
                                   font=theme.font(11, "bold"))
        # The caption sits over whatever page the user is on. A small dark
        # plate keeps it readable instead of blending into the text behind.
        box = canvas.bbox(label)
        if box:
            plate = _round_rect(canvas, box[0] - 7, box[1] - 3,
                                box[2] + 7, box[3] + 3, 8,
                                fill="#1C1611", outline="#3B2C21", width=1)
            canvas.tag_lower(plate)
            canvas.tag_raise(label)

        try:
            self.window.deiconify()
            self.window.attributes("-topmost", True)
            self.window.lift()
        except Exception:
            logger.debug("Guidance highlight could not be shown",
                         exc_info=True)
