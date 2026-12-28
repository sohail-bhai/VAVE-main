"""
Notifications popup dialog.
Displays clean user alerts with direct jump actions.
"""
from __future__ import annotations

import customtkinter as ctk
from typing import Callable
from gui import a11y, icons, theme
from gui.store import store


class NotificationsModal(ctk.CTkToplevel):
    def __init__(self, parent, on_navigate: Callable[[str], None]):
        super().__init__(parent)
        # Laid out while still hidden: a light-theme Toplevel that maps
        # early is a white rectangle in the top-left corner first.
        self.withdraw()
        self.on_navigate = on_navigate

        self.title("Notifications")
        # Taller, and the body scrolls: a pending approval plus history plus
        # notifications otherwise ran off the bottom of a fixed window.
        self.geometry("420x480")
        self.resizable(False, False)
        self.configure(fg_color=theme.CARD_BG)

        self.transient(parent)
        self.grab_set()

        # Position near top right of parent
        parent_x = parent.winfo_rootx()
        parent_y = parent.winfo_rooty()
        parent_w = parent.winfo_width()
        x = parent_x + parent_w - 430
        y = parent_y + 60
        self.geometry(f"+{max(10, x)}+{max(10, y)}")

        container = ctk.CTkFrame(self, fg_color=theme.CARD_BG, corner_radius=theme.RADIUS)
        container.pack(fill="both", expand=True, padx=16, pady=16)

        # Header
        hdr = ctk.CTkFrame(container, fg_color="transparent")
        hdr.pack(fill="x", pady=(0, 12))

        ctk.CTkLabel(
            hdr,
            text="Notifications",
            font=theme.font(15, "bold"),
            text_color=theme.TEXT_PRIMARY,
        ).pack(side="left")

        self._close_glyph = icons.image("x", theme.ICON_SM, theme.TEXT_SECONDARY)
        def _mark_all_read():
            for notif in store.notifications:
                notif["unread"] = False
            store.unread_notifications_count = 0
            store._notify("notifications_updated")
            self.destroy()

        ctk.CTkButton(
            hdr,
            text="Mark all read",
            font=theme.font(10),
            width=75,
            height=24,
            fg_color=theme.MAIN_BG,
            hover_color=theme.CARD_BORDER,
            text_color=theme.TEXT_SECONDARY,
            corner_radius=theme.RADIUS_SM,
            command=_mark_all_read,
        ).pack(side="right", padx=(0, 8))

        close_btn = ctk.CTkButton(
            hdr,
            image=self._close_glyph,
            text="" if self._close_glyph else "X",
            font=theme.font(11),
            width=26,
            height=26,
            fg_color=theme.MAIN_BG,
            hover_color=theme.CARD_BORDER,
            text_color=theme.TEXT_SECONDARY,
            corner_radius=13,
            command=self.destroy,
        )
        close_btn.pack(side="right")
        a11y.name_button(close_btn, "Close notifications")

        body = ctk.CTkScrollableFrame(
            container, fg_color="transparent",
            scrollbar_button_color=theme.CARD_BORDER,
        )
        body.pack(fill="both", expand=True)

        # Pending approval first: it is the only thing here that needs an answer.
        if store.pending_approval:
            approval = store.pending_approval
            card = ctk.CTkFrame(
                body,
                fg_color=theme.WARNING_LIGHT,
                border_width=1,
                border_color=theme.WARNING_BORDER,
                corner_radius=theme.RADIUS_SM,
            )
            card.pack(fill="x", pady=(0, 8))
            ctk.CTkLabel(
                card, text=approval.get("title", "Approval needed"),
                font=theme.font(12, "bold"), text_color=theme.TEXT_PRIMARY,
                anchor="w", wraplength=330, justify="left",
            ).pack(fill="x", padx=10, pady=(8, 2))
            ctk.CTkLabel(
                card, text=approval.get("description", ""),
                font=theme.font(10), text_color=theme.TEXT_SECONDARY,
                anchor="w", wraplength=330, justify="left",
            ).pack(fill="x", padx=10, pady=(0, 6))

            btn_row = ctk.CTkFrame(card, fg_color="transparent")
            btn_row.pack(fill="x", padx=10, pady=(0, 8))
            ctk.CTkButton(
                btn_row, text="Deny", font=theme.font(10, "bold"),
                fg_color=theme.MAIN_BG, hover_color=theme.CARD_BORDER,
                text_color=theme.TEXT_PRIMARY, corner_radius=8,
                width=70, height=26,
                command=lambda: (store.resolve_approval(False), self.destroy()),
            ).pack(side="left")
            ctk.CTkButton(
                btn_row, text="Approve", font=theme.font(10, "bold"),
                fg_color=theme.ACCENT, hover_color=theme.ACCENT_HOVER,
                text_color=theme.ON_ACCENT, corner_radius=8,
                width=80, height=26,
                command=lambda: (store.resolve_approval(True), self.destroy()),
            ).pack(side="right")

        # Approval inbox: what was asked and what was decided this session.
        for entry in store.approval_history[:5]:
            row = ctk.CTkFrame(body, fg_color=theme.MAIN_BG,
                               corner_radius=theme.RADIUS_SM)
            row.pack(fill="x", pady=2)
            ctk.CTkLabel(
                row, text=entry.get("title", "Approval"),
                font=theme.font(10, "bold"), text_color=theme.TEXT_PRIMARY,
                anchor="w",
            ).pack(side="left", padx=10, pady=6)
            ctk.CTkLabel(
                row, text=entry.get("status", ""),
                font=theme.font(10), text_color=theme.TEXT_MUTED,
            ).pack(side="right", padx=10)

        # Local reminders list with cancel action (WP-3F.3, 3F.3-04).
        try:
            import time as _time
            from assistant import reminders as _reminders
            local_reminders = _reminders.pending("local")
        except Exception:
            local_reminders = []
        if local_reminders:
            ctk.CTkLabel(
                body, text="Reminders",
                font=theme.font(11, "bold"), text_color=theme.TEXT_SECONDARY,
                anchor="w",
            ).pack(fill="x", pady=(6, 2))
            for item in local_reminders[:10]:
                rem_row = ctk.CTkFrame(body, fg_color=theme.MAIN_BG, corner_radius=theme.RADIUS_SM)
                rem_row.pack(fill="x", pady=2)
                stamp = _time.strftime("%a %H:%M", _time.localtime(float(item.get("fire_at", 0))))
                daily = " · daily" if item.get("repeat") == "daily" else ""
                ctk.CTkLabel(
                    rem_row,
                    text=f"{item.get('text', '')} ({stamp}{daily})",
                    font=theme.font(10),
                    text_color=theme.TEXT_PRIMARY,
                    anchor="w",
                    wraplength=275,
                    justify="left",
                ).pack(side="left", padx=10, pady=6, fill="x", expand=True)
                rid = str(item.get("id", ""))

                def _cancel_rem(target_id=rid, widget=rem_row):
                    from assistant import reminders as _rem
                    if _rem.cancel(target_id, chat_id="local") is not None:
                        widget.destroy()

                ctk.CTkButton(
                    rem_row, text="Cancel", font=theme.font(9),
                    width=54, height=22,
                    fg_color=theme.CARD_BG, hover_color=theme.CARD_BORDER,
                    text_color=theme.TEXT_SECONDARY, corner_radius=6,
                    command=_cancel_rem,
                ).pack(side="right", padx=8)

        # Notification Items
        for notif in store.notifications:
            card = ctk.CTkFrame(
                body,
                fg_color=theme.MAIN_BG if not notif.get("unread") else theme.INFO_LIGHT,
                border_width=1,
                border_color=theme.INFO_BORDER if notif.get("unread") else theme.CARD_BORDER,
                corner_radius=theme.RADIUS_SM,
            )
            card.pack(fill="x", pady=4)

            row = ctk.CTkFrame(card, fg_color="transparent")
            row.pack(fill="x", padx=10, pady=(8, 2))

            ctk.CTkLabel(
                row,
                text=notif.get("title", ""),
                font=theme.font(12, "bold"),
                text_color=theme.TEXT_PRIMARY,
            ).pack(side="left")

            ctk.CTkLabel(
                row,
                text=notif.get("time", ""),
                font=theme.font(10),
                text_color=theme.TEXT_MUTED,
            ).pack(side="right")

            ctk.CTkLabel(
                card,
                text=notif.get("message", ""),
                font=theme.font(11),
                text_color=theme.TEXT_SECONDARY,
                wraplength=340,
                justify="left",
                anchor="w",
            ).pack(fill="x", padx=10, pady=(0, 8))

        a11y.reveal(self)
