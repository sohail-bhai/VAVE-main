"""Drag a box over the screen and hand the rectangle back.

The window that does this is a full-screen, dimmed, top-most sheet with a
crosshair. Release the mouse to finish, Escape or right-click to cancel. It
destroys itself before the callback runs, so the box the user drew is not in
the screenshot they just asked VAVE to read.
"""
from __future__ import annotations

from assistant.identity import PRODUCT
import logging
import tkinter as tk
from typing import Callable, Optional

from gui import theme

logger = logging.getLogger(__name__)

MIN_SIZE = 8
DIM_ALPHA = 0.35
RECT_COLOUR = "#FFB454"
HINT_COLOUR = "#FDF1E3"


class RegionSelector:
    """One selector per request; it removes itself when it finishes."""

    def __init__(self, master: tk.Misc,
                 on_done: Callable[[tuple], None],
                 on_cancel: Optional[Callable[[], None]] = None):
        self.master = master
        self.on_done = on_done
        self.on_cancel = on_cancel
        self.window: Optional[tk.Toplevel] = None
        self._canvas = None
        self._rect_id = None
        self._size_label = None
        self._start = None
        self._finished = False
        self._build()

    def _build(self) -> None:
        window = tk.Toplevel(self.master)
        # Hidden first, so the sheet cannot appear as an unpainted light
        # rectangle at the top-left before its canvas and alpha are set.
        window.withdraw()
        window.overrideredirect(True)
        window.attributes("-topmost", True)
        try:
            window.attributes("-alpha", DIM_ALPHA)
        except tk.TclError:
            # Older builds ignore alpha; the sheet is then fully opaque,
            # which still works, it just hides the screen behind it.
            pass
        window.configure(bg="#0E0B08")

        width = window.winfo_screenwidth()
        height = window.winfo_screenheight()
        window.geometry(f"{width}x{height}+0+0")

        canvas = tk.Canvas(window, bg="#0E0B08", highlightthickness=0, bd=0,
                           cursor="crosshair")
        canvas.pack(fill="both", expand=True)
        canvas.create_text(
            width // 2, 46, text=f"Drag a box over what {PRODUCT} should look at",
            fill=HINT_COLOUR, font=theme.font(15, "bold"))
        canvas.create_text(
            width // 2, 72,
            text="Esc or right-click to cancel",
            fill="#C2AE9A", font=theme.font(10))

        canvas.bind("<ButtonPress-1>", self._press)
        canvas.bind("<B1-Motion>", self._drag)
        canvas.bind("<ButtonRelease-1>", self._release)
        canvas.bind("<Button-3>", lambda _event: self.cancel())
        window.bind("<Escape>", lambda _event: self.cancel())

        self.window = window
        self._canvas = canvas
        try:
            window.deiconify()
            window.lift()
            window.focus_force()
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)

    # -- drawing -----------------------------------------------------------

    def _press(self, event) -> None:
        self._start = (event.x_root, event.y_root)
        if self._rect_id is None:
            self._rect_id = self._canvas.create_rectangle(
                event.x, event.y, event.x, event.y, outline=RECT_COLOUR,
                width=2)
        else:
            self._canvas.coords(self._rect_id, event.x, event.y,
                                event.x, event.y)
        if self._size_label is None:
            self._size_label = self._canvas.create_text(
                event.x, event.y, anchor="sw", text="", fill=HINT_COLOUR,
                font=theme.font(10))

    def _drag(self, event) -> None:
        if self._start is None or self._rect_id is None:
            return
        x0, y0 = self._start
        self._canvas.coords(self._rect_id, x0, y0, event.x_root, event.y_root)
        self._canvas.coords(self._size_label, event.x_root,
                            max(0, event.y_root - 8))
        self._canvas.itemconfigure(
            self._size_label,
            text=f"{abs(event.x_root - x0)} x {abs(event.y_root - y0)}")

    def _release(self, event) -> None:
        if self._start is None:
            return
        x0, y0 = self._start
        x1, y1 = event.x_root, event.y_root
        if abs(x1 - x0) < MIN_SIZE or abs(y1 - y0) < MIN_SIZE:
            self.cancel()
            return
        self._finish((min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)))

    # -- ending ------------------------------------------------------------

    def _destroy(self) -> None:
        if self.window is not None:
            try:
                self.window.destroy()
            except Exception:
                logger.debug("Best-effort step failed; continuing.", exc_info=True)
            self.window = None

    def _finish(self, bbox: tuple) -> None:
        if self._finished:
            return
        self._finished = True
        self._destroy()
        try:
            self.on_done(bbox)
        except Exception:
            logger.exception("Point-and-ask handler failed")

    def cancel(self) -> None:
        if self._finished:
            return
        self._finished = True
        self._destroy()
        if self.on_cancel:
            try:
                self.on_cancel()
            except Exception:
                logger.exception("Point-and-ask cancel handler failed")
