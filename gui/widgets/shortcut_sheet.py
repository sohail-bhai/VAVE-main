"""Read-only Ctrl+/ sheet: the global hotkeys, and the words VAVE answers to.

Hotkey rows come from `assistant.hotkeys.shortcut_rows()`, the same names the
keyboard hook registers, with the push-to-talk combination read from settings
at the moment the sheet opens. The phrase rows below are the pointing and
walkthrough commands, which are otherwise only in the README: a command
nobody can find is a command that does not exist.
"""
from __future__ import annotations

from assistant.identity import PRODUCT
import customtkinter as ctk

from gui import a11y, theme

# (what to say or type, what it does). Deliberately short: this is a reminder,
# not the manual.
PHRASE_ROWS = (
    ("/point Save", "Point the orb at a label on screen"),
    ("point it out / do it", f"Answer {PRODUCT}'s \"point or do it\" question"),
    ("click it", "Press the spot the pointer just found"),
    ("walk me through ...", "Start a step-by-step walkthrough"),
    ("next / back / repeat / stop", "Drive a running walkthrough"),
    ("resume", "Pick up the walkthrough you left"),
    ("/teach <title> ... /teach done", "Save your own walkthrough"),
)


class ShortcutSheet(ctk.CTkToplevel):
    """Modal list of global shortcuts. Nothing here changes a setting."""

    def __init__(self, parent):
        super().__init__(parent)
        # Laid out while still hidden: a light-theme Toplevel that maps
        # early is a white rectangle in the top-left corner first.
        self.withdraw()
        from assistant.command_shortcuts import shortcut_rows as personal_rows

        # The person's own phrases, newest first. Read before the geometry so
        # the window is tall enough for them instead of clipping the last row.
        mine = personal_rows(limit=5)
        self.title("Keyboard shortcuts")
        self.geometry(f"560x{520 + 26 * len(mine)}")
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
            self._row(combo, what)

        if mine:
            ctk.CTkLabel(self, text="Your shortcuts",
                         font=theme.font(13, "bold"),
                         text_color=theme.TEXT_PRIMARY,
                         anchor="w").pack(fill="x", padx=20, pady=(12, 2))
            for trigger, expansion in mine:
                self._row(trigger, f"runs: {expansion}", accent=False)
            ctk.CTkLabel(self, text="All of them: say or type 'list my shortcuts'",
                         font=theme.font(10), anchor="w",
                         text_color=theme.TEXT_MUTED).pack(fill="x", padx=20,
                                                           pady=(0, 2))

        ctk.CTkLabel(self, text="Say or type",
                     font=theme.font(13, "bold"),
                     text_color=theme.TEXT_PRIMARY,
                     anchor="w").pack(fill="x", padx=20, pady=(12, 2))
        for said, what in PHRASE_ROWS:
            self._row(said, what, accent=False)
        a11y.reveal(self)

    def _row(self, combo, what, accent=True):
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=20, pady=3)
        ctk.CTkLabel(row, text=combo, width=200, anchor="w",
                     font=theme.font(12, "bold") if accent
                     else theme.font(12),
                     text_color=theme.ACCENT_DEEP if accent
                     else theme.TEXT_PRIMARY).pack(side="left")
        ctk.CTkLabel(row, text=what, anchor="w",
                     font=theme.font(12),
                     text_color=theme.TEXT_PRIMARY).pack(side="left", fill="x")
