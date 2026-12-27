"""RC6 Final Bounded Integrity Corrections regression suite (DEF-53..DEF-58).

100% isolated: synthetic Google accounts, temp SQLite DBs, fake vector
collections, FastAPI TestClient against temporary ControlPlane, zero live
network/cloud/account/owner data.
"""
from __future__ import annotations

import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from assistant import agent_tools, execution_result, guard, secret_redaction
from assistant.api.routes_workspace import register_workspace_routes
from assistant.control import secrets as control_secrets
from assistant.control.service import ControlPlane
from assistant.control.store import ControlStore
from assistant.execution_result import ActionStatus, Verification, from_legacy
from assistant.workspace import auth as ws_auth
from assistant.workspace import drive_indexer as di_mod
from assistant.workspace.drive_indexer import DriveSemanticIndexer
from assistant.workspace.gateway import WorkspaceGateway
from assistant.workspace.result import WorkspaceList
from scripts import run_tests as runner


class _InMemoryChroma:
    """Minimal fake ChromaDB collection tracking documents and metadata."""

    def __init__(self, *, fail_upsert=False, fail_delete=False, fail_tail_delete=False):
        self.rows: dict[str, dict] = {}
        self.upsert_calls = 0
        self.delete_calls = 0
        self.fail_upsert = fail_upsert
        self.fail_delete = fail_delete
        self.fail_tail_delete = fail_tail_delete

    def count(self) -> int:
        return len(self.rows)

    def upsert(self, documents, ids, metadatas):
        self.upsert_calls += 1
        if self.fail_upsert:
            raise RuntimeError("chromadb upsert failed")
        for cid, doc, meta in zip(ids, documents, metadatas):
            self.rows[cid] = {"doc": doc, "meta": dict(meta)}

    def delete(self, where=None, ids=None):
        self.delete_calls += 1
        if self.fail_delete:
            raise RuntimeError("chromadb delete failed")
        if ids is not None:
            if self.fail_tail_delete:
                raise RuntimeError("chromadb tail delete failed")
            for cid in ids:
                self.rows.pop(cid, None)
            return
        if where:
            def _matches(meta):
                if "$and" in where:
                    return all(_clause_match(meta, c) for c in where["$and"])
                return _clause_match(meta, where)

            def _clause_match(meta, clause):
                for k, cond in clause.items():
                    if isinstance(cond, dict) and "$eq" in cond:
                        if meta.get(k) != cond["$eq"]:
                            return False
                    elif meta.get(k) != cond:
                        return False
                return True

            for cid in [k for k, v in list(self.rows.items()) if _matches(v["meta"])]:
                self.rows.pop(cid, None)

    def query(self, query_texts, n_results=5, where=None):
        items = list(self.rows.items())
        if where:
            def _clause_match(meta, clause):
                if "$and" in clause:
                    return all(_clause_match(meta, c) for c in clause["$and"])
                for k, cond in clause.items():
                    if isinstance(cond, dict) and "$eq" in cond:
                        if meta.get(k) != cond["$eq"]:
                            return False
                    elif meta.get(k) != cond:
                        return False
                return True

            items = [(k, v) for k, v in items if _clause_match(v["meta"], where)]
        q = (query_texts[0] or "").lower()
        scored = []
        for cid, v in items:
            dist = 0.1 if q in v["doc"].lower() or q in str(v["meta"].get("name", "")).lower() else 0.8
            scored.append((dist, v["doc"], v["meta"]))
        scored.sort(key=lambda x: x[0])
        top = scored[:n_results]
        return {
            "documents": [[x[1] for x in top]],
            "metadatas": [[x[2] for x in top]],
            "distances": [[x[0] for x in top]],
        }


def _fake_drive_service(email: str, perm_id: str):
    svc = mock.MagicMock()
    svc.about().get().execute.return_value = {
        "user": {"emailAddress": email, "permissionId": perm_id}
    }
    return svc


class Section1_PersistentAccountIsolationTests(unittest.TestCase):
    """DEF-53: Durable account ownership across restarts, gateway, and API routes."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="alina-rc6f-acct-")
        self.db_path = Path(self.tmp) / "control.db"
        self.col = _InMemoryChroma()
        ws_auth._services_cache.clear()
        ws_auth._account_id_cache.clear() if hasattr(ws_auth, "_account_id_cache") else None

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_account_b_after_restart_never_sees_account_a_and_cannot_overwrite(self):
        svc_a = _fake_drive_service("alice@example.com", "perm-a")
        svc_b = _fake_drive_service("bob@example.com", "perm-b")
        files_a = WorkspaceList(
            [{"id": "file-a", "name": "AliceSecret.txt", "mimeType": "text/plain",
              "modifiedTime": "2026-12-01T00:00:00Z", "content": "Alice quarterly launch codename ORION"}],
            live=True, demo=False, ok=True, status="live",
        )
        files_b = WorkspaceList(
            [{"id": "file-b", "name": "BobNotes.txt", "mimeType": "text/plain",
              "modifiedTime": "2026-12-02T00:00:00Z", "content": "Bob roadmap notes"}],
            live=True, demo=False, ok=True, status="live",
        )

        # Index under Account A with first indexer instance.
        store1 = ControlStore(self.db_path)
        idx1 = DriveSemanticIndexer(store=store1)
        with mock.patch.object(ws_auth, "get_google_service", return_value=svc_a), \
                mock.patch("assistant.workspace.drive_indexer.list_drive_files", return_value=files_a), \
                mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=self.col):
            res_a = idx1.sync_drive_index()
        self.assertTrue(res_a["ok"])
        self.assertEqual(res_a["indexed"], 1)
        store1.close()

        # Simulate restart: brand-new ControlStore + DriveSemanticIndexer under Account B.
        if hasattr(ws_auth, "_account_id_cache"):
            ws_auth._account_id_cache.clear()
        store2 = ControlStore(self.db_path)
        idx2 = DriveSemanticIndexer(store=store2)
        try:
            with mock.patch.object(ws_auth, "get_google_service", return_value=svc_b), \
                    mock.patch("assistant.workspace.drive_indexer.list_drive_files", return_value=files_b), \
                    mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=self.col):
                res_b = idx2.sync_drive_index()
                self.assertFalse(res_b["ok"])
                self.assertEqual(res_b["status"], "account_changed")

                # Semantic search under Account B (Chroma + keyword fallback) MUST NOT return Alice's text.
                hits_chroma = idx2.semantic_search("ORION", limit=5)
                self.assertEqual(hits_chroma, [])

                with mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=None):
                    hits_kw = idx2.semantic_search("AliceSecret", limit=5)
                self.assertEqual(hits_kw, [])

            # Disconnected (demo off): must NOT return Alice's cached text either.
            with mock.patch.object(ws_auth, "get_google_service", return_value=None), \
                    mock.patch("assistant.config.get_setting", side_effect=lambda k, d=None: False if k == "demo_commands_enabled" else d), \
                    mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=self.col):
                self.assertEqual(idx2.semantic_search("ORION", limit=5), [])
        finally:
            store2.close()

    def test_legacy_unowned_records_are_excluded_from_live_search(self):
        store = ControlStore(self.db_path)
        self.addCleanup(store.close)
        # Seed a legacy unowned SQLite row + unowned vector chunk.
        store.save_drive_sync_file(
            file_id="legacy-1", name="LegacyNotes.txt", mime_type="text/plain",
            modified_time="2026-10-01T00:00:00Z", last_indexed_at=1.0, chunk_count=1,
        )
        self.col.upsert(
            documents=["Legacy unowned text ZEPHYR"],
            ids=["drive_legacy-1_chunk_0"],
            metadatas=[{"file_id": "legacy-1", "name": "LegacyNotes.txt", "mime_type": "text/plain"}],
        )
        svc_a = _fake_drive_service("alice@example.com", "perm-a")
        idx = DriveSemanticIndexer(store=store)
        with mock.patch.object(ws_auth, "get_google_service", return_value=svc_a), \
                mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=self.col):
            self.assertEqual(idx.semantic_search("ZEPHYR", limit=5), [])
            with mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=None):
                self.assertEqual(idx.semantic_search("LegacyNotes", limit=5), [])

    def test_gateway_and_api_routes_enforce_account_ownership(self):
        store = ControlStore(self.db_path)
        plane = ControlPlane(store=store)
        self.addCleanup(plane.close)
        idx = DriveSemanticIndexer(store=store)
        gw = WorkspaceGateway()
        gw._capabilities["google.drive.sync"] = idx.sync_drive_index
        gw._capabilities["google.drive.semantic_search"] = idx.semantic_search
        gw._capabilities["google.drive.export"] = idx.export_to_drive

        app = FastAPI()
        register_workspace_routes(app, plane)
        client = TestClient(app)

        svc_a = _fake_drive_service("alice@example.com", "perm-a")
        svc_b = _fake_drive_service("bob@example.com", "perm-b")
        files_a = WorkspaceList(
            [{"id": "ga", "name": "AliceAPI.txt", "mimeType": "text/plain",
              "modifiedTime": "2026-12-01T00:00:00Z", "content": "Secret project TITAN"}],
            live=True, demo=False, ok=True, status="live",
        )
        with mock.patch("assistant.workspace.gateway.gateway", gw), \
                mock.patch.object(ws_auth, "get_google_service", return_value=svc_a), \
                mock.patch.object(ws_auth, "is_workspace_live", return_value=True), \
                mock.patch("assistant.workspace.drive_indexer.list_drive_files", return_value=files_a), \
                mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=self.col):
            r_sync = client.post("/api/google/drive/sync")
            self.assertEqual(r_sync.status_code, 200)
            self.assertEqual(r_sync.json()["status"], "success")

        with mock.patch("assistant.workspace.gateway.gateway", gw), \
                mock.patch.object(ws_auth, "get_google_service", return_value=svc_b), \
                mock.patch.object(ws_auth, "is_workspace_live", return_value=True), \
                mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=self.col):
            r_search = client.get("/api/google/drive/semantic-search", params={"query": "TITAN"})
            self.assertEqual(r_search.status_code, 200)
            self.assertEqual(r_search.json()["items"], [])


class Section2_DemoPersistenceIsolationTests(unittest.TestCase):
    """DEF-54: Demo export/sync never mutate persistent live indexes or cross-contaminate search."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="alina-rc6f-demo-")
        self.db_path = Path(self.tmp) / "control.db"
        self.col = _InMemoryChroma()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_demo_export_never_writes_persistent_vector_or_sqlite(self):
        store = ControlStore(self.db_path)
        idx = DriveSemanticIndexer(store=store)
        try:
            demo_upload = {
                "id": "mock_demo_99", "name": "DemoDeck.txt", "mimeType": "text/plain",
                "live": False, "demo": True, "ok": True, "status": "demo",
                "notice": "[Demo Mode] simulated upload",
            }
            with mock.patch("assistant.workspace.drive_indexer.upload_drive_file", return_value=demo_upload), \
                    mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=self.col), \
                    mock.patch.object(ws_auth, "get_google_service", return_value=None), \
                    mock.patch("assistant.config.get_setting", side_effect=lambda k, d=None: True if k == "demo_commands_enabled" else d):
                res = idx.export_to_drive("DemoDeck.txt", "Synthetic demo text NEBULA")
            self.assertTrue(res["demo"])
            self.assertFalse(res["live"])
            self.assertEqual(self.col.upsert_calls, 0, "Demo export must NEVER upsert persistent ChromaDB")
            self.assertEqual(store.list_drive_sync_files(include_legacy=True), [], "Demo export must NEVER write live SQLite")
            self.assertEqual(res["chunks_persisted"], 0)

            # Demo search finds demo doc; live search never sees it; restart clears ephemeral demo.
            with mock.patch.object(ws_auth, "get_google_service", return_value=None), \
                    mock.patch("assistant.config.get_setting", side_effect=lambda k, d=None: True if k == "demo_commands_enabled" else d), \
                    mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=self.col):
                demo_hits = idx.semantic_search("NEBULA", limit=5)
            self.assertEqual(len(demo_hits), 1)

            svc_a = _fake_drive_service("alice@example.com", "perm-a")
            with mock.patch.object(ws_auth, "get_google_service", return_value=svc_a), \
                    mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=self.col):
                self.assertEqual(idx.semantic_search("NEBULA", limit=5), [])
        finally:
            store.close()

        # After restart, new indexer sees zero demo remnants.
        store2 = ControlStore(self.db_path)
        idx2 = DriveSemanticIndexer(store=store2)
        try:
            with mock.patch.object(ws_auth, "get_google_service", return_value=None), \
                    mock.patch("assistant.config.get_setting", side_effect=lambda k, d=None: True if k == "demo_commands_enabled" else d), \
                    mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=self.col):
                self.assertEqual(idx2.semantic_search("NEBULA", limit=5), [])
        finally:
            store2.close()

    def test_demo_search_never_returns_live_documents(self):
        store = ControlStore(self.db_path)
        idx = DriveSemanticIndexer(store=store)
        self.addCleanup(store.close)
        svc_a = _fake_drive_service("alice@example.com", "perm-a")
        files_a = WorkspaceList(
            [{"id": "live-1", "name": "LivePrivate.txt", "mimeType": "text/plain",
              "modifiedTime": "2026-12-01T00:00:00Z", "content": "Private live text QUASAR"}],
            live=True, demo=False, ok=True, status="live",
        )
        with mock.patch.object(ws_auth, "get_google_service", return_value=svc_a), \
                mock.patch("assistant.workspace.drive_indexer.list_drive_files", return_value=files_a), \
                mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=self.col):
            idx.sync_drive_index()

        # Now disconnected with demo enabled: demo search must NEVER see QUASAR.
        with mock.patch.object(ws_auth, "get_google_service", return_value=None), \
                mock.patch("assistant.config.get_setting", side_effect=lambda k, d=None: True if k == "demo_commands_enabled" else d), \
                mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=self.col):
            self.assertEqual(idx.semantic_search("QUASAR", limit=5), [])


class Section3_PersistenceCountersAndDeletionTests(unittest.TestCase):
    """DEF-55: Accurate metadata_only counters and durable pending_delete on vector failures."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="alina-rc6f-del-")
        self.db_path = Path(self.tmp) / "control.db"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_unavailable_chromadb_reports_metadata_only_and_zero_persisted_chunks(self):
        store = ControlStore(self.db_path)
        idx = DriveSemanticIndexer(store=store)
        self.addCleanup(store.close)
        svc_a = _fake_drive_service("alice@example.com", "perm-a")
        upload_mock = mock.MagicMock(return_value={
            "id": "up-1", "name": "Report.txt", "mimeType": "text/plain",
            "live": True, "demo": False, "ok": True, "status": "created",
        })
        with mock.patch.object(ws_auth, "get_google_service", return_value=svc_a), \
                mock.patch("assistant.workspace.drive_indexer.upload_drive_file", upload_mock), \
                mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=None):
            res = idx.export_to_drive("Report.txt", "Real report content needing indexing.")
        self.assertEqual(upload_mock.call_count, 1)
        self.assertTrue(res["uploaded"])
        self.assertFalse(res["indexed"])
        self.assertEqual(res["status"], "metadata_only")
        self.assertEqual(res["chunks_generated"], 1)
        self.assertEqual(res["chunks_persisted"], 0)
        self.assertEqual(res["chunks_indexed"], 0)

        files = WorkspaceList(
            [{"id": "s-1", "name": "SyncDoc.txt", "mimeType": "text/plain",
              "modifiedTime": "2026-12-01T00:00:00Z", "content": "Sync text without vector db."}],
            live=True, demo=False, ok=True, status="live",
        )
        with mock.patch.object(ws_auth, "get_google_service", return_value=svc_a), \
                mock.patch("assistant.workspace.drive_indexer.list_drive_files", return_value=files), \
                mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=None):
            sres = idx.sync_drive_index()
        self.assertEqual(sres["chunks_generated"], 1)
        self.assertEqual(sres["chunks_persisted"], 0)
        self.assertEqual(sres["status"], "metadata_only")

    def test_failed_vector_deletion_keeps_pending_delete_hides_from_search_and_retries_after_restart(self):
        svc_a = _fake_drive_service("alice@example.com", "perm-a")
        col_ok = _InMemoryChroma()
        store1 = ControlStore(self.db_path)
        idx1 = DriveSemanticIndexer(store=store1)
        initial = WorkspaceList(
            [{"id": "d-1", "name": "ToDelete.txt", "mimeType": "text/plain",
              "modifiedTime": "2026-12-01T00:00:00Z", "content": "Ephemeral delete target PULSAR"}],
            live=True, demo=False, ok=True, status="live",
        )
        with mock.patch.object(ws_auth, "get_google_service", return_value=svc_a), \
                mock.patch("assistant.workspace.drive_indexer.list_drive_files", return_value=initial), \
                mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=col_ok):
            idx1.sync_drive_index()

        # Both vector delete attempts fail.
        col_fail = _InMemoryChroma(fail_delete=True)
        col_fail.rows = dict(col_ok.rows)
        empty_live = WorkspaceList([], live=True, demo=False, ok=True, status="live")
        with mock.patch.object(ws_auth, "get_google_service", return_value=svc_a), \
                mock.patch("assistant.workspace.drive_indexer.list_drive_files", return_value=empty_live), \
                mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=col_fail):
            del_res = idx1.sync_drive_index(authoritative_delete=True)
        self.assertFalse(del_res["ok"])
        self.assertEqual(del_res["deleted"], 0)
        self.assertIn("d-1", del_res["failed_deletions"])
        rec = store1.get_drive_sync_file("d-1")
        self.assertIsNotNone(rec, "Metadata must be preserved as pending_delete until vector deletion succeeds")
        self.assertEqual(rec["pending_delete"], 1)

        # Must NOT remain searchable as active content.
        with mock.patch.object(ws_auth, "get_google_service", return_value=svc_a), \
                mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=col_fail):
            self.assertEqual(idx1.semantic_search("PULSAR", limit=5), [])
            with mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=None):
                self.assertEqual(idx1.semantic_search("ToDelete", limit=5), [])
        store1.close()

        # Restart with working vector store: pending_delete retries and completes!
        store2 = ControlStore(self.db_path)
        idx2 = DriveSemanticIndexer(store=store2)
        col_retry = _InMemoryChroma()
        col_retry.rows = dict(col_fail.rows)
        try:
            with mock.patch.object(ws_auth, "get_google_service", return_value=svc_a), \
                    mock.patch("assistant.workspace.drive_indexer.list_drive_files", return_value=empty_live), \
                    mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=col_retry):
                retry_res = idx2.sync_drive_index()
            self.assertTrue(retry_res["ok"])
            self.assertEqual(retry_res["deleted"], 1)
            self.assertIsNone(store2.get_drive_sync_file("d-1"))
            self.assertEqual(col_retry.count(), 0)
        finally:
            store2.close()

    def test_stale_tail_chunk_cleanup_failure_reports_partial(self):
        svc_a = _fake_drive_service("alice@example.com", "perm-a")
        store = ControlStore(self.db_path)
        idx = DriveSemanticIndexer(store=store)
        self.addCleanup(store.close)
        col = _InMemoryChroma()
        long_text = ("Paragraph of alpha text. " * 40) + "\n\n" + ("Second block of beta text. " * 40)
        v1 = WorkspaceList(
            [{"id": "t-1", "name": "Shrink.txt", "mimeType": "text/plain",
              "modifiedTime": "2026-12-01T00:00:00Z", "content": long_text}],
            live=True, demo=False, ok=True, status="live",
        )
        with mock.patch.object(ws_auth, "get_google_service", return_value=svc_a), \
                mock.patch("assistant.workspace.drive_indexer.list_drive_files", return_value=v1), \
                mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=col):
            r1 = idx.sync_drive_index()
        self.assertGreater(r1["chunks_persisted"], 1)

        col.fail_tail_delete = True
        v2 = WorkspaceList(
            [{"id": "t-1", "name": "Shrink.txt", "mimeType": "text/plain",
              "modifiedTime": "2026-12-02T00:00:00Z", "content": "Short updated content."}],
            live=True, demo=False, ok=True, status="live",
        )
        with mock.patch.object(ws_auth, "get_google_service", return_value=svc_a), \
                mock.patch("assistant.workspace.drive_indexer.list_drive_files", return_value=v2), \
                mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=col):
            r2 = idx.sync_drive_index()
        self.assertFalse(r2["ok"])
        self.assertEqual(r2["status"], "partial")
        self.assertIn("t-1", r2["stale_cleanup_failed"])


class Section4_ExecutionResultEdgeCaseTests(unittest.TestCase):
    """DEF-56: waiting_approval, truncated/oversized JSON starting with 'message'."""

    def test_waiting_approval_and_truncated_or_oversized_json_never_succeed(self):
        truncated = '{"message":"' + ("x" * 100) + '","ok":false'
        oversized = '{"message":"' + ("x" * (execution_result.MAX_STRUCTURED_TEXT_LEN + 500)) + '","ok":false}'
        cases = [
            ({"status": "waiting_approval"}, ActionStatus.APPROVAL_REQUIRED),
            ('{"status": "waiting_approval"}', ActionStatus.APPROVAL_REQUIRED),
            ({"ok": True, "status": "waiting_approval"}, ActionStatus.APPROVAL_REQUIRED),
            (truncated, ActionStatus.UNCERTAIN),
            (oversized, ActionStatus.UNCERTAIN),
        ]
        for val, expected in cases:
            with self.subTest(expected=expected, val_preview=str(val)[:50]):
                ar = from_legacy("google_send", val)
                self.assertEqual(ar.status, expected)
                self.assertFalse(ar.recordable_success)
                self.assertFalse(agent_tools._result_ok(val))

        # Ordinary natural prose remains unaffected.
        ok_ar = from_legacy("note", "Here is the message summary you asked for.")
        self.assertEqual(ok_ar.status, ActionStatus.SUCCEEDED)


class Section5_CredentialSanitationTests(unittest.TestCase):
    """DEF-57: Numeric JSON creds redacted, harmless numbers kept, vault failure fails closed."""

    def test_numeric_json_pin_redacted_while_harmless_numbers_preserved(self):
        cleaned, changed = secret_redaction.sanitize_text('{"pin":1234,"otp":987654,"port":8080,"count":42}')
        self.assertTrue(changed)
        self.assertNotIn("1234", cleaned)
        self.assertNotIn("987654", cleaned)
        self.assertIn('"port":8080', cleaned)
        self.assertIn('"count":42', cleaned)

    def test_uninitialized_vault_allowed_but_initialized_vault_error_fails_closed(self):
        # Intentionally uninitialized vault (store=None): normal sanitization succeeds.
        with mock.patch.object(control_secrets, "_shared_store", None):
            cleaned, changed = secret_redaction.sanitize_text("Normal project update.")
        self.assertEqual(cleaned, "Normal project update.")
        self.assertFalse(changed)

        # Initialized vault whose redact() raises: MUST fail closed!
        broken_store = mock.MagicMock()
        broken_store.redact.side_effect = RuntimeError("vault corrupt")
        with mock.patch.object(control_secrets, "_shared_store", broken_store):
            cleaned2, changed2 = secret_redaction.sanitize_text("Sensitive payload value")
        self.assertEqual(cleaned2, "[REDACTED_ERROR]")
        self.assertTrue(changed2)


class Section6_CompleteTestIsolationTests(unittest.TestCase):
    """DEF-58: run_tests.py consumes added, modified, AND deleted recursive manifest entries."""

    def test_isolation_evaluator_catches_nested_create_modify_same_size_delete_and_allows_history(self):
        tmp = Path(tempfile.mkdtemp(prefix="alina-rc6f-iso-"))
        try:
            nested = tmp / "sub" / "nested.json"
            nested.parent.mkdir(parents=True, exist_ok=True)
            nested.write_text("aaaa", encoding="utf-8")
            (tmp / "test_history.json").write_text("[]", encoding="utf-8")

            before = runner.directory_manifest(tmp)

            # Intentional test_history.json update only -> OK.
            (tmp / "test_history.json").write_text('[{"ok":true}]', encoding="utf-8")
            after_ok = runner.directory_manifest(tmp)
            diff_ok = runner.diff_directory_manifests(
                before, after_ok, ignore=runner.ALLOWED_DATA_NAMES | {"test_history.json"},
            )
            ev_ok = runner.evaluate_isolation_diff(diff_ok, config_changed=False)
            self.assertTrue(ev_ok["ok"])

            # Same-size nested modification -> FAIL.
            nested.write_text("bbbb", encoding="utf-8")
            # Nested creation -> FAIL.
            created = tmp / "sub" / "new_file.txt"
            created.write_text("x", encoding="utf-8")
            after_mut = runner.directory_manifest(tmp)
            diff_mut = runner.diff_directory_manifests(
                before, after_mut, ignore=runner.ALLOWED_DATA_NAMES | {"test_history.json"},
            )
            ev_mut = runner.evaluate_isolation_diff(diff_mut, config_changed=False)
            self.assertFalse(ev_mut["ok"])
            self.assertIn("sub/nested.json", ev_mut["unexpected_modified"])
            self.assertIn("sub/new_file.txt", ev_mut["unexpected_added"])

            # Nested deletion -> FAIL.
            nested.unlink()
            after_del = runner.directory_manifest(tmp)
            diff_del = runner.diff_directory_manifests(
                before, after_del, ignore=runner.ALLOWED_DATA_NAMES | {"test_history.json"},
            )
            ev_del = runner.evaluate_isolation_diff(diff_del, config_changed=False)
            self.assertFalse(ev_del["ok"])
            self.assertIn("sub/nested.json", ev_del["unexpected_deleted"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
