"""WP-3F.1 / DEF-04 regression tests: Google Workspace Reliability & Honesty.

Covers:
- Disconnected default (demo_commands_enabled=False): explicit not_configured /
  needs_auth / auth_expired, zero fake emails/events/files/docs/links.
- Gateway get_status(): live / demo (opt-in only) / unavailable.
- Live API failures (401/403/429/TimeoutError) NEVER fall back to mock data
  even when demo_commands_enabled=True.
- Partial creation errors (Docs create succeeds, insert fails; Slides create
  succeeds, batchUpdate fails) report status="partial", ok=False.
- Drive indexer: disconnect does NOT delete previously indexed files;
  semantic_search does NOT leak mock fixtures when demo mode is off.
- routes_workspace.py: never logs/returns "sent" when disconnected or demo.
- ExecutionResult status mapping for demo/not_configured/needs_auth/quota.
- Error text secret redaction.
- Invalid Calendar timestamps rejected loudly.

100% isolated: fake Google service objects, temp SQLite DBs, zero live calls.
"""
from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from assistant.control.service import ControlPlane
from assistant.control.store import ControlStore
from assistant.execution_result import ActionStatus, from_legacy
from assistant.workspace import (
    auth as ws_auth,
    calendar as ws_calendar,
    docs_sheets as ws_docs,
    drive as ws_drive,
    gmail as ws_gmail,
    slides as ws_slides,
)
from assistant.workspace.drive_indexer import DriveSemanticIndexer
from assistant.workspace.gateway import WorkspaceGateway
from assistant.workspace.result import classify_api_error, sanitize_error_text


class _FakeHttpError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.resp = SimpleNamespace(status=status)


class DisconnectedDefaultHonestyTests(unittest.TestCase):
    def setUp(self):
        self._patchers = [
            mock.patch("assistant.config.get_setting", side_effect=lambda k, d=None: False if k == "demo_commands_enabled" else d),
            mock.patch.object(ws_auth, "load_saved_credentials", return_value=None),
            mock.patch.object(ws_auth, "get_google_service", return_value=None),
            mock.patch("assistant.workspace.gmail.get_google_service", return_value=None),
            mock.patch("assistant.workspace.calendar.get_google_service", return_value=None),
            mock.patch("assistant.workspace.drive.get_google_service", return_value=None),
            mock.patch("assistant.workspace.docs_sheets.get_google_service", return_value=None),
            mock.patch("assistant.workspace.slides.get_google_service", return_value=None),
        ]
        for p in self._patchers:
            p.start()
            self.addCleanup(p.stop)

    def test_disconnected_services_never_return_mock_data(self):
        state = {"state": ws_auth.NOT_CONFIGURED, "revoked": False, "detail": "credentials.json missing"}
        with mock.patch.object(ws_auth, "connection_state", return_value=state):
            msgs = ws_gmail.search_emails("is:unread")
            self.assertEqual(list(msgs), [])
            self.assertFalse(msgs.live)
            self.assertFalse(msgs.demo)
            self.assertFalse(msgs.ok)
            self.assertEqual(msgs.status, "not_configured")

            sent = ws_gmail.send_email("a@example.com", "Hi", "Body")
            self.assertFalse(sent["live"])
            self.assertFalse(sent["demo"])
            self.assertFalse(sent["ok"])
            self.assertEqual(sent["status"], "not_configured")

            evs = ws_calendar.get_upcoming_events(5)
            self.assertEqual(list(evs), [])
            self.assertFalse(evs.ok)
            self.assertEqual(evs.status, "not_configured")

            files = ws_drive.list_drive_files(5)
            self.assertEqual(list(files), [])
            self.assertFalse(files.ok)

            doc = ws_docs.create_google_doc("Spec", "Body")
            self.assertFalse(doc["ok"])
            self.assertEqual(doc["status"], "not_configured")

            deck = ws_slides.create_google_slides("Deck", ["Slide 1"])
            self.assertFalse(deck["ok"])
            self.assertEqual(deck["status"], "not_configured")

            gw_status = WorkspaceGateway().get_status()
            self.assertFalse(gw_status["connected"])
            self.assertEqual(gw_status["mode"], "unavailable")
            self.assertEqual(gw_status["services"]["gmail"]["status"], "not_configured")

    def test_revoked_token_reports_auth_expired(self):
        state = {"state": ws_auth.NEEDS_AUTHORIZATION, "revoked": True, "detail": "token revoked"}
        with mock.patch.object(ws_auth, "connection_state", return_value=state):
            res = ws_gmail.draft_email("a@example.com", "Hi", "Body")
            self.assertEqual(res["status"], "auth_expired")
            self.assertFalse(res["ok"])
            self.assertFalse(res["demo"])


class LiveErrorNoMockFallbackTests(unittest.TestCase):
    def test_api_errors_never_fall_back_to_mock_even_if_demo_enabled(self):
        bad_service = mock.MagicMock()
        bad_service.users().messages().list().execute.side_effect = _FakeHttpError(401, "invalid_grant")
        with mock.patch("assistant.config.get_setting", side_effect=lambda k, d=None: True if k == "demo_commands_enabled" else d), \
                mock.patch("assistant.workspace.gmail.get_google_service", return_value=bad_service):
            res = ws_gmail.search_emails("is:unread")
            self.assertEqual(list(res), [])
            self.assertTrue(res.live)
            self.assertFalse(res.demo)
            self.assertFalse(res.ok)
            self.assertEqual(res.status, "auth_expired")

        bad_send = mock.MagicMock()
        bad_send.users().messages().send().execute.side_effect = TimeoutError("timed out")
        with mock.patch("assistant.config.get_setting", side_effect=lambda k, d=None: True if k == "demo_commands_enabled" else d), \
                mock.patch("assistant.workspace.gmail.get_google_service", return_value=bad_send):
            res = ws_gmail.send_email("a@example.com", "Hi", "Body")
            self.assertTrue(res["live"])
            self.assertFalse(res["demo"])
            self.assertFalse(res["ok"])
            self.assertEqual(res["status"], "timeout")
            self.assertTrue(res.get("uncertain"))

    def test_partial_doc_and_slides_creation_report_partial(self):
        docs_svc = mock.MagicMock()
        docs_svc.documents().create().execute.return_value = {"documentId": "doc123", "title": "MyDoc"}
        docs_svc.documents().batchUpdate().execute.side_effect = _FakeHttpError(429, "quota exceeded")
        with mock.patch("assistant.workspace.docs_sheets.get_google_service", return_value=docs_svc):
            res = ws_docs.create_google_doc("MyDoc", "Initial content")
            self.assertTrue(res["live"])
            self.assertFalse(res["ok"])
            self.assertEqual(res["status"], "partial")
            self.assertEqual(res["documentId"], "doc123")

        slides_svc = mock.MagicMock()
        slides_svc.presentations().create().execute.return_value = {"presentationId": "deck123"}
        slides_svc.presentations().batchUpdate().execute.side_effect = _FakeHttpError(403, "permission denied")
        with mock.patch("assistant.workspace.slides.get_google_service", return_value=slides_svc):
            res = ws_slides.create_google_slides("Deck", ["Intro"])
            self.assertTrue(res["live"])
            self.assertFalse(res["ok"])
            self.assertEqual(res["status"], "partial")
            self.assertEqual(res["presentationId"], "deck123")

    def test_invalid_calendar_timestamp_rejected_loudly(self):
        res = ws_calendar.create_calendar_event("Sync", start_time_iso="not-a-timestamp")
        self.assertFalse(res["ok"])
        self.assertEqual(res["status"], "error")
        self.assertIn("ISO 8601", res["notice"])


class DriveIndexerAndApiHonestyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="alina-wp3f1-")
        self.store = ControlStore(Path(self.tmp) / "control.db")
        self.indexer = DriveSemanticIndexer(store=self.store)

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_disconnect_does_not_wipe_indexed_files_and_search_hides_mocks(self):
        self.store.save_drive_sync_file(
            file_id="real-1", name="RealDoc.txt", mime_type="text/plain",
            modified_time="2026-12-01T00:00:00Z", last_indexed_at=1.0, chunk_count=1,
            account_id="acct-owner-1",
        )
        with mock.patch("assistant.config.get_setting", side_effect=lambda k, d=None: False if k == "demo_commands_enabled" else d), \
                mock.patch("assistant.workspace.drive.get_google_service", return_value=None), \
                mock.patch.object(ws_auth, "connection_state",
                                  return_value={"state": ws_auth.NOT_CONFIGURED, "detail": "missing"}):
            sync_res = self.indexer.sync_drive_index()
            self.assertFalse(sync_res["ok"])
            self.assertEqual(sync_res["status"], "not_configured")
            self.assertEqual(len(self.store.list_drive_sync_files(account_id="acct-owner-1")), 1)

        empty_store = ControlStore(Path(self.tmp) / "empty.db")
        self.addCleanup(empty_store.close)
        empty_idx = DriveSemanticIndexer(store=empty_store)
        with mock.patch("assistant.config.get_setting", side_effect=lambda k, d=None: False if k == "demo_commands_enabled" else d), \
                mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=None):
            self.assertEqual(empty_idx.semantic_search("Hackwave"), [])

    def test_routes_workspace_never_claims_sent_when_disconnected(self):
        from fastapi.testclient import TestClient
        from assistant.api.app import create_app
        from assistant.api.auth import ApiSecurity

        plane = ControlPlane(store=self.store)
        sec = ApiSecurity(self.store, trust_local=True, trusted_hosts=("testclient", "127.0.0.1"))
        client = TestClient(create_app(control=plane, security=sec))
        with mock.patch("assistant.config.get_setting", side_effect=lambda k, d=None: False if k == "demo_commands_enabled" else d), \
                mock.patch("assistant.workspace.gmail.get_google_service", return_value=None), \
                mock.patch.object(ws_auth, "connection_state",
                                  return_value={"state": ws_auth.NOT_CONFIGURED, "detail": "missing"}):
            payload = {"to": "person@example.com", "subject": "Hi", "body": "Hello"}
            client.post("/api/google/gmail/send", json=payload)
            for a in plane.list_approvals(pending_only=True):
                plane.resolve_approval(a.id, True)
            resp = client.post("/api/google/gmail/send", json=payload)
            self.assertEqual(resp.status_code, 200)
            body = resp.json()
            self.assertFalse(body["live"])
            self.assertFalse(body["demo"])
            self.assertEqual(body["status"], "not_configured")
            events = plane.store.list_events()
            self.assertFalse(any("Sent an email to" in e.message for e in events))

    def test_error_classification_secret_redaction_and_execution_result_mapping(self):
        clean = sanitize_error_text("Bearer ya29.secret_abc api_key=sk-123456 failed")
        self.assertNotIn("ya29.secret_abc", clean)
        self.assertNotIn("sk-123456", clean)
        self.assertIn("[redacted]", clean)

        self.assertEqual(classify_api_error(_FakeHttpError(401, "unauthenticated"))[0], "auth_expired")
        self.assertEqual(classify_api_error(_FakeHttpError(403, "insufficientPermissions"))[0], "permission_denied")
        self.assertEqual(classify_api_error(_FakeHttpError(429, "rateLimitExceeded"))[0], "quota_exceeded")
        self.assertEqual(classify_api_error(TimeoutError("timed out"))[0], "timeout")

        self.assertEqual(from_legacy("t", {"demo": True, "live": False, "notice": "demo"}).status, ActionStatus.DRY_RUN)
        self.assertEqual(from_legacy("t", {"status": "not_configured", "notice": "no creds"}).status, ActionStatus.UNSUPPORTED)
        self.assertEqual(from_legacy("t", {"status": "auth_expired", "notice": "expired"}).status, ActionStatus.BLOCKED)
        self.assertEqual(from_legacy("t", {"status": "quota_exceeded", "notice": "429"}).status, ActionStatus.FAILED)


if __name__ == "__main__":
    unittest.main()
