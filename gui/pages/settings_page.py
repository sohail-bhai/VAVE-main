"""
Settings screen.
Minimal, non-technical configuration including Security, Emergency Stop,
What VAVE Remembers (Memory), and AI Helpers.
"""
from __future__ import annotations

from assistant.identity import PRODUCT
import threading
import time

import customtkinter as ctk

from gui import icons, theme, ui_queue
from gui.store import store
from gui.pages.settings_general import SettingsGeneralMixin
from gui.pages.settings_security import SettingsSecurityMixin
from gui.pages.settings_cloud import SettingsCloudMixin
from assistant.config import get_setting, update_setting
import logging

logger = logging.getLogger(__name__)

__all__ = [
    "SettingsPage",
    "_ago",
    "_model_rows",
    "actions_waiting",
    "approve_waiting",
    "deny_waiting",
    "get_setting",
    "headless_error",
    "headless_waiting",
    "update_setting",
]


def _model_rows():
    """One honest row per installed model, or None when Ollama is down.

    Kept module-level so tests can verify what the card claims without a
    Tk window. Every number is measured (model_stats) or reported by
    Ollama; nothing is invented to fill the card.
    """
    from assistant.model_selection import installed_models
    from assistant import model_stats

    names = installed_models(refresh=True)
    if names is None:
        return None
    stats = {str(row["model"]): row for row in model_stats.table()}
    rows = []
    for name in sorted(names):
        entry = stats.get(name)
        if entry:
            detail = (f"{entry['calls']} calls, average "
                      f"{entry['average']:.1f}s, "
                      f"{entry['failures']} failed")
            score = model_stats.probe_score(name)
            if score is not None:
                detail += f", tool probe {score:.0%}"
        else:
            detail = "never called yet - no measurements"
        rows.append({"name": name, "detail": detail})
    return rows


def _ago(timestamp):
    """A short "how long ago" for a stored check result."""
    try:
        seconds = max(0.0, time.time() - float(timestamp))
    except (TypeError, ValueError):
        return "just now"
    if seconds < 90:
        return "just now"
    if seconds < 3600:
        return f"{int(seconds // 60)}m ago"
    if seconds < 86400:
        return f"{int(seconds // 3600)}h ago"
    return f"{int(seconds // 86400)}d ago"


def headless_waiting():
    """Questions a run with no mouth left for a person to answer.

    Read straight from the approval broker, so a task that stalled under
    `--text` or a schedule is visible without opening a terminal.
    """
    try:
        from assistant import approvals
        return list(approvals.entries())
    except Exception:
        return []


def headless_error():
    """Why the headless queue cannot be read, or '' when it can.

    "Nothing waiting" and "could not read the file" must not look the same:
    a corrupt store would otherwise hide every question.
    """
    try:
        from assistant import approvals
        return str(approvals.load_error() or "")
    except Exception as error:
        return f"The approval store could not be read: {error}"


def actions_waiting(control_plane_waiting=0):
    """Both approval queues: the control plane's and the headless broker's.

    The card used to count only the in-session approval, so a scheduled run
    waiting for an answer showed zero waiting actions.
    """
    return int(control_plane_waiting or 0) + len(headless_waiting())


def approve_waiting(approval_id, scope="once", on_command=None):
    """Answer one waiting question. Returns (ok, message).

    `scope="tool"` is "stop asking for this tool for an hour". A one-shot
    approval consumes the next matching call; when the original run left an
    instruction, it is handed to `on_command` so the work actually continues.
    """
    try:
        from assistant import approvals
        entry = approvals.approve(approval_id, scope)
    except Exception as error:
        return False, f"Could not approve that: {error}"
    if not entry:
        return False, "That approval was already answered or has expired."
    if str(scope).lower() == "tool":
        return True, f"Allowed {entry.get('tool') or 'that action'} for the next hour."
    stored = str(entry.get("instruction") or "").strip()
    shown = str(entry.get("action") or "")[:120]
    if not stored:
        return True, (f"Approved {shown}. Nothing was stored to re-run, so "
                      "that task has to be started again.")
    if on_command is None:
        return True, f"Approved. Re-run this to continue: {stored[:120]}"
    on_command(stored)
    return True, f"Approved and re-running: {stored[:120]}"


def deny_waiting(approval_id):
    """Throw one waiting question away. Returns (ok, message)."""
    try:
        from assistant import approvals
        entry = approvals.deny(approval_id)
    except Exception as error:
        return False, f"Could not deny that: {error}"
    if not entry:
        return False, "That approval was already answered or has expired."
    return True, f"Denied: {str(entry.get('action') or '')[:120]}"


class SettingsPage(
    SettingsGeneralMixin,
    SettingsSecurityMixin,
    SettingsCloudMixin,
    ctk.CTkScrollableFrame,
):
    def __init__(self, parent, on_execute_command=None):
        super().__init__(
            parent,
            fg_color="transparent",
            scrollbar_button_color=theme.CARD_BORDER,
        )
        self.active_section = "General"
        self.section_buttons = {}
        # Approving a headless question should finish the work it stopped,
        # so the page can hand that instruction back to the dashboard.
        self.on_execute_command = on_execute_command
        # Tk drops an image nothing references, so glyphs are kept here.
        self._glyphs = []

        # 1. Header
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=16, pady=(16, 12))

        ctk.CTkLabel(
            header,
            text="Settings",
            font=theme.font(20, "bold"),
            text_color=theme.TEXT_PRIMARY,
            anchor="w",
        ).pack(anchor="w")

        ctk.CTkLabel(
            header,
            text=f"Customize your {PRODUCT} preferences, connected accounts, and privacy.",
            font=theme.font(12),
            text_color=theme.TEXT_SECONDARY,
            anchor="w",
        ).pack(anchor="w", pady=(2, 0))

        # One version string, from the same source the doctor reports.
        try:
            from assistant.crash_report import app_version
            ctk.CTkLabel(
                header,
                text=f"{PRODUCT} {app_version()}",
                font=theme.font(10),
                text_color=theme.TEXT_MUTED,
                anchor="w",
            ).pack(anchor="w", pady=(1, 0))
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)

        # 2. Section Navigation Tabs
        nav_row = ctk.CTkFrame(self, fg_color="transparent")
        nav_row.pack(fill="x", padx=16, pady=(0, 16))

        sections = [
            ("General", "settings"),
            ("Security", "shield"),
            ("Memory", "memory"),
            ("Connected Services", "link"),
            ("AI Helpers", "helper"),
            ("Doctor", "check"),
        ]

        # Both states of every tab glyph, so switching never re-rasterises.
        self._tab_icons = {}

        for sec_name, icon_name in sections:
            selected = sec_name == "General"
            self._tab_icons[sec_name] = {
                "on": icons.image(icon_name, theme.ICON_SM, theme.ON_ACCENT),
                "off": icons.image(icon_name, theme.ICON_SM, theme.TEXT_SECONDARY),
            }
            glyph = self._tab_icons[sec_name]["on" if selected else "off"]
            btn = ctk.CTkButton(
                nav_row,
                image=glyph,
                compound="left",
                text=f"   {sec_name}" if glyph else sec_name,
                font=theme.font(11, "bold" if selected else "normal"),
                fg_color=theme.ACCENT if selected else theme.CARD_BG,
                hover_color=theme.ACCENT_HOVER if selected else theme.CARD_HOVER,
                text_color=theme.ON_ACCENT if selected else theme.TEXT_SECONDARY,
                border_width=0 if selected else 1,
                border_color=theme.CARD_BORDER,
                corner_radius=theme.RADIUS_SM,
                height=32,
                command=lambda name=sec_name: self._switch_section(name),
            )
            btn.pack(side="left", padx=3)
            self.section_buttons[sec_name] = btn

        # 3. Content Area
        self.content_container = ctk.CTkFrame(self, fg_color="transparent")
        self.content_container.pack(fill="x", padx=16, pady=(0, 20))

        self._render_content()

    def _switch_section(self, name: str):
        self.active_section = name
        self._reset_scroll = True
        for s_name, btn in self.section_buttons.items():
            selected = s_name == name
            btn.configure(
                fg_color=theme.ACCENT if selected else theme.CARD_BG,
                text_color=theme.ON_ACCENT if selected else theme.TEXT_SECONDARY,
                border_width=0 if selected else 1,
                font=theme.font(11, "bold" if selected else "normal"),
            )
            glyph = self._tab_icons.get(s_name, {}).get("on" if selected else "off")
            if glyph:
                btn.configure(image=glyph)
        self._render_content()

    def _render_content(self):
        # Saving a key or checking one rebuilds the page. Jumping back to the
        # top of a twelve-row card would lose the reader's place every time.
        canvas = getattr(self, "_parent_canvas", None)
        keep = 0.0
        if canvas is not None and not getattr(self, "_reset_scroll", False):
            try:
                keep = canvas.yview()[0]
            except Exception:
                keep = 0.0
        self._reset_scroll = False
        for child in self.content_container.winfo_children():
            child.destroy()

        if self.active_section == "General":
            self._render_general()
        elif self.active_section == "Security":
            self._render_security()
        elif self.active_section == "Memory":
            self._render_memory()
        elif self.active_section == "Connected Services":
            self._render_services()
        elif self.active_section == "AI Helpers":
            self._render_helpers()
        elif self.active_section == "Doctor":
            self._render_doctor()

        if canvas is not None and keep:
            def restore():
                try:
                    # The new content has to be measured before a fraction of
                    # the scroll region means the same place again.
                    canvas.update_idletasks()
                    canvas.yview_moveto(keep)
                except Exception:
                    logger.debug("Best-effort step failed; continuing.", exc_info=True)

            canvas.after_idle(restore)
            canvas.after(60, restore)

    def _save_memory(self):
        fact = self.memory_entry.get().strip()
        if not fact:
            return
        try:
            from assistant import memory
            saved = memory.remember_fact(fact, announce=False)
        except Exception as error:
            store.add_system_log(f"Could not save that memory: {error}", "waiting")
            return
        if not saved:
            store.add_system_log(
                "Semantic memory is not available, so that was not saved.", "waiting")
            return
        self.memory_entry.delete(0, "end")
        store.add_system_log(f"Remembered: {fact[:70]}", "completed")
        self._memory_state = "idle"
        self._render_content()

    def _load_memories(self):
        store.refresh_memories()
        ui_queue.post_to(self, self._memory_loaded)

    def _memory_loaded(self):
        self._memory_state = "ready"
        if self.active_section == "Memory":
            self._render_content()

    def _render_memory(self):
        card = ctk.CTkFrame(self.content_container, fg_color=theme.CARD_BG, corner_radius=theme.RADIUS, border_width=1, border_color=theme.CARD_BORDER)
        card.pack(fill="x", pady=4)

        ctk.CTkLabel(card, text=f"What {PRODUCT} Remembers", font=theme.font(14, "bold"), text_color=theme.TEXT_PRIMARY).pack(anchor="w", padx=16, pady=(14, 4))
        ctk.CTkLabel(card, text=f"{PRODUCT} learns your preferences so you don't have to repeat yourself.", font=theme.font(11), text_color=theme.TEXT_MUTED).pack(anchor="w", padx=16, pady=(0, 12))

        # A memory the user types here goes through the same vector store as
        # one VAVE saves by voice.
        entry_row = ctk.CTkFrame(card, fg_color="transparent")
        entry_row.pack(fill="x", padx=16, pady=(0, 12))
        self.memory_entry = ctk.CTkEntry(
            entry_row,
            placeholder_text=f"Something {PRODUCT} should remember...",
            placeholder_text_color=theme.TEXT_MUTED,
            font=theme.font(11),
            fg_color=theme.MAIN_BG,
            border_color=theme.CARD_BORDER,
            corner_radius=8,
            height=30,
        )
        self.memory_entry.pack(side="left", fill="x", expand=True)
        self.memory_entry.bind("<Return>", lambda e: self._save_memory())
        ctk.CTkButton(
            entry_row,
            text="Remember",
            font=theme.font(11, "bold"),
            fg_color=theme.ACCENT,
            hover_color=theme.ACCENT_HOVER,
            text_color=theme.ON_ACCENT,
            corner_radius=8,
            width=90,
            height=30,
            command=self._save_memory,
        ).pack(side="left", padx=(8, 0))

        # Importing the vector store takes over a second, so it never runs on
        # the UI thread. The card says it is loading, then repaints once.
        if getattr(self, "_memory_state", "idle") == "idle":
            self._memory_state = "loading"
            threading.Thread(target=self._load_memories, daemon=True,
                             name="vave-memory-load").start()

        if not store.memories:
            ctk.CTkLabel(
                card,
                text=("Loading memories..."
                      if self._memory_state == "loading" else
                      f"Nothing remembered yet. Ask {PRODUCT} to remember something "
                      "and it will appear here."),
                font=theme.font(11),
                text_color=theme.TEXT_MUTED,
                anchor="w",
                justify="left",
                wraplength=480,
            ).pack(fill="x", padx=16, pady=(0, 12))

        for mem in store.memories:
            row = ctk.CTkFrame(card, fg_color=theme.MAIN_BG, corner_radius=theme.RADIUS_SM)
            row.pack(fill="x", padx=14, pady=4)

            inner = ctk.CTkFrame(row, fg_color="transparent")
            inner.pack(fill="x", padx=12, pady=10)

            col = ctk.CTkFrame(inner, fg_color="transparent")
            col.pack(side="left", fill="both", expand=True)

            ctk.CTkLabel(col, text=mem["fact"], font=theme.font(12, "bold"), text_color=theme.TEXT_PRIMARY, anchor="w").pack(anchor="w")
            ctk.CTkLabel(col, text=f"Saved from: {mem['source']}", font=theme.font(10), text_color=theme.TEXT_MUTED, anchor="w").pack(anchor="w", pady=(2, 0))

            ctk.CTkButton(
                inner,
                text="Forget this",
                font=theme.font(10),
                fg_color=theme.CARD_BG,
                hover_color=theme.DANGER_LIGHT,
                text_color=theme.TEXT_MUTED,
                border_width=1,
                border_color=theme.CARD_BORDER,
                corner_radius=8,
                width=80,
                height=26,
                command=lambda mid=mem["id"], fact=mem["fact"]: self._forget_memory(mid, fact),
            ).pack(side="right")

        ctk.CTkFrame(card, height=10, fg_color="transparent").pack()

    def _forget_memory(self, memory_id, fact):
        """Forget one fact after the same yes/no prompt the other destructive buttons use."""
        import tkinter.messagebox as messagebox
        if not messagebox.askyesno(
                "Forget this",
                f"{PRODUCT} will stop remembering this fact:\n\n{fact}\n\nForget it?",
                parent=self.winfo_toplevel()):
            return
        store.forget_memory(memory_id)
        self._render_content()

    def _render_services(self):
        card = ctk.CTkFrame(self.content_container, fg_color=theme.CARD_BG, corner_radius=theme.RADIUS, border_width=1, border_color=theme.CARD_BORDER)
        card.pack(fill="x", pady=4)

        ctk.CTkLabel(card, text="Connected Services", font=theme.font(14, "bold"), text_color=theme.TEXT_PRIMARY).pack(anchor="w", padx=16, pady=(14, 4))
        ctk.CTkLabel(card, text=f"Third-party platforms and integrations connected to {PRODUCT}.", font=theme.font(11), text_color=theme.TEXT_MUTED).pack(anchor="w", padx=16, pady=(0, 12))

        # Every line is checked rather than assumed, so this page can be
        # trusted to say when something is not actually connected.
        from assistant.api.server import get_local_server
        from gui import integrations

        # Cached so opening this tab never waits on a network timeout.
        def _refresh(_value):
            from gui import ui_queue
            ui_queue.post_to(self, self._render_content)

        google = integrations.cached("google", _refresh)
        local_ai = integrations.cached("local_ai", _refresh)
        phone = get_local_server().running

        services = [
            ("Google Workspace", "Drive, Gmail, Calendar, Docs, Slides",
             f"● {google['label']}",
             theme.SUCCESS if google["connected"] else theme.TEXT_MUTED),
            ("Phone", "This computer, reachable from your phone",
             "● On" if phone else "● Off",
             theme.SUCCESS if phone else theme.TEXT_MUTED),
            ("AI Helpers", "Local Ollama engine", f"● {local_ai['label']}",
             theme.INFO if local_ai["connected"] else theme.TEXT_MUTED),
        ]

        for title, desc, st, col in services:
            row = ctk.CTkFrame(card, fg_color=theme.MAIN_BG, corner_radius=theme.RADIUS_SM)
            row.pack(fill="x", padx=14, pady=4)

            inner = ctk.CTkFrame(row, fg_color="transparent")
            inner.pack(fill="x", padx=12, pady=10)

            c = ctk.CTkFrame(inner, fg_color="transparent")
            c.pack(side="left", fill="both", expand=True)

            ctk.CTkLabel(c, text=title, font=theme.font(12, "bold"), text_color=theme.TEXT_PRIMARY, anchor="w").pack(anchor="w")
            ctk.CTkLabel(c, text=desc, font=theme.font(10), text_color=theme.TEXT_MUTED, anchor="w").pack(anchor="w")

            ctk.CTkLabel(inner, text=st, font=theme.font(11, "bold"), text_color=col).pack(side="right", padx=8)

        ctk.CTkFrame(card, height=10, fg_color="transparent").pack()

    def _render_helpers(self):
        self._render_ollama_models_card()
        self._render_latency_card()
        self._render_cloud_card()

        card = ctk.CTkFrame(self.content_container, fg_color=theme.CARD_BG, corner_radius=theme.RADIUS, border_width=1, border_color=theme.CARD_BORDER)
        card.pack(fill="x", pady=4)

        ctk.CTkLabel(card, text="Your AI Helpers", font=theme.font(14, "bold"), text_color=theme.TEXT_PRIMARY).pack(anchor="w", padx=16, pady=(14, 4))
        ctk.CTkLabel(card, text=f"{PRODUCT} coordinates specialized internal helpers for you behind the scenes.", font=theme.font(11), text_color=theme.TEXT_MUTED).pack(anchor="w", padx=16, pady=(0, 12))

        store.refresh_helpers()
        if not store.ai_helpers:
            ctk.CTkLabel(
                card,
                text=f"No helpers registered yet. {PRODUCT} registers one when a helper starts.",
                font=theme.font(11),
                text_color=theme.TEXT_MUTED,
                anchor="w",
                justify="left",
                wraplength=480,
            ).pack(fill="x", padx=16, pady=(0, 12))

        for helper in store.ai_helpers:
            row = ctk.CTkFrame(card, fg_color=theme.MAIN_BG, corner_radius=theme.RADIUS_SM)
            row.pack(fill="x", padx=14, pady=4)

            inner = ctk.CTkFrame(row, fg_color="transparent")
            inner.pack(fill="x", padx=12, pady=10)

            c = ctk.CTkFrame(inner, fg_color="transparent")
            c.pack(side="left", fill="both", expand=True)

            ctk.CTkLabel(c, text=helper["name"], font=theme.font(12, "bold"), text_color=theme.TEXT_PRIMARY, anchor="w").pack(anchor="w")
            ctk.CTkLabel(c, text=helper["description"], font=theme.font(10), text_color=theme.TEXT_MUTED, anchor="w").pack(anchor="w")

            is_work = helper["status"] == "Working"
            ctk.CTkLabel(
                inner,
                text=f"● {helper['status']}",
                font=theme.font(11, "bold"),
                text_color=theme.INFO if is_work else theme.SUCCESS,
            ).pack(side="right", padx=8)

        ctk.CTkFrame(card, height=10, fg_color="transparent").pack()

    def _render_ollama_models_card(self):
        """Machine-local Ollama model directory with folder picker."""
        from pathlib import Path
        from assistant.config import normalize_ollama_models_dir

        model_dir = normalize_ollama_models_dir()
        path = Path(model_dir) if model_dir else None
        manifest_count = (
            sum(1 for item in (path / "manifests").rglob("*") if item.is_file())
            if path is not None and (path / "manifests").is_dir()
            else 0
        )
        status = (
            f"Folder ready · {manifest_count} model manifest(s)"
            if path is not None and path.is_dir()
            else "Folder not found"
        )

        card = ctk.CTkFrame(
            self.content_container,
            fg_color=theme.CARD_BG,
            corner_radius=theme.RADIUS,
            border_width=1,
            border_color=theme.CARD_BORDER,
        )
        card.pack(fill="x", pady=(4, 12))
        ctk.CTkLabel(
            card,
            text="Local Ollama Model Directory",
            font=theme.font(14, "bold"),
            text_color=theme.TEXT_PRIMARY,
        ).pack(anchor="w", padx=16, pady=(14, 4))
        ctk.CTkLabel(
            card,
            text=(
                "Saved only on this computer. Restart Ollama after changing "
                "the folder so its running server inherits the location."
            ),
            font=theme.font(11),
            text_color=theme.TEXT_MUTED,
            anchor="w",
            justify="left",
        ).pack(anchor="w", padx=16, pady=(0, 8))

        entry_row = ctk.CTkFrame(card, fg_color="transparent")
        entry_row.pack(fill="x", padx=16, pady=(0, 8))
        self.ollama_models_entry = ctk.CTkEntry(
            entry_row,
            font=("Consolas", 11),
            fg_color=theme.MAIN_BG,
            border_color=theme.CARD_BORDER,
            corner_radius=8,
            height=32,
        )
        self.ollama_models_entry.insert(0, model_dir)
        self.ollama_models_entry.pack(side="left", fill="x", expand=True)
        ctk.CTkButton(
            entry_row,
            text="Browse",
            font=theme.font(11),
            fg_color=theme.CARD_BG,
            hover_color=theme.CARD_HOVER,
            text_color=theme.TEXT_PRIMARY,
            border_width=1,
            border_color=theme.CARD_BORDER,
            corner_radius=8,
            width=72,
            height=32,
            command=self._browse_ollama_models_dir,
        ).pack(side="left", padx=(8, 0))
        ctk.CTkButton(
            entry_row,
            text="Save & Apply",
            font=theme.font(11, "bold"),
            fg_color=theme.ACCENT,
            hover_color=theme.ACCENT_HOVER,
            text_color=theme.ON_ACCENT,
            corner_radius=8,
            width=98,
            height=32,
            command=self._save_ollama_models_dir,
        ).pack(side="left", padx=(8, 0))

        ctk.CTkLabel(
            card,
            text=f"● {status}",
            font=theme.font(10, "bold"),
            text_color=(
                theme.SUCCESS
                if path is not None and path.is_dir() and manifest_count
                else theme.WARNING
            ),
            anchor="w",
        ).pack(anchor="w", padx=16, pady=(0, 14))

    def _browse_ollama_models_dir(self):
        from tkinter import filedialog

        current = self.ollama_models_entry.get().strip()
        selected = filedialog.askdirectory(
            parent=self,
            title="Choose Ollama model directory",
            initialdir=current or None,
            mustexist=True,
        )
        if selected:
            self.ollama_models_entry.delete(0, "end")
            self.ollama_models_entry.insert(0, selected)

    def _save_ollama_models_dir(self):
        from pathlib import Path
        from assistant.config import (
            apply_ollama_models_dir,
            normalize_ollama_models_dir,
            update_setting,
        )

        raw = self.ollama_models_entry.get().strip()
        try:
            model_dir = normalize_ollama_models_dir(raw)
        except (OSError, ValueError):
            model_dir = ""
        path = Path(model_dir) if model_dir else None
        if path is None or not path.is_absolute() or not path.is_dir():
            store.add_system_log(
                "Choose an existing Ollama model directory before saving",
                "waiting",
            )
            return

        import os
        system_drive = os.environ.get("SystemDrive", "C:").casefold()
        if os.name == "nt" and path.drive.casefold() == system_drive:
            store.add_system_log("Choose a folder off the Windows system drive", "waiting")
            return

        try:
            update_setting("ollama_models_dir", str(path))
            result = apply_ollama_models_dir(str(path), persist_user=True)
        except Exception as error:
            store.add_system_log(
                f"Could not save Ollama model directory: {error}",
                "error",
            )
            return

        message = f"Saved Ollama model directory: {result['path']}"
        if result.get("restart_required"):
            message += ". Restart Ollama to apply it to the running server"
        store.add_system_log(message, "completed")
        self._render_content()

    def _render_doctor(self):
        """Run the same read-only checks as `vave doctor`, in the dashboard."""
        card = ctk.CTkFrame(self.content_container, fg_color=theme.CARD_BG,
                            corner_radius=theme.RADIUS, border_width=1,
                            border_color=theme.CARD_BORDER)
        card.pack(fill="x", pady=4)

        ctk.CTkLabel(card, text="Checkup", font=theme.font(14, "bold"),
                     text_color=theme.TEXT_PRIMARY).pack(anchor="w", padx=16, pady=(14, 4))
        ctk.CTkLabel(
            card,
            text="Checks Python, packages, the model server, the browser and your "
                 "data files. It only reads: nothing is started or changed.",
            font=theme.font(11), text_color=theme.TEXT_MUTED,
            anchor="w", justify="left", wraplength=480,
        ).pack(fill="x", padx=16, pady=(0, 10))

        self.doctor_button = ctk.CTkButton(
            card, text="Run checks", font=theme.font(11, "bold"),
            fg_color=theme.ACCENT, hover_color=theme.ACCENT_HOVER,
            text_color=theme.ON_ACCENT, corner_radius=8, width=120, height=30,
            command=self._run_doctor,
        )
        self.doctor_button.pack(side="left", anchor="w", padx=16, pady=(0, 12))

        self.diagnostics_button = ctk.CTkButton(
            card, text="Export diagnostics", font=theme.font(11, "bold"),
            fg_color=theme.CARD_BG, hover_color=theme.ACCENT_HOVER,
            border_width=1, border_color=theme.CARD_BORDER,
            text_color=theme.TEXT_PRIMARY, corner_radius=8, width=140,
            height=30,
            command=self._export_diagnostics,
        )
        self.diagnostics_button.pack(side="left", anchor="w", padx=(0, 16),
                                     pady=(0, 12))

        self.doctor_results = ctk.CTkFrame(card, fg_color="transparent")
        self.doctor_results.pack(fill="x", padx=16, pady=(0, 12))
        self._doctor_hint = ctk.CTkLabel(
            self.doctor_results, text="No checks run yet.",
            font=theme.font(11), text_color=theme.TEXT_MUTED, anchor="w",
        )
        self._doctor_hint.pack(fill="x")

    def _export_diagnostics(self):
        """Write the redacted support zip in a worker, report where it went."""
        self.diagnostics_button.configure(state="disabled",
                                          text="Exporting...")

        def work():
            from assistant import diagnostics
            try:
                path = diagnostics.build_bundle()
                message, ok = f"Saved: {path}", True
            except Exception as error:
                message, ok = f"Export failed: {error}", False
            ui_queue.post_to(self, lambda: self._show_diagnostics(
                message, ok))

        threading.Thread(target=work, daemon=True).start()

    def _show_diagnostics(self, message, ok):
        try:
            if self.diagnostics_button.winfo_exists():
                self.diagnostics_button.configure(state="normal",
                                                  text="Export diagnostics")
                self._doctor_hint.configure(text=message)
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)

    def _run_doctor(self):
        self.doctor_button.configure(state="disabled", text="Checking...")
        self._doctor_hint.configure(text="Running checks...")
        def work():
            from assistant.doctor import run_checks
            try:
                # A person clicked the button, so the full checkup runs:
                # the live inference probe catches a brain that lists
                # models but cannot run them - the silent failure mode.
                results = run_checks(include_inference=True)
            except Exception as error:  # keep the button usable
                results = [{"name": "Checkup", "status": "fail",
                            "detail": str(error), "fix": "Run vave doctor in a terminal."}]
            # Reading a week of ledger lines can take a moment on a big audit
            # file; it belongs in this worker, not on the UI thread.
            try:
                from assistant import task_journal
                weekly = task_journal.get_weekly_failure_summary(7)
            except Exception:
                weekly = {}
            ui_queue.post_to(self, lambda: self._show_doctor(results, weekly))

        threading.Thread(target=work, daemon=True, name="vave-doctor").start()

    def _show_doctor(self, results, weekly=None):
        # Switching section while the checkup runs destroys these widgets;
        # the results are then simply dropped rather than raising in Tk.
        if not getattr(self, "doctor_results", None) or \
                not self.doctor_results.winfo_exists():
            return
        self.doctor_button.configure(state="normal", text="Run checks again")
        for child in self.doctor_results.winfo_children():
            child.destroy()

        colors = {"ok": theme.SUCCESS, "warn": theme.WARNING, "fail": theme.DANGER}
        marks = {"ok": "\u2713", "warn": "!", "fail": "\u00d7"}
        for item in results:
            status = item.get("status", "warn")
            row = ctk.CTkFrame(self.doctor_results, fg_color="transparent")
            row.pack(fill="x", pady=1)
            ctk.CTkLabel(row, text=marks.get(status, "?"),
                         font=theme.font(11, "bold"), width=16,
                         text_color=colors.get(status, theme.TEXT_MUTED)).pack(side="left")
            ctk.CTkLabel(row, text=item.get("name", "?"),
                         font=theme.font(11, "bold"), anchor="w", width=150,
                         text_color=theme.TEXT_PRIMARY).pack(side="left")
            ctk.CTkLabel(row, text=item.get("detail", ""), font=theme.font(11),
                         anchor="w", justify="left", wraplength=320,
                         text_color=theme.TEXT_SECONDARY).pack(side="left", fill="x", expand=True)
            if item.get("fix") and status != "ok":
                ctk.CTkLabel(self.doctor_results, text=f"      fix: {item['fix']}",
                             font=theme.font(10), text_color=theme.TEXT_MUTED,
                             anchor="w", justify="left", wraplength=470).pack(fill="x")

        warnings = sum(1 for i in results if i.get("status") == "warn")
        failures = sum(1 for i in results if i.get("status") == "fail")
        ctk.CTkLabel(
            self.doctor_results,
            text=f"{len(results) - warnings - failures} ok, {warnings} warnings, "
                 f"{failures} failures",
            font=theme.font(11, "bold"), text_color=theme.TEXT_MUTED, anchor="w",
        ).pack(fill="x", pady=(8, 0))

        # One score, with the reasons behind it.
        try:
            from assistant.health import score
            if weekly is None:
                from assistant import task_journal
                weekly = task_journal.get_weekly_failure_summary(7)
            failed_tasks = sum((weekly or {}).get("failures_by_outcome", {}).values())
            health = score(results, failed_tasks,
                           (weekly or {}).get("total_tasks", 0))
        except Exception:
            return
        colour = (theme.SUCCESS if health["score"] >= 90 else
                  theme.WARNING if health["score"] >= 70 else theme.DANGER)
        ctk.CTkLabel(
            self.doctor_results,
            text=f"Health {health['score']}/100 · {health['label']}" +
                 (f" — {'; '.join(health['reasons'])}" if health["reasons"] else ""),
            font=theme.font(11, "bold"), text_color=colour, anchor="w",
            justify="left", wraplength=470,
        ).pack(fill="x", pady=(4, 0))

    def _render_latency_card(self):
        """Measured model speed, from calls that actually ran on this machine."""
        from assistant import model_stats

        card = ctk.CTkFrame(self.content_container, fg_color=theme.CARD_BG,
                            corner_radius=theme.RADIUS, border_width=1,
                            border_color=theme.CARD_BORDER)
        card.pack(fill="x", pady=(4, 12))

        ctk.CTkLabel(card, text="Model Speed (measured)", font=theme.font(14, "bold"),
                     text_color=theme.TEXT_PRIMARY).pack(anchor="w", padx=16, pady=(14, 4))

        rows = model_stats.table()
        if not rows:
            ctk.CTkLabel(
                card,
                text=f"No model calls measured yet. The table fills as {PRODUCT} thinks.",
                font=theme.font(11), text_color=theme.TEXT_MUTED, anchor="w",
                justify="left", wraplength=480,
            ).pack(fill="x", padx=16, pady=(0, 14))
            return

        for row in rows[:6]:
            line = ctk.CTkFrame(card, fg_color=theme.MAIN_BG, corner_radius=theme.RADIUS_SM)
            line.pack(fill="x", padx=14, pady=3)
            inner = ctk.CTkFrame(line, fg_color="transparent")
            inner.pack(fill="x", padx=12, pady=8)
            ctk.CTkLabel(inner, text=str(row["model"]), font=theme.font(11, "bold"),
                         text_color=theme.TEXT_PRIMARY, anchor="w").pack(side="left")
            ctk.CTkLabel(
                inner,
                text=f"avg {row['average']}s · {row['calls']} call(s) · "
                     f"{row['failures']} failed",
                font=theme.font(10), text_color=theme.TEXT_MUTED,
            ).pack(side="right")

        ctk.CTkFrame(card, height=8, fg_color="transparent").pack()
