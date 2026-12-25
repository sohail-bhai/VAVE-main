"""Security, waiting-approvals, TLS toggle, and backup cards for SettingsPage."""
from __future__ import annotations

from assistant.identity import PRODUCT
import sys

import datetime
import threading
import time

import customtkinter as ctk

from assistant.config import get_setting, update_setting
from gui import theme, ui_queue
from gui.store import store


def _cfg_get(key, default=None):
    sp = sys.modules.get("gui.pages.settings_page")
    fn = getattr(sp, "get_setting", None) if sp is not None else None
    return (fn or get_setting)(key, default)


def _cfg_update(key, value):
    sp = sys.modules.get("gui.pages.settings_page")
    fn = getattr(sp, "update_setting", None) if sp is not None else None
    return (fn or update_setting)(key, value)


class SettingsSecurityMixin:
    """Renders Security status, origins, waiting queue, TLS, grants, and backup."""

    _ORIGINS = (
        ("voice", "Spoken commands"),
        ("desktop", "Typed in this window"),
        ("mobile", "Phone or API"),
        ("routine", "Scheduled routines"),
    )
    _TIERS = ("safe", "sensitive", "destructive")

    def _render_security(self):
        from gui.pages.settings_page import actions_waiting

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

        overview = ctk.CTkFrame(
            self.content_container,
            fg_color=theme.DANGER_LIGHT if stopped else theme.SUCCESS_LIGHT,
            border_width=1,
            border_color=theme.DANGER_BORDER if stopped else theme.SUCCESS_BORDER,
            corner_radius=theme.RADIUS,
        )
        overview.pack(fill="x", pady=4)

        inner = ctk.CTkFrame(overview, fg_color="transparent")
        inner.pack(fill="x", padx=16, pady=14)

        ctk.CTkLabel(
            inner, text=f"{PRODUCT} is stopped" if stopped else "You're protected",
            font=theme.font(14, "bold"), text_color=theme.TEXT_PRIMARY, anchor="w",
        ).pack(anchor="w")
        ctk.CTkLabel(
            inner,
            text=(f"● All actions are paused until you resume {PRODUCT}." if stopped
                  else f"● {PRODUCT} is working normally within safe boundaries."),
            font=theme.font(11),
            text_color=theme.DANGER if stopped else theme.SUCCESS,
            anchor="w",
        ).pack(anchor="w", pady=(2, 10))

        stat_row = ctk.CTkFrame(inner, fg_color="transparent")
        stat_row.pack(fill="x")
        waiting = actions_waiting(1 if store.pending_approval else 0)
        online_devices = [
            d for d in store.devices if d.get("status") in ("Online", "Connected")]
        for label, val in [
            ("Connected Devices", str(len(online_devices))),
            ("Actions Waiting", str(waiting)),
            ("Temporary Access Grants", str(len(grants))),
        ]:
            col = ctk.CTkFrame(stat_row, fg_color="transparent")
            col.pack(side="left", padx=(0, 24))
            ctk.CTkLabel(col, text=val, font=theme.font(16, "bold"), text_color=theme.TEXT_PRIMARY, anchor="w").pack(anchor="w")
            ctk.CTkLabel(col, text=label, font=theme.font(10), text_color=theme.TEXT_MUTED, anchor="w").pack(anchor="w")

        self._render_origins_card()
        self._render_waiting_card()

        # Temporary Permissions Card
        perm_card = ctk.CTkFrame(
            self.content_container, fg_color=theme.CARD_BG,
            corner_radius=theme.RADIUS, border_width=1, border_color=theme.CARD_BORDER,
        )
        perm_card.pack(fill="x", pady=12)

        ctk.CTkLabel(
            perm_card, text="Temporary Access", font=theme.font(13, "bold"),
            text_color=theme.TEXT_PRIMARY,
        ).pack(anchor="w", padx=16, pady=(14, 6))

        if not grants:
            ctk.CTkLabel(
                perm_card,
                text="No temporary access is granted right now. Grants appear here "
                     "while a task holds one, and expire on their own.",
                font=theme.font(11), text_color=theme.TEXT_MUTED, anchor="w",
                justify="left", wraplength=480,
            ).pack(fill="x", padx=16, pady=(2, 14))

        for grant in grants[:8]:
            p_row = ctk.CTkFrame(perm_card, fg_color=theme.MAIN_BG, corner_radius=theme.RADIUS_SM)
            p_row.pack(fill="x", padx=14, pady=4)
            p_inner = ctk.CTkFrame(p_row, fg_color="transparent")
            p_inner.pack(fill="x", padx=12, pady=10)

            p_text = ctk.CTkFrame(p_inner, fg_color="transparent")
            p_text.pack(side="left", fill="both", expand=True)

            actions = grant.actions if isinstance(grant.actions, list) else []
            ctk.CTkLabel(
                p_text, text=str(grant.resource or "Resource"),
                font=theme.font(12, "bold"), text_color=theme.TEXT_PRIMARY, anchor="w",
            ).pack(anchor="w")
            try:
                when = datetime.datetime.fromtimestamp(grant.expires_at).strftime("%H:%M")
                expiry = f"expires at {when}"
            except (TypeError, ValueError, OSError):
                expiry = "no expiry recorded"
            ctk.CTkLabel(
                p_text, text=f"Can: {', '.join(actions) or 'use'} · {expiry}",
                font=theme.font(11), text_color=theme.TEXT_MUTED, anchor="w",
            ).pack(anchor="w")

            ctk.CTkButton(
                p_inner, text="Remove Access", font=theme.font(11),
                fg_color=theme.CARD_BG, hover_color=theme.DANGER_LIGHT,
                text_color=theme.DANGER, border_width=1,
                border_color=theme.CARD_BORDER, corner_radius=8,
                command=lambda pid=grant.id: self._revoke_grant(pid),
            ).pack(side="right")

        ctk.CTkFrame(perm_card, height=8, fg_color="transparent").pack()

        # Local API Transport Security Card
        tls_card = ctk.CTkFrame(
            self.content_container, fg_color=theme.CARD_BG,
            corner_radius=theme.RADIUS, border_width=1, border_color=theme.CARD_BORDER,
        )
        tls_card.pack(fill="x", pady=(0, 12))
        tls_row = ctk.CTkFrame(tls_card, fg_color="transparent")
        tls_row.pack(fill="x", padx=16, pady=14)
        tls_col = ctk.CTkFrame(tls_row, fg_color="transparent")
        tls_col.pack(side="left", fill="both", expand=True)
        ctk.CTkLabel(tls_col, text="Local API HTTPS / TLS", font=theme.font(13, "bold"), text_color=theme.TEXT_PRIMARY, anchor="w").pack(anchor="w")
        ctk.CTkLabel(
            tls_col,
            text="Encrypt LAN/phone API and event-stream traffic with a local self-signed certificate (takes effect on server start).",
            font=theme.font(11), text_color=theme.TEXT_MUTED, anchor="w", wraplength=440, justify="left",
        ).pack(anchor="w", pady=(2, 0))
        tls_switch = ctk.CTkSwitch(
            tls_row, text="", onvalue=True, offvalue=False, command=self._toggle_api_tls)
        if bool(_cfg_get("api_tls_enabled", False)):
            tls_switch.select()
        tls_switch.pack(side="right")

        # Emergency Stop Card
        stop_card = ctk.CTkFrame(
            self.content_container, fg_color=theme.CARD_BG,
            corner_radius=theme.RADIUS, border_width=1, border_color=theme.DANGER_BORDER,
        )
        stop_card.pack(fill="x", pady=4)

        stop_inner = ctk.CTkFrame(stop_card, fg_color="transparent")
        stop_inner.pack(fill="x", padx=16, pady=14)

        ctk.CTkLabel(stop_inner, text="Something wrong?", font=theme.font(13, "bold"), text_color=theme.TEXT_PRIMARY, anchor="w").pack(anchor="w")
        ctk.CTkLabel(
            stop_inner,
            text="Instantly pause all background tasks and revoke temporary device access.",
            font=theme.font(11), text_color=theme.TEXT_MUTED, anchor="w",
        ).pack(anchor="w", pady=(2, 10))

        ctk.CTkButton(
            stop_inner, text=f"Stop {PRODUCT}", font=theme.font(12, "bold"),
            fg_color=theme.DANGER, hover_color=theme.DANGER_HOVER,
            text_color=theme.ON_ACCENT, corner_radius=8, height=34,
            command=self._confirm_emergency_stop,
        ).pack(anchor="w")

        if stopped:
            ctk.CTkButton(
                stop_inner, text=f"Resume {PRODUCT}", font=theme.font(11, "bold"),
                fg_color=theme.MAIN_BG, hover_color=theme.CARD_BORDER,
                text_color=theme.SUCCESS, border_width=1,
                border_color=theme.SUCCESS_BORDER, corner_radius=8, height=32,
                command=self._resume_vave,
            ).pack(anchor="w", pady=(10, 0))

        self._render_backup_card()

    def _toggle_api_tls(self):
        nxt = not bool(_cfg_get("api_tls_enabled", False))
        _cfg_update("api_tls_enabled", nxt)
        store.add_system_log(
            f"Local API HTTPS/TLS {'enabled' if nxt else 'disabled'} (applies next server start).",
            "completed",
        )

    def _render_origins_card(self):
        policy = _cfg_get("safety", {}) or {}
        card = ctk.CTkFrame(
            self.content_container, fg_color=theme.CARD_BG,
            corner_radius=theme.RADIUS, border_width=1, border_color=theme.CARD_BORDER,
        )
        card.pack(fill="x", pady=12)

        ctk.CTkLabel(
            card, text="What each channel may do", font=theme.font(13, "bold"),
            text_color=theme.TEXT_PRIMARY, anchor="w",
        ).pack(anchor="w", padx=16, pady=(14, 2))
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
                allowed = [t for t in self._TIERS if rule.get(f"allow_{t}")]
                asks = [t for t in self._TIERS if rule.get(f"confirm_{t}")]
                summary = "allowed: " + (", ".join(allowed) or "nothing")
                if asks:
                    summary += " \u00b7 asks first: " + ", ".join(asks)
            row = ctk.CTkFrame(card, fg_color=theme.MAIN_BG, corner_radius=theme.RADIUS_SM)
            row.pack(fill="x", padx=14, pady=3)
            ctk.CTkLabel(
                row, text=label, font=theme.font(11, "bold"),
                text_color=theme.TEXT_PRIMARY, anchor="w", width=170,
            ).pack(side="left", padx=12, pady=8)
            ctk.CTkLabel(
                row, text=summary, font=theme.font(11),
                text_color=theme.TEXT_SECONDARY, anchor="w", justify="left",
            ).pack(side="left", fill="x", expand=True, pady=8)

        ctk.CTkFrame(card, height=8, fg_color="transparent").pack()

    def _render_waiting_card(self):
        from gui.pages.settings_page import headless_error, headless_waiting

        waiting = headless_waiting()
        problem = headless_error()
        if not waiting and not problem:
            return

        card = ctk.CTkFrame(
            self.content_container, fg_color=theme.CARD_BG,
            corner_radius=theme.RADIUS, border_width=1,
            border_color=theme.DANGER_BORDER if problem else (
                theme.WARNING_BORDER if hasattr(theme, "WARNING_BORDER") else theme.CARD_BORDER),
        )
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
            ctk.CTkLabel(
                card, text=f"{problem}", font=theme.font(11),
                text_color=theme.DANGER, anchor="w", justify="left", wraplength=520,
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
        from gui.pages.settings_page import _ago

        row = ctk.CTkFrame(card, fg_color=theme.MAIN_BG, corner_radius=theme.RADIUS_SM)
        row.pack(fill="x", padx=14, pady=4)

        inner = ctk.CTkFrame(row, fg_color="transparent")
        inner.pack(fill="x", padx=12, pady=10)

        text_col = ctk.CTkFrame(inner, fg_color="transparent")
        text_col.pack(side="left", fill="both", expand=True)
        ctk.CTkLabel(
            text_col, text=str(entry.get("action") or "Action"),
            font=theme.font(12, "bold"), text_color=theme.TEXT_PRIMARY,
            anchor="w", justify="left", wraplength=330,
        ).pack(anchor="w")
        meta = f"asked {_ago(entry.get('created'))}"
        try:
            left = float(entry.get("expires") or 0) - time.time()
            if left > 0:
                meta += (
                    f" \u00b7 expires in {int(left // 3600)}h"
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
        from gui.pages.settings_page import approve_waiting
        ok, message = approve_waiting(
            entry.get("id"), scope, on_command=self.on_execute_command)
        store.add_system_log(message, "completed" if ok else "waiting")
        self._render_content()

    def _deny_waiting(self, entry):
        from gui.pages.settings_page import deny_waiting
        ok, message = deny_waiting(entry.get("id"))
        store.add_system_log(message, "completed" if ok else "waiting")
        self._render_content()

    def _resume_vave(self):
        try:
            from assistant.safety_stop import reset_hard_stop
            reset_hard_stop()
        except Exception as error:
            store.add_system_log(f"Could not resume {PRODUCT}: {error}", "waiting")
            return
        store.add_system_log(f"{PRODUCT} resumed: actions are allowed again.", "completed")
        self._render_content()

    def _revoke_grant(self, permission_id: str):
        try:
            from assistant.control.service import get_control_plane
            removed = get_control_plane().revoke(permission_id, "removed in Settings")
        except Exception as error:
            store.add_system_log(f"Could not remove that access: {error}", "waiting")
            return
        store.add_system_log(
            "Removed temporary access." if removed else "That access was already gone.",
            "completed")
        self._render_content()

    def _render_backup_card(self):
        card = ctk.CTkFrame(
            self.content_container, fg_color=theme.CARD_BG,
            corner_radius=theme.RADIUS, border_width=1, border_color=theme.CARD_BORDER,
        )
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
            filetypes=[(f"{PRODUCT} vault", "*.vault"), ("All files", "*")],
            parent=self.winfo_toplevel(),
        )
        if not path:
            return
        passphrase = simpledialog.askstring(
            "Backup passphrase",
            "Choose a passphrase for this backup. Without it the file cannot be restored.",
            show="\u2022", parent=self.winfo_toplevel(),
        )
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
                message = f"Saved {result['secrets']} credential(s) to {result['path']}."
            store.add_system_log(message, "completed" if ok else "waiting")
            show = messagebox.showinfo if ok else messagebox.showerror
            ui_queue.post_to(self, lambda: show(
                "Credential backup", message, parent=self.winfo_toplevel()))

        threading.Thread(target=work, daemon=True, name="vave-vault-backup").start()

    def _confirm_emergency_stop(self):
        modal = ctk.CTkToplevel(self)
        modal.withdraw()
        modal.title(f"Stop {PRODUCT}?")
        modal.resizable(False, False)
        modal.configure(fg_color=theme.CARD_BG)
        modal.transient(self)

        inner = ctk.CTkFrame(modal, fg_color=theme.CARD_BG)
        inner.pack(fill="both", expand=True, padx=20, pady=20)

        ctk.CTkLabel(inner, text=f"Stop {PRODUCT}?", font=theme.font(16, "bold"), text_color=theme.DANGER).pack(anchor="w")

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
            btn_row, text="Cancel", font=theme.font(11),
            fg_color=theme.MAIN_BG, text_color=theme.TEXT_PRIMARY,
            hover_color=theme.CARD_BORDER, corner_radius=8, command=modal.destroy,
        ).pack(side="left", expand=True, fill="x", padx=(0, 6))

        def _do_stop():
            modal.destroy()
            try:
                from assistant.safety_stop import hard_stop
                hard_stop(source="gui")
            except Exception as e:
                store.add_system_log(f"Emergency stop error: {e}", "error")
            store.add_system_log(
                "EMERGENCY STOP: All tasks paused, overwatch halted, kill switch active.",
                "completed",
            )
            if self.active_section == "Security":
                self._render_content()

        ctk.CTkButton(
            btn_row, text="Stop Everything", font=theme.font(11, "bold"),
            fg_color=theme.DANGER, hover_color=theme.DANGER_HOVER,
            text_color=theme.ON_ACCENT, corner_radius=8, command=_do_stop,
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
