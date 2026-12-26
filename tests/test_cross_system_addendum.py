"""Cross-system reliability addendum regression tests (DEF-21..DEF-25, WP-3C.1 3C/3D)."""

from __future__ import annotations

import unittest
from unittest import mock

from assistant import audit, call_context, command_chain, execution_result, guard
from assistant.browser import actions
from assistant.browser.session import (
    AmbiguousElementError,
    BlockedBrowserUrlError,
    BrowserSession,
    BrowserUnavailable,
    PartialFormError,
    StaleElementError,
    TargetNotActionableError,
    set_session,
)
from assistant.execution_result import ActionResult, ActionStatus, Verification


class ExecutionResultContractTests(unittest.TestCase):
    def test_negative_dict_statuses_and_string_booleans_fail_not_succeed(self):
        for payload in (
            {"status": "failed", "summary": "boom"},
            {"status": "error", "message": "bad"},
            {"status": "failure"},
            {"ok": "false"},
            {"ok": "False"},
            {"ok": "0"},
            {"ok": "no"},
            {"ok": 0},
            {"ok": False},
            {"ok": True, "status": "failed"},  # contradictory -> conservative fail
            {"ok": "maybe"},  # malformed bool -> conservative uncertain/fail
        ):
            with self.subTest(payload=payload):
                res = execution_result.from_legacy("demo_tool", payload)
                self.assertNotEqual(ActionStatus.SUCCEEDED, res.status, f"bad success for {payload}")

    def test_positive_data_dicts_and_bools_still_succeed(self):
        self.assertEqual(ActionStatus.SUCCEEDED, execution_result.from_legacy("t", {"ok": True, "output": "done"}).status)
        self.assertEqual(ActionStatus.SUCCEEDED, execution_result.from_legacy("t", {"ok": "true"}).status)
        self.assertEqual(ActionStatus.SUCCEEDED, execution_result.from_legacy("t", {"url": "https://example.com", "title": "Ex"}).status)
        self.assertEqual(ActionStatus.FAILED, execution_result.from_legacy("t", False).status)
        self.assertEqual(ActionStatus.SUCCEEDED, execution_result.from_legacy("t", True).status)

    def test_redaction_failure_never_returns_unsanitized_secret(self):
        secret = "SUPER_SECRET_TOKEN_XYZ_999"
        with mock.patch("assistant.events._scrub_text", side_effect=RuntimeError("scrubber broke")):
            cleaned = execution_result._redact_text(f"token={secret}")
        self.assertNotIn(secret, cleaned)
        self.assertIn("redacted", cleaned.lower())


class GuardAuditAccuracyTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        guard.register_name("safe", "fake_ret_fail")
        guard.register_name("safe", "fake_ret_ok")
        self._tok = call_context.set_origin("desktop")

    def tearDown(self):
        call_context.reset_origin(self._tok)

    def test_normal_return_with_failure_does_not_emit_tool_call_success(self):
        def fake_ret_fail():
            return {"ok": False, "error": "disk full"}

        def fake_ret_ok():
            return {"ok": True, "output": "all good"}

        with mock.patch.object(audit, "append", side_effect=lambda rec: (self.events.append(rec), "id1")[1]):
            guard.call(fake_ret_fail, "fake_ret_fail")
            guard.call(fake_ret_ok, "fake_ret_ok")

        fail_events = [e["event"] for e in self.events if e.get("tool") == "fake_ret_fail"]
        ok_events = [e["event"] for e in self.events if e.get("tool") == "fake_ret_ok"]
        self.assertNotIn("tool_call_success", fail_events)
        self.assertIn("tool_call_error", fail_events)
        self.assertIn("tool_call_success", ok_events)


class CommandChainQuoteTests(unittest.TestCase):
    def test_quoted_delimiters_stay_single_literal_command(self):
        for literal in (
            'Type "first then second" into Notes',
            'Search for "cats; dogs"',
            'Type "he said \\"go then stop\\"" in editor',
            "Write 'a and then b' to file",
            r"Open C:\docs\notes;v2.txt",
        ):
            with self.subTest(cmd=literal):
                self.assertEqual([literal], command_chain.split_chain(literal))

    def test_genuine_chains_still_split(self):
        self.assertEqual(
            ["open notepad", "open calculator"],
            command_chain.split_chain("open notepad then open calculator"),
        )
        self.assertEqual(
            ["say hello", "check battery"],
            command_chain.split_chain("say hello; check battery"),
        )


class BrowserStructuredResultTests(unittest.TestCase):
    def tearDown(self):
        set_session(None)

    def test_browser_errors_carry_non_success_action_result_through_from_legacy(self):
        cases = [
            (BrowserUnavailable("missing"), ActionStatus.UNSUPPORTED),
            (AmbiguousElementError("Save", [{"index": 1, "role": "button", "label": "Save"}, {"index": 2, "role": "button", "label": "Save"}]), ActionStatus.FAILED),
            (StaleElementError("Save"), ActionStatus.FAILED),
            (TargetNotActionableError("Save", "disabled"), ActionStatus.BLOCKED),
            (PartialFormError("partial", ["Name"], "Qty"), ActionStatus.UNCERTAIN),
            (BlockedBrowserUrlError("blocked"), ActionStatus.BLOCKED),
            (PermissionError("protected"), ActionStatus.BLOCKED),
            (TimeoutError("Browser worker exceeded 5s; effects uncertain."), ActionStatus.UNCERTAIN),
            (LookupError("Nothing on this page looks like 'Missing'."), ActionStatus.FAILED),
            (RuntimeError("boom"), ActionStatus.FAILED),
        ]
        for exc, expected_status in cases:
            with self.subTest(exc=type(exc).__name__):
                class Broken:
                    def describe(self):
                        raise exc
                    def elements(self, *a, **kw):
                        return []
                set_session(Broken())
                raw = actions.browser_read()
                self.assertIsInstance(raw, str)
                adapted = execution_result.from_legacy("browser_read", raw)
                self.assertEqual(expected_status, adapted.status, f"{type(exc).__name__}: {raw!r} -> {adapted}")

    def test_browser_ask_site_does_not_report_success_when_refused_or_unchanged(self):
        class RefusedInputSession:
            def goto(self, url):
                return {"url": url, "title": "Chat"}
            def elements(self):
                return [{"index": 1, "role": "textbox", "label": "Prompt"}]
            def read_text(self, limit=3000):
                return "Static page text"
            def describe(self):
                return {"url": "https://chat.example.com", "title": "Chat"}
            def type_text(self, target, text, submit=True):
                return {"typed_into": "Password", "submitted": False, "warning": "ALINA security policy: ALINA does not type passwords."}

        set_session(RefusedInputSession())
        res = actions.browser_ask_site("https://chat.example.com", "hi", answer_appears_within=0)
        self.assertNotIn("Asked on", res)
        self.assertEqual(ActionStatus.BLOCKED, execution_result.from_legacy("browser_ask_site", res).status)

        class UnchangedSession(RefusedInputSession):
            def type_text(self, target, text, submit=True):
                return {"typed_into": "Prompt", "submitted": True}
            def wait_for_content(self, **kw):
                return False

        set_session(UnchangedSession())
        res2 = actions.browser_ask_site("https://chat.example.com", "hi", answer_appears_within=0)
        self.assertEqual(ActionStatus.UNCERTAIN, execution_result.from_legacy("browser_ask_site", res2).status)

    def test_cancel_during_fill_prevents_subsequent_enter_submit(self):
        pressed = []

        class FakeHandle:
            def get_attribute(self, _):
                return None
            def evaluate(self, js):
                if "isConnected" in js:
                    return True
                if "contentEditable" in js:
                    return {"tag": "input", "type": "text", "role": "textbox", "contentEditable": False, "readOnly": False}
                if "checkValidity" in js:
                    return True
                return "hello"
            def is_visible(self):
                return True
            def is_editable(self):
                return True
            def fill(self, text):
                # Trigger cancellation while fill is running.
                tok.cancelled = True
            def press(self, key):
                pressed.append(key)

        class Tok:
            cancelled = False
            def check(self):
                if self.cancelled:
                    raise call_context.Cancelled("stop before submit")

        tok = Tok()
        s = BrowserSession(headless=True)
        try:
            fake_page = mock.MagicMock(url="http://127.0.0.1/x")
            fake_page.is_closed.return_value = False
            s._page = fake_page
            s._context = mock.MagicMock(pages=[fake_page])
            s._all_elements = [{"index": 1, "role": "textbox", "label": "Query", "text": "", "context": "", "handle": FakeHandle()}]
            s._element_scope = s._current_scope(fake_page)
            with call_context.cancellation_scope(tok):
                with self.assertRaises(call_context.Cancelled):
                    s._fill_control("Query", "hello", submit=True, verify=True)
            self.assertEqual([], pressed)
        finally:
            s.close()


if __name__ == "__main__":
    unittest.main()
