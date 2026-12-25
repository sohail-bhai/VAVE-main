"""Searchable cheatsheet generated from the real registries.

The tool list is built from `assistant.ai_brain.LLM_TOOLS` - the exact
schema the model is offered - and the phrase examples from
`assistant.commands`. Registries cannot drift from the model, so this help
cannot drift from what VAVE can actually do. Everything is searchable.
"""
from __future__ import annotations

from assistant.identity import PRODUCT
import customtkinter as ctk

from gui import a11y, theme
import logging

logger = logging.getLogger(__name__)


def tool_catalogue() -> list:
    """[{name, description, args}] from the schema the model really gets."""
    from assistant.ai_brain import LLM_TOOLS
    catalogue = []
    for item in LLM_TOOLS:
        fn = item.get("function", {})
        params = fn.get("parameters", {})
        required = set(params.get("required") or [])
        args = [
            {"name": name,
             "required": name in required,
             "description": str(spec.get("description", ""))[:80]}
            for name, spec in (params.get("properties") or {}).items()
        ]
        catalogue.append({
            "name": fn.get("name", "?"),
            "description": fn.get("description", ""),
            "args": args,
        })
    return catalogue


def filter_tools(catalogue: list, query: str) -> list:
    query = str(query or "").strip().lower()
    if not query:
        return catalogue
    words = query.split()
    hits = []
    for tool in catalogue:
        haystack = (tool["name"] + " " + tool["description"]).lower()
        if all(word in haystack for word in words):
            hits.append(tool)
    return hits


class HelpSheet(ctk.CTkToplevel):
    """Modal cheatsheet: every tool VAVE can call, searchable."""

    def __init__(self, parent):
        super().__init__(parent)
        # Laid out while still hidden: a light-theme Toplevel that maps
        # early is a white rectangle in the top-left corner first.
        self.withdraw()
        self.title(f"What {PRODUCT} can do")
        self.geometry("640x520")
        self.configure(fg_color=theme.CARD_BG)
        self.transient(parent)
        self.grab_set()
        self.bind("<Escape>", lambda e: self.destroy())
        self._glyphs = []

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=20, pady=(16, 8))
        ctk.CTkLabel(header, text=f"What {PRODUCT} can do",
                     font=theme.font(16, "bold"),
                     text_color=theme.TEXT_PRIMARY).pack(side="left")
        ctk.CTkLabel(header, text="ESC to close",
                     font=theme.font(10),
                     text_color=theme.TEXT_MUTED).pack(side="right")

        self._search = ctk.CTkEntry(
            self, placeholder_text="Search abilities...",
            font=theme.font(12), height=36)
        self._search.pack(fill="x", padx=20, pady=(0, 8))
        self._search.bind("<KeyRelease>", lambda e: self._refresh())

        self._scroll = ctk.CTkScrollableFrame(
            self, fg_color=theme.CARD_BG,
            scrollbar_button_color=theme.CARD_BORDER)
        self._scroll.pack(fill="both", expand=True, padx=20, pady=(0, 16))

        self._rows = []
        self._refresh()
        a11y.reveal(self)

    def _refresh(self):
        for row in self._rows:
            try:
                row.destroy()
            except Exception:
                logger.debug("Best-effort step failed; continuing.", exc_info=True)
        self._rows.clear()
        try:
            if not self._scroll.winfo_exists():
                return
        except Exception:
            return

        catalogue = filter_tools(tool_catalogue(), self._search.get())
        if not catalogue:
            empty = ctk.CTkLabel(
                self._scroll, text="Nothing matches that search.",
                font=theme.font(12), text_color=theme.TEXT_MUTED)
            empty.pack(anchor="w", pady=8)
            self._rows.append(empty)
            return

        for tool in catalogue:
            row = ctk.CTkFrame(self._scroll, fg_color=theme.MAIN_BG,
                               corner_radius=theme.RADIUS)
            row.pack(fill="x", pady=4)
            ctk.CTkLabel(
                row, text=tool["name"],
                font=theme.font(12, "bold"),
                text_color=theme.ACCENT_DEEP).pack(
                    anchor="w", padx=12, pady=(8, 0))
            ctk.CTkLabel(
                row, text=tool["description"],
                font=theme.font(11), text_color=theme.TEXT_PRIMARY,
                wraplength=560, justify="left").pack(
                    anchor="w", padx=12, pady=(2, 4))
            if tool["args"]:
                arg_text = ", ".join(
                    a["name"] + ("*" if a["required"] else "")
                    for a in tool["args"])
                ctk.CTkLabel(
                    row, text=f"Arguments: {arg_text}  (* required)",
                    font=theme.font(10), text_color=theme.TEXT_MUTED).pack(
                        anchor="w", padx=12, pady=(0, 8))
            self._rows.append(row)
