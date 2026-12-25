"""General preferences, routines, knowledge, and model cards for SettingsPage."""
from __future__ import annotations

from assistant.identity import PRODUCT
import sys
from pathlib import Path

import threading

import customtkinter as ctk

from assistant.config import get_setting, update_setting
from gui import a11y, theme, ui_queue
from gui.store import store
import logging

logger = logging.getLogger(__name__)


def _cfg_get(key, default=None):
    sp = sys.modules.get("gui.pages.settings_page")
    fn = getattr(sp, "get_setting", None) if sp is not None else None
    return (fn or get_setting)(key, default)


def _cfg_update(key, value):
    sp = sys.modules.get("gui.pages.settings_page")
    fn = getattr(sp, "update_setting", None) if sp is not None else None
    return (fn or update_setting)(key, value)


class SettingsGeneralMixin:
    """Renders General preferences, Folder Knowledge, Scheduled Routines, and Models."""

    def _render_general(self):
        card = ctk.CTkFrame(
            self.content_container, fg_color=theme.CARD_BG,
            corner_radius=theme.RADIUS, border_width=1, border_color=theme.CARD_BORDER,
        )
        card.pack(fill="x", pady=4)

        ctk.CTkLabel(
            card, text="General Preferences", font=theme.font(14, "bold"),
            text_color=theme.TEXT_PRIMARY,
        ).pack(anchor="w", padx=16, pady=(14, 12))

        # Preference 1: Spoken Responses
        row1 = ctk.CTkFrame(card, fg_color="transparent")
        row1.pack(fill="x", padx=16, pady=8)
        c1 = ctk.CTkFrame(row1, fg_color="transparent")
        c1.pack(side="left", fill="both", expand=True)
        ctk.CTkLabel(c1, text="Spoken Voice Responses", font=theme.font(12, "bold"), text_color=theme.TEXT_PRIMARY, anchor="w").pack(anchor="w")
        ctk.CTkLabel(c1, text=f"{PRODUCT} speaks aloud when completing tasks", font=theme.font(11), text_color=theme.TEXT_MUTED, anchor="w").pack(anchor="w")
        switch1 = ctk.CTkSwitch(row1, text="", onvalue=True, offvalue=False)
        if _cfg_get("speech_enabled", True):
            switch1.select()
        switch1.configure(command=lambda: self._set_spoken(bool(switch1.get())))
        switch1.pack(side="right")
        self._render_voice_options(card)

        # Preference 2: Simple Language Mode
        row2 = ctk.CTkFrame(card, fg_color="transparent")
        row2.pack(fill="x", padx=16, pady=8)
        c2 = ctk.CTkFrame(row2, fg_color="transparent")
        c2.pack(side="left", fill="both", expand=True)
        ctk.CTkLabel(c2, text="Simple Language Mode", font=theme.font(12, "bold"), text_color=theme.TEXT_PRIMARY, anchor="w").pack(anchor="w")
        ctk.CTkLabel(c2, text="Explain tasks in plain English without technical terms", font=theme.font(11), text_color=theme.TEXT_MUTED, anchor="w").pack(anchor="w")
        switch2 = ctk.CTkSwitch(row2, text="", onvalue=True, offvalue=False)
        switch2.select()
        switch2.pack(side="right")

        # Preference 3: Approval Confirmation Gate
        row3 = ctk.CTkFrame(card, fg_color="transparent")
        row3.pack(fill="x", padx=16, pady=(8, 12))
        c3 = ctk.CTkFrame(row3, fg_color="transparent")
        c3.pack(side="left", fill="both", expand=True)
        ctk.CTkLabel(c3, text="Approval Confirmation Gate", font=theme.font(12, "bold"), text_color=theme.TEXT_PRIMARY, anchor="w").pack(anchor="w")
        ctk.CTkLabel(c3, text="Always ask for permission before modifying project files", font=theme.font(11), text_color=theme.TEXT_MUTED, anchor="w").pack(anchor="w")
        switch3 = ctk.CTkSwitch(row3, text="", onvalue=True, offvalue=False)
        switch3.select()
        switch3.pack(side="right")

        # Preference 4: High contrast text
        row5 = ctk.CTkFrame(card, fg_color="transparent")
        row5.pack(fill="x", padx=16, pady=(0, 12))
        c5 = ctk.CTkFrame(row5, fg_color="transparent")
        c5.pack(side="left", fill="both", expand=True)
        ctk.CTkLabel(c5, text="High Contrast Text", font=theme.font(12, "bold"), text_color=theme.TEXT_PRIMARY, anchor="w").pack(anchor="w")
        ctk.CTkLabel(c5, text="Darker secondary text, for bright rooms and low-quality screens", font=theme.font(11), text_color=theme.TEXT_MUTED, anchor="w").pack(anchor="w")
        contrast_switch = ctk.CTkSwitch(
            row5, text="", onvalue=True, offvalue=False, command=self._toggle_high_contrast)
        if bool(_cfg_get("high_contrast", False)):
            contrast_switch.select()
        contrast_switch.pack(side="right")

        # Preference 5: Reduced Motion for floating 3D orb
        row_rm = ctk.CTkFrame(card, fg_color="transparent")
        row_rm.pack(fill="x", padx=16, pady=(0, 12))
        c_rm = ctk.CTkFrame(row_rm, fg_color="transparent")
        c_rm.pack(side="left", fill="both", expand=True)
        ctk.CTkLabel(c_rm, text="Reduced Orb Motion", font=theme.font(12, "bold"), text_color=theme.TEXT_PRIMARY, anchor="w").pack(anchor="w")
        ctk.CTkLabel(c_rm, text="Keep the floating orb calmly still while showing state colours", font=theme.font(11), text_color=theme.TEXT_MUTED, anchor="w").pack(anchor="w")
        rm_switch = ctk.CTkSwitch(
            row_rm, text="", onvalue=True, offvalue=False, command=self._toggle_reduced_motion)
        if bool(_cfg_get("presence_reduced_motion", False)):
            rm_switch.select()
        rm_switch.pack(side="right")

        # Preference 6: Timed Focus Mode (Do Not Disturb)
        self._render_focus_row(card)

        # Preference 7: Idle local model unload timeout
        self._render_idle_unload_row(card)

        # Preference 8: Portable Settings Export / Import (non-secret)
        self._render_settings_transfer_row(card)

        # Speech input readiness
        row4 = ctk.CTkFrame(card, fg_color="transparent")
        row4.pack(fill="x", padx=16, pady=(0, 12))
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

        # Shortcuts summary
        row6 = ctk.CTkFrame(card, fg_color="transparent")
        row6.pack(fill="x", padx=16, pady=(0, 16))
        c6 = ctk.CTkFrame(row6, fg_color="transparent")
        c6.pack(side="left", fill="both", expand=True)
        ctk.CTkLabel(c6, text="Keyboard Shortcuts", font=theme.font(12, "bold"), text_color=theme.TEXT_PRIMARY, anchor="w").pack(anchor="w")
        ptt = str(_cfg_get("push_to_talk_hotkey", "ctrl+alt+space") or "ctrl+alt+space").strip().title()
        ctk.CTkLabel(
            c6,
            text=(f"Push-to-talk from any app: {ptt}.  "
                  "Stop the speaking instantly: Ctrl+Shift+Space.  "
                  "Full list: Ctrl+/ or the README."),
            font=theme.font(11), text_color=theme.TEXT_MUTED,
            anchor="w", wraplength=380, justify="left",
        ).pack(anchor="w")

        self._render_knowledge_card()
        self._render_workspaces_card()
        self._render_downloads_card()
        self._render_scheduled_card()
        self._render_models_card()

    @staticmethod
    def _set_spoken(enabled):
        from assistant import speech
        _cfg_update("speech_enabled", enabled)
        speech.set_speech_enabled(enabled)
        if not enabled:
            speech.interrupt_speech()

    def _render_voice_options(self, card):
        from assistant import local_voice, personality, speech

        button = ctk.CTkButton(card, text="Voice, personality and listening")
        button.pack(anchor="w", padx=16, pady=6)
        holder = ctk.CTkFrame(card, fg_color="transparent")
        holder.pack(fill="x", padx=16)
        panel = ctk.CTkFrame(holder, fg_color=theme.MAIN_BG)

        def toggle():
            if panel.winfo_manager():
                panel.pack_forget()
            else:
                status.configure(text=f"Last output engine · {speech.voice_status()}")
                panel.pack(fill="x", pady=6)

        button.configure(command=toggle)

        def choice(title, key, options, default, cast=str):
            row = ctk.CTkFrame(panel, fg_color="transparent")
            row.pack(fill="x", padx=10, pady=3)
            ctk.CTkLabel(row, text=title, font=theme.font(12)).pack(side="left")
            menu = ctk.CTkOptionMenu(row, values=list(options),
                                     command=lambda value: _cfg_update(key, cast(value)))
            menu.set(str(_cfg_get(key, default)))
            menu.pack(side="right")

        def flag(title, key, default):
            switch = ctk.CTkSwitch(panel, text=title, font=theme.font(12))
            if _cfg_get(key, default):
                switch.select()
            switch.configure(command=lambda: _cfg_update(key, bool(switch.get())))
            switch.pack(anchor="w", padx=10, pady=5)

        def name(title, key, default):
            row = ctk.CTkFrame(panel, fg_color="transparent")
            row.pack(fill="x", padx=10, pady=3)
            ctk.CTkLabel(row, text=title).pack(side="left")
            entry = ctk.CTkEntry(row, width=120)
            entry.insert(0, str(_cfg_get(key, default)))

            def save():
                value = entry.get().strip()
                if 0 < len(value) <= 80:
                    _cfg_update(key, value)
                    status.configure(text="Saved")
                else:
                    status.configure(text="Enter a name of 1 to 80 characters.")

            ctk.CTkButton(row, text="Save", width=54, command=save).pack(side="right")
            entry.pack(side="right", padx=4)

        name("Your name", "user_name", "")
        name("Spoken name", "assistant_name", PRODUCT.title())
        choice("Conversation", "conversation_style", personality.STYLES, "friend")
        flag("Allow occasional humour", "humour_enabled", True)
        choice("Voice engine", "voice_engine", ("system", "kokoro", "piper", "edge"), "system")
        choice("Kokoro voice", "kokoro_voice", local_voice.VOICES, "af_heart")
        choice("Rate · system and Kokoro", "voice_rate", ("130", "150", "170", "190", "210"), 170, int)
        choice("Volume · except Piper", "voice_volume", ("0.25", "0.5", "0.75", "1.0"), 1.0, float)
        flag("Allow Edge to send reply text online", "online_speech_allowed", False)
        def mute():
            from assistant import system_tasks
            if muted.get():
                system_tasks.disable_voice_input()
            else:
                system_tasks.enable_voice_input()

        muted = ctk.CTkSwitch(panel, text="Mute microphone", command=mute, font=theme.font(12))
        if _cfg_get("microphone_muted", False):
            muted.select()
        muted.pack(anchor="w", padx=10, pady=5)
        flag("Require Hey Alina or Alina while listening", "require_wake_phrase", False)
        choice("Follow-up seconds", "follow_up_seconds", ("0", "5", "8", "15", "30"), 8, int)
        choice("Microphone index (−1 default)", "microphone_index", map(str, range(-1, 32)), -1, int)
        flag("Interrupt with voice activity", "barge_in_enabled", True)
        status = ctk.CTkLabel(panel, text="", font=theme.font(11))
        status.pack(anchor="w", padx=10)

        def preview():
            if not speech.is_speech_enabled() or personality.preferences()[0] == "quiet":
                status.configure(text="Enable speech and leave quiet mode to preview.")
                return
            speech.interrupt_speech()
            speech.speak(f"Hi, I'm {_cfg_get('assistant_name', PRODUCT.title())}. What are we working on today?")
            status.configure(text="Preview requested. Reopen for the last engine used.")

        ctk.CTkButton(panel, text="Preview voice", command=preview).pack(anchor="w", padx=10, pady=8)

    def _toggle_high_contrast(self):
        """Flip the setting and re-tone the quiet text straight away."""
        from gui import theme as theme_module
        current = bool(_cfg_get("high_contrast", False))
        _cfg_update("high_contrast", not current)
        theme_module.apply_contrast()

    def _toggle_reduced_motion(self):
        """Toggle floating orb reduced motion and notify live presence orb."""
        nxt = not bool(_cfg_get("presence_reduced_motion", False))
        _cfg_update("presence_reduced_motion", nxt)
        try:
            top = self.winfo_toplevel()
            presence = getattr(top, "presence", None)
            if presence is not None:
                presence.set_reduced_motion(nxt, persist=False)
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)

    def _render_focus_row(self, card):
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=(0, 12))
        col = ctk.CTkFrame(row, fg_color="transparent")
        col.pack(side="left", fill="both", expand=True)
        ctk.CTkLabel(col, text="Focus Mode (Do Not Disturb)", font=theme.font(12, "bold"), text_color=theme.TEXT_PRIMARY, anchor="w").pack(anchor="w")
        try:
            from assistant import focus_mode
            st = focus_mode.focus_status()
        except Exception:
            st = {"active": False, "remaining_seconds": 0}
        if st.get("active"):
            mins = max(1, int(round(st.get("remaining_seconds", 0) / 60.0)))
            subtitle = f"Active ({mins} min remaining) - non-critical notices held in digest."
        else:
            subtitle = "Hold proactive notices for 25 minutes while keeping security alerts live."
        ctk.CTkLabel(col, text=subtitle, font=theme.font(11), text_color=theme.TEXT_MUTED, anchor="w").pack(anchor="w")
        btn = ctk.CTkButton(
            row,
            text="End Focus" if st.get("active") else "Focus 25m",
            width=96, height=28, corner_radius=8, font=theme.font(11),
            command=self._toggle_focus_mode,
        )
        btn.pack(side="right")

    def _toggle_focus_mode(self):
        from assistant import focus_mode
        if focus_mode.is_focus_active():
            focus_mode.stop_focus()
            store.add_system_log("Focus mode ended.", "completed")
        else:
            focus_mode.start_focus(minutes=25.0, reason="Settings toggle")
            store.add_system_log("Focus mode enabled for 25 minutes.", "completed")
        store.notify_focus_changed(focus_mode.is_focus_active())
        self._render_content()

    def _render_idle_unload_row(self, card):
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=(0, 12))
        col = ctk.CTkFrame(row, fg_color="transparent")
        col.pack(side="left", fill="both", expand=True)
        ctk.CTkLabel(col, text="Idle Model Unload", font=theme.font(12, "bold"), text_color=theme.TEXT_PRIMARY, anchor="w").pack(anchor="w")
        ctk.CTkLabel(col, text="Unload local Ollama models from RAM/VRAM after idle minutes (Off = never)", font=theme.font(11), text_color=theme.TEXT_MUTED, anchor="w").pack(anchor="w")

        cur = int(_cfg_get("ollama_idle_unload_minutes", 0) or 0)
        label_map = {0: "Off", 5: "5 min", 15: "15 min", 30: "30 min", 60: "60 min"}
        current_label = label_map.get(cur, f"{cur} min" if cur > 0 else "Off")
        menu = ctk.CTkOptionMenu(
            row,
            values=["Off", "5 min", "15 min", "30 min", "60 min"],
            width=106, height=28,
            font=theme.font(11),
            fg_color=theme.MAIN_BG, button_color=theme.CARD_BORDER,
            text_color=theme.TEXT_PRIMARY, dropdown_fg_color=theme.CARD_BG,
            command=self._save_idle_unload,
        )
        menu.set(current_label)
        menu.pack(side="right")

    def _save_idle_unload(self, choice: str):
        mins = 0 if choice == "Off" else int(str(choice).split()[0])
        _cfg_update("ollama_idle_unload_minutes", mins)
        store.add_system_log(
            f"Idle model unload set to {choice.lower()}.", "completed")

    def _render_settings_transfer_row(self, card):
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=(0, 14))
        col = ctk.CTkFrame(row, fg_color="transparent")
        col.pack(side="left", fill="both", expand=True)
        ctk.CTkLabel(col, text="Portable Settings Backup", font=theme.font(12, "bold"), text_color=theme.TEXT_PRIMARY, anchor="w").pack(anchor="w")
        ctk.CTkLabel(col, text="Export or import preferences cleanly without copying API keys or tokens", font=theme.font(11), text_color=theme.TEXT_MUTED, anchor="w").pack(anchor="w")

        btns = ctk.CTkFrame(row, fg_color="transparent")
        btns.pack(side="right")
        ctk.CTkButton(
            btns, text="Export", width=72, height=28, corner_radius=8,
            font=theme.font(11), fg_color=theme.MAIN_BG,
            hover_color=theme.CARD_HOVER, text_color=theme.TEXT_PRIMARY,
            border_width=1, border_color=theme.CARD_BORDER,
            command=self._export_non_secret_settings,
        ).pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            btns, text="Import", width=72, height=28, corner_radius=8,
            font=theme.font(11), fg_color=theme.MAIN_BG,
            hover_color=theme.CARD_HOVER, text_color=theme.TEXT_PRIMARY,
            border_width=1, border_color=theme.CARD_BORDER,
            command=self._import_non_secret_settings,
        ).pack(side="left")

    def _export_non_secret_settings(self):
        from tkinter import filedialog, messagebox
        from assistant.settings_transfer import export_non_secret_settings

        path = filedialog.asksaveasfilename(
            title=f"Export {PRODUCT} settings (non-secret)",
            defaultextension=".json",
            filetypes=[("JSON settings", "*.json"), ("All files", "*")],
            parent=self.winfo_toplevel(),
        )
        if not path:
            return
        try:
            bundle = export_non_secret_settings(path)
            msg = f"Exported {len(bundle['settings'])} settings to {path} (secrets excluded)."
            store.add_system_log(msg, "completed")
            messagebox.showinfo("Settings exported", msg, parent=self.winfo_toplevel())
        except Exception as err:
            messagebox.showerror("Export failed", str(err), parent=self.winfo_toplevel())

    def _import_non_secret_settings(self):
        from tkinter import filedialog, messagebox
        from assistant.settings_transfer import import_non_secret_settings

        path = filedialog.askopenfilename(
            title=f"Import {PRODUCT} settings (non-secret)",
            filetypes=[("JSON settings", "*.json"), ("All files", "*")],
            parent=self.winfo_toplevel(),
        )
        if not path:
            return
        try:
            result = import_non_secret_settings(path, backup=True)
            msg = f"Applied {len(result['applied'])} setting(s); existing secrets kept intact."
            store.add_system_log(msg, "completed")
            messagebox.showinfo("Settings imported", msg, parent=self.winfo_toplevel())
            self._render_content()
        except Exception as err:
            messagebox.showerror("Import rejected", str(err), parent=self.winfo_toplevel())

    def _render_knowledge_card(self):
        """Show which folders are opted in, when they last indexed, refresh now."""
        from assistant import knowledge_refresh
        from assistant.folder_knowledge import configured_folders

        card = ctk.CTkFrame(
            self.content_container, fg_color=theme.CARD_BG,
            corner_radius=theme.RADIUS, border_width=1, border_color=theme.CARD_BORDER,
        )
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
            message = str(last.get("message") or "")
            if message.startswith("Refresh failed") or "already running" in message:
                detail += f" {message}"

        ctk.CTkLabel(
            card, text=detail, font=theme.font(11),
            text_color=theme.TEXT_MUTED, anchor="w", justify="left",
            wraplength=480,
        ).pack(fill="x", padx=16, pady=(0, 8))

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

        threading.Thread(target=work, daemon=True, name="vave-knowledge-now").start()

    def _render_workspaces_card(self):
        """Workspace shortcuts: 'start <name>' opens these steps together."""
        card = ctk.CTkFrame(
            self.content_container, fg_color=theme.CARD_BG,
            corner_radius=theme.RADIUS, border_width=1, border_color=theme.CARD_BORDER,
        )
        card.pack(fill="x", pady=4)
        ctk.CTkLabel(card, text="Workspaces", font=theme.font(13, "bold"),
                     text_color=theme.TEXT_PRIMARY).pack(anchor="w", padx=16, pady=(14, 4))
        ctk.CTkLabel(
            card,
            text="Say 'start <name>' to open an app, folders, notes and tabs together.",
            font=theme.font(11), text_color=theme.TEXT_MUTED,
            anchor="w", justify="left", wraplength=460,
        ).pack(fill="x", padx=16, pady=(0, 8))
        raw = _cfg_get("workspaces", {}) or {}
        if not isinstance(raw, dict):
            raw = {}
        if not raw:
            ctk.CTkLabel(
                card, text="No workspaces configured yet.",
                font=theme.font(11), text_color=theme.TEXT_MUTED, anchor="w",
            ).pack(fill="x", padx=16, pady=(0, 8))
        for name, spec in raw.items():
            if not isinstance(spec, dict):
                continue
            row = ctk.CTkFrame(card, fg_color="transparent")
            row.pack(fill="x", padx=16, pady=3)
            parts = []
            if spec.get("app"):
                parts.append(f"app: {spec['app']}")
            if spec.get("folder"):
                parts.append(f"folder: {spec['folder']}")
            if spec.get("notes"):
                parts.append("notes")
            tabs = spec.get("tabs", spec.get("urls", [])) or []
            if isinstance(tabs, str):
                tabs = [tabs]
            if tabs:
                parts.append(f"{len(tabs)} tab(s)")
            text_col = ctk.CTkFrame(row, fg_color="transparent")
            text_col.pack(side="left", fill="x", expand=True)
            ctk.CTkLabel(text_col, text=f"start {name}",
                         font=theme.font(12, "bold"), text_color=theme.TEXT_PRIMARY,
                         anchor="w").pack(anchor="w")
            ctk.CTkLabel(text_col, text=", ".join(parts) or "no steps yet",
                         font=theme.font(10), text_color=theme.TEXT_MUTED,
                         anchor="w", justify="left", wraplength=380).pack(anchor="w")
            del_btn = ctk.CTkButton(
                row, text="✕", width=28, height=24,
                fg_color="transparent", hover_color=theme.MAIN_BG,
                text_color=theme.DANGER,
                command=lambda n=str(name): self._delete_workspace(n))
            del_btn.pack(side="right")
            a11y.name_button(del_btn, f"Delete workspace {name}")
        form = ctk.CTkFrame(card, fg_color="transparent")
        form.pack(fill="x", padx=16, pady=(10, 4))
        self._ws_name = ctk.CTkEntry(form, width=90, placeholder_text="name")
        self._ws_name.pack(side="left", padx=(0, 6))
        self._ws_app = ctk.CTkEntry(form, width=90, placeholder_text="app")
        self._ws_app.pack(side="left", padx=(0, 6))
        self._ws_folder = ctk.CTkEntry(form, width=140, placeholder_text="folder")
        self._ws_folder.pack(side="left", padx=(0, 6))
        self._ws_notes = ctk.CTkEntry(form, width=120, placeholder_text="notes file")
        self._ws_notes.pack(side="left")
        form2 = ctk.CTkFrame(card, fg_color="transparent")
        form2.pack(fill="x", padx=16, pady=(4, 14))
        self._ws_tabs = ctk.CTkEntry(
            form2, width=320, placeholder_text="tabs: https://a, https://b")
        self._ws_tabs.pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            form2, text="Add workspace", width=100,
            command=self._add_workspace).pack(side="left")
        self._ws_note = ctk.CTkLabel(
            card, text="", font=theme.font(10),
            text_color=theme.TEXT_MUTED, anchor="w", wraplength=480)
        self._ws_note.pack(fill="x", padx=16, pady=(0, 12))

    def _add_workspace(self):
        from assistant.workspace_start import validate_workspace_name
        raw = _cfg_get("workspaces", {}) or {}
        if not isinstance(raw, dict):
            raw = {}
        try:
            name = validate_workspace_name(self._ws_name.get())
        except ValueError as error:
            self._ws_note.configure(text=str(error), text_color=theme.WARNING)
            return
        spec = {}
        for key, entry in (("app", self._ws_app), ("folder", self._ws_folder),
                           ("notes", self._ws_notes)):
            value = str(entry.get() or "").strip()
            if value:
                spec[key] = value
        tabs = [part.strip() for part in str(self._ws_tabs.get() or "").split(",")
                if part.strip()]
        if tabs:
            spec["tabs"] = tabs
        if not spec:
            self._ws_note.configure(
                text="Add at least an app, folder, notes file or tab.",
                text_color=theme.WARNING)
            return
        raw[name] = spec
        _cfg_update("workspaces", raw)
        self._switch_section(self.active_section)

    def _delete_workspace(self, name):
        raw = _cfg_get("workspaces", {}) or {}
        if isinstance(raw, dict):
            raw.pop(name, None)
            _cfg_update("workspaces", raw)
            self._switch_section(self.active_section)

    def _render_downloads_card(self):
        """Downloads inbox: preview first, move only on an explicit click."""
        card = ctk.CTkFrame(
            self.content_container, fg_color=theme.CARD_BG,
            corner_radius=theme.RADIUS, border_width=1, border_color=theme.CARD_BORDER,
        )
        card.pack(fill="x", pady=4)
        ctk.CTkLabel(card, text="Downloads Inbox", font=theme.font(13, "bold"),
                     text_color=theme.TEXT_PRIMARY).pack(anchor="w", padx=16, pady=(14, 4))
        ctk.CTkLabel(
            card,
            text="Preview the suggested folder and name for each download, then move only what you approve.",
            font=theme.font(11), text_color=theme.TEXT_MUTED,
            anchor="w", justify="left", wraplength=460,
        ).pack(fill="x", padx=16, pady=(0, 8))
        ctk.CTkButton(
            card, text="Preview downloads", width=140, height=30,
            command=self._preview_downloads).pack(anchor="w", padx=16, pady=(0, 8))
        rows = getattr(self, "_downloads_preview", None)
        if rows is None:
            ctk.CTkLabel(
                card, text="Nothing moves until you click Preview and then Move.",
                font=theme.font(11), text_color=theme.TEXT_MUTED,
                anchor="w", wraplength=460, justify="left",
            ).pack(fill="x", padx=16, pady=(0, 10))
        elif not rows:
            ctk.CTkLabel(
                card, text="No files to show, or the Downloads folder was not found.",
                font=theme.font(11), text_color=theme.TEXT_MUTED,
                anchor="w", wraplength=460, justify="left",
            ).pack(fill="x", padx=16, pady=(0, 10))
        else:
            for row in rows:
                item = ctk.CTkFrame(card, fg_color="transparent")
                item.pack(fill="x", padx=16, pady=2)
                if row.get("ok"):
                    name = row["name"]
                    if row["destination_name"] != name:
                        name = f"{name} -> {row['destination_name']}"
                    detail = f"{name} -> {Path(row['target_folder']).name}"
                    color = theme.TEXT_PRIMARY
                else:
                    detail = f"{row.get('name', '?')} cannot move: {row.get('reason', '')}"
                    color = theme.WARNING
                ctk.CTkLabel(
                    item, text=detail, font=theme.font(11), text_color=color,
                    anchor="w", justify="left", wraplength=340,
                ).pack(side="left", fill="x", expand=True)
                if row.get("ok"):
                    btn = ctk.CTkButton(
                        item, text="Move", width=52, height=24,
                        command=lambda r=row: self._move_download(r))
                    btn.pack(side="right")
                    a11y.name_button(btn, f"Move {row['name']}")
            ctk.CTkLabel(card, text="", height=4).pack()
        self._downloads_note = ctk.CTkLabel(
            card, text="", font=theme.font(10),
            text_color=theme.TEXT_MUTED, anchor="w", wraplength=460)
        self._downloads_note.pack(fill="x", padx=16, pady=(0, 12))

    def _preview_downloads(self):
        from assistant import downloads_inbox
        self._downloads_preview = downloads_inbox.preview()
        self._switch_section(self.active_section)

    def _move_download(self, row):
        from assistant import downloads_inbox
        ok, message = downloads_inbox.apply_download(row)
        store.add_system_log(message, "completed" if ok else "waiting")
        self._downloads_preview = downloads_inbox.preview()
        self._switch_section(self.active_section)

    def _render_scheduled_card(self):
        """Scheduled routines: read back, add, disable, delete - no JSON."""
        from assistant import routines

        card = ctk.CTkFrame(
            self.content_container, fg_color=theme.CARD_BG,
            corner_radius=theme.RADIUS, border_width=1, border_color=theme.CARD_BORDER,
        )
        card.pack(fill="x", pady=4)

        ctk.CTkLabel(card, text="Scheduled Routines", font=theme.font(13, "bold"),
                     text_color=theme.TEXT_PRIMARY).pack(anchor="w", padx=16, pady=(14, 4))

        raw = _cfg_get("scheduled_routines", []) or []
        if not isinstance(raw, list):
            raw = []
        self._editing_routine = None
        if not raw:
            ctk.CTkLabel(
                card, text="No routines configured yet.",
                font=theme.font(11), text_color=theme.TEXT_MUTED,
                anchor="w",
            ).pack(fill="x", padx=16, pady=(0, 10))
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
            ctk.CTkLabel(
                text_col, text=f"{name}{state_text}",
                font=theme.font(12, "bold"), text_color=theme.TEXT_PRIMARY,
                anchor="w",
            ).pack(anchor="w")
            interval = (
                f"every {every:g} min" if every >= routines.MIN_INTERVAL_MINUTES
                else "interval below the 1 min minimum - not running")
            ctk.CTkLabel(
                text_col, text=f"{command} · {interval}",
                font=theme.font(10), text_color=theme.TEXT_MUTED,
                anchor="w", justify="left", wraplength=380,
            ).pack(anchor="w")
            toggle = ctk.CTkSwitch(
                row, text="", width=50,
                command=lambda n=name: self._toggle_routine(n))
            if enabled:
                toggle.select()
            toggle.pack(side="right", padx=(6, 6))
            del_btn = ctk.CTkButton(
                row, text="✕", width=28, height=24,
                fg_color="transparent", hover_color=theme.MAIN_BG,
                text_color=theme.DANGER,
                command=lambda n=name: self._delete_routine(n))
            del_btn.pack(side="right")
            a11y.name_button(del_btn, f"Delete routine {name}")
            edit_btn = ctk.CTkButton(
                row, text="Edit", width=44, height=24,
                fg_color="transparent", border_width=1,
                border_color=theme.CARD_BORDER, hover_color=theme.MAIN_BG,
                text_color=theme.TEXT_SECONDARY,
                command=lambda n=name, c=command, e=every:
                self._open_routine_editor(n, c, e))
            edit_btn.pack(side="right", padx=(0, 6))
            a11y.name_button(edit_btn, f"Edit routine {name}")

        form = ctk.CTkFrame(card, fg_color="transparent")
        form.pack(fill="x", padx=16, pady=(10, 14))
        self._routine_name = ctk.CTkEntry(form, width=120, placeholder_text="name")
        self._routine_name.pack(side="left", padx=(0, 6))
        self._routine_command = ctk.CTkEntry(
            form, width=210, placeholder_text="command, e.g. read my emails")
        self._routine_command.pack(side="left", padx=(0, 6))
        self._routine_every = ctk.CTkEntry(form, width=70, placeholder_text="min")
        self._routine_every.pack(side="left", padx=(0, 6))
        self._routine_save_btn = ctk.CTkButton(
            form, text="Add", width=64, command=self._on_routine_save)
        self._routine_save_btn.pack(side="left")
        self._routine_note = ctk.CTkLabel(
            card, text="", font=theme.font(10),
            text_color=theme.TEXT_MUTED, anchor="w", wraplength=480)
        self._routine_note.pack(fill="x", padx=16, pady=(0, 12))

    def _on_routine_save(self):
        if getattr(self, "_editing_routine", None):
            self._save_routine_edit()
        else:
            self._add_routine()

    def _write_routines(self, raw):
        _cfg_update("scheduled_routines", raw)
        self._switch_section(self.active_section)

    def _open_routine_editor(self, name, command, every):
        self._editing_routine = name
        self._routine_note.configure(
            text=f"Editing '{name}': change the command or interval, then Save.",
            text_color=theme.TEXT_MUTED)
        self._routine_command.delete(0, "end")
        self._routine_command.insert(0, command)
        self._routine_every.delete(0, "end")
        self._routine_every.insert(0, f"{every:g}")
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
        raw = _cfg_get("scheduled_routines", []) or []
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
        raw = _cfg_get("scheduled_routines", []) or []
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
        raw = _cfg_get("scheduled_routines", []) or []
        if not isinstance(raw, list):
            return
        for item in raw:
            if isinstance(item, dict) and str(item.get("name") or "").strip() == name:
                item["enabled"] = item.get("enabled") is False
        self._write_routines(raw)

    def _delete_routine(self, name):
        raw = _cfg_get("scheduled_routines", []) or []
        if not isinstance(raw, list):
            return
        raw = [item for item in raw
               if not (isinstance(item, dict)
                       and str(item.get("name") or "").strip() == name)]
        self._write_routines(raw)

    def _render_models_card(self):
        """Model manager: what is installed, how it measures, pull/delete."""
        from gui.pages.settings_page import _model_rows

        card = ctk.CTkFrame(
            self.content_container, fg_color=theme.CARD_BG,
            corner_radius=theme.RADIUS, border_width=1, border_color=theme.CARD_BORDER,
        )
        card.pack(fill="x", pady=12)

        ctk.CTkLabel(
            card, text="Models", font=theme.font(13, "bold"),
            text_color=theme.TEXT_PRIMARY,
        ).pack(anchor="w", padx=16, pady=(14, 4))

        rows = _model_rows()
        if rows is None:
            detail = "Ollama is not reachable, so the installed list could not be read."
        elif not rows:
            detail = "No models are installed. Pull one below."
        else:
            detail = ""
        if detail:
            ctk.CTkLabel(
                card, text=detail, font=theme.font(11),
                text_color=theme.TEXT_MUTED, anchor="w",
                wraplength=480, justify="left",
            ).pack(fill="x", padx=16, pady=(0, 10))

        routing = {
            "fast": _cfg_get("llm_model_fast", "qwen2.5:3b"),
            "smart": _cfg_get("llm_model_smart", "") or "-",
            "deep": _cfg_get("llm_model_deep", "") or "-",
        }
        for row in (rows or []):
            box = ctk.CTkFrame(card, fg_color="transparent")
            box.pack(fill="x", padx=16, pady=3)
            text_col = ctk.CTkFrame(box, fg_color="transparent")
            text_col.pack(side="left", fill="x", expand=True)
            tiers = [tier for tier, name in routing.items() if name == row["name"]]
            tier_text = f" · routes {'/'.join(tiers)}" if tiers else ""
            ctk.CTkLabel(
                text_col, text=row["name"] + tier_text,
                font=theme.font(12, "bold"),
                text_color=theme.TEXT_PRIMARY, anchor="w",
            ).pack(anchor="w")
            ctk.CTkLabel(
                text_col, text=row["detail"], font=theme.font(10),
                text_color=theme.TEXT_MUTED, anchor="w",
                justify="left", wraplength=400,
            ).pack(anchor="w")
            if row["name"] == routing["fast"]:
                continue
            del_btn = ctk.CTkButton(
                box, text="Delete", width=64, height=24,
                fg_color="transparent", border_width=1,
                border_color=theme.CARD_BORDER,
                hover_color=theme.MAIN_BG, text_color=theme.DANGER,
                command=lambda n=row["name"]: self._delete_model_async(n),
            )
            del_btn.pack(side="right")
            a11y.name_button(del_btn, f"Delete model {row['name']}")

        form = ctk.CTkFrame(card, fg_color="transparent")
        form.pack(fill="x", padx=16, pady=(8, 14))
        self._pull_name = ctk.CTkEntry(
            form, width=240, placeholder_text="model, e.g. qwen3:4b")
        self._pull_name.pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            form, text="Pull", width=64, command=self._pull_model_async,
        ).pack(side="left")
        self._pull_note = ctk.CTkLabel(
            card, text="", font=theme.font(10),
            text_color=theme.TEXT_MUTED, anchor="w", wraplength=480)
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
            message = (
                f"Model {name} deleted." if ok else
                f"Delete of {name} failed - Ollama refused or could not be reached. Nothing was freed."
            )
            ui_queue.post_to(self, lambda: self._show_pull_note(message, ok))

        threading.Thread(target=work, daemon=True, name="vave-model-delete").start()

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

        threading.Thread(target=work, daemon=True, name="vave-model-pull").start()

    def _show_pull_note(self, message, ok=None):
        colour = theme.TEXT_MUTED if ok is None else (
            theme.SUCCESS if ok else theme.DANGER)
        try:
            self._pull_note.configure(text=message, text_color=colour)
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)
