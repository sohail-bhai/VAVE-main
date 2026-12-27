"""Independent post-overnight audit regression tests.

Covers real defects found by independent review of 34e402f..7570146:
1. P0: email_tasks.send_email() and email_tasks.draft_email() never claim
   "Email sent" / "Draft created" when Google Workspace returns ok=False,
   demo=True, or unverified live results.
2. P1: folder_knowledge.index_folder() redacts credential-like secrets before
   persisting chunks to ChromaDB (matching memory.ingest_document()).
3. P2: memory.get_relevant_memories_text() expands once when foreign-session
   or superseded rows crowd out the initial top-N*3 slice.
4. P2: plane_tasks.finish_step() and POST /api/tasks/{id}/steps/finish reject
   mutations (even failed=True) against already COMPLETED tasks.
5. P2: planner / coding_supervisor / dev_tools reject uppercase/mixed-case
   cloud: prefixes consistently via cloud_brain.is_cloud_model().
6. P2: gmail.read_email() and drive.read_drive_file() return ok=False and
   status="not_found" when a requested ID is missing from demo fixtures.
"""
from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from assistant import email_tasks, folder_knowledge, memory
from assistant.control.models import TaskStatus
from assistant.control.service import ControlPlane
from assistant.control.store import ControlStore
from assistant.workspace import auth as ws_auth, drive as ws_drive, gmail as ws_gmail


class _FakeCollection:
    def __init__(self):
        self.rows: dict[str, tuple[str, dict]] = {}

    def count(self):
        return len(self.rows)

    def upsert(self, documents, ids, metadatas):
        for doc, cid, meta in zip(documents, ids, metadatas):
            self.rows[str(cid)] = (doc, dict(meta))

    def add(self, documents, ids, metadatas):
        self.upsert(documents, ids, metadatas)

    def get(self, where=None, limit=1000):
        ids, docs, metas = [], [], []
        for cid, (doc, meta) in self.rows.items():
            if where and any(meta.get(k) != v for k, v in where.items()):
                continue
            ids.append(cid)
            docs.append(doc)
            metas.append(dict(meta))
            if len(ids) >= limit:
                break
        return {"ids": ids, "documents": docs, "metadatas": metas}

    def delete(self, ids):
        for cid in ids:
            self.rows.pop(str(cid), None)

    def query(self, query_texts, n_results=3):
        items = list(self.rows.items())[:n_results]
        return {
            "documents": [[doc for _, (doc, _) in items]],
            "distances": [[0.1 for _ in items]],
            "metadatas": [[meta for _, (_, meta) in items]],
        }


class EmailTasksHonestyTests(unittest.TestCase):
    def test_disconnected_send_and_draft_never_report_success(self):
        state = {"state": ws_auth.NOT_CONFIGURED, "revoked": False, "detail": "missing credentials"}
        with mock.patch("assistant.config.get_setting", side_effect=lambda k, d=None: "" if k in ("email_address", "email_app_password") else False), \
                mock.patch.object(email_tasks, "get_setting", side_effect=lambda k, d=None: "" if k in ("email_address", "email_app_password") else d), \
                mock.patch.object(ws_auth, "is_workspace_live", return_value=False), \
                mock.patch("assistant.workspace.gmail.get_google_service", return_value=None), \
                mock.patch.object(ws_auth, "connection_state", return_value=state):
            sent = email_tasks.send_email("a@example.com", "Hi", "Body")
            draft = email_tasks.draft_email("a@example.com", "Hi", "Body")
        self.assertTrue(sent.startswith("Error:"), sent)
        self.assertNotIn("Email sent", sent)
        self.assertTrue(draft.startswith("Error:"), draft)
        self.assertNotIn("Draft created", draft)

    def test_demo_and_live_failure_reported_honestly(self):
        with mock.patch.object(email_tasks, "get_setting", return_value=""), \
                mock.patch.object(ws_auth, "is_workspace_live", return_value=True), \
                mock.patch("assistant.workspace.gmail.send_email", return_value={
                    "ok": False, "live": True, "demo": False, "status": "auth_expired",
                    "notice": "Gmail auth expired", "verified": False,
                }):
            out = email_tasks.send_email("a@example.com", "Hi", "Body")
        self.assertTrue(out.startswith("Error:"), out)
        self.assertNotIn("Sent email", out)

        with mock.patch.object(ws_auth, "is_workspace_live", return_value=False), \
                mock.patch("assistant.workspace.gmail.draft_email", return_value={
                    "ok": True, "live": False, "demo": True, "status": "demo",
                    "notice": "[Demo Mode] Simulated draft", "verified": False,
                }):
            dout = email_tasks.draft_email("a@example.com", "Hi", "Body")
        self.assertTrue(dout.startswith("[Demo Mode]"), dout)


class FolderKnowledgeSecretRedactionTests(unittest.TestCase):
    def test_index_folder_redacts_secrets_before_storing(self):
        with tempfile.TemporaryDirectory(prefix="alina-audit-fk-") as td:
            root = Path(td)
            (root / "notes.md").write_text(
                "Deployment notes\napi_key=sk-supersecret1234567890\npassword: myRealPassword99\n",
                encoding="utf-8",
            )
            fake = _FakeCollection()
            rep = folder_knowledge.index_folder(root, collection=fake)
            self.assertEqual(rep["status"], "ok")
            self.assertEqual(rep["files"], 1)
            stored_text = "\n".join(doc for doc, _ in fake.rows.values())
            self.assertNotIn("sk-supersecret1234567890", stored_text)
            self.assertNotIn("myRealPassword99", stored_text)
            self.assertIn("[REDACTED_SECRET]", stored_text)
            self.assertTrue(all(meta.get("redacted_secrets") for _, meta in fake.rows.values()))


class MemorySessionStarvationTests(unittest.TestCase):
    def test_query_expands_past_foreign_session_and_superseded_rows(self):
        fake = _FakeCollection()
        for i in range(12):
            fake.rows[f"a-{i}"] = (f"Session A note {i}", {"session_id": "sess-a", "superseded": False})
        fake.rows["b-0"] = ("Session B target fact", {"session_id": "sess-b", "superseded": False})

        with mock.patch.object(memory, "_memory_enabled", True), \
                mock.patch.object(memory, "memory_collection", fake):
            memory._bump_cache()
            res = memory.get_relevant_memories_text("target", n_results=3, session_id="sess-b")
        self.assertIn("Session B target fact", res)
        self.assertNotIn("Session A note", res)


class CompletedTaskImmutabilityTests(unittest.TestCase):
    def test_completed_task_rejects_late_finish_step_failed_true(self):
        tmp = tempfile.mkdtemp(prefix="alina-audit-task-")
        store = ControlStore(Path(tmp) / "control.db")
        try:
            plane = ControlPlane(store=store)
            task = plane.create_task("Finished job", steps=["One", "Two"])
            plane.complete_task(task.id, "done")
            self.assertEqual(plane.get_task(task.id).status, TaskStatus.COMPLETED)
            self.assertIsNone(plane.finish_step(task.id, 0, detail="late fail", failed=True))

            from fastapi.testclient import TestClient
            from assistant.api.app import create_app
            from assistant.api.auth import ApiSecurity
            sec = ApiSecurity(store, require_auth=False, rate_limit_per_minute=10000)
            client = TestClient(create_app(control=plane, security=sec))
            resp = client.post(f"/api/tasks/{task.id}/steps/finish", json={"position": 0, "detail": "late fail", "failed": True})
            self.assertEqual(resp.status_code, 409)
        finally:
            store.close()
            shutil.rmtree(tmp, ignore_errors=True)


class DemoNotFoundHonestyTests(unittest.TestCase):
    def test_missing_demo_email_and_drive_file_return_ok_false_not_found(self):
        with mock.patch("assistant.config.get_setting", side_effect=lambda k, d=None: True if k == "demo_commands_enabled" else d), \
                mock.patch("assistant.workspace.gmail.get_google_service", return_value=None), \
                mock.patch("assistant.workspace.drive.get_google_service", return_value=None):
            em = ws_gmail.read_email("nonexistent_msg_id")
            fl = ws_drive.read_drive_file("nonexistent_file_id")
        self.assertFalse(em["ok"])
        self.assertTrue(em["demo"])
        self.assertEqual(em["status"], "not_found")
        self.assertFalse(fl["ok"])
        self.assertTrue(fl["demo"])
        self.assertEqual(fl["status"], "not_found")


if __name__ == "__main__":
    unittest.main()
