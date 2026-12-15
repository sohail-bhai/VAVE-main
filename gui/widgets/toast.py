"""A short toast with an Undo button, shown after an undoable action."""

from __future__ import annotations

import logging

import customtkinter as ctk

from gui import theme

logger = logging.getLogger(__name__)

DEFAULT_MS = 9000


class UndoToast:
    """One small bar near the bottom of the window. Closes itself after a while."""

    def __init__(self, parent, description, on_undo, duration_ms=DEFAULT_MS):
        self._job = None
        self._on_undo = on_undo
        self.frame = ctk.CTkFrame(
            parent,
            fg_color=theme.CARD_BG,
            corner_radius=theme.RADIUS,
            border_width=1,
            border_color=theme.CARD_BORDER,
        )
        ctk.CTkLabel(
            self.frame,
            text=f"Done \u2014 {description}"[:90],
            font=theme.font(11),
            text_color=theme.TEXT_PRIMARY,
        ).pack(side="left", padx=(12, 8), pady=8)
        self.button = ctk.CTkButton(
            self.frame,
            text="Undo",
            width=64,
            height=26,
            font=theme.font(11, "bold"),
            fg_color=theme.ACCENT,
            hover_color=theme.ACCENT_DEEP,
            text_color=theme.ON_ACCENT,
            command=self._undo,
        )
        self.button.pack(side="right", padx=(0, 8), pady=8)
        ctk.CTkButton(
            self.frame,
            text="x",
            width=24,
            height=26,
            fg_color="transparent",
            hover_color=theme.SURFACE_SUBTLE,
            text_color=theme.TEXT_MUTED,
            command=self.close,
        ).pack(side="right", padx=(0, 4), pady=8)
        self.frame.place(relx=0.5, rely=0.97, anchor="s")
        try:
            self._job = parent.after(duration_ms, self.close)
        except Exception:
            self._job = None

    def _undo(self):
        callback = self._on_undo
        self.close()
        if callback:
            callback()

    def close(self):
        job = self._job
        self._job = None
        if job is not None:
            try:
                self.frame.after_cancel(job)
            except Exception:
                logger.debug("Toast timer already gone", exc_info=True)
        try:
            self.frame.destroy()
        except Exception:
            logger.debug("Toast frame already gone", exc_info=True)
