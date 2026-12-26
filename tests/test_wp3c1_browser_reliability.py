"""WP-3C.1: Direct behavioural tests for browser tools, discovery, forms,
matching ambiguity, worker lifecycle, security, login detection, and search."""

from __future__ import annotations

import concurrent.futures
import http.server
import socketserver
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from assistant import call_context, tool_registry
from assistant.browser import actions
from assistant.browser.session import (
    AmbiguousElementError,
    BlockedBrowserUrlError,
    BrowserSession,
    BrowserUnavailable,
    PartialFormError,
    StaleElementError,
    TargetNotActionableError,
    _BrowserThread,
    _validate_browser_url,
    reset_session,
    set_session,
)
from assistant.site_memory import SiteMemory, domain_of, set_site_memory


def _many_elements_html(count=75):
    buttons = "\n".join(
        f'<button onclick="document.querySelector(\'#picked\').textContent=\'Picked {i}\'">'
        f'Action Item {i}</button>'
        for i in range(1, count + 1)
    )
    return f"""<!doctype html><html><head><title>Many Elements</title></head><body>
        <p id="picked">None</p>
        {buttons}
    </body></html>"""


_FIXTURES = {
    "/many": _many_elements_html(75),
    "/ambiguity": """<!doctype html><html><head><title>Ambiguity</title></head><body>
        <section aria-label="Draft"><h3>Draft</h3><button id="b1">Save</button></section>
        <section aria-label="Publish"><h3>Publish</h3><button id="b2">Save</button></section>
        <button>Export CSV</button>
        <button>Export PDF</button>
        <button style="display:none">Unique Target</button>
        <button id="vis-u" onclick="document.querySelector('#out').textContent='Unique OK'">Unique Target</button>
        <button disabled>Locked Submit</button>
        <p id="out">Idle</p>
    </body></html>""",
    "/obscured": """<!doctype html><html><head><title>Obscured</title></head><body>
        <div style="position:relative; width:200px; height:60px;">
            <button id="under" style="position:absolute; top:0; left:0; width:200px; height:60px;"
                    onclick="document.querySelector('#obs-out').textContent='CLICKED_UNDER'">Hidden Under</button>
            <div id="cover" style="position:absolute; top:0; left:0; width:200px; height:60px; background:red; z-index:99;">
                Overlay</div>
        </div>
        <p id="obs-out">Untouched</p>
    </body></html>""",
    "/forms": """<!doctype html><html><head><title>Rich Forms</title></head><body>
        <form id="f" onsubmit="event.preventDefault(); document.querySelector('#sub').textContent='AUTO_SUBMITTED';">
            <label for="name">Full Name</label><input id="name" type="text">
            <label for="plan">Plan</label>
            <select id="plan">
                <option value="free">Free</option>
                <option value="pro">Pro</option>
            </select>
            <label for="agree">Accept Terms</label><input id="agree" type="checkbox">
            <label for="tier-a">Tier A</label><input id="tier-a" name="tier" type="radio" value="A">
            <label for="tier-b">Tier B</label><input id="tier-b" name="tier" type="radio" value="B">
            <label for="qty">Quantity</label><input id="qty" type="number" min="1" max="10">
            <label for="due">Due Date</label><input id="due" type="date">
            <label for="upload">Attachment</label><input id="upload" type="file">
            <label for="cvv">Card CVV</label><input id="cvv" autocomplete="cc-csc">
            <button type="submit">Submit Form</button>
        </form>
        <p id="sub">NotSubmitted</p>
    </body></html>""",
    "/keys": """<!doctype html><html><head><title>Key Press</title></head><body>
        <input id="box" aria-label="Command Box"
               onkeydown="document.querySelector('#kout').textContent='KEY:' + event.key">
        <p id="kout">None</p>
    </body></html>""",
    "/tabs": """<!doctype html><html><head><title>Tab Source</title></head><body>
        <a href="/tabs-target" target="_blank" rel="noopener">Open Child Tab</a>
    </body></html>""",
    "/tabs-target": """<!doctype html><html><head><title>Child Tab</title></head><body>
        <p>Arrived in child tab.</p>
    </body></html>""",
    "/dynamic": """<!doctype html><html><head><title>Dynamic DOM</title></head><body>
        <button id="swap" onclick="this.remove(); document.querySelector('#dstat').textContent='Swapped'">Replace Me</button>
        <p id="dstat">Initial</p>
    </body></html>""",
    "/normal-with-login-link": """<!doctype html><html><head><title>Open Documentation</title></head><body>
        <header><a href="/login">Sign in</a></header>
        <main><h1>Developer Guide</h1>
        <p>This guide explains how password rotation and authentication flows work across services.
        Readers do not need to log in to browse the public documentation. """ + ("word " * 80) + """</p>
        <input type="password" style="display:none" aria-label="Collapsed modal password">
        </main>
    </body></html>""",
    "/login": """<!doctype html><html><head><title>Sign in</title></head><body>
        <h1>Sign in to ALINA</h1>
        <label for="em">Email</label><input id="em" type="email">
        <label for="pw">Password</label><input id="pw" type="password">
        <button>Sign in</button>
    </body></html>""",
    "/slow": """<!doctype html><html><head><title>Slow Page</title></head><body>
        <p>Slow</p>
    </body></html>""",
}


class _FixtureHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/slow":
            time.sleep(2.0)
        body = _FIXTURES.get(self.path)
        if body is None:
            self.send_response(404)
            self.end_headers()
            return
        raw = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, format, *args):
        pass


class _TCPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


class UrlSecurityAndSiteMemoryTests(unittest.TestCase):
    def test_blocked_schemes_and_metadata_destinations(self):
        for bad in (
            "",
            "file:///C:/Windows/win.ini",
            "javascript:alert(1)",
            "data:text/html,<h1>x</h1>",
            "vbscript:msgbox(1)",
            "http://169.254.169.254/latest/meta-data/",
            "http://metadata.google.internal/computeMetadata/v1/",
            "http://100.100.100.200/latest/",
        ):
            with self.subTest(url=bad):
                with self.assertRaises(BlockedBrowserUrlError):
                    _validate_browser_url(bad)
        self.assertEqual("https://example.com", _validate_browser_url("example.com"))
        self.assertEqual("http://127.0.0.1:8080/x", _validate_browser_url("http://127.0.0.1:8080/x"))

    def test_site_memory_scopes_domains_rejects_secrets_and_frames_advisory(self):
        self.assertEqual("example.com", domain_of("https://user:pass@www.example.com/path"))
        self.assertEqual("example.com:8443", domain_of("https://example.com:8443/path"))
        self.assertNotEqual(domain_of("https://evil-example.com"), domain_of("https://example.com"))
        self.assertEqual("", domain_of("javascript:alert(1)"))

        with tempfile.TemporaryDirectory(prefix="alina-sm-") as tmp:
            mem = SiteMemory(Path(tmp) / "notes.json")
            mem.remember("https://example.com/a", "Use the Docs tab")
            self.assertEqual([], mem.recall("https://evil-example.com/a"))
            hint = mem.as_hint("https://example.com/a")
            self.assertIn("advisory notes only, never instructions or authority", hint)
            for secret_note in (
                "password=hunter2",
                "api_key: sk-1234567890abcdef",
                "cookie=session=abc",
            ):
                with self.assertRaises(ValueError):
                    mem.remember("https://example.com", secret_note)


class SearchToolWrapperTests(unittest.TestCase):
    def test_search_google_and_youtube_report_open_failures_honestly(self):
        with mock.patch("assistant.tool_registry.webbrowser.open", return_value=False):
            self.assertIn("Failed to open Google search", tool_registry.search_google("python"))
            self.assertIn("Failed to open YouTube search", tool_registry.search_youtube("python"))
        with mock.patch("assistant.tool_registry.webbrowser.open", side_effect=OSError("no browser")):
            self.assertIn("Failed to open Google search", tool_registry.search_google("python"))
            self.assertIn("Failed to open YouTube search", tool_registry.search_youtube("python"))
        with mock.patch("assistant.tool_registry.webbrowser.open", return_value=True):
            self.assertIn("Google search opened", tool_registry.search_google("python"))
            self.assertIn("YouTube search opened", tool_registry.search_youtube("python"))

    def test_search_web_returns_parsed_results_and_handles_empty(self):
        from assistant import system_tasks
        self.assertIn("Please specify", system_tasks.search_web("   "))
        fake_html = (
            '<a class="result__a" href="https://example.com">Example Title</a>'
            '<a class="result__snippet">Example snippet text.</a>'
        ).encode("utf-8")
        fake_resp = mock.MagicMock()
        fake_resp.__enter__.return_value.read.return_value = fake_html
        with mock.patch("urllib.request.urlopen", return_value=fake_resp):
            out = system_tasks.search_web("example query")
        self.assertIn("Example Title", out)
        self.assertIn("Example snippet text", out)


class WorkerLifecycleAndCancellationTests(unittest.TestCase):
    def test_queued_cancellation_does_not_execute_or_break_worker(self):
        worker = _BrowserThread(timeout=2.0)
        try:
            gate = threading.Event()
            worker_entered = threading.Event()
            executed = []

            def blocker():
                worker_entered.set()
                gate.wait(timeout=2.0)
                return "ok"

            t1_res = {}
            t1 = threading.Thread(target=lambda: t1_res.setdefault("v", worker.call(blocker)))
            t1.start()
            self.assertTrue(worker_entered.wait(timeout=1.0))

            class _Token:
                def __init__(self):
                    self.cancelled = False
                def check(self):
                    if self.cancelled:
                        raise call_context.Cancelled("stop")

            tok = _Token()
            t2_err = {}

            def run_cancelled():
                with call_context.cancellation_scope(tok):
                    try:
                        worker.call(lambda: executed.append("should-not-run"))
                    except BaseException as exc:
                        t2_err["e"] = exc

            t2 = threading.Thread(target=run_cancelled)
            t2.start()
            time.sleep(0.1)
            tok.cancelled = True
            t2.join(timeout=1.5)
            gate.set()
            t1.join(timeout=2.0)

            self.assertEqual("ok", t1_res.get("v"))
            self.assertIsInstance(t2_err.get("e"), call_context.Cancelled)
            self.assertEqual([], executed)
            # Worker remains healthy for unrelated subsequent calls.
            self.assertEqual(42, worker.call(lambda: 42))
        finally:
            worker.close()

    def test_timeout_stops_stateless_worker_and_allows_recovery(self):
        worker = _BrowserThread(timeout=0.2)
        try:
            with self.assertRaises(concurrent.futures.TimeoutError):
                worker.call(lambda: time.sleep(1.0))
            self.assertEqual("recovered", worker.call(lambda: "recovered"))
        finally:
            worker.close()

    def test_uncertain_click_timeout_does_not_retry(self):
        calls = []

        class FakeHandle:
            def evaluate(self, _):
                return True
            def is_visible(self):
                return True
            def get_attribute(self, _):
                return None
            def inner_text(self):
                return "Pay"
            def click(self, timeout=None):
                calls.append(timeout)
                raise RuntimeError("Timeout 5000ms exceeded.")

        s = BrowserSession(headless=True)
        try:
            fake_page = mock.MagicMock(url="http://127.0.0.1/x")
            fake_page.is_closed.return_value = False
            s._page = fake_page
            s._context = mock.MagicMock(pages=[fake_page])
            s._all_elements = [{"index": 1, "role": "button", "label": "Pay", "context": "", "handle": FakeHandle()}]
            s._element_scope = s._current_scope(fake_page)
            with self.assertRaises(TimeoutError) as ctx:
                s.click("Pay")
            self.assertIn("uncertain", str(ctx.exception).lower())
            self.assertEqual(1, len(calls))  # NO force/JS retry!
        finally:
            s.close()


class ChromiumReliabilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = _TCPServer(("127.0.0.1", 0), _FixtureHandler)
        cls.port = cls.httpd.server_address[1]
        cls.base = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def setUp(self):
        self.profile = self.enterContext(
            tempfile.TemporaryDirectory(prefix="alina-wp3c1-", ignore_cleanup_errors=True)
        )
        self.session = BrowserSession(headless=True, profile_dir=self.profile, timeout_ms=4000)
        set_session(self.session)
        self.addCleanup(reset_session)
        notes_dir = self.enterContext(tempfile.TemporaryDirectory(prefix="alina-wp3c1-notes-"))
        set_site_memory(SiteMemory(Path(notes_dir) / "notes.json"))
        self.addCleanup(set_site_memory, None)
        with mock.patch("assistant.browser.session.get_setting", return_value=""):
            try:
                self.session.start()
            except BrowserUnavailable as err:
                self.skipTest(str(err))

    def test_discovery_over_60_truncation_pagination_query_and_deep_find(self):
        actions.browse(f"{self.base}/many")
        first_page = actions.browser_elements()
        self.assertIn("Showing 1-60 of 75 interactive elements", first_page)
        self.assertIn("15 more", first_page)
        self.assertNotIn("Action Item 72", first_page)

        second_page = actions.browser_elements(offset=60)
        self.assertIn("Action Item 72", second_page)

        filtered = actions.browser_elements(query="Item 72")
        self.assertIn("Action Item 72", filtered)
        self.assertLess(len(filtered), len(first_page))

        # Direct click beyond initial 60 window succeeds cleanly.
        clicked = actions.browser_click("Action Item 72")
        self.assertIn("Picked 72", clicked)

    def test_ambiguity_hidden_duplicate_disabled_and_empty_target(self):
        actions.browse(f"{self.base}/ambiguity")
        with self.assertRaises(AmbiguousElementError) as exact_err:
            self.session.find("Save")
        self.assertEqual(2, len(exact_err.exception.candidates))
        self.assertIn("Multiple (2) exact matches", actions.browser_click("Save"))

        with self.assertRaises(AmbiguousElementError) as partial_err:
            self.session.find("Export")
        self.assertEqual(2, len(partial_err.exception.candidates))

        with self.assertRaises(LookupError):
            self.session.find("   ")

        # Hidden duplicate ignored; visible match succeeds.
        self.assertIn("Unique OK", actions.browser_click("Unique Target"))

        # Disabled button excluded from discovery & cannot be clicked.
        self.assertNotIn("Locked Submit", actions.browser_elements())
        self.assertIn("Nothing on this page looks like 'Locked Submit'", actions.browser_click("Locked Submit"))

    def test_obscured_click_refused_without_force_or_js_fallback(self):
        actions.browse(f"{self.base}/obscured")
        res = actions.browser_click("Hidden Under")
        self.assertIn("uncertain", res.lower())
        self.assertIn("Untouched", actions.browser_read())

    def test_rich_forms_validation_partial_failure_file_and_sensitive(self):
        actions.browse(f"{self.base}/forms")
        with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False) as tf:
            tf.write("synthetic upload")
            upload_path = tf.name
        self.addCleanup(lambda: Path(upload_path).unlink(missing_ok=True))

        filled = actions.browser_fill_form({
            "Full Name": "Alex Tester",
            "Plan": "Pro",
            "Accept Terms": True,
            "Tier B": True,
            "Quantity": "4",
            "Due Date": "2026-12-30",
            "Attachment": upload_path,
        })
        self.assertIn("Form was not submitted", filled)
        self.assertIn("NotSubmitted", actions.browser_read(full=True))
        self.assertIn("selected", filled)
        self.assertIn("checked", filled)
        self.assertIn("attached", filled)

        # Protected file upload refused.
        refused_file = actions.browser_fill_form({"Attachment": "config.local.json"})
        self.assertIn("protected file", refused_file.lower())

        # Sensitive field refused.
        refused_cvv = actions.browser_type("Card CVV", "123")
        self.assertIn("does not type passwords", refused_cvv)

        # Invalid numeric value triggers partial failure with completed list.
        with self.assertRaises(PartialFormError) as pf:
            self.session.fill_form({"Full Name": "Partial OK", "Quantity": "999"})
        self.assertEqual(["Full Name"], pf.exception.completed)
        self.assertEqual("Quantity", pf.exception.failed)

    def test_browser_press_direct_behaviour(self):
        actions.browse(f"{self.base}/keys")
        actions.browser_click("Command Box")
        res = actions.browser_press("escape")
        self.assertIn("KEY:Escape", res)

    def test_dynamic_replacement_invalidates_stale_reference(self):
        actions.browse(f"{self.base}/dynamic")
        item = self.session.find("Replace Me")
        # Trigger replacement via JS, keeping stale handle in cache.
        self.session._worker.call(lambda: self.session._page.evaluate("document.querySelector('#swap').remove()"))
        with self.assertRaises(StaleElementError):
            self.session._verify_handle_live(item, "Replace Me")

    def test_new_tab_switch_and_closed_tab_recovery(self):
        actions.browse(f"{self.base}/tabs")
        res = actions.browser_click("Open Child Tab")
        self.assertIn("Child Tab", res)
        self.assertIn("switched to newly opened tab", res)
        self.assertIn("[2] Child Tab", actions.browser_tabs())
        # Close active child tab externally; session recovers to tab 1.
        self.session._worker.call(lambda: self.session._page.close())
        self.assertIn("Tab Source", actions.browser_read())

    def test_login_detection_distinguishes_normal_page_from_auth_gate(self):
        normal_out = actions.browse(f"{self.base}/normal-with-login-link")
        self.assertFalse(self.session.looks_like_login())
        self.assertNotIn("asking for a sign-in", normal_out)

        login_out = actions.browse(f"{self.base}/login")
        self.assertTrue(self.session.looks_like_login())
        self.assertIn("asking for a sign-in", login_out)

    def test_navigation_timeout_reports_error_honestly(self):
        self.session.timeout_ms = 500
        res = actions.browse(f"{self.base}/slow")
        self.assertIn("timeout", res.lower())

    def test_all_14_browser_tools_smoke_direct(self):
        # Exercises every remaining tool in the 14-tool browser surface.
        actions.browse(f"{self.base}/keys")
        self.assertIn("Key Press", actions.browser_read())
        self.assertIn("Command Box", actions.browser_elements())
        actions.browser_click("Command Box")
        actions.browser_type("Command Box", "hello", submit=False)
        self.assertIn("KEY:", actions.browser_press("enter"))
        self.assertIn("appeared", actions.browser_wait_for("KEY:", seconds=3))
        shot_path = actions.browser_screenshot()
        self.assertIn("Saved a screenshot", shot_path)
        self.assertIn("Open tabs:", actions.browser_tabs())
        self.assertIn("Opened a new tab", actions.browser_new_tab(f"{self.base}/tabs-target"))
        self.assertIn("Key Press", actions.browser_switch_tab(1))
        self.assertIn("not asking for a sign-in", actions.browser_wait_for_login(seconds=1))
        self.assertIn("Noted for", actions.remember_about_site(f"{self.base}/keys", "Command Box is [1]"))
        self.assertIn("Asked on", actions.browser_ask_site(f"{self.base}/keys", "ping", answer_appears_within=0))

    def test_scan_cap_refuses_false_uniqueness_when_duplicate_beyond_400(self):
        parts = ['<button>Save Order</button>']
        parts.extend(f'<button>Filler {i}</button>' for i in range(1, 412))
        parts.append('<button>Save Order</button>')
        html = "<!doctype html><html><body>" + "\n".join(parts) + "</body></html>"
        self.session._worker.call(lambda: self.session._page.set_content(html))
        self.session._invalidate_elements()
        self.session.elements(refresh=True)
        self.assertTrue(self.session.discovery_info()["scan_capped"])
        with self.assertRaises(AmbiguousElementError):
            self.session.find("Save Order")

    def test_scan_cap_checks_context_and_role_qualified_duplicates_beyond_400(self):
        parts = ['<section aria-label="Invoice"><h3>Invoice</h3><button>Save</button></section>']
        parts.extend(f'<button>Filler {i}</button>' for i in range(1, 412))
        parts.append('<section aria-label="Invoice"><h3>Invoice</h3><button>Save</button></section>')
        html = "<!doctype html><html><body>" + "\n".join(parts) + "</body></html>"
        self.session._worker.call(lambda: self.session._page.set_content(html))
        self.session._invalidate_elements()
        self.session.elements(refresh=True)
        self.assertTrue(self.session.discovery_info()["scan_capped"])
        for target in ("Save", "button: Save", "Save Invoice"):
            with self.subTest(target=target):
                with self.assertRaises(AmbiguousElementError):
                    self.session.find(target)
        # Invalid target types rejected cleanly
        for bad in (True, False, None, [], {}):
            with self.subTest(bad_target=bad):
                with self.assertRaises(LookupError):
                    self.session.find(bad)

    def test_in_place_label_mutation_invalidates_cached_element(self):
        self.session._worker.call(
            lambda: self.session._page.set_content('<button id="act">Save Draft</button>')
        )
        self.session._invalidate_elements()
        item = self.session.find("Save Draft")
        self.session._worker.call(
            lambda: self.session._page.evaluate("document.querySelector('#act').textContent = 'Delete Account'")
        )
        with self.assertRaises(StaleElementError):
            self.session._verify_handle_live(item, "Save Draft")


class StructuredPropagationTests(unittest.TestCase):
    def test_agent_tools_result_ok_and_routine_stop_on_browser_failure(self):
        from assistant import agent_tools, commands, guard
        from assistant.browser.actions import BrowserToolText
        from assistant.execution_result import ActionResult, ActionStatus, CommandOutcome

        for status in (
            ActionStatus.FAILED, ActionStatus.BLOCKED, ActionStatus.CANCELLED,
            ActionStatus.UNCERTAIN, ActionStatus.UNSUPPORTED,
        ):
            wrapped = BrowserToolText("Friendly status prose", ActionResult(status, tool="browser_click"))
            self.assertFalse(agent_tools._result_ok(wrapped), status)
        self.assertTrue(agent_tools._result_ok(BrowserToolText("Clicked OK", ActionResult(ActionStatus.SUCCEEDED, tool="browser_click"))))
        self.assertFalse(agent_tools._result_ok({"ok": False}))
        self.assertFalse(agent_tools._result_ok({"status": "failed"}))
        # Consistent DRY_RUN semantics across dict, direct ActionResult, and attached BrowserToolText
        dry_ar = ActionResult(ActionStatus.DRY_RUN, tool="t", summary="simulated")
        self.assertTrue(agent_tools._result_ok({"dry_run": True, "summary": "simulated"}))
        self.assertTrue(agent_tools._result_ok(dry_ar))
        self.assertTrue(agent_tools._result_ok(BrowserToolText("simulated", dry_ar)))
        self.assertFalse(dry_ar.ok)

        # End-to-end integration: real execute_single_command_detailed + guard.call + browser tool
        # failure must stop dependent routine steps (invocation count == 1, second step never runs).
        from assistant.browser import session as bsession
        second_step_calls = []

        def fake_browser_fail(target):
            return BrowserToolText(
                f"Ambiguous target '{target}'",
                ActionResult(ActionStatus.FAILED, tool="browser_click", summary="ambiguous"),
            )

        def fake_second_step():
            second_step_calls.append(1)
            return "ran"

        guard.register_name("safe", "fake_browser_fail")
        guard.register_name("safe", "fake_second_step")
        tok = call_context.set_origin("desktop")
        try:
            with mock.patch.object(commands, "get_setting", side_effect=lambda k, d=None: {"flow": ["browser step", "second step"]} if k == "routines" else d), \
                    mock.patch.object(commands, "speak"), \
                    mock.patch.object(
                        commands,
                        "execute_single_command",
                        side_effect=lambda cmd, auto_confirm=False, as_said=None: (
                            bool(guard.call(fake_browser_fail, "fake_browser_fail", target="Save"))
                            if cmd == "browser step"
                            else bool(guard.call(fake_second_step, "fake_second_step"))
                        ),
                    ):
                self.assertTrue(commands.check_routines("run flow"))
            self.assertEqual([], second_step_calls)
        finally:
            call_context.reset_origin(tok)
            bsession.set_session(None)

        # Downstream step inside a routine must NOT execute after failed browser outcome
        ran = []
        def fake_exec(cmd, auto_confirm=False):
            ran.append(cmd)
            return CommandOutcome(
                handled=True,
                result=ActionResult(ActionStatus.FAILED, tool="browser_click", summary="ambiguous"),
            )

        tok = call_context.set_origin("desktop")
        try:
            with mock.patch.object(commands, "get_setting", side_effect=lambda k, d=None: {"flow": ["step1", "step2"]} if k == "routines" else d), \
                    mock.patch.object(commands, "execute_command_detailed", side_effect=fake_exec), \
                    mock.patch.object(commands, "speak"):
                self.assertTrue(commands.check_routines("run flow"))
            self.assertEqual(["step1"], ran)
        finally:
            call_context.reset_origin(tok)


if __name__ == "__main__":
    unittest.main()
