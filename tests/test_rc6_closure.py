"""RC6 Closure regression suite (DEF-59 & DEF-60).

100% isolated: synthetic accounts, controlled threading barriers, fake Drive
services, in-memory vector collection, temp SQLite DBs, zero live calls.
"""
from __future__ import annotations

import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from assistant.control.store import ControlStore
from assistant.workspace import auth as ws_auth
from assistant.workspace import drive as ws_drive
from assistant.workspace.drive_indexer import DriveSemanticIndexer
from assistant.workspace.result import WorkspaceList


class _RecoveryChroma:
    """In-memory fake ChromaDB supporting get/upsert/delete/query for recovery tests."""

    def __init__(self, *, fail_tail_delete: bool = False):
        self.rows: dict[str, dict] = {}
        self.fail_tail_delete = fail_tail_delete

    def count(self) -> int:
        return len(self.rows)

    def upsert(self, documents, ids, metadatas):
        for cid, doc, meta in zip(ids, documents, metadatas):
            self.rows[cid] = {"doc": doc, "meta": dict(meta)}

    def get(self, where=None, ids=None):
        if ids is not None:
            found_ids = [i for i in ids if i in self.rows]
            return {
                "ids": found_ids,
                "documents": [self.rows[i]["doc"] for i in found_ids],
                "metadatas": [self.rows[i]["meta"] for i in found_ids],
            }
        matched = [(cid, v) for cid, v in self.rows.items() if _where_match(v["meta"], where)]
        return {
            "ids": [c for c, _ in matched],
            "documents": [v["doc"] for _, v in matched],
            "metadatas": [v["meta"] for _, v in matched],
        }

    def delete(self, where=None, ids=None):
        if ids is not None:
            if self.fail_tail_delete:
                raise RuntimeError("tail delete failure")
            for cid in ids:
                self.rows.pop(cid, None)
            return
        for cid in [k for k, v in list(self.rows.items()) if _where_match(v["meta"], where)]:
            self.rows.pop(cid, None)

    def query(self, query_texts, n_results=5, where=None):
        q = (query_texts[0] or "").lower()
        scored = []
        for cid, v in self.rows.items():
            if not _where_match(v["meta"], where):
                continue
            dist = 0.05 if q in v["doc"].lower() or q in str(v["meta"].get("name", "")).lower() else 0.85
            scored.append((dist, v["doc"], v["meta"]))
        scored.sort(key=lambda x: x[0])
        top = scored[:n_results]
        return {
            "documents": [[x[1] for x in top]],
            "metadatas": [[x[2] for x in top]],
            "distances": [[x[0] for x in top]],
        }


def _where_match(meta: dict, where: dict | None) -> bool:
    if not where:
        return True
    if "$and" in where:
        return all(_where_match(meta, clause) for clause in where["$and"])
    for key, cond in where.items():
        if isinstance(cond, dict) and "$eq" in cond:
            if meta.get(key) != cond["$eq"]:
                return False
        elif meta.get(key) != cond:
            return False
    return True


def _fake_drive_svc(email: str, perm_id: str, files=None, read_map=None):
    svc = mock.MagicMock()
    svc.about().get().execute.return_value = {"user": {"emailAddress": email, "permissionId": perm_id}}
    if files is not None:
        svc.files().list().execute.return_value = {"files": files, "nextPageToken": ""}
    if read_map is not None:
        def _get(fileId, fields=None):
            m = mock.MagicMock()
            meta = read_map[fileId]["meta"]
            m.execute.return_value = meta
            return m

        def _export(fileId, mimeType=None):
            m = mock.MagicMock()
            m.execute.return_value = read_map[fileId]["content"]
            return m

        svc.files().get.side_effect = _get
        svc.files().export.side_effect = _export
    return svc


class DEF59_AccountChangeDuringActiveOpTests(unittest.TestCase):
    """Auth generation & identity must stay consistent across active Drive ops."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="alina-def59-")
        self.db_path = Path(self.tmp) / "control.db"
        self.store = ControlStore(self.db_path)
        self.indexer = DriveSemanticIndexer(store=self.store)
        self.col = _RecoveryChroma()
        with ws_auth._lock:
            ws_auth._services_cache.clear()
            ws_auth._account_id_cache.clear()

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_account_switch_during_read_drive_file_aborts_commit_and_hides_foreign_text(self):
        state = {"acct": "acct_alpha"}
        files_a = WorkspaceList(
            [{"id": "doc-switch", "name": "Shared.txt", "mimeType": "text/plain",
              "modifiedTime": "2026-12-01T00:00:00Z"}],
            live=True, demo=False, ok=True, status="live",
        )

        def _read_with_switch(file_id: str):
            # Simulate account B taking over while read_drive_file is in flight.
            with ws_auth._lock:
                ws_auth._auth_generation += 1
                ws_auth._services_cache.clear()
                ws_auth._account_id_cache.clear()
            state["acct"] = "acct_beta"
            return {"ok": True, "live": True, "demo": False, "id": file_id,
                    "content": "FOREIGN BETA SECRET COBALT"}

        with mock.patch.object(ws_auth, "get_connected_account_id", side_effect=lambda: state["acct"]), \
                mock.patch("assistant.workspace.drive_indexer.list_drive_files", return_value=files_a), \
                mock.patch("assistant.workspace.drive_indexer.read_drive_file", side_effect=_read_with_switch), \
                mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=self.col):
            res = self.indexer.sync_drive_index()

        self.assertFalse(res["ok"])
        self.assertEqual(res["status"], "account_changed")
        self.assertEqual(self.col.count(), 0, "Foreign Account B content must NEVER be indexed")
        self.assertIsNone(self.store.get_drive_sync_file("doc-switch"))

        # Even if queried as Account A afterward, foreign content cannot appear.
        with mock.patch.object(ws_auth, "get_connected_account_id", return_value="acct_alpha"), \
                mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=self.col):
            self.assertEqual(self.indexer.semantic_search("COBALT", limit=5), [])

    def test_stale_service_is_never_cached_after_concurrent_auth_generation_change(self):
        entered_build = threading.Event()
        release_build = threading.Event()
        stale_service = object()

        def _slow_build(service_name, version, credentials=None, cache_discovery=False):
            entered_build.set()
            release_build.wait(timeout=2.0)
            return stale_service

        fake_creds = mock.MagicMock(valid=True)
        with mock.patch.object(ws_auth, "load_saved_credentials", return_value=fake_creds), \
                mock.patch("googleapiclient.discovery.build", side_effect=_slow_build):
            result_holder = {}
            t = threading.Thread(
                target=lambda: result_holder.setdefault("svc", ws_auth.get_google_service("drive", "v3"))
            )
            t.start()
            self.assertTrue(entered_build.wait(timeout=2.0))
            # Concurrent disconnect / credential rotation bumps generation.
            with ws_auth._lock:
                ws_auth._auth_generation += 1
                ws_auth._services_cache.clear()
                ws_auth._account_id_cache.clear()
            release_build.set()
            t.join(timeout=2.0)

        with ws_auth._lock:
            self.assertNotIn("drive_v3", ws_auth._services_cache)
        self.assertIsNone(result_holder["svc"], "Stale service built under prior auth generation must be discarded")

    def test_upload_with_midflight_account_change_never_retries_and_skips_local_commit(self):
        state = {"acct": "acct_alpha"}
        upload_calls = []

        def _upload(name, content, mime_type="text/plain"):
            upload_calls.append(name)
            with ws_auth._lock:
                ws_auth._auth_generation += 1
                ws_auth._services_cache.clear()
                ws_auth._account_id_cache.clear()
            state["acct"] = "acct_beta"
            return {"id": "up-race-1", "name": name, "mimeType": mime_type,
                    "live": True, "demo": False, "ok": True, "status": "created"}

        with mock.patch.object(ws_auth, "get_connected_account_id", side_effect=lambda: state["acct"]), \
                mock.patch("assistant.workspace.drive_indexer.upload_drive_file", side_effect=_upload), \
                mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=self.col):
            res = self.indexer.export_to_drive("Race.txt", "Data exported during switch")

        self.assertEqual(len(upload_calls), 1, "Remote write must NEVER be retried")
        self.assertTrue(res["uploaded"])
        self.assertFalse(res["indexed"])
        self.assertEqual(res["status"], "account_changed")
        self.assertEqual(self.col.count(), 0)
        self.assertIsNone(self.store.get_drive_sync_file("up-race-1"))

    def test_read_drive_file_rejects_midflight_auth_generation_change(self):
        def _switching_get(fileId, fields=None):
            m = mock.MagicMock()

            def _exec():
                with ws_auth._lock:
                    ws_auth._auth_generation += 1
                return {"id": fileId, "name": "Doc.txt", "mimeType": "application/vnd.google-apps.document"}

            m.execute.side_effect = _exec
            return m

        fake_svc = mock.MagicMock()
        fake_svc.files().get.side_effect = _switching_get
        fake_svc.files().export().execute.return_value = "FOREIGN CONTENT"
        with mock.patch.object(ws_drive, "get_google_service", return_value=fake_svc):
            out = ws_drive.read_drive_file("f-race")
        self.assertFalse(out["ok"])
        self.assertEqual(out["status"], "account_changed")
        self.assertEqual(out.get("content", ""), "")


class DEF60_VectorRecoveryAndStaleChunkTests(unittest.TestCase):
    """metadata_only/partial states retry on recovery without stale v1 or duplicates."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="alina-def60-")
        self.db_path = Path(self.tmp) / "control.db"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_v1_outage_v2_recovery_without_full_reindex_or_duplicates(self):
        acct = "acct_recover_1"
        col = _RecoveryChroma()
        store1 = ControlStore(self.db_path)
        idx1 = DriveSemanticIndexer(store=store1)

        # 1. Index v1 (2 chunks) while ChromaDB is healthy.
        v1_text = ("Version one OLDMARKER alpha paragraph. " * 20) + "\n\n" + ("Second old block. " * 20)
        v1 = WorkspaceList(
            [{"id": "doc-r1", "name": "Plan.txt", "mimeType": "text/plain",
              "modifiedTime": "2026-12-01T00:00:00Z", "content": v1_text}],
            live=True, demo=False, ok=True, status="live",
        )
        with mock.patch.object(ws_auth, "get_connected_account_id", return_value=acct), \
                mock.patch("assistant.workspace.drive_indexer.list_drive_files", return_value=v1), \
                mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=col):
            r1 = idx1.sync_drive_index()
        self.assertTrue(r1["ok"])
        self.assertGreaterEqual(r1["chunks_persisted"], 2)

        # 2. ChromaDB becomes unavailable; doc updates to shorter v2.
        v2 = WorkspaceList(
            [{"id": "doc-r1", "name": "Plan.txt", "mimeType": "text/plain",
              "modifiedTime": "2026-12-02T00:00:00Z", "content": "Version two NEWMARKER concise update."}],
            live=True, demo=False, ok=True, status="live",
        )
        with mock.patch.object(ws_auth, "get_connected_account_id", return_value=acct), \
                mock.patch("assistant.workspace.drive_indexer.list_drive_files", return_value=v2), \
                mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=None):
            r2 = idx1.sync_drive_index()
        self.assertEqual(r2["status"], "metadata_only")
        self.assertEqual(r2["chunks_persisted"], 0)
        self.assertEqual(store1.get_drive_sync_file("doc-r1")["sync_status"], "metadata_only")
        store1.close()

        # 3. Restart BEFORE recovery: stale v1 chunks must NOT be returned as current!
        store2 = ControlStore(self.db_path)
        idx2 = DriveSemanticIndexer(store=store2)
        try:
            with mock.patch.object(ws_auth, "get_connected_account_id", return_value=acct), \
                    mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=col):
                stale_hits = idx2.semantic_search("OLDMARKER", limit=5)
            self.assertEqual(stale_hits, [], "Stale v1 chunks must NOT appear when row is metadata_only")

            # 4. ChromaDB restored; run NORMAL incremental sync (same v2 timestamp, full_reindex=False).
            with mock.patch.object(ws_auth, "get_connected_account_id", return_value=acct), \
                    mock.patch("assistant.workspace.drive_indexer.list_drive_files", return_value=v2), \
                    mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=col):
                r3 = idx2.sync_drive_index(full_reindex=False)
            self.assertTrue(r3["ok"])
            self.assertEqual(r3["status"], "success")
            self.assertEqual(r3["updated"], 1)
            self.assertEqual(r3["chunks_persisted"], 1)
            self.assertEqual(col.count(), 1, "Stale tail chunks from v1 must be removed with zero duplicates")

            with mock.patch.object(ws_auth, "get_connected_account_id", return_value=acct), \
                    mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=col):
                old_hits = idx2.semantic_search("OLDMARKER", limit=5)
                new_hits = idx2.semantic_search("NEWMARKER", limit=5)
            self.assertTrue(all("OLDMARKER" not in h["snippet"] for h in old_hits))
            self.assertEqual(len(new_hits), 1)
            self.assertIn("NEWMARKER", new_hits[0]["snippet"])
        finally:
            store2.close()

    def test_first_time_metadata_only_and_empty_replacement_and_partial_tail_retry(self):
        acct = "acct_recover_2"
        store = ControlStore(self.db_path)
        idx = DriveSemanticIndexer(store=store)
        col = _RecoveryChroma()
        try:
            # First-time ingestion during outage.
            first = WorkspaceList(
                [{"id": "doc-first", "name": "First.txt", "mimeType": "text/plain",
                  "modifiedTime": "2026-12-01T00:00:00Z", "content": "First doc FIRSTMARKER."}],
                live=True, demo=False, ok=True, status="live",
            )
            with mock.patch.object(ws_auth, "get_connected_account_id", return_value=acct), \
                    mock.patch("assistant.workspace.drive_indexer.list_drive_files", return_value=first), \
                    mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=None):
                res_m = idx.sync_drive_index()
            self.assertEqual(res_m["status"], "metadata_only")

            # Recovery without full_reindex indexes FIRSTMARKER.
            with mock.patch.object(ws_auth, "get_connected_account_id", return_value=acct), \
                    mock.patch("assistant.workspace.drive_indexer.list_drive_files", return_value=first), \
                    mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=col):
                res_rec = idx.sync_drive_index()
            self.assertEqual(res_rec["status"], "success")
            self.assertEqual(col.count(), 1)

            # Empty replacement clears old chunks so FIRSTMARKER disappears.
            empty_v2 = WorkspaceList(
                [{"id": "doc-first", "name": "First.txt", "mimeType": "text/plain",
                  "modifiedTime": "2026-12-02T00:00:00Z", "content": ""}],
                live=True, demo=False, ok=True, status="live",
            )
            with mock.patch.object(ws_auth, "get_connected_account_id", return_value=acct), \
                    mock.patch("assistant.workspace.drive_indexer.list_drive_files", return_value=empty_v2), \
                    mock.patch("assistant.workspace.drive_indexer.read_drive_file",
                               return_value={"ok": True, "live": True, "demo": False, "id": "doc-first", "content": ""}), \
                    mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=col):
                res_emp = idx.sync_drive_index()
            self.assertTrue(res_emp["ok"])
            self.assertEqual(col.count(), 0, "Empty replacement must prune old vector chunks")
            self.assertEqual(store.get_drive_sync_file("doc-first")["sync_status"], "empty")

            # Partial stale-tail cleanup retries cleanly on next incremental sync.
            long_v3 = WorkspaceList(
                [{"id": "doc-tail", "name": "Tail.txt", "mimeType": "text/plain",
                  "modifiedTime": "2026-12-01T00:00:00Z",
                  "content": ("Long block one. " * 30) + "\n\n" + ("Long block two. " * 30)}],
                live=True, demo=False, ok=True, status="live",
            )
            short_v4 = WorkspaceList(
                [{"id": "doc-tail", "name": "Tail.txt", "mimeType": "text/plain",
                  "modifiedTime": "2026-12-02T00:00:00Z", "content": "Short TAILNEW content."}],
                live=True, demo=False, ok=True, status="live",
            )
            with mock.patch.object(ws_auth, "get_connected_account_id", return_value=acct), \
                    mock.patch("assistant.workspace.drive_indexer.list_drive_files", return_value=long_v3), \
                    mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=col):
                idx.sync_drive_index()
            self.assertGreaterEqual(col.count(), 2)

            col.fail_tail_delete = True
            with mock.patch.object(ws_auth, "get_connected_account_id", return_value=acct), \
                    mock.patch("assistant.workspace.drive_indexer.list_drive_files", return_value=short_v4), \
                    mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=col):
                res_p = idx.sync_drive_index()
            self.assertEqual(res_p["status"], "partial")
            self.assertEqual(store.get_drive_sync_file("doc-tail")["sync_status"], "partial")

            col.fail_tail_delete = False
            with mock.patch.object(ws_auth, "get_connected_account_id", return_value=acct), \
                    mock.patch("assistant.workspace.drive_indexer.list_drive_files", return_value=short_v4), \
                    mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=col):
                res_fixed = idx.sync_drive_index(full_reindex=False)
            self.assertTrue(res_fixed["ok"])
            self.assertEqual(res_fixed["status"], "success")
            self.assertEqual(col.count(), 1)
        finally:
            store.close()


if __name__ == "__main__":
    unittest.main()
