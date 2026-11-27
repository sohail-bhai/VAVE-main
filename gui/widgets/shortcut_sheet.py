"""Read-only Ctrl+/ sheet of the global hotkeys.

Rows come from `assistant.hotkeys.shortcut_rows()`, the same names the
keyboard hook registers, with the push-to-talk combination read from
settings at the moment the sheet opens.
"""
from __future__ import annotations

import customtkinter as ctk

from gui import theme


class ShortcutSheet(ctk.CTkToplevel):
    """Modal list of global shortcuts. Nothing here changes a setting."""

    def __init__(self, parent):
        super().__init__(parent)
        self.title("Keyboard shortcuts")
        self.geometry("560x340")
        self.configure(fg_color=theme.CARD_BG)
        self.transient(parent)
        self.grab_set()
        self.bind("<Escape>", lambda e: self.destroy())

        from assistant.hotkeys import shortcut_rows

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=20, pady=(16, 8))
        ctk.CTkLabel(header, text="Keyboard shortcuts",
                     font=theme.font(16, "bold"),
                     text_color=theme.TEXT_PRIMARY).pack(side="left")
        ctk.CTkLabel(header, text="ESC to close",
                     font=theme.font(10),
                     text_color=theme.TEXT_MUTED).pack(side="right")

        for combo, what in shortcut_rows():
            row = ctk.CTkFrame(self, fg_color="transparent")
            row.pack(fill="x", padx=20, pady=4)
            ctk.CTkLabel(row, text=combo, width=180, anchor="w",
                         font=theme.font(12, "bold"),
                         text_color=theme.ACCENT_DEEP).pack(side="left")
            ctk.CTkLabel(row, text=what, anchor="w",
                         font=theme.font(12),
                         text_color=theme.TEXT_PRIMARY).pack(side="left", fill="x")
