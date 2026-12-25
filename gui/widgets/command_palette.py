"""
Global Command Palette modal (Ctrl+K / ⌘K).
Allows natural language input and one-click execution of suggestions.
"""
from __future__ import annotations

from assistant.identity import PRODUCT
import customtkinter as ctk
from typing import Callable
from gui import a11y, icons, theme
import logging

logger = logging.getLogger(__name__)

# Fixed examples, shown when there is no history yet.
_SUGGESTIONS = [
    ("Continue my project", "play"),
    ("Find my presentation", "slides"),
    ("Check my emails", "mail"),
    ("Research something online", "search"),
    ("Send this file to my phone", "phone"),
    ("Find a free time for a meeting tomorrow", "calendar"),
]


class CommandPalette(ctk.CTkToplevel):
    def __init__(self, parent, on_execute: Callable[[str], None]):
        super().__init__(parent)
        # Laid out while still hidden: a light-theme Toplevel that maps
        # early is a white rectangle in the top-left corner first.
        self.withdraw()
        self.on_execute = on_execute

        self.title(f"Ask {PRODUCT}")
        self.geometry("540x380")
        self.resizable(False, False)
        self.configure(fg_color=theme.CARD_BG)

        # Center over parent
        self.transient(parent)
        self.grab_set()

        # Center calculation
        parent_x = parent.winfo_rootx()
        parent_y = parent.winfo_rooty()
        parent_w = parent.winfo_width()
        parent_h = parent.winfo_height()
        x = parent_x + (parent_w // 2) - 270
        y = parent_y + (parent_h // 2) - 190
        self.geometry(f"+{max(10, x)}+{max(10, y)}")

        # Container
        main_frame = ctk.CTkFrame(self, fg_color=theme.CARD_BG, corner_radius=theme.RADIUS)
        main_frame.pack(fill="both", expand=True, padx=20, pady=20)

        # Header
        header = ctk.CTkFrame(main_frame, fg_color="transparent")
        header.pack(fill="x", pady=(0, 14))

        self._glyphs = []
        spark = icons.image("sparkle", theme.ICON_LG, theme.ACCENT_DEEP)
        self._glyphs.append(spark)
        sparkle = ctk.CTkLabel(
            header,
            image=spark,
            text="" if spark else "*",
            font=theme.font(16, "bold"),
            text_color=theme.ACCENT_DEEP,
        )
        sparkle.pack(side="left", padx=(0, 6))

        title = ctk.CTkLabel(
            header,
            text="What would you like me to do?",
            font=theme.font(16, "bold"),
            text_color=theme.TEXT_PRIMARY,
        )
        title.pack(side="left")

        esc_hint = ctk.CTkLabel(
            header,
            text="ESC to close",
            font=theme.font(10),
            text_color=theme.TEXT_MUTED,
        )
        esc_hint.pack(side="right")

        # Input field
        input_container = ctk.CTkFrame(
            main_frame,
            fg_color=theme.MAIN_BG,
            corner_radius=theme.RADIUS,
            border_width=1,
            border_color=theme.CARD_BORDER,
        )
        input_container.pack(fill="x", pady=(0, 16))

        self.entry = ctk.CTkEntry(
            input_container,
            placeholder_text="Tell me in your own words...",
            placeholder_text_color=theme.TEXT_MUTED,
            font=theme.font(13),
            fg_color="transparent",
            border_width=0,
            height=42,
            text_color=theme.TEXT_PRIMARY,
        )
        self.entry.pack(side="left", fill="x", expand=True, padx=12)
        self.entry.focus_set()
        self.entry.bind("<Return>", lambda e: self._submit())
        self.entry.bind("<KeyRelease>", lambda e: self._refresh_suggestions())
        self.bind("<Escape>", lambda e: self.destroy())

        send_glyph = icons.image("send", theme.ICON, theme.ON_ACCENT)
        self._glyphs.append(send_glyph)
        submit_btn = ctk.CTkButton(
            input_container,
            image=send_glyph,
            text="" if send_glyph else "Go",
            font=theme.font(12, "bold"),
            width=34,
            height=34,
            corner_radius=17,
            fg_color=theme.ACCENT,
            hover_color=theme.ACCENT_HOVER,
            text_color=theme.ON_ACCENT,
            command=self._submit,
        )
        submit_btn.pack(side="right", padx=6, pady=5)
        a11y.name_button(submit_btn, "Send")

        # Suggestions list
        self._suggestions_frame = main_frame
        self._suggestions_label = ctk.CTkLabel(
            main_frame,
            text="Try something like:",
            font=theme.font(11, "bold"),
            text_color=theme.TEXT_MUTED,
            anchor="w",
        )
        self._suggestions_label.pack(fill="x", pady=(0, 8))

        self._suggestion_buttons = []
        self._refresh_suggestions()
        a11y.reveal(self)

    def _suggestions(self):
        """Recent commands first, then the fixed examples."""
        from gui import palette_memory
        typed = self.entry.get().strip()
        recents = palette_memory.suggest(typed)
        if typed:
            return recents or []
        return (recents + [s for s, _ in _SUGGESTIONS
                           if s not in recents])[:8]

    def _refresh_suggestions(self):
        for btn in self._suggestion_buttons:
            try:
                btn.destroy()
            except Exception:
                logger.debug("Best-effort step failed; continuing.", exc_info=True)
        self._suggestion_buttons.clear()
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return
        typed = self.entry.get().strip()
        if self._suggestions_label:
            try:
                self._suggestions_label.configure(
                    text="Your recent commands:" if typed
                    else "Try something like:")
            except Exception:
                logger.debug("Best-effort step failed; continuing.", exc_info=True)
        for text in self._suggestions():
            icon_name = next((n for s, n in _SUGGESTIONS if s == text), "sparkle")
            glyph = icons.image(icon_name, theme.ICON_SM, theme.TEXT_MUTED)
            self._glyphs.append(glyph)
            btn = ctk.CTkButton(
                self._suggestions_frame,
                image=glyph,
                compound="left",
                text=f"   {text}" if glyph else f"  {text}",
                font=theme.font(12),
                fg_color="transparent",
                hover_color=theme.MAIN_BG,
                text_color=theme.TEXT_PRIMARY,
                anchor="w",
                height=32,
                corner_radius=8,
                command=lambda t=text: self._execute_suggestion(t),
            )
            btn.pack(fill="x", pady=2)
            self._suggestion_buttons.append(btn)

    def _submit(self):
        cmd = self.entry.get().strip()
        if cmd:
            from gui import palette_memory
            palette_memory.record(cmd)
            self.destroy()
            self.on_execute(cmd)

    def _execute_suggestion(self, text: str):
        from gui import palette_memory
        palette_memory.record(text)
        self.destroy()
        self.on_execute(text)
