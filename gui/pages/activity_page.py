"""Activity Screen component.

One timeline of what VAVE actually did: the task journal plus the control
plane's real web tasks, ordered by recorded time. Nothing is seeded.
"""
from __future__ import annotations

from assistant.identity import PRODUCT
import threading

import customtkinter as ctk

from assistant import activity
from gui import theme, ui_queue
from gui.store import store

PAGE_SIZE = activity.PAGE_SIZE


def _journal_item(entry):
    """One journal record in the shape the timeline renders.

    Kept as a small adapter for callers (and tests) that hand in a single
    entry; the normal path goes through assistant.activity.
    """
    outcome = str(entry.get("outcome", "completed"))
    tools = entry.get("tools_run") or []
    bits = [outcome]
    if tools:
        shown = ", ".join(tools[:4])
        extra = f" +{len(tools) - 4} more" if len(tools) > 4 else ""
        bits.append(f"{len(tools)} tool{'s' if len(tools) != 1 else ''}: {shown}{extra}")
    if entry.get("step_count"):
        bits.append(f"{entry['step_count']} steps")
    reason = str(entry.get("reason") or "")
    if reason:
        bits.append(reason)
    elif outcome != "completed":
        # Mirror assistant.activity: a red card always names what broke.
        if tools:
            bits.append(f"stopped at {str(tools[-1])}")
        else:
            bits.append("stopped before any tool ran")
    reply = str(entry.get("reply") or "")
    if reply:
        bits.append(f"Replied: {reply[:120]}")
    ts = entry.get("ts", 0) or 0
    try:
        import datetime
        clock = datetime.datetime.fromtimestamp(ts).strftime("%H:%M")
    except (OSError, OverflowError, ValueError):
        clock = "--:--"
    return {
        "time": clock,
        "title": (str(entry.get("request") or "Untitled"))[:80],
        "detail": " · ".join(bits),
        "category": "Journal",
        "tone": theme.SUCCESS if outcome == "completed" else theme.DANGER,
        "outcome": outcome,
        "reason": reason,
    }


def journal_items(limit=50):
    """Kept for callers that only want the journal half."""
    return activity.journal_items(limit)


class ActivityPage(ctk.CTkScrollableFrame):
    def __init__(self, parent, on_execute_command=None):
        super().__init__(
            parent,
            fg_color="transparent",
            scrollbar_button_color=theme.CARD_BORDER,
        )
        self.selected_filter = "All"
        self.filter_buttons = {}
        self._shown = PAGE_SIZE
        # Resume and Cancel go through the same entry point as a typed
        # command, so a card action and the spoken phrase cannot diverge.
        self.on_execute_command = on_execute_command
        self._refresh_pending = False

        # 1. Header
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=16, pady=(16, 12))

        heading = ctk.CTkFrame(header, fg_color="transparent")
        heading.pack(fill="x")

        title_col = ctk.CTkFrame(heading, fg_color="transparent")
        title_col.pack(side="left", fill="x", expand=True)

        ctk.CTkLabel(
            title_col,
            text=f"What {PRODUCT} has been doing",
            font=theme.font(20, "bold"),
            text_color=theme.TEXT_PRIMARY,
            anchor="w",
        ).pack(anchor="w")

        ctk.CTkLabel(
            title_col,
            text="A transparent timeline of actions taken on your devices and in the cloud.",
            font=theme.font(12),
            text_color=theme.TEXT_SECONDARY,
            anchor="w",
        ).pack(anchor="w", pady=(2, 0))

        # Undo only appears for actions that can honestly be reversed.
        self.undo_btn = ctk.CTkButton(
            heading,
            text="Undo last action",
            font=theme.font(11, "bold"),
            fg_color=theme.MAIN_BG,
            hover_color=theme.CARD_BORDER,
            text_color=theme.TEXT_PRIMARY,
            border_width=1,
            border_color=theme.CARD_BORDER,
            corner_radius=8,
            width=130,
            height=30,
            command=self._undo_last,
        )
        self.undo_btn.pack(side="right", pady=6)
        self._refresh_undo_button()

        # 2. Filters
        filters_row = ctk.CTkFrame(self, fg_color="transparent")
        filters_row.pack(fill="x", padx=16, pady=(0, 14))

        # Only views backed by a real record.
        filters = ["All", "Paused", "Web", "Journal", "Conversation"]
        for f in filters:
            btn = ctk.CTkButton(
                filters_row,
                text=f,
                font=theme.font(11, "bold" if f == "All" else "normal"),
                fg_color=theme.ACCENT if f == "All" else theme.CARD_BG,
                hover_color=theme.ACCENT_HOVER if f == "All" else theme.CARD_HOVER,
                text_color=theme.ON_ACCENT if f == "All" else theme.TEXT_SECONDARY,
                border_width=0 if f == "All" else 1,
                border_color=theme.CARD_BORDER,
                corner_radius=theme.RADIUS_SM,
                height=30,
                command=lambda cat=f: self._set_filter(cat),
            )
            btn.pack(side="left", padx=3)
            self.filter_buttons[f] = btn

        # 3. Timeline Container
        self.timeline_container = ctk.CTkFrame(self, fg_color="transparent")
        self.timeline_container.pack(fill="x", padx=16, pady=(0, 20))

        # Web rows come from the plane, not from this session's memory.
        store.subscribe(self._on_store_event)
        store.refresh_web_tasks()
        self._render_timeline()

    def _on_store_event(self, event, data):
        if not hasattr(self, "timeline_container"):
            return
        if event == "web_tasks_updated":
            self._render_timeline()
        elif event == "system_log_added" and self._is_showing():
            # A pause or a resume arrives as a log line, and the Paused card
            # has to follow it. A burst of lines redraws once.
            self._schedule_refresh()
        elif event == "page_changed" and data == "activity":
            self._render_timeline()

    def _is_showing(self):
        try:
            return bool(self.winfo_ismapped())
        except Exception:
            return False

    def _schedule_refresh(self):
        if self._refresh_pending:
            return
        self._refresh_pending = True
        self.after(800, self._refresh_after_pause)

    def _refresh_after_pause(self):
        self._refresh_pending = False
        if self._is_showing():
            self._render_timeline()

    def _set_filter(self, category: str):
        self.selected_filter = category
        self._shown = PAGE_SIZE
        for cat, btn in self.filter_buttons.items():
            if cat == category:
                btn.configure(
                    fg_color=theme.ACCENT,
                    text_color=theme.ON_ACCENT,
                    border_width=0,
                    font=theme.font(11, "bold"),
                )
            else:
                btn.configure(
                    fg_color=theme.CARD_BG,
                    text_color=theme.TEXT_SECONDARY,
                    border_width=1,
                    font=theme.font(11, "normal"),
                )
        self._render_timeline()

    def _collect(self):
        """Timeline items from real records only, newest first."""
        if self.selected_filter == "Conversation":
            return activity.conversation_items(50)
        items = activity.collect(store.web_tasks, journal_limit=50)
        if self.selected_filter == "All":
            return items
        return [item for item in items if item.get("category") == self.selected_filter]

    def _refresh_undo_button(self):
        if not hasattr(self, "undo_btn"):
            return
        try:
            from assistant.undo import last_description
            description = last_description()
        except Exception:
            description = ""
        self.undo_btn.configure(
            text=(f"Undo: {description[:24]}" if description else "Nothing to undo"),
            state="normal" if description else "disabled",
        )

    def _undo_last(self):
        def work():
            from assistant.undo import undo_last
            message = undo_last()
            store.add_system_log(message, "completed")
            # Redraw after the undo finishes; a fixed timer could draw the
            # old button state while the work is still running.
            ui_queue.post_to(self, self._after_undo)

        threading.Thread(target=work, daemon=True, name="vave-undo").start()

    def _after_undo(self):
        self._shown = PAGE_SIZE
        self._render_timeline()

    def _paused_actions(self, row, item):
        """Resume / Cancel, offered only for the state the task is in.

        Resume is the user's explicit ask, and it is what brings the saved
        window forward; an expired task has nothing to resume, so it offers
        only Cancel.
        """
        profile = str(item.get("profile") or "")
        actions = ctk.CTkFrame(row, fg_color="transparent")
        actions.pack(side="right", padx=(6, 0))
        if not item.get("expired"):
            ctk.CTkButton(
                actions,
                text="Resume",
                font=theme.font(11, "bold"),
                fg_color=theme.ACCENT,
                hover_color=theme.ACCENT_HOVER,
                text_color=theme.ON_ACCENT,
                corner_radius=theme.RADIUS_SM,
                width=80,
                height=28,
                command=lambda name=profile: self._run_command(
                    f"continue Netflix for {name}"),
            ).pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            actions,
            text="Cancel paused task",
            font=theme.font(11),
            fg_color=theme.MAIN_BG,
            hover_color=theme.CARD_HOVER,
            text_color=theme.TEXT_PRIMARY,
            border_width=1,
            border_color=theme.CARD_BORDER,
            corner_radius=theme.RADIUS_SM,
            width=140,
            height=28,
            command=lambda name=profile: self._run_command(
                f"cancel the paused Netflix task for {name}"),
        ).pack(side="left")

    def _run_command(self, command):
        """Run a card action the way a typed command runs."""
        if not self.on_execute_command:
            return
        self.on_execute_command(command)
        # The reply arrives through the event bus; redraw after it has landed
        # so the card shows the new state rather than the one just left.
        self.after(1500, self._refresh_after_action)

    def _refresh_after_action(self):
        self._render_timeline()

    def _show_more(self):
        self._shown += PAGE_SIZE
        self._render_timeline()

    def _render_timeline(self):
        for child in self.timeline_container.winfo_children():
            child.destroy()
        self._refresh_undo_button()

        logs = self._collect()

        if not logs:
            empty_box = ctk.CTkFrame(
                self.timeline_container,
                fg_color=theme.CARD_BG,
                corner_radius=theme.RADIUS,
            )
            empty_box.pack(fill="x", pady=20, padx=4)
            ctk.CTkLabel(
                empty_box,
                text=f"Nothing recorded here yet.\nAsk {PRODUCT} to do something and it will show up here.",
                font=theme.font(12),
                text_color=theme.TEXT_MUTED,
                pady=30,
            ).pack()
            return

        tones = {"success": theme.SUCCESS, "danger": theme.DANGER, "warning": theme.WARNING,
                 "info": theme.INFO}

        for item in activity.visible(logs, self._shown):
            card = ctk.CTkFrame(
                self.timeline_container,
                fg_color=theme.CARD_BG,
                border_width=1,
                border_color=theme.CARD_BORDER,
                corner_radius=theme.RADIUS,
            )
            card.pack(fill="x", pady=4)

            row = ctk.CTkFrame(card, fg_color="transparent")
            row.pack(fill="x", padx=14, pady=12)

            time_box = ctk.CTkFrame(row, fg_color=theme.MAIN_BG, corner_radius=8, width=74, height=36)
            time_box.pack(side="left", padx=(0, 12))
            time_box.pack_propagate(False)
            ctk.CTkLabel(time_box, text=item["time"], font=theme.font(10, "bold"), text_color=theme.TEXT_PRIMARY).pack(expand=True)

            col = ctk.CTkFrame(row, fg_color="transparent")
            col.pack(side="left", fill="both", expand=True)

            title_row = ctk.CTkFrame(col, fg_color="transparent")
            title_row.pack(fill="x", anchor="w")

            ctk.CTkLabel(title_row, text=item["title"], font=theme.font(12, "bold"), text_color=theme.TEXT_PRIMARY).pack(side="left")

            badge = ctk.CTkLabel(
                title_row,
                text=item["category"],
                font=theme.font(9, "bold"),
                text_color=tones.get(item.get("tone"), theme.TEXT_MUTED),
                fg_color=theme.MAIN_BG,
                corner_radius=6,
                padx=6,
                pady=2,
            )
            badge.pack(side="left", padx=8)

            ctk.CTkLabel(col, text=item["detail"], font=theme.font(11), text_color=theme.TEXT_SECONDARY, wraplength=450, justify="left", anchor="w").pack(anchor="w", pady=(2, 0))

            if item.get("category") == "Paused":
                self._paused_actions(row, item)

            view_btn = ctk.CTkButton(
                row,
                text="Details ›",
                font=theme.font(11),
                fg_color="transparent",
                hover_color=theme.MAIN_BG,
                text_color=theme.ACCENT_DEEP,
                width=60,
                command=lambda act=item: store.open_drawer("activity", act),
            )
            view_btn.pack(side="right")

            card.bind("<Button-1>", lambda e, act=item: store.open_drawer("activity", act))
            col.bind("<Button-1>", lambda e, act=item: store.open_drawer("activity", act))

        if len(logs) > self._shown:
            remaining = len(logs) - self._shown
            ctk.CTkButton(
                self.timeline_container,
                text=f"Show {min(PAGE_SIZE, remaining)} more",
                font=theme.font(11, "bold"),
                fg_color=theme.CARD_BG,
                hover_color=theme.CARD_HOVER,
                text_color=theme.TEXT_SECONDARY,
                border_width=1,
                border_color=theme.CARD_BORDER,
                corner_radius=theme.RADIUS_SM,
                height=32,
                command=self._show_more,
            ).pack(fill="x", pady=(8, 0))
