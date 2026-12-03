"""Deterministic 5-site web agent probe harness (Roadmap R5.2) and ARIA label tests."""

import http.server
import socketserver
import tempfile
import threading
import unittest
from unittest import mock

from assistant.browser import actions
from assistant.browser.session import (
    INTERACTIVE_SELECTOR,
    BrowserSession,
    BrowserUnavailable,
    _label_for,
    _role_for,
    reset_session,
    set_session,
)

_SITES = {
    "/site1-labels": """<!doctype html><html><head><title>Site 1 Labels</title></head><body>
        <h1>Support Portal</h1>
        <span id="lbl-city">Dispatch City</span>
        <form onsubmit="event.preventDefault();
            document.querySelector('#s1-out').textContent =
                'Submitted: ' + document.querySelector('#inp-name').value + ' @ ' + document.querySelector('#inp-city').value;">
            <label for="inp-name">Requester Name</label>
            <input id="inp-name">
            <label>Priority Note <input id="inp-note"></label>
            <input id="inp-city" aria-labelledby="lbl-city">
            <button disabled>Disabled Action</button>
            <button type="submit">Send Request</button>
        </form>
        <p id="s1-out">Idle</p>
    </body></html>""",
    "/site2-aria": """<!doctype html><html><head><title>Site 2 ARIA</title></head><body>
        <h1>Filter Controls</h1>
        <div role="combobox" aria-label="Region" tabindex="0"
             onclick="document.querySelector('#opts').style.display='block'">Choose Region</div>
        <div id="opts" style="display:none">
            <div role="option" tabindex="0"
                 onclick="document.querySelector('#s2-out').textContent='Region=APAC'">Asia Pacific</div>
        </div>
        <div role="switch" aria-label="Email Alerts" aria-checked="false" tabindex="0"
             onclick="const next=this.getAttribute('aria-checked')==='true'?'false':'true';
                      this.setAttribute('aria-checked', next);
                      document.querySelector('#s2-switch').textContent='Alerts=' + next;">
             Email Alerts</div>
        <p id="s2-out">Region=None</p>
        <p id="s2-switch">Alerts=false</p>
    </body></html>""",
    "/site3-spa": """<!doctype html><html><head><title>Site 3 SPA</title></head><body>
        <div id="mount">Loading workspace...</div>
        <script>
            setTimeout(() => {
                document.querySelector('#mount').innerHTML =
                    '<h2>Live Workspace Ready</h2>' +
                    '<input role="searchbox" aria-label="Search Catalog">' +
                    '<button onclick="document.querySelector(\\'#spa-res\\').textContent=\\'Catalog match: Laptop Dock\\'">Find Item</button>' +
                    '<p id="spa-res">Waiting</p>';
            }, 180);
        </script>
    </body></html>""",
    "/site4-wizard": """<!doctype html><html><head><title>Site 4 Wizard</title></head><body>
        <div id="step1">
            <h2>Step 1 Details</h2>
            <label for="wiz-proj">Project Code</label>
            <input id="wiz-proj">
            <button onclick="document.querySelector('#step1').style.display='none';
                             document.querySelector('#step2').style.display='block';">Continue Step</button>
        </div>
        <div id="step2" style="display:none">
            <h2>Step 2 Confirm</h2>
            <button onclick="document.querySelector('#wiz-done').textContent=
                'Confirmed ' + document.querySelector('#wiz-proj').value;">Confirm Order</button>
            <p id="wiz-done">Draft</p>
        </div>
    </body></html>""",
    "/site5-login": """<!doctype html><html><head><title>Site 5 Auth Gate</title></head><body>
        <h1>Sign in to Account</h1>
        <label for="u-mail">Email</label><input id="u-mail" type="email">
        <label for="u-pw">Password</label><input id="u-pw" type="password">
        <button>Sign in</button>
    </body></html>""",
}


class _Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = _SITES.get(self.path)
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


class _ReusableTCPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


class SelectorUnitTests(unittest.TestCase):
    def test_interactive_selector_covers_aria_inputs_and_controls(self):
        for role in ("combobox", "option", "switch", "checkbox", "searchbox", "textbox"):
            self.assertIn(f"[role={role}]", INTERACTIVE_SELECTOR)

    def test_label_for_resolves_aria_labelledby(self):
        handle = mock.MagicMock()

        def get_attr(name):
            return {"aria-labelledby": "lbl-1"}.get(name)

        handle.get_attribute.side_effect = get_attr
        handle.evaluate.return_value = "Account   Number"
        self.assertEqual("Account Number", _label_for(handle))

    def test_role_for_preserves_explicit_aria_role(self):
        handle = mock.MagicMock()
        handle.get_attribute.return_value = "combobox"
        self.assertEqual("combobox", _role_for(handle))


class FiveSiteWebProbesTests(unittest.TestCase):
    """Run 10 concrete probe checks across 5 realistic site archetypes (R5.2)."""

    @classmethod
    def setUpClass(cls):
        cls.httpd = _ReusableTCPServer(("127.0.0.1", 0), _Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def setUp(self):
        self.profile = self.enterContext(tempfile.TemporaryDirectory(prefix="vave-probes-"))
        self.session = BrowserSession(headless=True, profile_dir=self.profile, timeout_ms=4000)
        set_session(self.session)
        self.addCleanup(reset_session)
        with mock.patch("assistant.browser.session.get_setting", return_value=""):
            try:
                self.session.start()
            except BrowserUnavailable as err:
                self.skipTest(str(err))

    def test_five_site_ten_probes_meet_nine_of_ten_bar(self):
        base = f"http://127.0.0.1:{self.port}"
        passed = 0
        total = 10

        # Probe 1-3 (Site 1: labels, aria-labelledby, disabled filter, submit)
        actions.browse(f"{base}/site1-labels")
        elems = actions.browser_elements()
        if "Disabled Action" not in elems:
            passed += 1
        r1 = actions.browser_fill_form({
            "Requester Name": "Sohail",
            "Dispatch City": "Hyderabad",
        })
        if "Filled: Requester Name, Dispatch City" in r1:
            passed += 1
        r2 = actions.browser_click("Send Request")
        if "Submitted: Sohail @ Hyderabad" in r2:
            passed += 1

        # Probe 4-5 (Site 2: ARIA combobox + option + role=switch)
        actions.browse(f"{base}/site2-aria")
        actions.browser_click("Choose Region")
        if "Region=APAC" in actions.browser_click("Asia Pacific"):
            passed += 1
        if "Alerts=true" in actions.browser_click("Email Alerts"):
            passed += 1

        # Probe 6-7 (Site 3: Delayed SPA hydration + searchbox)
        actions.browse(f"{base}/site3-spa")
        if self.session.wait_for_text("Live Workspace Ready", timeout_ms=3000):
            passed += 1
        actions.browser_type("Search Catalog", "Laptop Dock")
        if "Catalog match: Laptop Dock" in actions.browser_click("Find Item"):
            passed += 1

        # Probe 8-9 (Site 4: Multi-step wizard)
        actions.browse(f"{base}/site4-wizard")
        actions.browser_type("Project Code", "VAVE-20")
        if "Step 2 Confirm" in actions.browser_click("Continue Step"):
            passed += 1
        if "Confirmed VAVE-20" in actions.browser_click("Confirm Order"):
            passed += 1

        # Probe 10 (Site 5: Login gate pauses safely without typing password)
        out_login = actions.browse(f"{base}/site5-login")
        blocked_pw = actions.browser_type("Password", "not-typed-secret")
        if "asking for a sign-in" in out_login and "does not type passwords" in blocked_pw:
            passed += 1

        self.assertGreaterEqual(passed, 9, f"Expected >= 9/10 probes, passed {passed}/{total}")


if __name__ == "__main__":
    unittest.main()
