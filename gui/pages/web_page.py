"""
Web tasks and research screen.
Shows web searches, background research tasks, and live browser progress.
"""
from __future__ import annotations

from assistant.identity import PRODUCT
import logging
import threading

import customtkinter as ctk

from gui import a11y, icons, theme, ui_queue
from gui.tasks import preview_plan, start_web_task
from gui.store import store

logger = logging.getLogger(__name__)


class WebPage(ctk.CTkScrollableFrame):
    def __init__(self, parent):
        super().__init__(
            parent,
            fg_color="transparent",
            scrollbar_button_color=theme.CARD_BORDER,
        )
        # Tk drops an image nothing references, so glyphs are kept here.
        self._glyphs = []
        # The web task card this page is currently following, if any.
        self._active_task = None

        # 1. Header
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=16, pady=(16, 12))

        ctk.CTkLabel(
            header,
            text="Web",
            font=theme.font(20, "bold"),
            text_color=theme.TEXT_PRIMARY,
            anchor="w",
        ).pack(anchor="w")

        ctk.CTkLabel(
            header,
            text=f"Ask {PRODUCT} to find answers, research topics, or perform web actions for you.",
            font=theme.font(12),
            text_color=theme.TEXT_SECONDARY,
            anchor="w",
        ).pack(anchor="w", pady=(2, 0))

        # 2. Main Input Box
        input_card = ctk.CTkFrame(
            self,
            fg_color=theme.CARD_BG,
            border_width=1,
            border_color=theme.CARD_BORDER,
            corner_radius=theme.RADIUS,
        )
        input_card.pack(fill="x", padx=16, pady=(0, 12))

        row = ctk.CTkFrame(input_card, fg_color="transparent")
        row.pack(fill="x", padx=14, pady=10)

        globe_glyph = icons.image("globe", theme.ICON, theme.ACCENT_DEEP)
        self._glyphs.append(globe_glyph)
        ctk.CTkLabel(
            row,
            image=globe_glyph,
            text="" if globe_glyph else "@",
            text_color=theme.ACCENT_DEEP,
            font=theme.font(14),
        ).pack(side="left", padx=(0, 10))

        self.web_entry = ctk.CTkEntry(
            row,
            placeholder_text="What should I find or do online?",
            placeholder_text_color=theme.TEXT_MUTED,
            font=theme.font(13),
            fg_color="transparent",
            border_width=0,
            text_color=theme.TEXT_PRIMARY,
        )
        self.web_entry.pack(side="left", fill="x", expand=True)
        self.web_entry.bind("<Return>", lambda e: self._submit_web_task())

        self.preview_btn = ctk.CTkButton(
            row,
            text="Preview plan",
            font=theme.font(11, "bold"),
            width=104,
            height=30,
            fg_color=theme.MAIN_BG,
            hover_color=theme.CARD_BORDER,
            text_color=theme.TEXT_PRIMARY,
            border_width=1,
            border_color=theme.CARD_BORDER,
            corner_radius=8,
            command=self._preview_plan,
        )
        self.preview_btn.pack(side="right", padx=(0, 8))

        send_glyph = icons.image("send", theme.ICON, theme.ON_ACCENT)
        self._glyphs.append(send_glyph)
        arrow_btn = ctk.CTkButton(
            row,
            image=send_glyph,
            text="" if send_glyph else "Go",
            font=theme.font(12, "bold"),
            width=34,
            height=34,
            corner_radius=17,
            fg_color=theme.ACCENT,
            hover_color=theme.ACCENT_HOVER,
            text_color=theme.ON_ACCENT,
            command=self._submit_web_task,
        )
        arrow_btn.pack(side="right")
        a11y.name_button(arrow_btn, "Send")

        # 3. Suggestions
        chips_row = ctk.CTkFrame(self, fg_color="transparent")
        chips_row.pack(fill="x", padx=16, pady=(0, 16))

        prompts = [
            "Research latest AI tools",
            "Find React documentation",
            "Compare GPU cloud pricing",
            "Summarize news on space tech",
        ]
        for p in prompts:
            ctk.CTkButton(
                chips_row,
                text=p,
                font=theme.font(11),
                fg_color=theme.CARD_BG,
                hover_color=theme.CARD_HOVER,
                text_color=theme.TEXT_SECONDARY,
                border_width=1,
                border_color=theme.CARD_BORDER,
                corner_radius=theme.RADIUS_SM,
                height=26,
                command=lambda text=p: self._trigger_prompt(text),
            ).pack(side="left", padx=3)

        # 4. Browser Task Live Progress Card
        self._build_browser_progress()

        # 5. Recent Web Tasks List
        self._build_recent_tasks()

        # The list is the control plane's list, so a task started from the
        # phone or another window shows up here too. Load what already exists
        # before drawing, or history is invisible until the next submit.
        store.subscribe(self._on_store_event)
        store.refresh_web_tasks()

    def _on_store_event(self, event, data):
        if event == "web_tasks_updated" and hasattr(self, "tasks_container"):
            self._render_recent_tasks()

    def _preview_plan(self):
        """Show the steps a task would take, without starting it."""
        text = self.web_entry.get().strip()
        if not text:
            return
        if self._active_task is not None:
            # The card is following a real task; a preview would overwrite it.
            store.add_system_log(
                "A web task is running. Its progress stays on the card; "
                "preview a plan once it finishes.", "waiting")
            return

        self.preview_btn.configure(state="disabled", text="Planning...")
        store.browser_progress["title"] = text
        store.browser_progress["goal"] = text
        store.browser_progress["steps"] = []
        store.browser_progress["state"] = "preview"
        self._build_browser_progress_refresh()

        def work():
            steps = preview_plan(text)
            ui_queue.post_to(self, lambda: self._show_preview(steps))

        threading.Thread(target=work, daemon=True, name="vave-plan-preview").start()

    def _show_preview(self, steps):
        self.preview_btn.configure(state="normal", text="Preview plan")
        if steps:
            store.browser_progress["steps"] = [
                {"text": step.get("label", str(step)) if isinstance(step, dict) else str(step),
                 "done": False}
                for step in steps
            ]
        else:
            store.browser_progress["steps"] = [
                {"text": "Could not plan that right now.", "failed": True, "done": False}
            ]
        self._build_browser_progress_refresh()

    def _run_preview(self):
        """Turn the plan on screen into a real task, on the user's word."""
        goal = str(store.browser_progress.get("goal") or "").strip()
        if not goal:
            return
        if self._active_task is not None:
            return
        self.web_entry.delete(0, "end")
        self.web_entry.insert(0, goal)
        store.browser_progress["state"] = "idle"
        self._build_browser_progress_refresh()
        self._submit_web_task()

    def _trigger_prompt(self, text: str):
        self.web_entry.delete(0, "end")
        self.web_entry.insert(0, text)
        self._submit_web_task()

    def _submit_web_task(self):
        text = self.web_entry.get().strip()
        if not text:
            return

        self.web_entry.delete(0, "end")
        store.add_system_log(f"Starting web research: '{text}'", "working")

        # Hand it to the control plane. The card below now follows real steps.
        store.browser_progress["title"] = text
        store.browser_progress["goal"] = text
        store.browser_progress["steps"] = []
        store.browser_progress["state"] = "active"
        self._build_browser_progress_refresh()

        try:
            task = start_web_task(text, on_progress=self._on_task_progress)
        except Exception as error:
            # A broken planner or executor must not leave the card saying
            # "Active" forever with no task behind it.
            logger.exception("Could not start web task")
            store.add_system_log(f"Could not start that task: {error}", "waiting")
            store.browser_progress["state"] = "idle"
            self._build_browser_progress_refresh()
            return
        if task is None:
            store.add_system_log(f"{PRODUCT} is stopped, so that task did not start.",
                                 "waiting")
            store.browser_progress["state"] = "idle"
            self._build_browser_progress_refresh()
            store.refresh_web_tasks()
            return

        # One list, from the plane; this page only follows it.
        store.refresh_web_tasks()
        self._active_task = next(
            (item for item in store.web_tasks if item.get("id") == task.id), None)
        self._render_recent_tasks()

    def _on_task_progress(self, step):
        """Called from a worker thread, so hop back onto the UI thread."""
        ui_queue.post_to(self, lambda: self._apply_progress(step))

    def _apply_progress(self, step):
        steps = store.browser_progress["steps"]

        if step["active"]:
            steps.append({"text": step["text"], "active": True})
        else:
            for existing in steps:
                existing.pop("active", None)
            steps.append({"text": step["text"], "done": step["done"],
                          "failed": step["failed"]})

        if step["needs_you"]:
            store.add_system_log(step["text"], "waiting")

        # The task card must stop saying "Working" once the task is over.
        if step.get("finished"):
            if self._active_task is not None:
                self._active_task["status"] = ("Failed" if step.get("failed")
                                               else "Completed")
                self._active_task = None
            # Re-read the plane's own status rather than trusting the card,
            # even if the first events arrived before the task was named.
            store.refresh_web_tasks()
            self._render_recent_tasks()

            # If this request has now failed more than once, offer help.
            if step.get("failed"):
                try:
                    from assistant.stuck import suggestion_text
                    hint = suggestion_text()
                except Exception:
                    hint = ""
                if hint:
                    store.add_system_log(hint, "waiting")

        store.browser_progress["steps"] = steps[-8:]
        self._build_browser_progress_refresh()

    def _build_browser_progress_refresh(self):
        """Redraw the progress card in place."""
        try:
            self.progress_card.destroy()
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)
        self._build_browser_progress()

    def _build_browser_progress(self):
        card = ctk.CTkFrame(
            self,
            fg_color=theme.CARD_BG,
            border_width=1,
            border_color=theme.CARD_BORDER,
            corner_radius=theme.RADIUS,
        )
        # Redrawing must not move the card below the task list: pack it before
        # the "Recent Web Tasks" heading once that heading exists.
        header = getattr(self, "tasks_header", None)
        if header is not None:
            card.pack(fill="x", padx=16, pady=(0, 16), before=header)
        else:
            card.pack(fill="x", padx=16, pady=(0, 16))
        self.progress_card = card

        inner = ctk.CTkFrame(card, fg_color="transparent")
        inner.pack(fill="x", padx=16, pady=14)

        top = ctk.CTkFrame(inner, fg_color="transparent")
        top.pack(fill="x", pady=(0, 10))

        headers = {
            "preview": "Plan Preview (nothing runs)",
            "active": "Active Browser Task",
            "idle": "Browser Task",
        }
        ctk.CTkLabel(
            top,
            text=headers.get(store.browser_progress.get("state", "idle"), "Browser Task"),
            font=theme.font(11, "bold"),
            text_color=theme.TEXT_MUTED,
        ).pack(anchor="w")

        ctk.CTkLabel(
            top,
            text=store.browser_progress["title"],
            font=theme.font(14, "bold"),
            text_color=theme.TEXT_PRIMARY,
        ).pack(anchor="w", pady=(2, 0))

        # A plan is only useful if it can be run. The button appears in the
        # preview state and disappears once a real task owns the card.
        preview_failed = any(step.get("failed")
                             for step in store.browser_progress.get("steps") or [])
        if (store.browser_progress.get("state") == "preview"
                and store.browser_progress.get("steps")
                and not preview_failed
                and store.browser_progress.get("goal")):
            ctk.CTkButton(
                top,
                text="Run this plan",
                font=theme.font(11, "bold"),
                fg_color=theme.ACCENT,
                hover_color=theme.ACCENT_HOVER,
                text_color=theme.ON_ACCENT,
                corner_radius=8,
                width=120,
                height=28,
                command=self._run_preview,
            ).pack(anchor="w", pady=(8, 0))

        if not store.browser_progress["steps"]:
            ctk.CTkLabel(
                inner,
                text="Nothing running. Type what you need above and its real steps appear here.",
                font=theme.font(11),
                text_color=theme.TEXT_MUTED,
                anchor="w",
                justify="left",
                wraplength=520,
            ).pack(fill="x", pady=(6, 2))
            return

        # Steps
        steps_row = ctk.CTkFrame(inner, fg_color=theme.MAIN_BG, corner_radius=theme.RADIUS_SM)
        steps_row.pack(fill="x", pady=4)

        for step in store.browser_progress["steps"]:
            row = ctk.CTkFrame(steps_row, fg_color="transparent")
            row.pack(fill="x", padx=12, pady=4)

            if step.get("done"):
                mark, col, char = "check", theme.SUCCESS, ""
            elif step.get("failed"):
                mark, col, char = None, theme.DANGER, "\u2715"
            elif step.get("active"):
                mark, col, char = None, theme.ACCENT_DEEP, "\u25cf"
            else:
                mark, col, char = None, theme.TEXT_MUTED, "\u25cb"

            glyph = icons.image(mark, 12, col, stroke_width=2.4) if mark else None
            self._glyphs.append(glyph)
            ctk.CTkLabel(row, image=glyph,
                         text="" if glyph else char,
                         font=theme.font(10, "bold"), text_color=col,
                         width=18).pack(side="left")
            ctk.CTkLabel(row, text=step["text"], font=theme.font(11), text_color=theme.TEXT_PRIMARY).pack(side="left", padx=4)

    def _build_recent_tasks(self):
        self.tasks_header = ctk.CTkLabel(
            self,
            text="Recent Web Tasks",
            font=theme.font(13, "bold"),
            text_color=theme.TEXT_PRIMARY,
            anchor="w",
        )
        self.tasks_header.pack(fill="x", padx=16, pady=(4, 8))

        self.tasks_container = ctk.CTkFrame(self, fg_color="transparent")
        self.tasks_container.pack(fill="x", padx=16, pady=(0, 20))

        self._render_recent_tasks()

    def _render_recent_tasks(self):
        for child in self.tasks_container.winfo_children():
            child.destroy()

        for t in store.web_tasks:
            card = ctk.CTkFrame(
                self.tasks_container,
                fg_color=theme.CARD_BG,
                border_width=1,
                border_color=theme.CARD_BORDER,
                corner_radius=theme.RADIUS,
            )
            card.pack(fill="x", pady=4)

            row = ctk.CTkFrame(card, fg_color="transparent")
            row.pack(fill="x", padx=14, pady=12)

            col = ctk.CTkFrame(row, fg_color="transparent")
            col.pack(side="left", fill="both", expand=True)

            ctk.CTkLabel(col, text=t["query"], font=theme.font(12, "bold"), text_color=theme.TEXT_PRIMARY, anchor="w").pack(anchor="w")
            ctk.CTkLabel(col, text=t["time"], font=theme.font(10), text_color=theme.TEXT_MUTED, anchor="w").pack(anchor="w", pady=(2, 0))

            # Status pill
            is_work = t["status"] in ("Working", "Queued", "Needs you")
            failed = t["status"] in ("Failed", "Stopped")
            mark = "●" if is_work else ("✕" if failed else "✓")
            tone = theme.INFO if is_work else (theme.DANGER if failed else theme.SUCCESS)
            tone_bg = (theme.INFO_LIGHT if is_work else
                       (theme.DANGER_LIGHT if failed else theme.SUCCESS_LIGHT))
            badge = ctk.CTkLabel(
                row,
                text=f"{mark} {t['status']}",
                font=theme.font(10, "bold"),
                text_color=tone,
                fg_color=tone_bg,
                corner_radius=8,
                padx=10,
                pady=4,
            )
            badge.pack(side="right")
