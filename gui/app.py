"""
VAVE Desktop Assistant Frontend Application.
Production-quality CustomTkinter desktop interface designed for normal, non-technical users.
"""
from __future__ import annotations

from assistant.identity import PRODUCT
import logging
import threading
import time

import customtkinter as ctk

from assistant.controller import AssistantController
from assistant.events import (
    EVENT_ASSISTANT_RESPONSE,
    EVENT_AUDIO_LEVEL,
    EVENT_CONFIRM_REQUEST,
    EVENT_CONFIRM_RESOLVED,
    EVENT_CONFIRM_EXPIRED,
    EVENT_ERROR,
    EVENT_GUIDANCE_END,
    EVENT_GUIDANCE_STEP,
    EVENT_RECOGNIZED_TEXT,
    EVENT_SCREEN_POINT,
    EVENT_STATE_CHANGED,
    EVENT_STATUS,
    EVENT_TOOL_CALL,
)
from assistant.speech import interrupt_speech
from assistant.config import get_setting
from gui import a11y, icons, scrolling, theme, ui_queue
from gui.overlay import PresenceOverlay
from gui.region_select import RegionSelector
from gui.screen_pointing import ScreenPointer
from gui.tray import start_tray
from gui.store import store
from gui.widgets.sidebar import Sidebar
from gui.widgets.topbar import TopBar
from gui.widgets.system_log import SystemLogPanel
from gui.widgets.drawer import DetailDrawer
from gui.widgets.command_palette import CommandPalette
from gui.widgets.notifications_modal import NotificationsModal
from gui.widgets.approval_modal import ApprovalModal

from gui.pages.home_page import HomePage

logger = logging.getLogger(__name__)

GUIDANCE_HOLD_MS = 15000


def _guidance_hold_ms():
    """How long a walkthrough ring stays before it clears itself.

    The ring used to have no lifetime at all: a step whose end event never
    arrived - a stopped walkthrough, a page switch, a failed lookup - left a
    top-most window on the desktop until the next step or the next run. It is
    a colour-key window, so it is invisible in a screenshot too.
    """
    try:
        from assistant.config import get_setting
        value = int(get_setting("guidance_hold_ms", GUIDANCE_HOLD_MS))
    except Exception:
        return GUIDANCE_HOLD_MS
    return max(3000, min(60000, value))


class VaveDashboardApp(ctk.CTk):
    def __init__(self, reveal: bool = True, speech_enabled: bool = True):
        """``reveal=False`` builds the whole window without showing it.

        Tests and screen probes use it so a test run never pops a dashboard
        over whatever the user is doing.
        """
        self._reveal_on_start = bool(reveal)
        theme.configure_theme(ctk)
        super().__init__()
        # A callback that raises must surface as a calm dialog, not a dead
        # poll loop or a silent console the user never sees.
        from assistant import crash_report
        self.report_callback_exception = crash_report.report_callback_exception
        crash_report.set_dialog_opener(self._open_crash_dialog)
        # Tk maps the window before CustomTkinter has painted its canvas, so a
        # cold start showed a blank white sheet for the length of __init__.
        # Build hidden and reveal after the first real paint.
        self.withdraw()

        self.title(f"{PRODUCT} — Your AI, Everywhere")
        # The old default window left four environment cards sharing about
        # 600px, which clipped their labels and made the whole page read as
        # zoomed out. A wider default gives every column its natural width.
        self.geometry("1440x880")
        self.minsize(1160, 720)
        self.configure(fg_color=theme.MAIN_BG)

        # 1. Event Bus & Assistant Controller
        from assistant.bootstrap import bootstrap_safety
        self.event_bus = bootstrap_safety()

        self.controller = AssistantController(
            event_bus=self.event_bus,
            speech_enabled=speech_enabled,
            start_background_services=True,
            start_wakeword=False,
        )

        self.listener_thread = None
        self.listening_active = False

        # Icons are drawn from SVG on first use; warming the common ones in
        # the background keeps the first visit to a page from stuttering.
        icons.prewarm(colors=(theme.TEXT_SECONDARY, theme.TEXT_MUTED,
                              theme.ACCENT_DEEP, theme.SIDEBAR_TEXT_MUTED,
                              theme.ON_ACCENT))

        # 2. Build Core Window Layout
        self._build_layout()

        # Undoable actions announce themselves; the dashboard shows a short
        # toast with an Undo button wherever the person is.
        self._toast = None
        from assistant import undo
        self._undo_listener = self._announce_undo
        undo.add_listener(self._undo_listener)

        # 2a. Desktop presence. The pill is a child window of this root, so a
        # hidden dashboard leaves it on screen, and the tray brings the
        # window back. Both are optional and config-gated.
        self._destroying = False
        self._poll_job = None
        self._reveal_job = None
        self._setup_job = None
        self.presence = PresenceOverlay(
            self,
            on_open=self._show_dashboard,
            on_quit=self._quit,
            on_submit=self.handle_user_command,
            on_mic_trigger=self._on_push_to_talk,
            on_toggle_focus=self._toggle_focus_mode,
            on_interrupt=interrupt_speech,
        )
        self._pending_confirms = set()
        self._approval_modal = None
        self._approval_queue = []
        self._last_dropped_events = getattr(self.event_bus, "dropped_events", 0)
        self.presence.start()
        self._sync_focus_orb()
        self._screen_pointer = ScreenPointer(
            self, self.presence, lambda text: store.add_system_log(text, "info"))
        self._closed_to_tray = False
        self._restore_presence = False
        self.tray = None
        self._start_tray()
        self._register_presence_hotkey()
        self._register_point_at_hotkey()
        self._register_push_to_talk()
        self._register_guidance_hotkey()
        self._selector = None
        self._guide_halo = None
        self._guide_generation = 0
        self._guide_job = None

        # 2b. Pick up work left running by a previous process, without
        # freezing window creation while models and planners warm up.
        resume_thread = threading.Thread(
            target=self._resume_interrupted_tasks, daemon=True,
            name="vave-resume-tasks")
        resume_thread.start()

        # 3. Register Store Subscriptions
        store.subscribe(self._on_store_event)

        # 4. Global Keyboard Shortcuts
        self.bind("<Command-k>", lambda e: self.open_command_palette())
        self.bind("<Control-k>", lambda e: self.open_command_palette())
        self.bind("<F1>", lambda e: self.open_help_sheet())
        self.bind("<Control-slash>", lambda e: self.open_shortcut_sheet())
        self.bind("<Command-slash>", lambda e: self.open_shortcut_sheet())

        # 5. Clean Window Close Handling
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        # 6. Event Bus Polling
        # The sidebar approval count is refreshed every 30th poll (about
        # every three seconds); a badge is not worth reading the approval
        # file ten times a second.
        self._badge_ticks = 0
        self._poll_job = self.after(100, self._poll_events)

        # 7. Show the finished window, never a half-built one.
        if self._reveal_on_start:
            self._reveal_job = self.after(120, self._reveal)

    def _reveal(self):
        """Show the dashboard once its theme has actually been drawn."""
        self._reveal_job = None
        try:
            self.update_idletasks()
            self.deiconify()
            self.lift()
        except Exception:
            logger.debug("Dashboard could not be shown", exc_info=True)
            return
        # A modal wizard needs a visible parent. Leave it to the normal event
        # loop so its callbacks cannot run inside the dashboard's first paint.
        if not self._destroying:
            self._setup_job = self.after(480, self._show_first_run_setup)

    def _show_first_run_setup(self):
        self._setup_job = None
        try:
            from gui.wizard import needs_setup, SetupWizard
            if needs_setup():
                SetupWizard(self)
        except Exception:
            logger.debug("Setup wizard could not start", exc_info=True)

    def _resume_interrupted_tasks(self):
        """Background part of step 2b: resume, then note it in the log."""
        try:
            from assistant.bootstrap import resume_interrupted_tasks
            count = resume_interrupted_tasks()
        except Exception:
            logger.exception("Task auto-resume failed")
            return
        if count:
            try:
                store.add_system_log(
                    f"Resumed {count} interrupted task(s) from last session.",
                    "running")
            except Exception:
                logger.exception("Could not log resumed tasks")

        # Opt-in: no-op unless the user set an interval and listed folders.
        try:
            from assistant import knowledge_refresh
            knowledge_refresh.start(
                say=lambda message: store.add_system_log(message, "completed"))
        except Exception:
            logger.exception("Could not start knowledge auto-refresh")

        # Opt-in: nothing runs unless scheduled_routines in config is non-empty.
        try:
            from assistant import routines
            # A routine fires on its own thread; run it through the UI queue so
            # command handling stays on Tk's thread.
            if routines.start(lambda command: ui_queue.post(
                    lambda: self.handle_user_command(
                        command, origin="routine"))):
                count = len(routines.load_routines())
                store.add_system_log(
                    f"Routine scheduler ready: {count} routine(s) configured.",
                    "info")
        except Exception:
            logger.exception("Could not start scheduled routines")

        # Opt-in: the daily brief goes to the phone once a day when enabled.
        try:
            from assistant import brief_push
            brief_push.start()
        except Exception:
            logger.exception("Could not start daily brief push")

    def _start_tray(self):
        """Tray callbacks arrive on pystray's thread, so they only queue work."""
        if not get_setting("presence_enabled", True):
            return
        self.tray = start_tray(
            on_show=lambda: ui_queue.post(self._show_dashboard),
            on_toggle_presence=lambda: ui_queue.post(self._toggle_presence),
            on_quit=lambda: ui_queue.post(self._quit),
            on_mic_trigger=lambda: ui_queue.post(self._on_push_to_talk),
            on_snap_corner=lambda corner: ui_queue.post(
                lambda: self.presence.snap_to_corner(corner)),
            on_toggle_focus=lambda: ui_queue.post(self._toggle_focus_mode),
        )

    def _sync_focus_orb(self):
        try:
            from assistant import focus_mode
            if hasattr(self, "presence") and self.presence is not None:
                self.presence.set_focus_mode(focus_mode.is_focus_active())
        except Exception:
            logger.debug("Focus mode sync unavailable", exc_info=True)

    def _toggle_focus_mode(self):
        """25 minutes of quiet, or back to normal when it is already running."""
        try:
            from assistant import focus_mode
            if focus_mode.is_focus_active():
                message = focus_mode.stop_focus_mode()
            else:
                message = focus_mode.start_focus_mode(
                    minutes=25.0, reason="Asked from the orb or the tray")
            store.add_system_log(message, "info")
            self._sync_focus_orb()
            self.presence.set_message(message)
        except Exception:
            logger.exception("Focus Mode could not be switched")

    def _register_point_at_hotkey(self):
        if not get_setting("point_at_enabled", True):
            return
        try:
            from assistant.interrupter import setup_point_at_hotkey
            setup_point_at_hotkey(lambda: ui_queue.post(self.point_at))
        except Exception:
            logger.debug("Point-and-ask hotkey was not registered")

    def _register_push_to_talk(self):
        combo = str(get_setting("push_to_talk_hotkey", "") or "").strip()
        if not combo:
            return
        try:
            from assistant.interrupter import setup_push_to_talk
            setup_push_to_talk(self._on_push_to_talk)
        except Exception:
            logger.debug("Push-to-talk hotkey was not registered")

    def _on_push_to_talk(self):
        """One press = one listen->process cycle, from any app.

        Runs in a worker thread (the hotkey fires on the keyboard
        library's thread); the controller's audio lock makes a press
        while the continuous loop is listening a harmless no-op. A repeat
        press while a push-to-talk cycle is already running is dropped
        instead of piling up worker threads that all end at the same lock.
        """
        if getattr(self, "_push_to_talk_running", False):
            return
        self._push_to_talk_running = True

        def work():
            try:
                self.controller.run_once()
            finally:
                self._push_to_talk_running = False

        threading.Thread(target=work, daemon=True,
                         name="vave-push-to-talk").start()

    def point_at(self):
        """Ctrl+Shift+T: drag a box over the screen and ask about it."""
        if not get_setting("point_at_enabled", True):
            store.add_system_log("Point and ask is switched off in config.",
                                 "info")
            return
        if self._selector is not None:
            return
        self._screen_pointer.cancel()
        a11y._hide_tooltip()

        # The pill sits above the screen, so it would end up inside the crop.
        was_visible = self.presence.visible
        self.presence.hide(by_user=False)

        def restore():
            self._selector = None
            if was_visible and not self._closed_to_tray:
                self.presence.show()

        def done(bbox):
            restore()
            threading.Thread(target=self._answer_pointed_region,
                             args=(bbox,), daemon=True,
                             name="vave-point-at").start()

        def cancel():
            restore()
            store.add_system_log("Point and ask cancelled.", "info")

        self._selector = RegionSelector(self, on_done=done, on_cancel=cancel)

    def _answer_pointed_region(self, bbox):
        # The selector sheet needs a frame to leave the screen, or the dimmed
        # overlay is part of the picture VAVE reads.
        time.sleep(0.18)
        try:
            from assistant.point_at import answer_region
            result = answer_region(bbox)
        except Exception:
            logger.exception("Point and ask failed")
            ui_queue.post(lambda: store.add_system_log(
                "Could not read that area of the screen.", "waiting"))
            return
        ui_queue.post(lambda: self._show_point_answer(result))

    def _show_point_answer(self, result):
        result = result or {}
        answer = result.get("answer") or "I could not read that area."
        store.add_system_log(answer, "completed")
        self.presence.set_state("idle")
        self.presence.set_message(answer)
        # speak() gates itself on the speech setting, so this stays quiet when
        # voice output is off.
        try:
            from assistant.speech import speak
            threading.Thread(target=speak, args=(answer,), daemon=True,
                             name="vave-point-speak").start()
        except Exception:
            logger.debug("Point-and-ask answer was not spoken")

    def _register_guidance_hotkey(self):
        """Ctrl+Shift+G advances the walkthrough that is running, if any."""
        if not get_setting("guidance_enabled", True):
            return
        try:
            from assistant.guidance import advance_active
            from assistant.interrupter import setup_guidance_hotkey
            setup_guidance_hotkey(lambda: ui_queue.post(advance_active))
        except Exception:
            logger.debug("Guidance hotkey was not registered")

    def _show_guidance_target(self, target, text):
        """Ring the control a walkthrough step names, if it can be found."""
        # A lookup can take seconds on a busy screen. Bumping a generation on
        # every step means a slow answer for step 2 cannot ring step 3's spot.
        self._guide_generation += 1
        generation = self._guide_generation
        if self._closed_to_tray:
            return
        if not target:
            self._hide_guidance()
            return
        if not get_setting("guidance_highlight", True):
            return
        if self._ensure_guidance_halo() is None:
            return
        self._guide_halo.hide()

        def locate():
            point = None
            try:
                from assistant.system_tasks import _foreground_window_bounds
                from assistant.vision import find_text_on_screen
                # Only the window in focus. A whole-desktop scan once turned
                # a stray word in an unrelated window into a ring pinned to
                # the screen's edge, which is what a ring at +10+8 meant.
                bounds = _foreground_window_bounds()
                if bounds is not None:
                    point = find_text_on_screen(target, within=bounds)
            except Exception:
                logger.debug("Guidance target lookup failed", exc_info=True)
            if generation != self._guide_generation:
                return
            if point is None:
                ui_queue.post(lambda: self._note_missing_target(target, generation))
                return
            ui_queue.post(lambda: self._draw_guidance_target(
                target, point, generation))

        threading.Thread(target=locate, daemon=True,
                         name="vave-guide-target").start()

    def _note_missing_target(self, target, generation):
        if generation == self._guide_generation:
            store.add_system_log(f"I could not spot '{target}' on screen.",
                                 "info")

    def _ensure_guidance_halo(self):
        """The ring window, built once. None when Tk cannot make it."""
        if self._guide_halo is None:
            try:
                from gui.guidance_halo import GuidanceHalo
                self._guide_halo = GuidanceHalo(self)
            except Exception:
                logger.debug("Guidance highlight was not created",
                             exc_info=True)
        return self._guide_halo

    def _draw_guidance_target(self, target, point, generation):
        if generation != self._guide_generation:
            return
        # Drawing is also reachable from a step that names a control before
        # any lookup has happened, so the window is created here too.
        halo = self._ensure_guidance_halo()
        if halo is not None:
            halo.show(f"Look for: {target}", point)
            self._hold_guidance()

    def _hold_guidance(self):
        """Clear the ring after a while, in case no end event comes."""
        if self._guide_job is not None:
            try:
                self.after_cancel(self._guide_job)
            except Exception:
                logger.debug("Guidance timer already gone", exc_info=True)
            self._guide_job = None
        try:
            self._guide_job = self.after(_guidance_hold_ms(),
                                         self._hide_guidance)
        except Exception:
            logger.debug("Guidance ring has no timer", exc_info=True)

    def _hide_guidance(self):
        # Also reachable while the dashboard is still being built, so every
        # attribute here is read defensively.
        self._guide_generation = getattr(self, "_guide_generation", 0) + 1
        job = getattr(self, "_guide_job", None)
        if job is not None:
            try:
                self.after_cancel(job)
            except Exception:
                logger.debug("Guidance timer already gone", exc_info=True)
            self._guide_job = None
        halo = getattr(self, "_guide_halo", None)
        if halo is not None:
            halo.hide()

    def _register_presence_hotkey(self):
        try:
            from assistant.interrupter import setup_presence_hotkey
            setup_presence_hotkey(lambda: ui_queue.post(self._toggle_presence))
        except Exception:
            logger.debug("Presence hotkey was not registered")

    def _show_dashboard(self):
        try:
            self.deiconify()
            self.lift()
            self.focus_force()
            if self._closed_to_tray and self._restore_presence:
                self.presence.show()
            self._closed_to_tray = False
            self._restore_presence = False
        except Exception:
            logger.debug("Could not raise the dashboard", exc_info=True)

    def _toggle_presence(self):
        if not self.presence.window:
            store.add_system_log("Presence pill is switched off in Settings.",
                                 "info")
            return
        self._screen_pointer.cancel()
        visible = self.presence.toggle()
        store.add_system_log(
            "Presence pill shown." if visible else "Presence pill hidden.",
            "info")

    def _quit(self):
        """Leave for real: tray, pill, then the Tk root."""
        self.listening_active = False
        stop = getattr(self, "_listen_stop", None)
        if stop is not None:
            stop.set()
        self._dismiss_desktop_overlays()
        try:
            self.controller.stop()
        except Exception:
            logger.warning("Controller stop failed", exc_info=True)
        finally:
            from assistant.bootstrap import shutdown_runtime
            shutdown_runtime()
        try:
            if self.tray:
                self.tray.stop()
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)
        try:
            self.presence.stop()
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)
        try:
            if self._guide_halo:
                self._guide_halo.stop()
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)
        self.destroy()

    def destroy(self):
        # Tk deletes every PhotoImage with the root that created it, so the
        # module-level icon cache and scheduled UI timers must stop cleanly.
        self._destroying = True
        for attr in ("_poll_job", "_reveal_job", "_setup_job"):
            job = getattr(self, attr, None)
            if job is not None:
                try:
                    self.after_cancel(job)
                except Exception:
                    logger.debug("Best-effort timer cancel skipped.", exc_info=True)
                setattr(self, attr, None)
        for component in ("_screen_pointer", "presence", "tray", "_selector", "_guide_halo"):
            obj = getattr(self, component, None)
            if obj is not None and hasattr(obj, "stop"):
                try:
                    obj.stop()
                except Exception:
                    logger.debug("Best-effort teardown failed; continuing.", exc_info=True)
        try:
            from assistant import undo
            undo.remove_listener(getattr(self, "_undo_listener", None))
        except Exception:
            logger.debug("Could not remove the undo listener", exc_info=True)
        toast = getattr(self, "_toast", None)
        if toast is not None:
            try:
                toast.close()
            except Exception:
                logger.debug("Undo toast already gone", exc_info=True)
            self._toast = None
        try:
            store.unsubscribe(self._on_store_event)
        except Exception:
            logger.debug("Best-effort store unsubscribe failed; continuing.", exc_info=True)
        try:
            icons.reset_cache()
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)
        super().destroy()

    def _build_layout(self):
        # Configure columns: Sidebar (0), Content (1), Right Panel (2)
        self.grid_columnconfigure(0, weight=0, minsize=234)
        self.grid_columnconfigure(1, weight=1)
        self.grid_columnconfigure(2, weight=0, minsize=310)
        self.grid_rowconfigure(0, weight=1)

        # Left Sidebar
        self.sidebar = Sidebar(
            self,
            on_navigate=self.navigate_to,
            on_voice_toggle=self.toggle_voice_listening,
        )
        self.sidebar.grid(row=0, column=0, sticky="nsew")

        # Center Column: TopBar + Dynamic Page Content
        center_frame = ctk.CTkFrame(self, fg_color="transparent")
        center_frame.grid(row=0, column=1, sticky="nsew")
        center_frame.grid_rowconfigure(3, weight=1)
        center_frame.grid_columnconfigure(0, weight=1)

        self.topbar = TopBar(
            center_frame,
            on_open_command_palette=self.open_command_palette,
            on_open_notifications=self.open_notifications,
        )
        self.topbar.grid(row=0, column=0, sticky="ew", padx=14, pady=(8, 0))

        # A hairline keeps the top bar from floating against the page.
        separator = ctk.CTkFrame(center_frame, height=1, corner_radius=0,
                                 fg_color=theme.CARD_BORDER)
        separator.grid(row=1, column=0, sticky="ew", padx=14)

        # Text/Remote mode: with no microphone, say so on every page so the
        # typed path reads as the normal one rather than a broken voice one.
        self.mode_banner = None
        try:
            from assistant import audio_input
            if audio_input.text_remote_mode():
                self.mode_banner = ctk.CTkFrame(
                    center_frame, fg_color=theme.CARD_BG,
                    corner_radius=theme.RADIUS, border_width=1,
                    border_color=theme.CARD_BORDER)
                self.mode_banner.grid(row=2, column=0, sticky="ew", padx=14,
                                      pady=(8, 0))
                ctk.CTkLabel(
                    self.mode_banner,
                    text="Text/Remote mode \u2014 no microphone configured.",
                    font=theme.font(11),
                    text_color=theme.TEXT_SECONDARY,
                ).pack(side="left", padx=12, pady=6)
        except Exception:
            logger.debug("Mode banner could not be shown", exc_info=True)

        # Dynamic Content Container
        self.page_container = ctk.CTkFrame(center_frame, fg_color="transparent")
        self.page_container.grid(row=3, column=0, sticky="nsew", padx=14,
                                 pady=(8, 8))

        # Text that runs the full width of a wide monitor is tiring to read,
        # so the column is centred once it passes a comfortable width.
        self._content_pad = 14
        center_frame.bind("<Configure>", self._fit_content_width)
        self.page_container.grid_rowconfigure(0, weight=1)
        self.page_container.grid_columnconfigure(0, weight=1)

        # Non-initial pages defer both module import and widget creation to first visit,
        # avoiding heavy startup chains (Google Drive index, secrets, settings cards).
        self.page_factories = {
            "home": lambda: HomePage(self.page_container,
                                     on_navigate=self.navigate_to,
                                     on_execute_command=self.handle_user_command,
                                     on_voice_toggle=self.toggle_voice_listening,
                                     on_stop_task=self.controller.stop_current_task),
            "projects": lambda: self._lazy_page("gui.pages.projects_page", "ProjectsPage"),
            "devices": lambda: self._lazy_page("gui.pages.devices_page", "DevicesPage"),
            "files": lambda: self._lazy_page("gui.pages.files_page", "FilesPage"),
            "google": lambda: self._lazy_page("gui.pages.google_page", "GooglePage"),
            "web": lambda: self._lazy_page("gui.pages.web_page", "WebPage"),
            "activity": lambda: self._lazy_page(
                "gui.pages.activity_page", "ActivityPage",
                on_execute_command=self.handle_user_command),
            "settings": lambda: self._lazy_page(
                "gui.pages.settings_page", "SettingsPage",
                on_execute_command=self.handle_user_command),
        }
        self.pages = {}

        # Mount initial page
        self.current_page_widget = self._page("home")
        self.current_page_widget.grid(row=0, column=0, sticky="nsew")

        # Right Column: System Log Panel & Reusable Drawer
        right_container = ctk.CTkFrame(self, fg_color="transparent")
        right_container.grid(row=0, column=2, sticky="nsew", padx=(0, 14), pady=14)
        right_container.grid_rowconfigure(0, weight=1)
        right_container.grid_columnconfigure(0, weight=1)

        self.system_log_panel = SystemLogPanel(right_container)
        self.system_log_panel.grid(row=0, column=0, sticky="nsew")

        self.detail_drawer = DetailDrawer(right_container, on_close=self.close_drawer)
        # detail_drawer initially hidden

    def _fit_content_width(self, event):
        """Keep the page column at a readable width on a large screen."""
        extra = max(0, event.width - theme.CONTENT_MAX_WIDTH)
        pad = 14 + extra // 2
        if pad == self._content_pad:
            return
        self._content_pad = pad
        self.page_container.grid_configure(padx=pad)

    def _lazy_page(self, module_name: str, class_name: str, **kwargs):
        import importlib
        cls = getattr(importlib.import_module(module_name), class_name)
        return cls(self.page_container, **kwargs)

    def _page(self, page_id: str):
        """The page widget, built on first use and kept afterwards."""
        page = self.pages.get(page_id)
        if page is None:
            page = self.page_factories[page_id]()
            scrolling.tune(page)
            self.pages[page_id] = page
        return page

    def navigate_to(self, page_id: str):
        if page_id not in self.page_factories:
            return

        # A ring names a control on the page that is being left. Switching
        # pages left it floating over the new page, near the sidebar.
        self._hide_guidance()

        # Hide current page
        if self.current_page_widget:
            self.current_page_widget.grid_forget()

        # Mount new page
        self.current_page_widget = self._page(page_id)
        self.current_page_widget.grid(row=0, column=0, sticky="nsew")

        # Update TopBar title
        title_map = {
            "home": "Home",
            "devices": "My Devices",
            "files": "My Files",
            "google": "Google Workspace",
            "web": "Web Assistant",
            "activity": "Activity History",
            "settings": "Settings",
        }
        self.topbar.set_title(title_map.get(page_id, PRODUCT))
        # Navigation also happens from cards and the command palette, so the
        # sidebar has to follow the app rather than only lead it.
        self.sidebar.highlight(page_id)
        store.set_page(page_id)

    def open_drawer(self, drawer_type: str, data: any):
        self.detail_drawer.set_content(drawer_type, data)
        self.system_log_panel.grid_forget()
        self.detail_drawer.grid(row=0, column=0, sticky="nsew")

    def _hide_drawer_widget(self):
        self.detail_drawer.grid_forget()
        self.system_log_panel.grid(row=0, column=0, sticky="nsew")

    def close_drawer(self):
        self._hide_drawer_widget()
        if store.active_drawer is not None:
            store.close_drawer()

    def open_command_palette(self):
        CommandPalette(self, on_execute=self.handle_user_command)

    def open_help_sheet(self):
        """Searchable cheatsheet generated from the tool registry."""
        from gui.widgets.help_sheet import HelpSheet
        HelpSheet(self)

    def open_shortcut_sheet(self):
        """Ctrl+/: read-only list of the global hotkeys."""
        from gui.widgets.shortcut_sheet import ShortcutSheet
        ShortcutSheet(self)

    def open_notifications(self):
        store.refresh_approvals()
        NotificationsModal(self, on_navigate=self.navigate_to)

    def handle_user_command(self, command_text: str, origin: str = "desktop"):
        cmd_clean = command_text.strip()
        if not cmd_clean:
            return

        cmd_lower = cmd_clean.lower()
        store.add_system_log(f"User: \"{cmd_clean}\"", "info")

        # Scripted demo answers are opt-in. By default every command reaches
        # the real controller: a canned "found your file" reply is
        # indistinguishable from a lie when nothing was searched.
        if get_setting("demo_commands_enabled", False):
            if self._handle_demo_command(cmd_clean, cmd_lower):
                return

        # Pass through to the real AssistantController in a background thread
        def _exec():
            try:
                # Typed in the dashboard: confirm through the approval card,
                # not by speaking a question into the microphone.
                self.controller.handle_text_command(cmd_clean, origin=origin)
            except Exception as ex:
                logger.error(f"Error handling command: {ex}")
                self.event_bus.emit(EVENT_ERROR, f"Could not complete '{cmd_clean}'.")

        t = threading.Thread(target=_exec, daemon=True)
        t.start()

    def _handle_demo_command(self, cmd_clean: str, cmd_lower: str) -> bool:
        """The scripted hackathon flow, only when explicitly enabled."""
        if any(w in cmd_lower for w in ["continue my project", "hackwave",
                                        "continue project", "prepare project"]):
            store.run_hackwave_demo()
            return True
        if any(w in cmd_lower for w in ["find my presentation",
                                        "find presentation", "find files"]):
            store.add_system_log("[demo] Searching your computer and Google Drive...",
                                 "working")
            self.after(800, lambda: store.add_system_log(
                "[demo] Found 'Hackwave_Final.pptx' on your computer",
                "completed"))
            self.after(1200, lambda: self.navigate_to("files"))
            return True
        if any(w in cmd_lower for w in ["check my emails", "emails",
                                        "summarize my emails"]):
            store.add_system_log("[demo] Reading unread emails from Google "
                                 "Workspace...", "working")
            self.after(900, lambda: store.add_system_log(
                "[demo] Summarized 2 unread emails from Hackathon team",
                "completed"))
            self.after(1100, lambda: self.navigate_to("google"))
            return True
        if any(w in cmd_lower for w in ["research", "search web", "look up"]):
            store.add_system_log(f"[demo] Starting web research: '{cmd_clean}'",
                                 "working")
            self.after(1000, lambda: store.add_system_log(
                "[demo] Found 4 relevant documentation sources", "completed"))
            self.after(1200, lambda: self.navigate_to("web"))
            return True
        return False

    def toggle_voice_listening(self):
        if self.listening_active:
            self._stop_listening()
        else:
            self._start_listening()

    def _stop_listening(self):
        self.listening_active = False
        stop = getattr(self, "_listen_stop", None)
        if stop is not None:
            stop.set()
        self.sidebar.update_voice_state(False)
        store.add_system_log("Voice listening stopped.", "info")

    def _start_listening(self):
        # Text/Remote mode: a missing microphone never starts a listen that
        # cannot work. Refreshing finds a USB microphone plugged in later.
        try:
            from assistant import audio_input
            blocked = audio_input.listen_blocked_message(refresh=True)
        except Exception:
            blocked = ""
            logger.debug("Microphone probe failed", exc_info=True)
        if blocked:
            self.listening_active = False
            self.sidebar.update_voice_state(False)
            store.add_system_log(blocked, "info")
            return

        # Each run watches its own stop token. The one shared flag used to
        # serve as both status and stop signal, so a Stop -> Start before the
        # old worker left run_once() put the flag back up: the old loop kept
        # going and there were two listeners - and when the old one finally
        # exited, its cleanup quietly stopped the new one.
        stop = threading.Event()
        self.controller._follow_until = 0.0
        self.controller.listen_stop = stop
        self._listen_stop = stop
        self.listening_active = True
        self.sidebar.update_voice_state(True)
        store.add_system_log("Listening for voice commands...", "working")

        def _voice_loop():
            try:
                from assistant.speech import output_pending
                from assistant.config import get_setting
                while not stop.is_set():
                    if get_setting("microphone_muted", False) is True:
                        break
                    if output_pending():
                        stop.wait(0.05)
                        continue
                    if self.controller.run_once() is False:
                        break
            except Exception as ex:
                logger.error(f"Voice loop ended: {ex}")
            finally:
                # Only the run that still owns the status clears it.
                if self._listen_stop is stop:
                    self.controller.listen_stop = None
                    self.listening_active = False
                    ui_queue.post(lambda: self.sidebar.update_voice_state(False))

        self.listener_thread = threading.Thread(target=_voice_loop, daemon=True)
        self.listener_thread.start()

    def _announce_undo(self, description: str) -> None:
        """May arrive on a worker thread, so the toast is shown on Tk's."""
        ui_queue.post(lambda: self._show_undo_toast(description))

    def _show_undo_toast(self, description: str) -> None:
        if getattr(self, "_destroying", False):
            return
        try:
            if self._toast is not None:
                self._toast.close()
            from gui.widgets.toast import UndoToast
            self._toast = UndoToast(self, description, self._run_undo_from_toast)
        except Exception:
            logger.debug("Undo toast could not be shown", exc_info=True)

    def _run_undo_from_toast(self) -> None:
        try:
            from assistant.undo import undo_last
            message = undo_last()
        except Exception as error:
            message = f"I could not undo that: {error}"
        store.add_system_log(message, "completed")
        try:
            page = self.pages.get("activity")
            if page is not None and hasattr(page, "_refresh_undo_button"):
                page._refresh_undo_button()
        except Exception:
            logger.debug("Undo button refresh skipped", exc_info=True)

    def _ensure_approval_state(self) -> None:
        if not hasattr(self, "_pending_confirms"):
            self._pending_confirms = set()
        if not hasattr(self, "_approval_queue"):
            self._approval_queue = []
        if not hasattr(self, "_last_dropped_events"):
            bus = getattr(self, "event_bus", None)
            self._last_dropped_events = getattr(bus, "dropped_events", 0)

    def _sync_attention_badge(self, label: str = "Needs approval") -> None:
        VaveDashboardApp._ensure_approval_state(self)
        active = bool(self._pending_confirms or store.pending_approval)
        if hasattr(self, "presence") and self.presence is not None:
            self.presence.set_attention(active, label if active else "")
        self._refresh_waiting_badge()

    def _clear_confirm_attention(self, req_id: str = "") -> None:
        VaveDashboardApp._ensure_approval_state(self)
        if req_id:
            self._pending_confirms.discard(req_id)
            self._approval_queue = [
                item for item in self._approval_queue
                if str((item or {}).get("req_id", "") or "") != req_id
            ]
        current = getattr(self, "_approval_modal", None)
        if current is not None:
            current_rid = str((getattr(current, "approval_data", None) or {}).get("req_id", "") or "")
            if (req_id and current_rid == req_id) or not VaveDashboardApp._is_approval_modal_open(self):
                self._approval_modal = None
        self._sync_attention_badge()
        self._show_next_approval_modal()

    def _dismiss_pending_confirm(self, req_id: str = "") -> None:
        """Remove a resolved confirmation from UI tracking, queue, and open modal."""
        VaveDashboardApp._ensure_approval_state(self)
        if req_id:
            self._pending_confirms.discard(req_id)
            self._approval_queue = [
                item for item in self._approval_queue
                if str((item or {}).get("req_id", "") or "") != req_id
            ]
        current = getattr(self, "_approval_modal", None)
        if current is not None:
            current_rid = str((getattr(current, "approval_data", None) or {}).get("req_id", "") or "")
            if req_id and current_rid == req_id:
                try:
                    if current.winfo_exists():
                        if hasattr(current, "dismiss_remote"):
                            current.dismiss_remote()
                        else:
                            current.destroy()
                except Exception:
                    logger.debug("Approval window already closed", exc_info=True)
                self._approval_modal = None
        self._sync_attention_badge()
        self._show_next_approval_modal()

    def _reconcile_pending_confirms(self) -> None:
        """Synchronize local UI approval state against ConfirmationBroker on drops/ticks."""
        VaveDashboardApp._ensure_approval_state(self)
        try:
            from assistant import confirm
            live_ids = set(confirm.list_pending())
        except Exception:
            return
        stale_ids = {rid for rid in list(self._pending_confirms) if rid not in live_ids}
        current = getattr(self, "_approval_modal", None)
        if current is not None and VaveDashboardApp._is_approval_modal_open(self):
            open_rid = str((getattr(current, "approval_data", None) or {}).get("req_id", "") or "")
            if open_rid and open_rid not in live_ids:
                stale_ids.add(open_rid)
        for item in list(self._approval_queue):
            q_rid = str((item or {}).get("req_id", "") or "")
            if q_rid and q_rid not in live_ids:
                stale_ids.add(q_rid)
        for rid in sorted(stale_ids):
            self._dismiss_pending_confirm(rid)

    def _on_store_event(self, event: str, data: any):
        if event == "drawer_opened":
            self.open_drawer(data.get("type", "generic"), data.get("data", {}))
        elif event == "drawer_closed":
            self._hide_drawer_widget()
        elif event == "approval_requested":
            self._sync_attention_badge()
            self._show_approval_modal(data)
        elif event == "approval_resolved":
            self._sync_attention_badge()
        elif event == "focus_changed":
            self._sync_focus_orb()

    def _poll_events(self):
        """Poll the event bus from the main UI thread."""
        if getattr(self, "_destroying", False):
            return
        # Work handed back by background threads. Tk is not thread-safe, so
        # they queue callbacks rather than touching widgets themselves.
        ui_queue.drain()

        self._badge_ticks += 1
        if self._badge_ticks % 30 == 0:
            self._refresh_waiting_badge()
            self._sync_focus_orb()

        try:
            while not self.event_bus.empty():
                evt = self.event_bus.get_nowait()
                if not evt:
                    break

                if evt.event_type == EVENT_STATE_CHANGED:
                    state_name = evt.payload.get("state", "idle")
                    self.presence.set_state(state_name)
                    if state_name in ("idle", "stopped", "error"):
                        self.presence.set_audio_level(0.0)
                        self.presence.set_activity_detail("")

                elif evt.event_type == EVENT_AUDIO_LEVEL:
                    self.presence.set_audio_level(evt.payload.get("level", 0.0))

                elif evt.event_type == EVENT_TOOL_CALL:
                    self.presence.set_activity_detail(evt.payload.get("tool", ""))

                elif evt.event_type == EVENT_RECOGNIZED_TEXT:
                    text = evt.payload.get("text", "")
                    if text:
                        store.add_system_log(f"Heard: \"{text}\"", "info")
                        self.presence.set_message(f"You: {text}")

                elif evt.event_type == EVENT_ASSISTANT_RESPONSE:
                    resp = evt.payload.get("text", "")
                    if resp:
                        store.add_system_log(resp, "completed")
                        self.presence.set_message(resp)

                elif evt.event_type == EVENT_GUIDANCE_STEP:
                    text = evt.payload.get("say") or evt.message
                    number = evt.payload.get("number", 0)
                    total = evt.payload.get("total", 0)
                    if text:
                        prefix = f"Guide {number}/{total}" if total else "Guide"
                        store.add_system_log(f"{prefix}: {text}", "working")
                        self.presence.set_message(text)
                    self._show_guidance_target(
                        evt.payload.get("target", ""), text or "")

                elif evt.event_type == EVENT_GUIDANCE_END:
                    self._hide_guidance()
                    if evt.message:
                        store.add_system_log(evt.message, "completed")
                        self.presence.set_message(evt.message)

                elif evt.event_type == EVENT_STATUS and evt.payload.get("progress"):
                    # A step that is starting now. The orb says what is
                    # happening while it runs, so one slow step never looks
                    # like a stuck assistant.
                    self.presence.set_message(evt.message, 8)

                elif evt.event_type == EVENT_STATUS and evt.payload.get("task_control"):
                    store.add_system_log(evt.message, "info")
                    self.presence.set_message(evt.message)

                elif evt.event_type == EVENT_SCREEN_POINT and not self._closed_to_tray:
                    self._screen_pointer.request(evt.payload.get("target", ""))

                elif evt.event_type == EVENT_ERROR:
                    err = evt.payload.get("error", "An unexpected error occurred.")
                    store.add_system_log(f"Notice: {err}", "waiting")
                    self.presence.set_state("error")
                    self.presence.set_message(str(err))

                elif evt.event_type == EVENT_CONFIRM_REQUEST:
                    msg = evt.message or evt.payload.get("message", "")
                    req_id = evt.payload.get("req_id", "")
                    origin = evt.payload.get("origin", "system")
                    if req_id:
                        self._pending_confirms.add(req_id)
                    self._sync_attention_badge(msg or "Needs approval")
                    store.add_system_log(f"Approval required [{origin}]: {msg}", "waiting")
                    self._show_approval_modal({
                        "title": f"Action Approval ({origin})",
                        "description": msg,
                        "req_id": req_id,
                        "origin": origin,
                        "on_resolve": lambda _ok, rid=req_id: self._clear_confirm_attention(rid),
                        "on_stop_task": self.controller.stop_current_task if origin == "desktop" else None,
                    })

                elif evt.event_type in (EVENT_CONFIRM_RESOLVED, EVENT_CONFIRM_EXPIRED):
                    self._dismiss_pending_confirm(evt.payload.get("req_id", ""))

            dropped = getattr(self.event_bus, "dropped_events", 0)
            last_dropped = getattr(self, "_last_dropped_events", 0)
            if dropped != last_dropped:
                self._last_dropped_events = dropped
                self._reconcile_pending_confirms()
            elif self._badge_ticks % 30 == 0:
                self._reconcile_pending_confirms()

        except Exception as e:
            logger.debug(f"Event polling note: {e}")

        finally:
            # Reschedule from a finally block: one failing event must never
            # stop the loop and freeze the whole UI.
            try:
                if not getattr(self, "_destroying", False):
                    self._poll_job = self.after(100, self._poll_events)
            except Exception:
                # The window was destroyed mid-event. There is no main loop
                # left to schedule onto, and an unhandled TclError here used
                # to surface as a crash dialog over a closing app.
                logger.debug("Event poll stopped with the window",
                             exc_info=True)

    def _is_approval_modal_open(self) -> bool:
        current = getattr(self, "_approval_modal", None)
        if current is None:
            return False
        try:
            if current.winfo_exists():
                return True
        except Exception:
            logger.debug("Approval window already closed", exc_info=True)
        self._approval_modal = None
        return False

    def _show_next_approval_modal(self) -> None:
        VaveDashboardApp._ensure_approval_state(self)
        if VaveDashboardApp._is_approval_modal_open(self):
            return
        while self._approval_queue:
            nxt = self._approval_queue.pop(0)
            rid = str((nxt or {}).get("req_id", "") or "")
            if rid and rid not in self._pending_confirms:
                continue
            self._approval_modal = ApprovalModal(self, nxt)
            return

    def _show_approval_modal(self, data):
        """Show one approval window at a time, queuing distinct concurrent asks.

        The same request can arrive again from the event bus or the health
        sweep. Repeats for an already displayed or queued req_id are ignored,
        while distinct concurrent confirmations wait in FIFO order instead of
        being dropped.
        """
        VaveDashboardApp._ensure_approval_state(self)
        req_id = str((data or {}).get("req_id", "") or "")
        if VaveDashboardApp._is_approval_modal_open(self):
            current_rid = str((getattr(self._approval_modal, "approval_data", None) or {}).get("req_id", "") or "")
            if req_id and current_rid == req_id:
                return
            if req_id and any(str((item or {}).get("req_id", "") or "") == req_id for item in self._approval_queue):
                return
            self._approval_queue.append(dict(data or {}))
            return
        self._approval_modal = ApprovalModal(self, data)

    def _refresh_waiting_badge(self):
        """Keep the sidebar count in step with the Settings card's count."""
        try:
            from gui.pages.settings_page import actions_waiting
            local_waiting = len(self._pending_confirms) + (1 if store.pending_approval else 0)
            count = actions_waiting(local_waiting)
        except Exception:
            count = 0
        if hasattr(self, "sidebar") and self.sidebar is not None:
            self.sidebar.update_waiting_badge(count)

    def _open_crash_dialog(self, report_text: str):
        """Calm, copyable crash dialog. Must never itself raise."""
        try:
            import customtkinter as ctk
            dialog = ctk.CTkToplevel(self)
            dialog.title("Something went wrong")
            dialog.geometry("560x360")
            dialog.transient(self)
            dialog.grab_set()
            dialog.configure(fg_color=theme.CARD_BG)

            header = ctk.CTkFrame(dialog, fg_color="transparent")
            header.pack(fill="x", padx=20, pady=(16, 4))
            ctk.CTkLabel(header, text=f"{PRODUCT} hit an unexpected error",
                         font=ctk.CTkFont(size=16, weight="bold")).pack()
            ctk.CTkLabel(
                header,
                text=("The window stayed open and the assistant is still "
                      "running. Details were written to logs/vave.log."),
                wraplength=500,
                justify="center",
            ).pack(pady=(4, 0))

            box = ctk.CTkTextbox(dialog, fg_color=theme.MAIN_BG,
                                 font=ctk.CTkFont(family="Consolas", size=11))
            box.pack(fill="both", expand=True, padx=20, pady=10)
            box.insert("1.0", report_text)
            box.configure(state="disabled")

            buttons = ctk.CTkFrame(dialog, fg_color="transparent")
            buttons.pack(fill="x", padx=20, pady=(0, 14))
            ctk.CTkButton(buttons, text="Copy details", width=130,
                          command=lambda: self._copy_crash(report_text)
                          ).pack(side="left", padx=(0, 8))
            ctk.CTkButton(buttons, text="Close", width=100,
                          fg_color=theme.CARD_BG,
                          command=dialog.destroy).pack(side="right")
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)

    def _copy_crash(self, report_text: str):
        try:
            self.clipboard_clear()
            self.clipboard_append(report_text)
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)

    def _dismiss_desktop_overlays(self):
        a11y._hide_tooltip()
        self._screen_pointer.cancel()
        self._hide_guidance()
        if self._selector is not None:
            self._selector.cancel()
        self.presence.hide()

    def _on_close(self):
        if self.tray and get_setting("close_to_tray", True):
            self._closed_to_tray = True
            self._restore_presence = self.presence.visible
            if self.listening_active:
                self.toggle_voice_listening()
            self._dismiss_desktop_overlays()
            self.withdraw()
            store.add_system_log(
                f"{PRODUCT} is still running. Use the tray icon to bring it back.",
                "info")
            return
        self._quit()
