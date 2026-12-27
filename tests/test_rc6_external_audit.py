"""Regression suite for all 13 external RC6 audit findings (RC6-01..RC6-13).

100% isolated: synthetic credentials, temp SQLite DBs, fake Google services,
controlled threading barriers, zero live network/cloud/account/owner data.
"""
from __future__ import annotations

import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from assistant import agent_tools, chat_memory, email_tasks, folder_knowledge, memory
from assistant.control.service import ControlPlane
from assistant.control.store import ControlStore
from assistant.execution_result import ActionStatus, Verification, from_legacy
from assistant.workspace import auth as ws_auth, drive as ws_drive, gmail as ws_gmail
from assistant.workspace.drive_indexer import DriveSemanticIndexer
from assistant.workspace.result import WorkspaceList


class RC6_01_FalseSuccessTests(unittest.TestCase):
    def test_error_verbs_json_false_and_uncertain_never_succeed(self):
        cases = [
            ("Error sending email: refused", ActionStatus.FAILED),
            ("Error drafting email: refused", ActionStatus.FAILED),
            ('{"ok":false,"status":"failed"}', ActionStatus.FAILED),
            ({"uncertain": True}, ActionStatus.UNCERTAIN),
            ({"ok": True, "status": "failed"}, ActionStatus.FAILED),
            ({"ok": True, "error": "boom"}, ActionStatus.FAILED),
            ({"ok": True, "uncertain": True}, ActionStatus.UNCERTAIN),
            ('{"ok": false, "status": ', ActionStatus.UNCERTAIN),
            ('{"status": "broken_json', ActionStatus.UNCERTAIN),
        ]
        for val, expected in cases:
            with self.subTest(val=val):
                ar = from_legacy("send_email", val)
                self.assertEqual(ar.status, expected)
                self.assertFalse(ar.recordable_success)
                self.assertFalse(agent_tools._result_ok(val))


class RC6_02_DuplicateEmailTests(unittest.TestCase):
    def test_workspace_timeout_never_retries_workspace_or_falls_back_to_smtp(self):
        calls = []

        def _timeout_send(to, subject, body):
            calls.append("ws")
            raise TimeoutError("timed out after request written")

        # Case 1: SMTP unconfigured -> must call ws_send_email ONCE, never twice.
        with mock.patch.object(ws_auth, "is_workspace_live", return_value=True), \
                mock.patch("assistant.workspace.gmail.send_email", side_effect=_timeout_send), \
                mock.patch.object(email_tasks, "get_setting", return_value=""):
            out = email_tasks.send_email("a@example.com", "Hi", "Body")
        self.assertEqual(calls, ["ws"])
        self.assertIn("uncertain", out.lower())

        # Case 2: SMTP configured -> must STILL NOT fall back to SMTP after live timeout.
        calls.clear()
        with mock.patch.object(ws_auth, "is_workspace_live", return_value=True), \
                mock.patch("assistant.workspace.gmail.send_email", side_effect=_timeout_send), \
                mock.patch.object(email_tasks, "get_setting", side_effect=lambda k, d=None: "u@example.com" if k == "email_address" else ("pw" if k == "email_app_password" else d)), \
                mock.patch("smtplib.SMTP_SSL") as smtp_cls:
            out2 = email_tasks.send_email("a@example.com", "Hi", "Body")
        self.assertEqual(calls, ["ws"])
        smtp_cls.assert_not_called()
        self.assertIn("uncertain", out2.lower())

    def test_workspace_pre_dispatch_unavailable_allows_safe_smtp_fallback(self):
        with mock.patch.object(ws_auth, "is_workspace_live", return_value=False), \
                mock.patch.object(email_tasks, "get_setting", side_effect=lambda k, d=None: "u@example.com" if k == "email_address" else ("pw" if k == "email_app_password" else d)), \
                mock.patch("smtplib.SMTP_SSL") as smtp_cls:
            out = email_tasks.send_email("a@example.com", "Hi", "Body")
        smtp_cls.assert_called_once()
        self.assertIn("Successfully sent", out)


class RC6_03_04_08_11_12_DriveIndexerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="alina-rc6-ext-drv-")
        self.store = ControlStore(Path(self.tmp) / "control.db")
        self.indexer = DriveSemanticIndexer(store=self.store)

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _seed_two_live_files(self, account_id="acct-1"):
        self.store.save_drive_sync_file(
            file_id="A", name="DocA.txt", mime_type="text/plain",
            modified_time="2026-12-01T00:00:00Z", last_indexed_at=1.0, chunk_count=1,
            account_id=account_id,
        )
        self.store.save_drive_sync_file(
            file_id="B", name="DocB.txt", mime_type="text/plain",
            modified_time="2026-12-01T00:00:00Z", last_indexed_at=1.0, chunk_count=1,
            account_id=account_id,
        )

    def test_limited_listing_and_empty_demo_never_delete_cached_live_files(self):
        self._seed_two_live_files()
        limited = WorkspaceList(
            [{"id": "A", "name": "DocA.txt", "mimeType": "text/plain", "modifiedTime": "2026-12-01T00:00:00Z"}],
            live=True, demo=False, ok=True, status="live",
        )
        with mock.patch.object(ws_auth, "get_connected_account_id", return_value="acct-1"), \
                mock.patch("assistant.workspace.drive_indexer.list_drive_files", return_value=limited), \
                mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=None):
            res = self.indexer.sync_drive_index(limit=1)
        ids = {r["file_id"] for r in self.store.list_drive_sync_files()}
        self.assertEqual(ids, {"A", "B"})
        self.assertEqual(res["deleted"], 0)

        empty_demo = WorkspaceList([], live=False, demo=True, ok=True, status="demo", notice="[Demo Mode] empty")
        with mock.patch("assistant.workspace.drive_indexer.list_drive_files", return_value=empty_demo), \
                mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=None):
            res2 = self.indexer.sync_drive_index(limit=50)
        ids2 = {r["file_id"] for r in self.store.list_drive_sync_files()}
        self.assertEqual(ids2, {"A", "B"})
        self.assertEqual(res2["deleted"], 0)

    def test_upsert_failure_preserves_old_chunks_and_reports_not_ok(self):
        self.store.save_drive_sync_file(
            file_id="A", name="DocA.txt", mime_type="text/plain",
            modified_time="2026-12-01T00:00:00Z", last_indexed_at=1.0, chunk_count=1,
            account_id="acct-1",
        )
        deleted_calls = []

        class _BrokenUpsertCol:
            def upsert(self, documents, ids, metadatas):
                raise RuntimeError("chromadb disk full")

            def delete(self, **kwargs):
                deleted_calls.append(kwargs)

        updated = WorkspaceList(
            [{"id": "A", "name": "DocA.txt", "mimeType": "text/plain",
              "modifiedTime": "2026-12-02T00:00:00Z", "content": "New updated content"}],
            live=True, demo=False, ok=True, status="live",
        )
        with mock.patch.object(ws_auth, "get_connected_account_id", return_value="acct-1"), \
                mock.patch("assistant.workspace.drive_indexer.list_drive_files", return_value=updated), \
                mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=_BrokenUpsertCol()):
            res = self.indexer.sync_drive_index()
        self.assertFalse(res["ok"])
        self.assertEqual(res["chunks_persisted"], 0)
        self.assertEqual(deleted_calls, [], "Must NOT delete old valid chunks before upsert succeeds")
        self.assertEqual(self.store.get_drive_sync_file("A")["chunk_count"], 1)

    def test_fallback_search_avoids_downloading_all_20_files_for_limit_1(self):
        for i in range(20):
            self.store.save_drive_sync_file(
                file_id=f"f-{i}", name=f"Project_{i}.txt", mime_type="text/plain",
                modified_time="2026-12-01T00:00:00Z", last_indexed_at=1.0, chunk_count=1,
                account_id="acct-1",
            )
        with mock.patch.object(ws_auth, "get_connected_account_id", return_value="acct-1"), \
                mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=None), \
                mock.patch("assistant.workspace.drive_indexer.read_drive_file",
                           return_value={"id": "f-0", "content": "unrelated"}) as rdf:
            hits = self.indexer.semantic_search("Project_19", limit=1)
        self.assertEqual(rdf.call_count, 0)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["file_id"], "f-19")

    def test_pagination_account_change_failed_read_cancellation_and_authoritative_delete(self):
        self._seed_two_live_files()
        # 1. Paginated listing (next_page_token set) preserves unvisited B.
        paged = WorkspaceList(
            [{"id": "A", "name": "DocA.txt", "mimeType": "text/plain", "modifiedTime": "2026-12-01T00:00:00Z"}],
            live=True, demo=False, ok=True, status="live",
        )
        paged.next_page_token = "page-2"
        paged.truncated = True
        with mock.patch.object(ws_auth, "get_connected_account_id", return_value="acct-1"), \
                mock.patch("assistant.workspace.drive_indexer.list_drive_files", return_value=paged), \
                mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=None):
            res_p = self.indexer.sync_drive_index(limit=50, authoritative_delete=True)
        self.assertTrue(res_p["truncated"])
        self.assertEqual({r["file_id"] for r in self.store.list_drive_sync_files()}, {"A", "B"})

        # 2. Failed read preserves existing chunks and marks partial/failed.
        updated = WorkspaceList(
            [{"id": "A", "name": "DocA.txt", "mimeType": "text/plain", "modifiedTime": "2026-12-03T00:00:00Z"}],
            live=True, demo=False, ok=True, status="live",
        )
        with mock.patch.object(ws_auth, "get_connected_account_id", return_value="acct-1"), \
                mock.patch("assistant.workspace.drive_indexer.list_drive_files", return_value=updated), \
                mock.patch("assistant.workspace.drive_indexer.read_drive_file",
                           return_value={"ok": False, "status": "permission_denied", "content": ""}), \
                mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=None):
            res_r = self.indexer.sync_drive_index(limit=50)
        self.assertFalse(res_r["ok"])
        self.assertIn("A", res_r["failed_files"])
        self.assertEqual(self.store.get_drive_sync_file("A")["modified_time"], "2026-12-01T00:00:00Z")

        # 3. Account change refuses to touch prior account index (derived from trusted auth identity).
        with mock.patch.object(ws_auth, "get_connected_account_id", return_value="acct-2"), \
                mock.patch("assistant.workspace.drive_indexer.list_drive_files", return_value=updated), \
                mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=None):
            res_ac = self.indexer.sync_drive_index(limit=50)
        self.assertFalse(res_ac["ok"])
        self.assertEqual(res_ac["status"], "account_changed")
        self.assertEqual({r["file_id"] for r in self.store.list_drive_sync_files()}, {"A", "B"})

        # 4. Cancellation stops cleanly without deleting cached files.
        with mock.patch("assistant.workspace.result.is_cancelled", return_value=True):
            res_c = self.indexer.sync_drive_index(limit=50)
        self.assertEqual(res_c["status"], "cancelled")
        self.assertEqual({r["file_id"] for r in self.store.list_drive_sync_files()}, {"A", "B"})

        # 5. Authoritative deletion removes ONLY explicitly missing/deleted file B once vector delete succeeds.
        complete = WorkspaceList(
            [{"id": "A", "name": "DocA.txt", "mimeType": "text/plain", "modifiedTime": "2026-12-01T00:00:00Z"}],
            live=True, demo=False, ok=True, status="live",
        )
        ok_col = mock.MagicMock()
        with mock.patch.object(ws_auth, "get_connected_account_id", return_value="acct-1"), \
                mock.patch("assistant.workspace.drive_indexer.list_drive_files", return_value=complete), \
                mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=ok_col):
            res_d = self.indexer.sync_drive_index(limit=50, authoritative_delete=True)
        self.assertTrue(res_d["ok"])
        self.assertEqual(res_d["deleted"], 1)
        self.assertEqual({r["file_id"] for r in self.store.list_drive_sync_files()}, {"A"})

    def test_fallback_remote_reads_bounded_across_1_20_100_1000_records(self):
        for count in (1, 20, 100, 1000):
            with self.subTest(count=count):
                tmp = tempfile.mkdtemp(prefix=f"alina-rc6-scale-{count}-")
                st = ControlStore(Path(tmp) / "c.db")
                try:
                    idx = DriveSemanticIndexer(store=st)
                    for i in range(count):
                        st.save_drive_sync_file(
                            file_id=f"s-{i}", name=f"File_{i}.txt", mime_type="text/plain",
                            modified_time="2026-12-01T00:00:00Z", last_indexed_at=1.0, chunk_count=1,
                            account_id="acct-1",
                        )
                    with mock.patch.object(ws_auth, "get_connected_account_id", return_value="acct-1"), \
                            mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=None), \
                            mock.patch("assistant.workspace.drive_indexer.read_drive_file",
                                       return_value={"ok": True, "content": "miss"}) as rdf:
                        idx.semantic_search("no_such_token", limit=1)
                        self.assertEqual(rdf.call_count, 0)
                        idx.semantic_search("no_such_token", limit=1, allow_remote_fetch=True, max_fallback_reads=3)
                        self.assertLessEqual(rdf.call_count, min(count, 3))
                finally:
                    st.close()
                    shutil.rmtree(tmp, ignore_errors=True)


class RC6_05_06_CredentialRedactionTests(unittest.TestCase):
    def test_json_quoted_spaces_and_multiline_private_key_redacted(self):
        payload = (
            '{"password": "my secret pass with spaces"}\n'
            'api_key="tok with spaces 123"\n'
            '-----BEGIN RSA PRIVATE KEY-----\n'
            'MIIEowIBAAKCAQEA1234567890abcdef\n'
            'SECONDLINEOFPEMBODY9876543210\n'
            '-----END RSA PRIVATE KEY-----\n'
            'Ordinary note: keep password policy brief.\n'
        )
        redacted, had = memory._redact_secret_values(payload)
        self.assertTrue(had)
        self.assertNotIn("my secret pass with spaces", redacted)
        self.assertNotIn("tok with spaces 123", redacted)
        self.assertNotIn("MIIEowIBAAKCAQEA1234567890abcdef", redacted)
        self.assertNotIn("SECONDLINEOFPEMBODY9876543210", redacted)
        self.assertIn("Ordinary note: keep password policy brief.", redacted)

        # Drive semantic_search fallback must also redact returned snippets.
        tmp = tempfile.mkdtemp(prefix="alina-rc6-ext-snip-")
        store = ControlStore(Path(tmp) / "control.db")
        try:
            idx = DriveSemanticIndexer(store=store)
            store.save_drive_sync_file(
                file_id="s-1", name="CredsNotes.txt", mime_type="text/plain",
                modified_time="2026-12-01T00:00:00Z", last_indexed_at=1.0, chunk_count=1,
                account_id="acct-1",
            )
            with mock.patch.object(ws_auth, "get_connected_account_id", return_value="acct-1"), \
                    mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=None), \
                    mock.patch("assistant.workspace.drive_indexer.read_drive_file",
                               return_value={"id": "s-1", "content": 'deploy {"password": "leak me please"}'}):
                hits = idx.semantic_search("CredsNotes", limit=1, allow_remote_fetch=True)
            self.assertEqual(len(hits), 1)
            self.assertNotIn("leak me please", hits[0]["snippet"])
        finally:
            store.close()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_redaction_fails_closed_and_handles_unclosed_pem_spanning_chunks(self):
        from assistant import secret_redaction
        unclosed = ("prefix " * 120) + "-----BEGIN PRIVATE KEY-----\nMIIE" + ("A" * 800)
        cleaned, changed = secret_redaction.sanitize_text(unclosed)
        self.assertTrue(changed)
        self.assertNotIn("MIIE", cleaned)
        with mock.patch.object(secret_redaction, "_PEM_PRIVATE_KEY_RE") as bad_re:
            bad_re.subn.side_effect = RuntimeError("regex failure")
            fb_text, fb_changed = secret_redaction.sanitize_text("secret=topsecret123")
        self.assertEqual(fb_text, "[REDACTED_ERROR]")
        self.assertTrue(fb_changed)


class RC6_07_09_MemoryCacheAndBudgetTests(unittest.TestCase):
    def test_concurrent_invalidation_never_caches_stale_result(self):
        entered_query = threading.Event()
        release_query = threading.Event()
        state = {"rows": {"1": ("Secret remembered fact", {"session_id": "", "superseded": False})}}

        class _RaceCol:
            def count(self):
                return len(state["rows"])

            def query(self, query_texts, n_results=3):
                entered_query.set()
                release_query.wait(timeout=3)
                return {
                    "documents": [["Secret remembered fact"]],
                    "distances": [[0.1]],
                    "metadatas": [[{"session_id": "", "superseded": False}]],
                }

        col = _RaceCol()
        out_holder = {}
        with mock.patch.object(memory, "_memory_enabled", True), \
                mock.patch.object(memory, "memory_collection", col):
            memory._bump_cache()
            t = threading.Thread(target=lambda: out_holder.setdefault(
                "first", memory.get_relevant_memories_text("secret", n_results=3)))
            t.start()
            self.assertTrue(entered_query.wait(timeout=3))
            # Concurrent forget empties store and bumps generation before query returns.
            state["rows"].clear()
            memory._bump_cache()
            release_query.set()
            t.join(timeout=3)
            after = memory.get_relevant_memories_text("secret", n_results=3)
        self.assertNotIn("Secret remembered fact", after)

    def test_max_chars_budget_enforced_strictly_including_first_entry(self):
        long_fact = "A" * 1000

        class _LongCol:
            def count(self):
                return 1

            def query(self, query_texts, n_results=3):
                return {
                    "documents": [[long_fact]],
                    "distances": [[0.1]],
                    "metadatas": [[{"session_id": "", "superseded": False}]],
                }

        with mock.patch.object(memory, "_memory_enabled", True), \
                mock.patch.object(memory, "memory_collection", _LongCol()):
            memory._bump_cache()
            res = memory.get_relevant_memories_text("aaa", n_results=3, max_chars=64)
            zero = memory.get_relevant_memories_text("aaa", n_results=3, max_chars=0)
        self.assertLessEqual(len(res), 64, f"Exceeded max_chars=64 with len={len(res)}")
        self.assertEqual(zero, "")

        with mock.patch.object(memory, "_memory_enabled", True), \
                mock.patch.object(memory, "document_collection", _LongCol()):
            doc_res = memory.query_document("aaa", n_results=3, max_chars=64)
        self.assertLessEqual(len(doc_res), 64, f"query_document exceeded max_chars=64 with len={len(doc_res)}")


class RC6_10_UnverifiedEmailStatusTests(unittest.TestCase):
    def test_unverified_live_gmail_send_returns_submitted_not_sent(self):
        fake_svc = mock.MagicMock()
        fake_svc.users().messages().send().execute.return_value = {"id": "msg-123"}
        fake_svc.users().messages().get().execute.return_value = {"id": "msg-123", "labelIds": ["INBOX"]}
        with mock.patch("assistant.workspace.gmail.get_google_service", return_value=fake_svc):
            res = ws_gmail.send_email("bob@example.com", "Hi", "Body")
        self.assertTrue(res["ok"])
        self.assertTrue(res["live"])
        self.assertFalse(res["verified"])
        self.assertEqual(res["status"], "submitted")
        ar = from_legacy("send_email", res)
        self.assertEqual(ar.status, ActionStatus.SUCCEEDED)
        self.assertEqual(ar.verification, Verification.REPORTED)

        # API route must report "submitted" and NOT log "Sent an email".
        from fastapi.testclient import TestClient
        from assistant.api.app import create_app
        from assistant.api.auth import ApiSecurity

        tmp = tempfile.mkdtemp(prefix="alina-rc6-ext-api-")
        store = ControlStore(Path(tmp) / "control.db")
        try:
            plane = ControlPlane(store=store)
            sec = ApiSecurity(store, trust_local=True, trusted_hosts=("testclient", "127.0.0.1"))
            client = TestClient(create_app(control=plane, security=sec))
            with mock.patch("assistant.workspace.gmail.get_google_service", return_value=fake_svc):
                payload = {"to": "bob@example.com", "subject": "Hi", "body": "Body"}
                client.post("/api/google/gmail/send", json=payload)
                for a in plane.list_approvals(pending_only=True):
                    plane.resolve_approval(a.id, True)
                resp = client.post("/api/google/gmail/send", json=payload)
            body = resp.json()
            self.assertEqual(body["status"], "submitted")
            events = [e.message for e in plane.store.list_events()]
            self.assertFalse(any(m.startswith("Sent an email to") for m in events))
        finally:
            store.close()
            shutil.rmtree(tmp, ignore_errors=True)


class RC6_13_ManifestIsolationDetectorTests(unittest.TestCase):
    def test_manifest_diff_detects_create_modify_and_delete(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "run_tests_mod", Path(__file__).resolve().parents[1] / "scripts" / "run_tests.py"
        )
        rt = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(rt)
        with tempfile.TemporaryDirectory(prefix="alina-rc6-ext-man-") as td:
            root = Path(td)
            (root / "keep.txt").write_text("v1", encoding="utf-8")
            (root / "gone.txt").write_text("bye", encoding="utf-8")
            before = rt.directory_manifest(root)
            (root / "keep.txt").write_text("v2", encoding="utf-8")
            (root / "gone.txt").unlink()
            (root / "added.txt").write_text("new", encoding="utf-8")
            after = rt.directory_manifest(root)
            diff = rt.diff_directory_manifests(before, after, ignore={"test_history.json"})
            self.assertIn("added.txt", diff["added"])
            self.assertIn("keep.txt", diff["modified"])
            self.assertIn("gone.txt", diff["deleted"])


if __name__ == "__main__":
    unittest.main()
