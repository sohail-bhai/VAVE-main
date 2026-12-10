import importlib.util
import unittest

HAS_TKINTER = importlib.util.find_spec("tkinter") is not None

if HAS_TKINTER:
    from unittest import mock
    from gui.store import AppStore
    from gui.app import VaveDashboardApp


def _next_event(bus, timeout=3.0, event_type=None):
    """Wait for the bus instead of racing the thread that emits to it.

    `get_nowait()` right after starting a worker was a timing test: the
    confirmation thread does a little I/O before it emits, so a busy machine
    could read an empty queue and fail for the wrong reason.
    """
    import time

    deadline = time.time() + timeout
    while time.time() < deadline:
        event = bus.get_nowait()
        if event is not None and (event_type is None or event.event_type == event_type):
            return event
        if event is None:
            time.sleep(0.01)
    return None


@unittest.skipUnless(HAS_TKINTER, "tkinter is not installed on this machine")
class TestVaveGUI(unittest.TestCase):
    def test_store_operations(self):
        store = AppStore()
        self.assertEqual(store.current_page, "home")
        
        # Test navigation
        store.set_page("devices")
        self.assertEqual(store.current_page, "devices")
        
        # Test logs
        initial_count = len(store.system_logs)
        store.add_system_log("Test log entry", "working")
        self.assertEqual(len(store.system_logs), initial_count + 1)
        self.assertEqual(store.system_logs[-1]["text"], "Test log entry")
        
        # Test memory. The store starts empty now: memories come from the
        # real vector store, so seed one here and check it can be forgotten.
        store.memories.append({"id": "mem-test", "fact": "Test fact",
                               "source": "Test"})
        initial_mem_count = len(store.memories)
        store.forget_memory("mem-test")
        self.assertEqual(len(store.memories), initial_mem_count - 1)
        
        # Test drawer
        store.open_drawer("device", {"name": "Test Device"})
        self.assertIsNotNone(store.active_drawer)
        self.assertEqual(store.active_drawer["type"], "device")
        store.close_drawer()
        self.assertIsNone(store.active_drawer)

        # Test device refresh
        store.refresh_devices()
        self.assertGreaterEqual(len(store.devices), 1)

    def test_app_lifecycle_and_page_switching(self):
        # Instantiate full CustomTkinter dashboard
        app = VaveDashboardApp(reveal=False)
        
        # Verify initial layout and widgets
        self.assertIsNotNone(app.sidebar)
        self.assertIsNotNone(app.topbar)
        self.assertIsNotNone(app.system_log_panel)
        self.assertIsNotNone(app.detail_drawer)
        
        # Cycle through all pages to ensure no errors in rendering
        for page_name in ["home", "devices", "files", "google", "web", "activity", "settings"]:
            app.navigate_to(page_name)
            self.assertEqual(app.current_page_widget, app.pages[page_name])
            app.update_idletasks()
            
        # Test drawer open/close
        app.open_drawer("device", {"name": "My Computer", "status": "Online", "capabilities": ["Access files"]})
        app.update_idletasks()
        app.close_drawer()
        app.update_idletasks()
        
        # Clean up window
        app.destroy()

    def test_dashboard_kicks_off_resume_in_background(self):
        import time
        from unittest import mock

        with mock.patch("assistant.bootstrap.resume_interrupted_tasks",
                        return_value=1) as mock_resume:
            app = VaveDashboardApp(reveal=False)
            try:
                deadline = time.monotonic() + 10
                while mock_resume.call_count == 0 \
                        and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertTrue(mock_resume.called,
                                "dashboard never kicked off task resume")
            finally:
                app.destroy()

    def test_approval_resolution_and_events(self):
        import threading
        from assistant import confirm
        from assistant import events

        bus = events.EventBus()
        confirm.configure(bus)

        resolved_values = []
        def _ask():
            res = confirm.ask("Delete database file?", origin="gui")
            resolved_values.append(res)

        t = threading.Thread(target=_ask)
        t.start()

        # Check bus received EVENT_CONFIRM_REQUEST
        evt = _next_event(bus, event_type=events.EVENT_CONFIRM_REQUEST)
        self.assertIsNotNone(evt)
        self.assertEqual(events.EVENT_CONFIRM_REQUEST, evt.event_type)
        req_id = evt.payload["req_id"]
        self.assertEqual("Delete database file?", evt.message)

        # Resolve via confirm.resolve
        confirm.resolve(req_id, True)
        t.join(timeout=2)
        self.assertEqual([True], resolved_values)

    def test_approval_modal_buttons(self):
        import threading
        from assistant import confirm
        from assistant import events
        from gui.widgets.approval_modal import ApprovalModal

        app = VaveDashboardApp(reveal=False)
        try:
            bus = events.EventBus()
            confirm.configure(bus)

            # Test Approve
            resolved = []
            def _ask_true():
                resolved.append(confirm.ask("Approve task step?", origin="gui"))

            t1 = threading.Thread(target=_ask_true)
            t1.start()
            evt = _next_event(bus, event_type=events.EVENT_CONFIRM_REQUEST)
            req_id = evt.payload["req_id"]

            modal = ApprovalModal(app, {
                "title": "Action Approval",
                "description": "Approve task step?",
                "req_id": req_id
            })
            modal._approve()
            t1.join(timeout=2)
            self.assertEqual([True], resolved)

            # Test Reject
            rejected = []
            def _ask_false():
                rejected.append(confirm.ask("Run dangerous script?", origin="gui"))

            t2 = threading.Thread(target=_ask_false)
            t2.start()
            evt2 = _next_event(bus, event_type=events.EVENT_CONFIRM_REQUEST)
            req_id2 = evt2.payload["req_id"]

            modal2 = ApprovalModal(app, {
                "title": "Action Approval",
                "description": "Run dangerous script?",
                "req_id": req_id2
            })
            modal2._reject()
            t2.join(timeout=2)
            self.assertEqual([False], rejected)

        finally:
            app.destroy()

    def test_live_orb_event_routing_and_clean_destroy(self):
        from assistant import events, speech

        app = VaveDashboardApp(reveal=False)
        try:
            self.assertIsNotNone(app.presence.window)
            self.assertEqual(speech.interrupt_speech, app.presence.on_interrupt)

            app.event_bus.emit(events.EVENT_STATE_CHANGED, "Thinking", state="processing")
            app.event_bus.emit(events.EVENT_TOOL_CALL, "Opening", tool="open_url")
            app.event_bus.emit(
                events.EVENT_CONFIRM_REQUEST,
                "Allow network call?",
                req_id="req-live-1",
                origin="desktop",
            )
            app._poll_events()
            self.assertEqual("processing", app.presence._state)
            self.assertEqual("browser", app.presence._activity_category)
            self.assertTrue(app.presence._attention_active)

            app.event_bus.emit(
                events.EVENT_CONFIRM_RESOLVED,
                "Approved",
                req_id="req-live-1",
                approved=True,
            )
            app.event_bus.emit(events.EVENT_STATE_CHANGED, "Idle", state="idle")
            app._poll_events()
            self.assertFalse(app.presence._attention_active)
            self.assertEqual("idle", app.presence._state)
        finally:
            app.destroy()
        self.assertTrue(app._destroying)
        self.assertIsNone(app.presence.window)

    def test_close_drawer_does_not_recurse_and_destroy_unsubscribes(self):
        from gui.store import store

        app = VaveDashboardApp(reveal=False)
        try:
            self.assertIn(app._on_store_event, store._listeners)
            with mock.patch.object(app, "close_drawer", wraps=app.close_drawer) as spy_close:
                store.open_drawer("device", {"name": "Desk"})
                store.close_drawer()
                self.assertEqual(0, spy_close.call_count)
                self.assertIsNone(store.active_drawer)

                store.open_drawer("device", {"name": "Desk 2"})
                app.close_drawer()
                self.assertEqual(1, spy_close.call_count)
                self.assertIsNone(store.active_drawer)
        finally:
            app.destroy()
        self.assertNotIn(app._on_store_event, store._listeners)

    def test_settings_focus_toggle_immediately_syncs_orb_via_store(self):
        import os
        import tempfile
        from assistant import focus_mode
        from gui.store import store

        app = VaveDashboardApp(reveal=False)
        try:
            self.assertEqual(3, len(app.presence._pill_buttons))
            app.navigate_to("settings")
            settings_page = app.pages["settings"]
            with tempfile.TemporaryDirectory() as tmp:
                with mock.patch.dict(os.environ, {"VAVE_DATA_DIR": tmp}), \
                     mock.patch.object(settings_page, "_render_content"):
                    self.assertFalse(app.presence._focus_active)
                    settings_page._toggle_focus_mode()
                    self.assertTrue(focus_mode.is_focus_active())
                    self.assertTrue(app.presence._focus_active)

                    settings_page._toggle_focus_mode()
                    self.assertFalse(focus_mode.is_focus_active())
                    self.assertFalse(app.presence._focus_active)
        finally:
            app.destroy()
        self.assertNotIn(app._on_store_event, store._listeners)

    def test_refresh_waiting_badge_counts_pending_confirms(self):
        from assistant import events

        app = VaveDashboardApp(reveal=False)
        try:
            with mock.patch.object(app.sidebar, "update_waiting_badge") as badge_spy, \
                 mock.patch("gui.pages.settings_page.headless_waiting", return_value=[]):
                app.event_bus.emit(
                    events.EVENT_CONFIRM_REQUEST,
                    "Allow action?",
                    req_id="req-badge-1",
                    origin="desktop",
                )
                app._poll_events()
                self.assertGreaterEqual(badge_spy.call_args_list[-1].args[0], 1)

                app.event_bus.emit(
                    events.EVENT_CONFIRM_RESOLVED,
                    "Approved",
                    req_id="req-badge-1",
                    approved=True,
                )
                app._poll_events()
                self.assertEqual(0, badge_spy.call_args_list[-1].args[0])
        finally:
            app.destroy()


if __name__ == "__main__":
    unittest.main()
