"""
Settings screen.
Minimal, non-technical configuration including Security, Emergency Stop,
What TEJAS Remembers (Memory), and AI Helpers.
"""
from __future__ import annotations

import threading
import time

import customtkinter as ctk

from gui import a11y, icons, theme, ui_queue
from gui.store import store
from assistant.config import get_setting, update_setting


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


class SettingsPage(ctk.CTkScrollableFrame):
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
            text="Customize your TEJAS preferences, connected accounts, and privacy.",
            font=theme.font(12),
            text_color=theme.TEXT_SECONDARY,
            anchor="w",
        ).pack(anchor="w", pady=(2, 0))

        # One version string, from the same source the doctor reports.
        try:
            from assistant.crash_report import app_version
            ctk.CTkLabel(
                header,
                text=f"TEJAS {app_version()}",
                font=theme.font(10),
                text_color=theme.TEXT_MUTED,
                anchor="w",
            ).pack(anchor="w", pady=(1, 0))
        except Exception:
            pass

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
                    pass

            canvas.after_idle(restore)
            canvas.after(60, restore)

    def _render_general(self):
        card = ctk.CTkFrame(self.content_container, fg_color=theme.CARD_BG, corner_radius=theme.RADIUS, border_width=1, border_color=theme.CARD_BORDER)
        card.pack(fill="x", pady=4)

        ctk.CTkLabel(card, text="General Preferences", font=theme.font(14, "bold"), text_color=theme.TEXT_PRIMARY).pack(anchor="w", padx=16, pady=(14, 12))

        # Preference 1: Spoken Responses
        row1 = ctk.CTkFrame(card, fg_color="transparent")
        row1.pack(fill="x", padx=16, pady=8)
        c1 = ctk.CTkFrame(row1, fg_color="transparent")
        c1.pack(side="left", fill="both", expand=True)
        ctk.CTkLabel(c1, text="Spoken Voice Responses", font=theme.font(12, "bold"), text_color=theme.TEXT_PRIMARY, anchor="w").pack(anchor="w")
        ctk.CTkLabel(c1, text="TEJAS speaks aloud when completing tasks", font=theme.font(11), text_color=theme.TEXT_MUTED, anchor="w").pack(anchor="w")
        switch1 = ctk.CTkSwitch(row1, text="", onvalue=True, offvalue=False)
        switch1.select()
        switch1.pack(side="right")

        # Preference 2: Non-technical language
        row2 = ctk.CTkFrame(card, fg_color="transparent")
        row2.pack(fill="x", padx=16, pady=8)
        c2 = ctk.CTkFrame(row2, fg_color="transparent")
        c2.pack(side="left", fill="both", expand=True)
        ctk.CTkLabel(c2, text="Simple Language Mode", font=theme.font(12, "bold"), text_color=theme.TEXT_PRIMARY, anchor="w").pack(anchor="w")
        ctk.CTkLabel(c2, text="Explain tasks in plain English without technical terms", font=theme.font(11), text_color=theme.TEXT_MUTED, anchor="w").pack(anchor="w")
        switch2 = ctk.CTkSwitch(row2, text="", onvalue=True, offvalue=False)
        switch2.select()
        switch2.pack(side="right")

        # Preference 3: Auto-summaries
        row3 = ctk.CTkFrame(card, fg_color="transparent")
        row3.pack(fill="x", padx=16, pady=(8, 16))
        c3 = ctk.CTkFrame(row3, fg_color="transparent")
        c3.pack(side="left", fill="both", expand=True)
        ctk.CTkLabel(c3, text="Approval Confirmation Gate", font=theme.font(12, "bold"), text_color=theme.TEXT_PRIMARY, anchor="w").pack(anchor="w")
        ctk.CTkLabel(c3, text="Always ask for permission before modifying project files", font=theme.font(11), text_color=theme.TEXT_MUTED, anchor="w").pack(anchor="w")
        switch3 = ctk.CTkSwitch(row3, text="", onvalue=True, offvalue=False)
        switch3.select()
        switch3.pack(side="right")

        # Preference 4: High contrast text. The one preference here that is
        # wired to a real setting: darker quiet text on the next screens.
        row5 = ctk.CTkFrame(card, fg_color="transparent")
        row5.pack(fill="x", padx=16, pady=(0, 16))
        c5 = ctk.CTkFrame(row5, fg_color="transparent")
        c5.pack(side="left", fill="both", expand=True)
        ctk.CTkLabel(c5, text="High Contrast Text", font=theme.font(12, "bold"), text_color=theme.TEXT_PRIMARY, anchor="w").pack(anchor="w")
        ctk.CTkLabel(c5, text="Darker secondary text, for bright rooms and low-quality screens", font=theme.font(11), text_color=theme.TEXT_MUTED, anchor="w").pack(anchor="w")
        contrast_switch = ctk.CTkSwitch(row5, text="", onvalue=True, offvalue=False,
                                        command=self._toggle_high_contrast)
        if bool(get_setting("high_contrast", False)):
            contrast_switch.select()
        contrast_switch.pack(side="right")

        # Speech input: the one place the interface answers "does my voice
        # leave this machine?". Read-only, because the answer is whatever is
        # installed, not a preference.
        row4 = ctk.CTkFrame(card, fg_color="transparent")
        row4.pack(fill="x", padx=16, pady=(0, 16))
        c4 = ctk.CTkFrame(row4, fg_color="transparent")
        c4.pack(side="left", fill="both", expand=True)
        ctk.CTkLabel(c4, text="Speech Input", font=theme.font(12, "bold"), text_color=theme.TEXT_PRIMARY, anchor="w").pack(anchor="w")
        try:
            from assistant import speech
            engine = speech.active_engine()
        except Exception:
            engine = "unavailable"
        if engine == "whisper":
            detail = "Offline faster-whisper. Audio stays on this computer."
            colour = theme.SUCCESS
        elif engine == "google":
            detail = ("Google's online recogniser. Audio leaves this computer. "
                      "Install faster-whisper to keep it local.")
            colour = theme.WARNING
        else:
            detail = ("stt_engine is set to whisper but faster-whisper is not "
                      "installed, so listening is off.")
            colour = theme.DANGER
        ctk.CTkLabel(c4, text=detail, font=theme.font(11), text_color=colour, anchor="w", wraplength=380, justify="left").pack(anchor="w")

        # Shortcuts: the interrupt and push-to-talk keys, stated where a new
        # user looks. Read-only text - the combos come from config, and the
        # registration happens at startup (gui/app.py).
        row6 = ctk.CTkFrame(card, fg_color="transparent")
        row6.pack(fill="x", padx=16, pady=(0, 16))
        c6 = ctk.CTkFrame(row6, fg_color="transparent")
        c6.pack(side="left", fill="both", expand=True)
        ctk.CTkLabel(c6, text="Keyboard Shortcuts", font=theme.font(12, "bold"), text_color=theme.TEXT_PRIMARY, anchor="w").pack(anchor="w")
        ptt = str(get_setting("push_to_talk_hotkey", "ctrl+alt+space") or "ctrl+alt+space").strip().title()
        ctk.CTkLabel(c6, text=(f"Push-to-talk from any app: {ptt}.  "
                               "Stop the speaking instantly: Ctrl+Shift+Space.  "
                               "Full list: tejas doctor or the README."),
                     font=theme.font(11), text_color=theme.TEXT_MUTED,
                     anchor="w", wraplength=380, justify="left").pack(anchor="w")

        self._render_knowledge_card()
        self._render_scheduled_card()
        self._render_models_card()

    def _toggle_high_contrast(self):
        """Flip the setting and re-tone the quiet text straight away."""
        from gui import theme as theme_module
        current = bool(get_setting("high_contrast", False))
        update_setting("high_contrast", not current)
        theme_module.apply_contrast()

    def _render_knowledge_card(self):
        """Show which folders are opted in, when they last indexed, refresh now."""
        from assistant import knowledge_refresh
        from assistant.folder_knowledge import configured_folders

        card = ctk.CTkFrame(self.content_container, fg_color=theme.CARD_BG,
                            corner_radius=theme.RADIUS, border_width=1,
                            border_color=theme.CARD_BORDER)
        card.pack(fill="x", pady=12)

        ctk.CTkLabel(card, text="Folder Knowledge", font=theme.font(13, "bold"),
                     text_color=theme.TEXT_PRIMARY).pack(anchor="w", padx=16, pady=(14, 4))

        folders = configured_folders()
        last = knowledge_refresh.last_run()
        if not folders:
            detail = "No folders are indexed yet. Add them to knowledge_folders in config.json."
        else:
            detail = f"{len(folders)} folder(s) opted in."
            if last["at"]:
                import datetime
                when = datetime.datetime.fromtimestamp(last["at"]).strftime("%H:%M")
                detail += f" Last indexed at {when}."
            else:
                detail += " No indexing pass has run yet."
            # A failed or busy pass must not hide behind an old success time.
            message = str(last.get("message") or "")
            if message.startswith("Refresh failed") or "already running" in message:
                detail += f" {message}"

        ctk.CTkLabel(card, text=detail, font=theme.font(11),
                     text_color=theme.TEXT_MUTED, anchor="w", justify="left",
                     wraplength=480).pack(fill="x", padx=16, pady=(0, 8))

        ctk.CTkButton(
            card, text="Refresh knowledge now", font=theme.font(11, "bold"),
            fg_color=theme.ACCENT if folders else theme.MAIN_BG,
            hover_color=theme.ACCENT_HOVER if folders else theme.CARD_BORDER,
            text_color=theme.ON_ACCENT if folders else theme.TEXT_MUTED,
            corner_radius=8, width=170, height=30,
            state="normal" if folders else "disabled",
            command=self._refresh_knowledge,
        ).pack(anchor="w", padx=16, pady=(0, 14))

    def _refresh_knowledge(self):
        def work():
            from assistant import knowledge_refresh
            result = knowledge_refresh.refresh_now()
            message = str(result["message"])
            failed = "failed" in message.lower() or "already running" in message.lower()
            store.add_system_log(message, "waiting" if failed else "completed")
            ui_queue.post_to(self, self._render_content)

        threading.Thread(target=work, daemon=True, name="tejas-knowledge-now").start()

    def _render_scheduled_card(self):
        """Scheduled routines: read back, add, disable, delete - no JSON."""
        from assistant import routines

        card = ctk.CTkFrame(self.content_container, fg_color=theme.CARD_BG,
                            corner_radius=theme.RADIUS, border_width=1,
                            border_color=theme.CARD_BORDER)
        card.pack(fill="x", pady=4)

        ctk.CTkLabel(card, text="Scheduled Routines", font=theme.font(13, "bold"),
                     text_color=theme.TEXT_PRIMARY).pack(anchor="w", padx=16, pady=(14, 4))

        raw = get_setting("scheduled_routines", []) or []
        if not isinstance(raw, list):
            raw = []
        self._editing_routine = None
        if not raw:
            ctk.CTkLabel(card, text="No routines configured yet.",
                         font=theme.font(11), text_color=theme.TEXT_MUTED,
                         anchor="w").pack(fill="x", padx=16, pady=(0, 10))
        for item in raw:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            command = str(item.get("command") or "").strip()
            if not name or not command:
                continue
            enabled = item.get("enabled") is not False
            try:
                every = float(item.get("every_minutes") or 0)
            except (TypeError, ValueError):
                every = 0
            row = ctk.CTkFrame(card, fg_color="transparent")
            row.pack(fill="x", padx=16, pady=3)
            text_col = ctk.CTkFrame(row, fg_color="transparent")
            text_col.pack(side="left", fill="x", expand=True)
            state_text = "" if enabled else " (disabled)"
            ctk.CTkLabel(text_col, text=f"{name}{state_text}",
                         font=theme.font(12, "bold"), text_color=theme.TEXT_PRIMARY,
                         anchor="w").pack(anchor="w")
            interval = (f"every {every:g} min" if every >= routines.MIN_INTERVAL_MINUTES
                        else "interval below the 1 min minimum - not running")
            ctk.CTkLabel(text_col, text=f"{command} · {interval}",
                         font=theme.font(10), text_color=theme.TEXT_MUTED,
                         anchor="w", justify="left", wraplength=380).pack(anchor="w")
            toggle = ctk.CTkSwitch(row, text="", width=50,
                                   command=lambda n=name: self._toggle_routine(n))
            if enabled:
                toggle.select()
            toggle.pack(side="right", padx=(6, 6))
            del_btn = ctk.CTkButton(row, text="✕", width=28, height=24,
                                    fg_color="transparent", hover_color=theme.MAIN_BG,
                                    text_color=theme.DANGER,
                                    command=lambda n=name: self._delete_routine(n))
            del_btn.pack(side="right")
            a11y.name_button(del_btn, f"Delete routine {name}")
            edit_btn = ctk.CTkButton(row, text="Edit", width=44, height=24,
                                     fg_color="transparent", border_width=1,
                                     border_color=theme.CARD_BORDER,
                                     hover_color=theme.MAIN_BG,
                                     text_color=theme.TEXT_SECONDARY,
                                     command=lambda n=name, c=command, e=every:
                                     self._open_routine_editor(n, c, e))
            edit_btn.pack(side="right", padx=(0, 6))
            a11y.name_button(edit_btn, f"Edit routine {name}")

        # Add form. Stored on save, validated by the same rules
        # routines.load_routines applies (name + command + interval).
        form = ctk.CTkFrame(card, fg_color="transparent")
        form.pack(fill="x", padx=16, pady=(10, 14))
        self._routine_name = ctk.CTkEntry(form, width=120,
                                          placeholder_text="name")
        self._routine_name.pack(side="left", padx=(0, 6))
        self._routine_command = ctk.CTkEntry(form, width=210,
                                             placeholder_text="command, e.g. read my emails")
        self._routine_command.pack(side="left", padx=(0, 6))
        self._routine_every = ctk.CTkEntry(form, width=70,
                                           placeholder_text="min")
        self._routine_every.pack(side="left", padx=(0, 6))
        self._routine_save_btn = ctk.CTkButton(form, text="Add", width=64,
                                               command=self._on_routine_save)
        self._routine_save_btn.pack(side="left")
        self._routine_note = ctk.CTkLabel(card, text="", font=theme.font(10),
                                          text_color=theme.TEXT_MUTED,
                                          anchor="w", wraplength=480)
        self._routine_note.pack(fill="x", padx=16, pady=(0, 12))

    def _on_routine_save(self):
        """The one save button: add a routine, or commit the open edit."""
        if getattr(self, "_editing_routine", None):
            self._save_routine_edit()
        else:
            self._add_routine()

    def _write_routines(self, raw):
        update_setting("scheduled_routines", raw)
        self._switch_section(self.active_section)

    def _open_routine_editor(self, name, command, every):
        """An inline edit form for one routine, opened below its row.

        The card re-renders on every save, so the editor is rebuilt each
        time and the old widgets die with their row. Saving validates with
        the same rules adding applies; the name is not editable here -
        renaming would silently strand the routine's last-run state.
        """
        self._editing_routine = name
        self._routine_note.configure(
            text=f"Editing '{name}': change the command or interval, then Save.",
            text_color=theme.TEXT_MUTED)
        self._routine_command.delete(0, "end")
        self._routine_command.insert(0, command)
        self._routine_every.delete(0, "end")
        self._routine_every.insert(0, f"{every:g}")
        # The add button becomes the save button for the edit; the name
        # entry is disabled so the key the state file is keyed on stays.
        self._routine_name.configure(state="disabled")
        self._routine_save_btn.configure(text="Save")

    def _save_routine_edit(self):
        name = self._editing_routine
        command = str(self._routine_command.get() or "").strip()
        try:
            every = float(str(self._routine_every.get() or "").strip() or 0)
        except ValueError:
            every = 0.0
        from assistant.routines import MIN_INTERVAL_MINUTES
        if not command:
            self._routine_note.configure(
                text="A routine needs a command.", text_color=theme.WARNING)
            return
        if every < MIN_INTERVAL_MINUTES:
            self._routine_note.configure(
                text=f"Interval must be at least {MIN_INTERVAL_MINUTES:g} minutes.",
                text_color=theme.WARNING)
            return
        raw = get_setting("scheduled_routines", []) or []
        if not isinstance(raw, list):
            raw = []
        for item in raw:
            if (isinstance(item, dict)
                    and str(item.get("name") or "").strip() == name):
                item["command"] = command
                item["every_minutes"] = every
        self._editing_routine = None
        self._routine_name.configure(state="normal")
        self._routine_name.delete(0, "end")
        self._routine_save_btn.configure(text="Add")
        self._write_routines(raw)

    def _add_routine(self):
        name = str(self._routine_name.get() or "").strip()
        command = str(self._routine_command.get() or "").strip()
        try:
            every = float(str(self._routine_every.get() or "").strip() or 0)
        except ValueError:
            every = 0.0
        if not name or not command:
            self._routine_note.configure(
                text="Both a name and a command are needed.",
                text_color=theme.WARNING)
            return
        raw = get_setting("scheduled_routines", []) or []
        if not isinstance(raw, list):
            raw = []
        if any(isinstance(r, dict) and str(r.get("name") or "").strip() == name
               for r in raw):
            self._routine_note.configure(
                text=f"A routine named '{name}' already exists.",
                text_color=theme.WARNING)
            return
        from assistant.routines import MIN_INTERVAL_MINUTES
        if every < MIN_INTERVAL_MINUTES:
            self._routine_note.configure(
                text=f"Interval must be at least {MIN_INTERVAL_MINUTES:g} minutes.",
                text_color=theme.WARNING)
            return
        raw.append({"name": name, "command": command,
                    "every_minutes": every, "enabled": True})
        self._write_routines(raw)

    def _toggle_routine(self, name):
        raw = get_setting("scheduled_routines", []) or []
        if not isinstance(raw, list):
            return
        for item in raw:
            if isinstance(item, dict) and str(item.get("name") or "").strip() == name:
                item["enabled"] = item.get("enabled") is False
        self._write_routines(raw)

    def _delete_routine(self, name):
        raw = get_setting("scheduled_routines", []) or []
        if not isinstance(raw, list):
            return
        raw = [item for item in raw
               if not (isinstance(item, dict)
                       and str(item.get("name") or "").strip() == name)]
        self._write_routines(raw)

    def _render_models_card(self):
        """Model manager (B5): what is installed, how it measures, pull/delete."""
        card = ctk.CTkFrame(self.content_container, fg_color=theme.CARD_BG,
                            corner_radius=theme.RADIUS, border_width=1,
                            border_color=theme.CARD_BORDER)
        card.pack(fill="x", pady=12)

        ctk.CTkLabel(card, text="Models", font=theme.font(13, "bold"),
                     text_color=theme.TEXT_PRIMARY).pack(anchor="w", padx=16,
                                                         pady=(14, 4))

        rows = _model_rows()
        if rows is None:
            detail = ("Ollama is not reachable, so the installed list "
                      "could not be read.")
        elif not rows:
            detail = "No models are installed. Pull one below."
        else:
            detail = ""
        if detail:
            ctk.CTkLabel(card, text=detail, font=theme.font(11),
                         text_color=theme.TEXT_MUTED, anchor="w",
                         wraplength=480, justify="left").pack(
                fill="x", padx=16, pady=(0, 10))

        routing = {"fast": get_setting("llm_model_fast", "qwen2.5:3b"),
                   "smart": get_setting("llm_model_smart", "") or "-",
                   "deep": get_setting("llm_model_deep", "") or "-"}
        for row in rows:
            box = ctk.CTkFrame(card, fg_color="transparent")
            box.pack(fill="x", padx=16, pady=3)
            text_col = ctk.CTkFrame(box, fg_color="transparent")
            text_col.pack(side="left", fill="x", expand=True)
            tiers = [tier for tier, name in routing.items() if name == row["name"]]
            tier_text = f" · routes {'/'.join(tiers)}" if tiers else ""
            ctk.CTkLabel(text_col, text=row["name"] + tier_text,
                         font=theme.font(12, "bold"),
                         text_color=theme.TEXT_PRIMARY, anchor="w").pack(anchor="w")
            ctk.CTkLabel(text_col, text=row["detail"], font=theme.font(10),
                         text_color=theme.TEXT_MUTED, anchor="w",
                         justify="left", wraplength=400).pack(anchor="w")
            if row["name"] == routing["fast"]:
                continue  # the always-on fallback model is not deletable here
            del_btn = ctk.CTkButton(
                box, text="Delete", width=64, height=24,
                fg_color="transparent", border_width=1,
                border_color=theme.CARD_BORDER,
                hover_color=theme.MAIN_BG, text_color=theme.DANGER,
                command=lambda n=row["name"]: self._delete_model_async(n))
            del_btn.pack(side="right")
            a11y.name_button(del_btn, f"Delete model {row['name']}")

        form = ctk.CTkFrame(card, fg_color="transparent")
        form.pack(fill="x", padx=16, pady=(8, 14))
        self._pull_name = ctk.CTkEntry(form, width=240,
                                       placeholder_text="model, e.g. qwen3:4b")
        self._pull_name.pack(side="left", padx=(0, 6))
        ctk.CTkButton(form, text="Pull", width=64,
                      command=self._pull_model_async).pack(side="left")
        self._pull_note = ctk.CTkLabel(card, text="", font=theme.font(10),
                                       text_color=theme.TEXT_MUTED,
                                       anchor="w", wraplength=480)
        self._pull_note.pack(fill="x", padx=16, pady=(0, 12))

    def _delete_model_async(self, name):
        import tkinter.messagebox as messagebox
        if not messagebox.askyesno(
                "Delete model",
                f"Delete {name} from Ollama? It can be pulled again later."):
            return

        def work():
            from gui.wizard import delete_model
            ok = delete_model(name)
            message = (f"Model {name} deleted." if ok else
                       f"Delete of {name} failed - Ollama refused or could "
                       "not be reached. Nothing was freed.")
            ui_queue.post_to(self, lambda: self._show_pull_note(message, ok))

        threading.Thread(target=work, daemon=True,
                         name="tejas-model-delete").start()

    def _pull_model_async(self):
        name = str(self._pull_name.get() or "").strip()
        if not name:
            self._show_pull_note("Type a model name first, e.g. qwen3:4b.", False)
            return
        self._show_pull_note(f"Pulling {name}... this can take minutes.", None)

        def work():
            from gui.wizard import pull_model
            ok = pull_model(name, progress=lambda text: ui_queue.post_to(
                self, lambda: self._show_pull_note(f"{name}: {text}", None)))
            self._show_pull_note(
                f"{name} pulled. Restart routing checks to pick it up."
                if ok else f"Pull of {name} failed - see the last line above.", ok)

        threading.Thread(target=work, daemon=True,
                         name="tejas-model-pull").start()

    def _show_pull_note(self, message, ok=None):
        colour = theme.TEXT_MUTED if ok is None else (
            theme.SUCCESS if ok else theme.DANGER)
        try:
            self._pull_note.configure(text=message, text_color=colour)
        except Exception:
            pass

    def _render_security(self):
        try:
            from assistant.control.service import get_control_plane
            grants = get_control_plane().list_permissions(active_only=True)
        except Exception:
            grants = []
        store.refresh_devices()
        try:
            from assistant import guard
            stopped = bool(guard.is_killed())
        except Exception:
            stopped = False

        # 1. Protection Overview Card. It must not claim protection while the
        # emergency stop is latched.
        overview = ctk.CTkFrame(
            self.content_container,
            fg_color=theme.DANGER_LIGHT if stopped else theme.SUCCESS_LIGHT,
            border_width=1,
            border_color=theme.DANGER_BORDER if stopped else theme.SUCCESS_BORDER,
            corner_radius=theme.RADIUS)
        overview.pack(fill="x", pady=4)

        inner = ctk.CTkFrame(overview, fg_color="transparent")
        inner.pack(fill="x", padx=16, pady=14)

        ctk.CTkLabel(inner, text="TEJAS is stopped" if stopped else "You're protected", font=theme.font(14, "bold"), text_color=theme.TEXT_PRIMARY, anchor="w").pack(anchor="w")
        ctk.CTkLabel(
            inner,
            text=("● All actions are paused until you resume TEJAS." if stopped
                  else "● TEJAS is working normally within safe boundaries."),
            font=theme.font(11),
            text_color=theme.DANGER if stopped else theme.SUCCESS,
            anchor="w",
        ).pack(anchor="w", pady=(2, 10))

        stat_row = ctk.CTkFrame(inner, fg_color="transparent")
        stat_row.pack(fill="x")
        waiting = actions_waiting(1 if store.pending_approval else 0)
        online_devices = [d for d in store.devices
                          if d.get("status") in ("Online", "Connected")]
        for label, val in [("Connected Devices", str(len(online_devices))),
                           ("Actions Waiting", str(waiting)),
                           ("Temporary Access Grants", str(len(grants)))]:
            col = ctk.CTkFrame(stat_row, fg_color="transparent")
            col.pack(side="left", padx=(0, 24))
            ctk.CTkLabel(col, text=val, font=theme.font(16, "bold"), text_color=theme.TEXT_PRIMARY, anchor="w").pack(anchor="w")
            ctk.CTkLabel(col, text=label, font=theme.font(10), text_color=theme.TEXT_MUTED, anchor="w").pack(anchor="w")

        # 1b. What each channel is allowed to do, in one place.
        self._render_origins_card()

        # 1c. Questions that stopped a run nobody was watching.
        self._render_waiting_card()

        # 2. Temporary Permissions Card
        perm_card = ctk.CTkFrame(self.content_container, fg_color=theme.CARD_BG, corner_radius=theme.RADIUS, border_width=1, border_color=theme.CARD_BORDER)
        perm_card.pack(fill="x", pady=12)

        ctk.CTkLabel(perm_card, text="Temporary Access", font=theme.font(13, "bold"), text_color=theme.TEXT_PRIMARY).pack(anchor="w", padx=16, pady=(14, 6))

        if not grants:
            ctk.CTkLabel(
                perm_card,
                text="No temporary access is granted right now. Grants appear here "
                     "while a task holds one, and expire on their own.",
                font=theme.font(11), text_color=theme.TEXT_MUTED, anchor="w",
                justify="left", wraplength=480,
            ).pack(fill="x", padx=16, pady=(2, 14))

        import datetime
        for grant in grants[:8]:
            p_row = ctk.CTkFrame(perm_card, fg_color=theme.MAIN_BG, corner_radius=theme.RADIUS_SM)
            p_row.pack(fill="x", padx=14, pady=4)
            p_inner = ctk.CTkFrame(p_row, fg_color="transparent")
            p_inner.pack(fill="x", padx=12, pady=10)

            p_text = ctk.CTkFrame(p_inner, fg_color="transparent")
            p_text.pack(side="left", fill="both", expand=True)

            actions = grant.actions if isinstance(grant.actions, list) else []
            ctk.CTkLabel(p_text, text=str(grant.resource or "Resource"), font=theme.font(12, "bold"), text_color=theme.TEXT_PRIMARY, anchor="w").pack(anchor="w")
            try:
                when = datetime.datetime.fromtimestamp(grant.expires_at).strftime("%H:%M")
                expiry = f"expires at {when}"
            except (TypeError, ValueError, OSError):
                expiry = "no expiry recorded"
            ctk.CTkLabel(p_text, text=f"Can: {', '.join(actions) or 'use'} · {expiry}", font=theme.font(11), text_color=theme.TEXT_MUTED, anchor="w").pack(anchor="w")

            ctk.CTkButton(
                p_inner,
                text="Remove Access",
                font=theme.font(11),
                fg_color=theme.CARD_BG,
                hover_color=theme.DANGER_LIGHT,
                text_color=theme.DANGER,
                border_width=1,
                border_color=theme.CARD_BORDER,
                corner_radius=8,
                command=lambda pid=grant.id: self._revoke_grant(pid),
            ).pack(side="right")

        ctk.CTkFrame(perm_card, height=8, fg_color="transparent").pack()

        # 3. Emergency Stop Card
        stop_card = ctk.CTkFrame(self.content_container, fg_color=theme.CARD_BG, corner_radius=theme.RADIUS, border_width=1, border_color=theme.DANGER_BORDER)
        stop_card.pack(fill="x", pady=4)

        stop_inner = ctk.CTkFrame(stop_card, fg_color="transparent")
        stop_inner.pack(fill="x", padx=16, pady=14)

        ctk.CTkLabel(stop_inner, text="Something wrong?", font=theme.font(13, "bold"), text_color=theme.TEXT_PRIMARY, anchor="w").pack(anchor="w")
        ctk.CTkLabel(
            stop_inner,
            text="Instantly pause all background tasks and revoke temporary device access.",
            font=theme.font(11),
            text_color=theme.TEXT_MUTED,
            anchor="w",
        ).pack(anchor="w", pady=(2, 10))

        ctk.CTkButton(
            stop_inner,
            text="Stop TEJAS",
            font=theme.font(12, "bold"),
            fg_color=theme.DANGER,
            hover_color=theme.DANGER_HOVER,
            text_color=theme.ON_ACCENT,
            corner_radius=8,
            height=34,
            command=self._confirm_emergency_stop,
        ).pack(anchor="w")

        if stopped:
            ctk.CTkButton(
                stop_inner,
                text="Resume TEJAS",
                font=theme.font(11, "bold"),
                fg_color=theme.MAIN_BG,
                hover_color=theme.CARD_BORDER,
                text_color=theme.SUCCESS,
                border_width=1,
                border_color=theme.SUCCESS_BORDER,
                corner_radius=8,
                height=32,
                command=self._resume_tejas,
            ).pack(anchor="w", pady=(10, 0))

        self._render_backup_card()

    _ORIGINS = (
        ("voice", "Spoken commands"),
        ("desktop", "Typed in this window"),
        ("mobile", "Phone or API"),
        ("telegram", "Telegram"),
        ("routine", "Scheduled routines"),
    )

    def _render_origins_card(self):
        """Read-only view of the safety policy per origin.

        The policy lived only in config.json, so the four channels could
        disagree silently. Showing the tiers makes the model legible.
        """
        policy = get_setting("safety", {}) or {}
        card = ctk.CTkFrame(self.content_container, fg_color=theme.CARD_BG,
                            corner_radius=theme.RADIUS, border_width=1,
                            border_color=theme.CARD_BORDER)
        card.pack(fill="x", pady=12)

        ctk.CTkLabel(card, text="What each channel may do",
                     font=theme.font(13, "bold"),
                     text_color=theme.TEXT_PRIMARY, anchor="w").pack(
            anchor="w", padx=16, pady=(14, 2))
        ctk.CTkLabel(
            card,
            text=("Set in config.json (safety). An origin with no block of "
                  "its own follows the voice policy."),
            font=theme.font(10), text_color=theme.TEXT_MUTED, anchor="w",
            justify="left", wraplength=520,
        ).pack(anchor="w", padx=16, pady=(0, 8))

        for key, label in self._ORIGINS:
            rule = policy.get(key)
            if not isinstance(rule, dict) or not rule:
                summary = "follows the voice policy"
            elif str(rule.get("mode", "")).lower() == "deny_all":
                summary = "everything denied"
            else:
                allowed = [tier for tier in ("safe", "sensitive", "destructive")
                           if rule.get(f"allow_{tier}")]
                asks = [tier for tier in ("safe", "sensitive", "destructive")
                        if rule.get(f"confirm_{tier}")]
                summary = "allowed: " + (", ".join(allowed) or "nothing")
                if asks:
                    summary += " \u00b7 asks first: " + ", ".join(asks)
            row = ctk.CTkFrame(card, fg_color=theme.MAIN_BG,
                               corner_radius=theme.RADIUS_SM)
            row.pack(fill="x", padx=14, pady=3)
            ctk.CTkLabel(row, text=label, font=theme.font(11, "bold"),
                         text_color=theme.TEXT_PRIMARY, anchor="w",
                         width=170).pack(side="left", padx=12, pady=8)
            ctk.CTkLabel(row, text=summary, font=theme.font(11),
                         text_color=theme.TEXT_SECONDARY, anchor="w",
                         justify="left").pack(side="left", fill="x",
                                               expand=True, pady=8)

        ctk.CTkFrame(card, height=8, fg_color="transparent").pack()

    def _render_waiting_card(self):
        """The headless approval queue, answerable without a terminal.

        Only drawn when something is waiting: an empty "nothing here" card
        every day trains people to ignore the one that matters.
        """
        waiting = headless_waiting()
        problem = headless_error()
        if not waiting and not problem:
            return

        card = ctk.CTkFrame(self.content_container, fg_color=theme.CARD_BG,
                            corner_radius=theme.RADIUS, border_width=1,
                            border_color=theme.DANGER_BORDER if problem else (
                                theme.WARNING_BORDER
                                if hasattr(theme, "WARNING_BORDER")
                                else theme.CARD_BORDER))
        card.pack(fill="x", pady=12)

        heading = ctk.CTkFrame(card, fg_color="transparent")
        heading.pack(fill="x", padx=16, pady=(14, 2))
        ctk.CTkLabel(heading, text="Waiting for your answer",
                     font=theme.font(13, "bold"),
                     text_color=theme.TEXT_PRIMARY, anchor="w").pack(side="left")
        ctk.CTkLabel(heading, text=str(len(waiting)),
                     font=theme.font(12, "bold"),
                     text_color=theme.TEXT_MUTED).pack(side="left", padx=8)

        if problem:
            # A file we cannot read is not an empty file. Say which one.
            ctk.CTkLabel(
                card, text=f"{problem}", font=theme.font(11),
                text_color=theme.DANGER, anchor="w", justify="left",
                wraplength=520,
            ).pack(fill="x", padx=16, pady=(0, 10))

        if not waiting:
            ctk.CTkFrame(card, height=8, fg_color="transparent").pack()
            return

        ctk.CTkLabel(
            card,
            text=("A run with no microphone - a scheduled task, or "
                  "--text - stopped here instead of guessing. Answering "
                  "applies to that one action."),
            font=theme.font(11), text_color=theme.TEXT_MUTED, anchor="w",
            justify="left", wraplength=520,
        ).pack(fill="x", padx=16, pady=(0, 8))

        for entry in waiting:
            self._render_waiting_row(card, entry)

        ctk.CTkFrame(card, height=8, fg_color="transparent").pack()

    def _render_waiting_row(self, card, entry):
        row = ctk.CTkFrame(card, fg_color=theme.MAIN_BG,
                           corner_radius=theme.RADIUS_SM)
        row.pack(fill="x", padx=14, pady=4)

        inner = ctk.CTkFrame(row, fg_color="transparent")
        inner.pack(fill="x", padx=12, pady=10)

        text_col = ctk.CTkFrame(inner, fg_color="transparent")
        text_col.pack(side="left", fill="both", expand=True)
        ctk.CTkLabel(
            # Untruncated: approving a prefix of a destructive command is
            # approving something nobody read.
            text_col, text=str(entry.get("action") or "Action"),
            font=theme.font(12, "bold"), text_color=theme.TEXT_PRIMARY,
            anchor="w", justify="left", wraplength=330,
        ).pack(anchor="w")
        meta = f"asked {_ago(entry.get('created'))}"
        try:
            left = float(entry.get("expires") or 0) - time.time()
            if left > 0:
                meta += (f" \u00b7 expires in {int(left // 3600)}h"
                         if left >= 3600 else
                         f" \u00b7 expires in {max(1, int(left // 60))}m")
        except (TypeError, ValueError):
            pass
        if entry.get("tool"):
            meta += f" · tool: {entry['tool']}"
        if entry.get("tier"):
            meta += f" · {entry['tier']}"
        ctk.CTkLabel(text_col, text=meta, font=theme.font(10),
                     text_color=theme.TEXT_MUTED, anchor="w").pack(anchor="w")

        buttons = ctk.CTkFrame(inner, fg_color="transparent")
        buttons.pack(side="right")
        stored = str(entry.get("instruction") or "").strip()
        ctk.CTkButton(
            buttons, text="Approve & run" if stored else "Approve once",
            font=theme.font(10, "bold"), width=112, height=28,
            corner_radius=8,
            command=lambda e=entry: self._approve_waiting(e, "once"),
        ).pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            buttons, text="Allow 1 hour", font=theme.font(10), width=94,
            height=28, corner_radius=8, fg_color=theme.CARD_BG,
            hover_color=theme.CARD_HOVER, text_color=theme.TEXT_SECONDARY,
            border_width=1, border_color=theme.CARD_BORDER,
            command=lambda e=entry: self._approve_waiting(e, "tool"),
        ).pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            buttons, text="Deny", font=theme.font(10), width=64, height=28,
            corner_radius=8, fg_color="transparent",
            hover_color=theme.DANGER_LIGHT, text_color=theme.DANGER,
            command=lambda e=entry: self._deny_waiting(e),
        ).pack(side="left")

    def _approve_waiting(self, entry, scope):
        ok, message = approve_waiting(
            entry.get("id"), scope, on_command=self.on_execute_command)
        store.add_system_log(message, "completed" if ok else "waiting")
        self._render_content()

    def _deny_waiting(self, entry):
        ok, message = deny_waiting(entry.get("id"))
        store.add_system_log(message, "completed" if ok else "waiting")
        self._render_content()

    def _resume_tejas(self):
        try:
            from assistant.safety_stop import reset_hard_stop
            reset_hard_stop()
        except Exception as error:
            store.add_system_log(f"Could not resume TEJAS: {error}", "waiting")
            return
        store.add_system_log("TEJAS resumed: actions are allowed again.", "completed")
        self._render_content()

    def _revoke_grant(self, permission_id: str):
        """Remove one temporary grant, through the control plane."""
        try:
            from assistant.control.service import get_control_plane
            removed = get_control_plane().revoke(permission_id, "removed in Settings")
        except Exception as error:
            store.add_system_log(f"Could not remove that access: {error}", "waiting")
            return
        store.add_system_log(
            "Removed temporary access." if removed else
            "That access was already gone.", "completed")
        self._render_content()

    def _render_backup_card(self):
        """The credential key is outside the database; offer a real backup."""
        card = ctk.CTkFrame(self.content_container, fg_color=theme.CARD_BG,
                            corner_radius=theme.RADIUS, border_width=1,
                            border_color=theme.CARD_BORDER)
        card.pack(fill="x", pady=12)

        ctk.CTkLabel(card, text="Credential Backup", font=theme.font(13, "bold"),
                     text_color=theme.TEXT_PRIMARY).pack(anchor="w", padx=16, pady=(14, 4))
        ctk.CTkLabel(
            card,
            text="The key that unlocks saved credentials is not in the database. "
                 "A lost key means a lost vault, so make a passphrase-protected copy.",
            font=theme.font(11), text_color=theme.TEXT_MUTED, anchor="w",
            justify="left", wraplength=480,
        ).pack(fill="x", padx=16, pady=(0, 10))

        ctk.CTkButton(
            card, text="Back up credentials", font=theme.font(11, "bold"),
            fg_color=theme.ACCENT, hover_color=theme.ACCENT_HOVER,
            text_color=theme.ON_ACCENT, corner_radius=8, width=160, height=30,
            command=self._backup_credentials,
        ).pack(anchor="w", padx=16, pady=(0, 14))

    def _backup_credentials(self):
        from tkinter import filedialog, messagebox, simpledialog

        from assistant.memory import get_data_dir

        if not (get_data_dir() / "secret.key").exists():
            store.add_system_log(
                "Nothing to back up yet: the credential key is created when the "
                "first credential is saved.", "waiting")
            return

        path = filedialog.asksaveasfilename(
            title="Save credential backup",
            defaultextension=".vault",
            filetypes=[("TEJAS vault", "*.vault"), ("All files", "*")],
            parent=self.winfo_toplevel(),
        )
        if not path:
            return
        passphrase = simpledialog.askstring(
            "Backup passphrase",
            "Choose a passphrase for this backup. Without it the file cannot "
            "be restored.", show="\u2022", parent=self.winfo_toplevel())
        if not passphrase:
            return

        def work():
            from assistant.secrets_backup import export_bundle
            ok = True
            try:
                result = export_bundle(path, passphrase)
            except Exception as error:
                ok = False
                message = f"Backup failed: {error}"
            else:
                message = (f"Saved {result['secrets']} credential(s) to "
                           f"{result['path']}.")
            # A failed backup is not a completed action, and must not read as
            # one in the log or the popup.
            store.add_system_log(message, "completed" if ok else "waiting")
            show = messagebox.showinfo if ok else messagebox.showerror
            ui_queue.post_to(self, lambda: show(
                "Credential backup", message, parent=self.winfo_toplevel()))

        threading.Thread(target=work, daemon=True, name="tejas-vault-backup").start()

    def _confirm_emergency_stop(self):
        modal = ctk.CTkToplevel(self)
        # A CTkToplevel paints its default light surface before the dark theme
        # reaches it. Build hidden, place it, then reveal it in one step.
        modal.withdraw()
        modal.title("Stop TEJAS?")
        modal.resizable(False, False)
        modal.configure(fg_color=theme.CARD_BG)
        modal.transient(self)

        inner = ctk.CTkFrame(modal, fg_color=theme.CARD_BG)
        inner.pack(fill="both", expand=True, padx=20, pady=20)

        ctk.CTkLabel(inner, text="Stop TEJAS?", font=theme.font(16, "bold"), text_color=theme.DANGER).pack(anchor="w")
        
        info = (
            "This will:\n\n"
            "• Stop ongoing tasks immediately\n"
            "• Remove all temporary access tokens\n"
            "• Prevent new actions\n\n"
            "Your files will not be deleted."
        )
        ctk.CTkLabel(inner, text=info, font=theme.font(11), text_color=theme.TEXT_SECONDARY, justify="left", anchor="w").pack(anchor="w", pady=10)

        btn_row = ctk.CTkFrame(inner, fg_color="transparent")
        btn_row.pack(fill="x", pady=(10, 0))

        ctk.CTkButton(
            btn_row,
            text="Cancel",
            font=theme.font(11),
            fg_color=theme.MAIN_BG,
            text_color=theme.TEXT_PRIMARY,
            hover_color=theme.CARD_BORDER,
            corner_radius=8,
            command=modal.destroy,
        ).pack(side="left", expand=True, fill="x", padx=(0, 6))

        def _do_stop():
            modal.destroy()
            try:
                from assistant.safety_stop import hard_stop
                hard_stop(source="gui")
            except Exception as e:
                store.add_system_log(f"Emergency stop error: {e}", "error")
            store.add_system_log("EMERGENCY STOP: All tasks paused, overwatch halted, kill switch active.", "completed")
            # The overview card must stop saying "protected" immediately.
            if self.active_section == "Security":
                self._render_content()

        ctk.CTkButton(
            btn_row,
            text="Stop Everything",
            font=theme.font(11, "bold"),
            fg_color=theme.DANGER,
            hover_color=theme.DANGER_HOVER,
            text_color=theme.ON_ACCENT,
            corner_radius=8,
            command=_do_stop,
        ).pack(side="left", expand=True, fill="x", padx=(6, 0))

        modal.update_idletasks()
        width, height = 380, 260
        try:
            x = self.winfo_rootx() + (self.winfo_width() - width) // 2
            y = self.winfo_rooty() + (self.winfo_height() - height) // 2
        except Exception:
            x = y = 0
        modal.geometry(f"{width}x{height}+{max(0, x)}+{max(0, y)}")
        modal.deiconify()
        modal.lift()
        modal.grab_set()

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

        ctk.CTkLabel(card, text="What TEJAS Remembers", font=theme.font(14, "bold"), text_color=theme.TEXT_PRIMARY).pack(anchor="w", padx=16, pady=(14, 4))
        ctk.CTkLabel(card, text="TEJAS learns your preferences so you don't have to repeat yourself.", font=theme.font(11), text_color=theme.TEXT_MUTED).pack(anchor="w", padx=16, pady=(0, 12))

        # A memory the user types here goes through the same vector store as
        # one TEJAS saves by voice.
        entry_row = ctk.CTkFrame(card, fg_color="transparent")
        entry_row.pack(fill="x", padx=16, pady=(0, 12))
        self.memory_entry = ctk.CTkEntry(
            entry_row,
            placeholder_text="Something TEJAS should remember...",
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
                             name="tejas-memory-load").start()

        if not store.memories:
            ctk.CTkLabel(
                card,
                text=("Loading memories..."
                      if self._memory_state == "loading" else
                      "Nothing remembered yet. Ask TEJAS to remember something "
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
                f"TEJAS will stop remembering this fact:\n\n{fact}\n\nForget it?",
                parent=self.winfo_toplevel()):
            return
        store.forget_memory(memory_id)
        self._render_content()

    def _render_services(self):
        card = ctk.CTkFrame(self.content_container, fg_color=theme.CARD_BG, corner_radius=theme.RADIUS, border_width=1, border_color=theme.CARD_BORDER)
        card.pack(fill="x", pady=4)

        ctk.CTkLabel(card, text="Connected Services", font=theme.font(14, "bold"), text_color=theme.TEXT_PRIMARY).pack(anchor="w", padx=16, pady=(14, 4))
        ctk.CTkLabel(card, text="Third-party platforms and integrations connected to TEJAS.", font=theme.font(11), text_color=theme.TEXT_MUTED).pack(anchor="w", padx=16, pady=(0, 12))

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
        self._render_latency_card()
        self._render_cloud_card()

        card = ctk.CTkFrame(self.content_container, fg_color=theme.CARD_BG, corner_radius=theme.RADIUS, border_width=1, border_color=theme.CARD_BORDER)
        card.pack(fill="x", pady=4)

        ctk.CTkLabel(card, text="Your AI Helpers", font=theme.font(14, "bold"), text_color=theme.TEXT_PRIMARY).pack(anchor="w", padx=16, pady=(14, 4))
        ctk.CTkLabel(card, text="TEJAS coordinates specialized internal helpers for you behind the scenes.", font=theme.font(11), text_color=theme.TEXT_MUTED).pack(anchor="w", padx=16, pady=(0, 12))

        store.refresh_helpers()
        if not store.ai_helpers:
            ctk.CTkLabel(
                card,
                text="No helpers registered yet. TEJAS registers one when a helper starts.",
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

    def _render_doctor(self):
        """Run the same read-only checks as `tejas doctor`, in the dashboard."""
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
            pass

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
                            "detail": str(error), "fix": "Run tejas doctor in a terminal."}]
            # Reading a week of ledger lines can take a moment on a big audit
            # file; it belongs in this worker, not on the UI thread.
            try:
                from assistant import task_journal
                weekly = task_journal.get_weekly_failure_summary(7)
            except Exception:
                weekly = {}
            ui_queue.post_to(self, lambda: self._show_doctor(results, weekly))

        threading.Thread(target=work, daemon=True, name="tejas-doctor").start()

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
                text="No model calls measured yet. The table fills as TEJAS thinks.",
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

    def _render_cloud_card(self):
        """The free hosted brain: provider, key, switch.

        Free tiers are rate limited and may use prompts to improve the
        provider's models, so this stays off until the user turns it on. The
        local engine is still the default and still the fallback.
        """
        from assistant import cloud_brain

        status = cloud_brain.status()
        # status already folds in an old Featherless-only config, so the switch
        # shows what is actually in use instead of a second guess at it.
        enabled = bool(status["enabled"])
        labels = [entry["label"] for entry in cloud_brain.PRESETS.values()]
        current = cloud_brain.preset()["label"]

        card = ctk.CTkFrame(self.content_container, fg_color=theme.CARD_BG, corner_radius=theme.RADIUS, border_width=1, border_color=theme.CARD_BORDER)
        card.pack(fill="x", pady=(4, 12))
        wrap_pairs = []

        ctk.CTkLabel(card, text="Free Cloud Brain", font=theme.font(14, "bold"), text_color=theme.TEXT_PRIMARY).pack(anchor="w", padx=16, pady=(14, 4))
        description = ctk.CTkLabel(
            card,
            text=("Groq, Google AI Studio, Cerebras, Mistral, OpenRouter, "
                  "SambaNova, NVIDIA, GitHub Models and more run a free tier - no "
                  "card, no bill. Add a key for as many as you like: each keeps "
                  "its own daily budget and a spent or busy one hands the "
                  "request to the next."),
            font=theme.font(11), text_color=theme.TEXT_MUTED,
            justify="left", anchor="w",
        )
        description.pack(anchor="w", padx=16, pady=(0, 12))
        wrap_pairs.append((description, 40))

        # Say the unproven part out loud instead of leaving it to the README.
        experimental = ctk.CTkLabel(
            card,
            text=("Experimental: cloud vision and the cloud-written plan are "
                  "written and unit-tested but have not made a real call in "
                  "this build. Test them with `python -m assistant.cloud_brain "
                  "--test-vision` and `python -m assistant.cloud_plan \"goal\"`."),
            font=theme.font(10), text_color=theme.WARNING,
            justify="left", anchor="w",
        )
        experimental.pack(anchor="w", padx=16, pady=(0, 12))
        wrap_pairs.append((experimental, 40))

        row = ctk.CTkFrame(card, fg_color=theme.MAIN_BG, corner_radius=theme.RADIUS_SM)
        row.pack(fill="x", padx=14, pady=4)
        inner = ctk.CTkFrame(row, fg_color="transparent")
        inner.pack(fill="x", padx=12, pady=10)

        col = ctk.CTkFrame(inner, fg_color="transparent")
        col.pack(side="left", fill="both", expand=True)
        ctk.CTkLabel(col, text="Use the free cloud brain", font=theme.font(12, "bold"), text_color=theme.TEXT_PRIMARY, anchor="w").pack(anchor="w")
        ctk.CTkLabel(col, text=status["detail"], font=theme.font(10), text_color=theme.TEXT_MUTED, anchor="w", wraplength=380, justify="left").pack(anchor="w", pady=(2, 0))

        ctk.CTkLabel(
            inner,
            text=f"● {status['label']}",
            font=theme.font(11, "bold"),
            text_color=theme.SUCCESS if status["connected"] else theme.TEXT_MUTED,
        ).pack(side="right", padx=(8, 8))

        self.cloud_switch = ctk.CTkSwitch(inner, text="", onvalue=True, offvalue=False, command=self._toggle_cloud_brain)
        if enabled:
            self.cloud_switch.select()
        else:
            self.cloud_switch.deselect()
        self.cloud_switch.pack(side="right")

        pick_row = ctk.CTkFrame(card, fg_color=theme.MAIN_BG, corner_radius=theme.RADIUS_SM)
        pick_row.pack(fill="x", padx=14, pady=4)
        pick_inner = ctk.CTkFrame(pick_row, fg_color="transparent")
        pick_inner.pack(fill="x", padx=12, pady=10)
        ctk.CTkLabel(pick_inner, text="Provider", font=theme.font(12, "bold"), text_color=theme.TEXT_PRIMARY).pack(side="left")

        self.cloud_provider_menu = ctk.CTkOptionMenu(
            pick_inner, values=labels, width=170, height=30,
            font=theme.font(11), fg_color=theme.CARD_BG, button_color=theme.CARD_BG,
            button_hover_color=theme.SIDEBAR_HOVER, text_color=theme.TEXT_PRIMARY,
            dropdown_fg_color=theme.CARD_BG, command=self._pick_cloud_provider,
        )
        self.cloud_provider_menu.set(current)
        self.cloud_provider_menu.pack(side="right")

        chain_row = ctk.CTkFrame(card, fg_color=theme.MAIN_BG, corner_radius=theme.RADIUS_SM)
        chain_row.pack(fill="x", padx=14, pady=4)
        chain_inner = ctk.CTkFrame(chain_row, fg_color="transparent")
        chain_inner.pack(fill="x", padx=12, pady=10)
        ctk.CTkLabel(chain_inner, text="Automatic failover", font=theme.font(12, "bold"), text_color=theme.TEXT_PRIMARY, anchor="w").pack(anchor="w")
        summary = cloud_brain.chain_summary()
        summary_label = ctk.CTkLabel(
            chain_inner,
            text=summary or "Only this provider is set up. Add a second key and it takes over when the first runs out.",
            font=theme.font(10), text_color=theme.TEXT_MUTED,
            justify="left", anchor="w",
        )
        summary_label.pack(anchor="w", pady=(2, 0))
        wrap_pairs.append((summary_label, 90))

        reset_label = ctk.CTkLabel(
            chain_inner,
            text=("Counts reset at midnight on this computer's clock. A "
                  "provider may reset its own allowance at a different time, "
                  "so a fresh local day can still meet a 429."),
            font=theme.font(9), text_color=theme.TEXT_MUTED,
            justify="left", anchor="w",
        )
        reset_label.pack(anchor="w", pady=(4, 0))
        wrap_pairs.append((reset_label, 90))

        # Routing and cloud telemetry in one line: measured calls, provider
        # readiness and any approval that is still waiting.
        try:
            from assistant import telemetry
            telemetry_line = telemetry.summary_line()
        except Exception:
            telemetry_line = ""
        if telemetry_line:
            telemetry_label = ctk.CTkLabel(
                chain_inner, text=telemetry_line, font=theme.font(10),
                text_color=theme.INFO, anchor="w", justify="left",
            )
            telemetry_label.pack(anchor="w", pady=(4, 0))
            wrap_pairs.append((telemetry_label, 90))

        # One row per provider, so every key can be added, replaced, removed
        # and checked here instead of only the picked provider's.
        keys_row = ctk.CTkFrame(card, fg_color=theme.MAIN_BG, corner_radius=theme.RADIUS_SM)
        keys_row.pack(fill="x", padx=14, pady=(4, 14))
        keys_inner = ctk.CTkFrame(keys_row, fg_color="transparent")
        keys_inner.pack(fill="x", padx=12, pady=10)
        heading = ctk.CTkFrame(keys_inner, fg_color="transparent")
        heading.pack(fill="x")
        ctk.CTkLabel(heading, text="API keys", font=theme.font(12, "bold"),
                     text_color=theme.TEXT_PRIMARY, anchor="w").pack(side="left")
        self._cloud_test_all_button = ctk.CTkButton(
            heading, text="Test all", font=theme.font(10),
            fg_color=theme.CARD_BG, hover_color=theme.SIDEBAR_HOVER,
            text_color=theme.TEXT_PRIMARY, border_width=1,
            border_color=theme.CARD_BORDER, corner_radius=8,
            width=74, height=26, command=self._test_all_cloud_keys,
        )
        self._cloud_test_all_button.pack(side="right")

        stored = cloud_brain.keys()
        expanded = getattr(self, "_show_all_cloud", None)
        if expanded is None:
            # First run (no keys) shows everything; afterwards only what is
            # keyed, so the card does not stay a twelve-row wall.
            expanded = not stored
        self._show_all_cloud = expanded
        if stored:
            ctk.CTkButton(
                heading,
                text="Show fewer" if expanded else f"Show all {len(cloud_brain.PRESETS) - 1}",
                font=theme.font(10), fg_color=theme.CARD_BG,
                hover_color=theme.SIDEBAR_HOVER, text_color=theme.TEXT_PRIMARY,
                border_width=1, border_color=theme.CARD_BORDER,
                corner_radius=8, width=96, height=26,
                command=self._toggle_cloud_rows,
            ).pack(side="right", padx=(0, 6))

        intro = ctk.CTkLabel(
            keys_inner,
            text=("One key per provider. Save puts it in config.local.json; "
                  "Test sends one real request to that provider and says what "
                  "came back. A key its provider refuses is skipped until you "
                  "replace it. Get key opens that provider's signup page."),
            font=theme.font(10), text_color=theme.TEXT_MUTED, anchor="w",
            justify="left",
        )
        intro.pack(anchor="w", pady=(2, 6))
        wrap_pairs.append((intro, 72))

        self._cloud_key_entries = {}
        self._cloud_key_labels = {}
        self._cloud_test_buttons = {}
        self._cloud_remove_buttons = {}
        self._cloud_vision_buttons = {}
        visible = [n for n in cloud_brain.PRESETS
                   if expanded or n == "custom" or stored.get(n)]
        for name in visible:
            entry = cloud_brain.PRESETS[name]
            saved = bool(stored.get(name))
            line = ctk.CTkFrame(keys_inner, fg_color="transparent")
            line.pack(fill="x", pady=(6, 0))

            head = ctk.CTkFrame(line, fg_color="transparent")
            head.pack(fill="x")
            ctk.CTkLabel(head, text=entry["label"], font=theme.font(11, "bold"),
                         text_color=theme.TEXT_PRIMARY, anchor="w",
                         width=112).pack(side="left")
            hint, colour = self._cloud_row_notes(cloud_brain, name)
            status_label = ctk.CTkLabel(
                head, text=hint, font=theme.font(10), text_color=colour,
                anchor="w", justify="left",
            )
            status_label.pack(side="left", fill="x", expand=True, padx=(6, 0))
            wrap_pairs.append((status_label, 210))
            if entry.get("key_url"):
                ctk.CTkButton(
                    head, text="Get key ↗", font=theme.font(10),
                    fg_color="transparent", hover_color=theme.SIDEBAR_HOVER,
                    text_color=theme.INFO, width=62, height=22,
                    command=lambda url=entry["key_url"]: self._open_key_page(url),
                ).pack(side="right")

            if name == "custom":
                # A private endpoint may need no key at all, so an empty field
                # is not the same unfinished state it is for a hosted provider.
                placeholder = "Paste a key (only if this endpoint needs one)"
            else:
                placeholder = ("Paste a new key to replace the saved one"
                               if saved else f"Paste your {entry['label']} key")

            entry_row = ctk.CTkFrame(line, fg_color="transparent")
            entry_row.pack(fill="x", pady=(3, 0))
            field = ctk.CTkEntry(
                entry_row, show="•", placeholder_text=placeholder,
                font=theme.font(11), fg_color=theme.CARD_BG,
                border_color=theme.CARD_BORDER, corner_radius=8, height=28,
            )
            field.pack(side="left", fill="x", expand=True)
            field.bind("<Return>", lambda _event, p=name: self._save_cloud_key(p))
            ctk.CTkButton(
                entry_row, text="Save", font=theme.font(10), fg_color=theme.ACCENT,
                hover_color=theme.ACCENT_HOVER, text_color=theme.ON_ACCENT,
                corner_radius=8, width=54, height=28,
                command=lambda p=name: self._save_cloud_key(p),
            ).pack(side="left", padx=(6, 0))
            test_button = ctk.CTkButton(
                entry_row, text="Test", font=theme.font(10), fg_color=theme.CARD_BG,
                hover_color=theme.SIDEBAR_HOVER, text_color=theme.TEXT_PRIMARY,
                border_width=1, border_color=theme.CARD_BORDER, corner_radius=8,
                width=54, height=28,
                command=lambda p=name: self._test_cloud_key(p),
            )
            test_button.pack(side="left", padx=(6, 0))
            if entry.get("vision_model"):
                # Present for every vision preset, greyed until a key exists,
                # so saving one never shifts the row.
                vision_button = ctk.CTkButton(
                    entry_row, text="Vision", font=theme.font(10),
                    fg_color=theme.CARD_BG, hover_color=theme.SIDEBAR_HOVER,
                    text_color=theme.TEXT_PRIMARY, text_color_disabled=theme.TEXT_MUTED,
                    border_width=1, border_color=theme.CARD_BORDER,
                    corner_radius=8, width=60, height=28,
                    state="normal" if saved else "disabled",
                    command=lambda p=name: self._test_cloud_vision(p),
                )
                vision_button.pack(side="left", padx=(6, 0))
                self._cloud_vision_buttons[name] = vision_button
            # Remove is always here, greyed out until a key is saved. A row
            # that grows a button after saving shifts every field beside it.
            remove_button = ctk.CTkButton(
                entry_row, text="Remove", font=theme.font(10),
                fg_color=theme.CARD_BG, hover_color=theme.DANGER_LIGHT,
                text_color=theme.DANGER, text_color_disabled=theme.TEXT_MUTED,
                border_width=1, border_color=theme.CARD_BORDER,
                corner_radius=8, width=64, height=28,
                state="normal" if saved else "disabled",
                command=lambda p=name: self._clear_cloud_key(p),
            )
            remove_button.pack(side="left", padx=(6, 0))

            self._cloud_key_entries[name] = field
            self._cloud_key_labels[name] = status_label
            self._cloud_test_buttons[name] = test_button
            self._cloud_remove_buttons[name] = remove_button

        self._bind_card_wrap(card, wrap_pairs)

    def _toggle_cloud_brain(self):
        from assistant import cloud_brain
        from assistant.config import update_setting

        on = bool(self.cloud_switch.get())
        if not on and cloud_brain.legacy_active():
            # Keep the provider the card is showing before retiring the old
            # switch, or turning it back on would silently land on Groq.
            update_setting("cloud_provider", "featherless")
        update_setting("cloud_brain_enabled", on)
        if not on:
            # One switch means one brain: turning it off must also retire the
            # old Featherless setting that would otherwise switch it back on.
            update_setting("featherless_enabled", False)
        if on and not cloud_brain.api_key():
            store.add_system_log("The free cloud brain needs a key before it can be used", "waiting")
        elif on:
            store.add_system_log(f"Cloud brain: {cloud_brain.status()['detail']}", "completed")
        else:
            store.add_system_log("Thinking on this computer", "completed")
        self._render_content()

    def _pick_cloud_provider(self, choice):
        from assistant import cloud_brain
        from assistant.config import update_setting

        for name, entry in cloud_brain.PRESETS.items():
            if entry["label"] == choice:
                update_setting("cloud_provider", name)
                # Picking a provider by hand moves the old config across.
                update_setting("featherless_enabled", False)
                break
        store.add_system_log(f"Cloud brain provider set to {choice}", "completed")
        self._render_content()

    def _bind_card_wrap(self, card, pairs):
        """Keep wrapping text inside the card when the window is resized.

        `wraplength` is in scaled units, while `winfo_width` is physical, so
        the width is divided by the widget scaling before it is used; without
        that the text wraps past the card's right edge.
        """
        labels = [(label, pad) for label, pad in pairs if label is not None]

        def resize(_event=None):
            try:
                from customtkinter import ScalingTracker
                factor = ScalingTracker.get_widget_scaling(card) or 1.0
            except Exception:
                factor = 1.0
            width = card.winfo_width() / factor
            for label, pad in labels:
                try:
                    label.configure(wraplength=max(220, width - pad))
                except Exception:
                    pass

        card.bind("<Configure>", resize)

    def _cloud_row_notes(self, cloud_brain, name):
        """The one line beside a provider: key state, today's count, last check."""
        key = cloud_brain.keys().get(name, "")
        if not key:
            if name == "custom":
                return "optional - set cloud_base_url", theme.TEXT_MUTED
            return "no key yet", theme.TEXT_MUTED
        refused = cloud_brain.rejection(name)
        if refused:
            return (f"rejected ({refused.get('code')}) - paste a fresh key",
                    theme.DANGER)

        hint = cloud_brain.key_hint(name)
        parts = [f"key saved {hint}".strip()]
        limit = cloud_brain.daily_limit(name)
        used = cloud_brain.usage(name)["requests"]
        paused = cloud_brain.paused(name)
        if paused:
            parts.append("paused after a 429")
        elif limit > 0 and used >= limit:
            parts.append("daily cap spent")
        elif limit > 0:
            parts.append(f"{used}/{limit} today")
        check = cloud_brain.last_check(name)
        if check and not check.get("vision"):
            parts.append(f"checked {_ago(check.get('at'))}: "
                         f"{'OK' if check.get('ok') else 'failed'}")
        colour = theme.WARNING if paused or (limit > 0 and used >= limit) else theme.SUCCESS
        return " · ".join(parts), colour

    def _open_key_page(self, url):
        """Open a provider's signup page in the user's browser."""
        import webbrowser
        try:
            webbrowser.open(url)
        except Exception as error:
            store.add_system_log(f"Could not open the key page: {error}", "failed")

    def _toggle_cloud_rows(self):
        self._show_all_cloud = not bool(getattr(self, "_show_all_cloud", True))
        self._render_content()

    def _cloud_status(self, provider, text, colour):
        """Write one provider's result line. Safe once the card is gone."""
        label = getattr(self, "_cloud_key_labels", {}).get(provider)
        try:
            label.configure(text=text, text_color=colour)
        except Exception:
            pass

    def _test_button(self, provider, text, state):
        """One provider's Test button, whichever card is currently built."""
        button = getattr(self, "_cloud_test_buttons", {}).get(provider)
        try:
            button.configure(text=text, state=state)
        except Exception:
            pass

    def _save_cloud_key(self, provider):
        from assistant import cloud_brain
        from assistant.config import update_setting

        field = getattr(self, "_cloud_key_entries", {}).get(provider)
        if field is None:
            return
        key = str(field.get() or "").strip()
        if not key:
            self._cloud_status(provider, "Type or paste a key first", theme.WARNING)
            return
        other = cloud_brain.duplicate_of(provider, key)
        if other:
            # Testing it would fail for a reason that looks like the provider's
            # fault, so refuse before it is stored.
            self._cloud_status(
                provider,
                f"That key is already saved for "
                f"{cloud_brain.preset(other)['label']}. One key per provider.",
                theme.WARNING)
            return
        if provider == "featherless" and cloud_brain.legacy_active():
            # A pasted key must be the one used, not the hidden legacy key.
            update_setting("cloud_provider", "featherless")
            update_setting("featherless_enabled", False)
        cloud_brain.set_key(provider, key)
        # The value itself never reaches the log or the screen again.
        backups = cloud_brain.status()["backups"]
        store.add_system_log(
            f"Saved your {cloud_brain.preset(provider)['label']} key"
            + (f" - {backups} backup(s) on standby" if backups else ""),
            "completed")
        self._render_content()

    def _test_cloud_key(self, provider, vision=False):
        """One real request to that provider, off the UI thread."""
        from assistant import cloud_brain

        if getattr(self, "_cloud_busy", False):
            return
        self._cloud_busy = True
        self._test_button(provider, "Testing", "disabled")
        self._cloud_status(
            provider,
            "Sending one picture..." if vision else "Sending one request...",
            theme.TEXT_MUTED)

        def work():
            check = cloud_brain.test_vision if vision else cloud_brain.test_provider
            try:
                result = check(provider)
            except Exception as error:  # a check must never kill the card
                result = {"ok": False, "label": provider, "vision": vision,
                          "detail": f"The check itself failed: {error}"}
            ui_queue.post_to(self,
                             lambda: self._show_cloud_test(provider, result))
            ui_queue.post_to(self, self._cloud_test_finished)

        threading.Thread(target=work, daemon=True,
                         name=f"tejas-cloud-test-{provider}").start()

    def _test_cloud_vision(self, provider):
        self._test_cloud_key(provider, vision=True)

    def _test_all_cloud_keys(self):
        """Check every saved key in order, one at a time.

        Sequential on purpose: free tiers rate-limit bursts, and twelve
        parallel checks would look like abuse to the provider that answers.
        """
        from assistant import cloud_brain

        if getattr(self, "_cloud_busy", False):
            return
        names = [n for n in cloud_brain.PRESETS if cloud_brain.keys().get(n)]
        if not names:
            store.add_system_log("Save a key before testing the chain", "waiting")
            return
        self._cloud_busy = True
        try:
            self._cloud_test_all_button.configure(state="disabled", text="Testing")
        except Exception:
            pass
        for name in names:
            self._test_button(name, "Testing", "disabled")

        def work():
            passed = 0
            for name in names:
                try:
                    result = cloud_brain.test_provider(name)
                except Exception as error:
                    result = {"ok": False, "label": name,
                              "detail": f"The check itself failed: {error}"}
                passed += 1 if result.get("ok") else 0
                ui_queue.post_to(
                    self, lambda r=result, n=name: self._show_cloud_test(n, r))
            ui_queue.post_to(self,
                             lambda: self._cloud_tests_done(len(names), passed))

        threading.Thread(target=work, daemon=True,
                         name="tejas-cloud-test-all").start()

    def _cloud_tests_done(self, total, passed):
        self._cloud_busy = False
        try:
            self._cloud_test_all_button.configure(state="normal", text="Test all")
        except Exception:
            pass
        store.add_system_log(
            f"Key check: {passed}/{total} connected",
            "completed" if passed == total else "failed")
        self._render_content()

    def _cloud_test_finished(self):
        self._cloud_busy = False
        self._render_content()

    def _show_cloud_test(self, provider, result):
        self._test_button(provider, "Test", "normal")
        ok = bool(result.get("ok"))
        detail = str(result.get("detail") or "no answer")
        seconds = result.get("seconds") or 0
        if ok:
            detail = f"OK in {seconds}s - {detail}"
        elif seconds:
            detail = f"{detail} (after {seconds}s)"
        self._cloud_status(provider, detail,
                          theme.SUCCESS if ok else theme.DANGER)
        kind = "vision check" if result.get("vision") else "key test"
        store.add_system_log(
            f"{result.get('label', provider)} {kind}: "
            f"{'connected' if ok else detail}",
            "completed" if ok else "failed")

    def _clear_cloud_key(self, provider):
        """Remove a key. The first click only asks; the second deletes."""
        from assistant import cloud_brain
        from assistant.config import update_setting

        asked = getattr(self, "_confirm_remove", {}).get(provider)
        if not asked or time.time() - asked > 6:
            self._confirm_remove = getattr(self, "_confirm_remove", {})
            self._confirm_remove[provider] = time.time()
            self._cloud_status(provider,
                               "Press Remove again to delete this key",
                               theme.WARNING)
            button = getattr(self, "_cloud_remove_buttons", {}).get(provider)
            try:
                button.configure(text="Confirm")
                self.after(6000, lambda p=provider: self._reset_remove(p))
            except Exception:
                pass
            return

        self._confirm_remove.pop(provider, None)
        cloud_brain.set_key(provider, "")
        if provider == "featherless":
            update_setting("featherless_api_key", "")
            update_setting("featherless_enabled", False)
        if not cloud_brain.keys():
            update_setting("cloud_brain_enabled", False)
        store.add_system_log(
            f"Removed your {cloud_brain.preset(provider)['label']} key", "completed")
        self._render_content()

    def _reset_remove(self, provider):
        """Undo the confirm state if the second click never came."""
        asked = getattr(self, "_confirm_remove", {}).get(provider)
        if asked and time.time() - asked <= 6:
            return
        getattr(self, "_confirm_remove", {}).pop(provider, None)
        button = getattr(self, "_cloud_remove_buttons", {}).get(provider)
        try:
            button.configure(text="Remove")
        except Exception:
            pass
