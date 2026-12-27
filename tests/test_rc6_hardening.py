"""Final RC6 targeted hardening regression tests (Sections 1A-1E).

100% isolated: synthetic temp dirs/DBs, fake Google services, zero live
cloud/Google/desktop/audio calls, zero owner data touched.
"""
from __future__ import annotations

import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from assistant import agent_tools, tool_registry
from assistant.control.executor import TaskExecutor
from assistant.control.models import StepStatus, TaskStatus
from assistant.control.service import ControlPlane
from assistant.control.store import ControlStore
from assistant.execution_result import ActionStatus, Verification, from_legacy
from assistant.workspace import auth as ws_auth
from assistant.workspace.drive_indexer import DriveSemanticIndexer


class ExecutionResultPropagationTests(unittest.TestCase):
    """1A: End-to-end Workspace wrapper -> ActionResult -> _result_ok contract."""

    def test_disconnected_and_demo_and_error_never_become_real_success(self):
        state = {"state": ws_auth.NOT_CONFIGURED, "revoked": False, "detail": "missing"}
        with mock.patch("assistant.config.get_setting", side_effect=lambda k, d=None: False if k == "demo_commands_enabled" else d), \
                mock.patch("assistant.workspace.gmail.get_google_service", return_value=None), \
                mock.patch("assistant.workspace.drive.get_google_service", return_value=None), \
                mock.patch.object(ws_auth, "connection_state", return_value=state):
            draft = tool_registry.draft_gmail_message("a@example.com", "Hi", "Body")
            search = tool_registry.search_google_drive("spec")
            summary = tool_registry.summarize_gmail_inbox(3)

        for res in (draft, search, summary):
            ar = from_legacy("t", res)
            self.assertEqual(ar.status, ActionStatus.UNSUPPORTED)
            self.assertFalse(ar.recordable_success)
            self.assertFalse(agent_tools._result_ok(res))

        # Serialized dict strings without .action_result attribute still parse safely.
        raw_fail = "{'live': True, 'demo': False, 'ok': False, 'status': 'quota_exceeded', 'error': '429'}"
        self.assertEqual(from_legacy("create_google_doc", raw_fail).status, ActionStatus.FAILED)
        raw_timeout = "{'live': True, 'demo': False, 'ok': False, 'status': 'timeout', 'uncertain': True, 'notice': 'timed out'}"
        self.assertEqual(from_legacy("create_google_calendar_event", raw_timeout).status, ActionStatus.UNCERTAIN)
        raw_demo = "{'live': False, 'demo': True, 'ok': True, 'status': 'demo', 'notice': '[Demo Mode] simulated'}"
        demo_ar = from_legacy("upload_google_drive_file", raw_demo)
        self.assertEqual(demo_ar.status, ActionStatus.DRY_RUN)
        self.assertFalse(demo_ar.recordable_success)
        # Demo missing item must be FAILED, never DRY_RUN.
        raw_nf = "{'live': False, 'demo': True, 'ok': False, 'status': 'not_found', 'notice': 'not found'}"
        self.assertEqual(from_legacy("read_google_drive_file", raw_nf).status, ActionStatus.FAILED)
        # Unverified live send must remain REPORTED, never VERIFIED.
        raw_unv = "{'live': True, 'demo': False, 'ok': True, 'status': 'sent', 'verified': False, 'notice': 'submitted'}"
        unv_ar = from_legacy("send_email", raw_unv)
        self.assertEqual(unv_ar.verification, Verification.REPORTED)
        self.assertNotEqual(unv_ar.verification, Verification.VERIFIED)


class DriveIndexerPrivacyTests(unittest.TestCase):
    """1B: Drive indexer redacts secrets before chunking, embedding, and upsert."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="alina-rc6-priv-")
        self.store = ControlStore(Path(self.tmp) / "control.db")
        self.indexer = DriveSemanticIndexer(store=self.store)

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_sync_and_export_redact_secrets_before_embedding(self):
        captured = {}

        class _Col:
            def upsert(self, documents, ids, metadatas):
                captured["docs"] = list(documents)
                captured["metas"] = list(metadatas)

            def delete(self, **kwargs):
                return None

        secret_body = "Notes\napi_key=sk-supersecretvalue987654\npassword: MySecretPass123\n"
        with mock.patch("assistant.workspace.auth.get_connected_account_id", return_value="acct_priv_test"), \
                mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=_Col()), \
                mock.patch("assistant.workspace.drive_indexer.upload_drive_file", return_value={
                    "id": "drv-1", "name": "secret.md", "mimeType": "text/markdown",
                    "live": True, "demo": False, "ok": True, "status": "created",
                }):
            res = self.indexer.export_to_drive("secret.md", secret_body, mime_type="text/markdown")
        self.assertTrue(res["ok"])
        joined = "\n".join(captured["docs"])
        self.assertNotIn("sk-supersecretvalue987654", joined)
        self.assertNotIn("MySecretPass123", joined)
        self.assertIn("[REDACTED_SECRET]", joined)
        self.assertTrue(all(m.get("untrusted") and m.get("redacted_secrets") for m in captured["metas"]))

        captured.clear()
        with mock.patch("assistant.workspace.auth.get_connected_account_id", return_value="acct_priv_test"), \
                mock.patch("assistant.workspace.drive_indexer._get_drive_collection", return_value=_Col()), \
                mock.patch("assistant.workspace.drive_indexer.list_drive_files", return_value=[{
                    "id": "drv-2", "name": "cfg.txt", "mimeType": "text/plain",
                    "modifiedTime": "2026-12-27T00:00:00Z", "content": secret_body,
                }]):
            sync_res = self.indexer.sync_drive_index()
        self.assertTrue(sync_res["ok"])
        joined_sync = "\n".join(captured["docs"])
        self.assertNotIn("sk-supersecretvalue987654", joined_sync)
        self.assertIn("[REDACTED_SECRET]", joined_sync)
        self.assertTrue(all(m.get("untrusted") and m.get("redacted_secrets") for m in captured["metas"]))


class WorkspaceToolSelectionTests(unittest.TestCase):
    """1D: Read-only Workspace queries find read tools without mutating tools."""

    def _names(self, query: str) -> list[str]:
        return [t["function"]["name"] for t in tool_registry.select_tools(query)]

    def test_read_only_queries_never_offer_mutating_workspace_tools(self):
        mutating = {
            "send_email", "upload_google_drive_file", "export_to_google_drive",
            "schedule_meeting", "create_google_calendar_event",
        }
        cases = [
            ("list my drive files", "search_google_drive"),
            ("show files in google drive", "search_google_drive"),
            ("what files are in my drive", "search_google_drive"),
            ("summarize my unread emails", "summarize_gmail_inbox"),
            ("check my unread emails", "read_unread_emails"),
            ("what emails do i have", "summarize_gmail_inbox"),
            ("what is on my calendar today", "get_schedule"),
            ("show my upcoming events", "get_schedule"),
            ("check my schedule", "get_schedule"),
            ("do i have any meetings tomorrow", "get_schedule"),
        ]
        for query, expected in cases:
            with self.subTest(query=query):
                picked = self._names(query)
                self.assertIn(expected, picked)
                self.assertEqual(mutating & set(picked), set(), f"Mutating tool leaked into read query {query!r}: {picked}")

    def test_explicit_mutating_and_draft_queries_still_select_right_tool(self):
        self.assertIn("send_email", self._names("send an email to bob"))
        self.assertIn("draft_gmail_message", self._names("draft an email to bob"))
        self.assertIn("schedule_meeting", self._names("schedule a meeting tomorrow"))
        self.assertIn("list_directory", self._names("list my local files in Documents"))
        self.assertNotIn("search_google_drive", self._names("list my local files in Documents"))


class TaskOrchestrationRaceTests(unittest.TestCase):
    """1E: Concurrent complete vs cancel, fallback rules, terminal immutability."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="alina-rc6-orch-")
        self.store = ControlStore(Path(self.tmp) / "control.db")
        self.plane = ControlPlane(store=self.store)

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_concurrent_complete_and_cancel_has_single_terminal_winner(self):
        task = self.plane.create_task("Race task", steps=["Only step"])
        barrier = threading.Barrier(2)

        def _complete():
            barrier.wait()
            self.plane.complete_task(task.id, "completed winner")

        def _cancel():
            barrier.wait()
            self.plane.cancel_task(task.id, "cancelled winner")

        t1 = threading.Thread(target=_complete)
        t2 = threading.Thread(target=_cancel)
        t1.start()
        t2.start()
        t1.join(timeout=5)
        t2.join(timeout=5)

        final = self.plane.get_task(task.id)
        self.assertIn(final.status, (TaskStatus.COMPLETED, TaskStatus.CANCELLED))
        events = [e.type.value for e in self.store.list_events(task_id=task.id)]
        terminal_events = [t for t in events if t in ("task_completed", "task_cancelled", "task_failed")]
        self.assertEqual(len(terminal_events), 1)
        # Once terminal, finish_step(failed=False) must never succeed.
        self.assertIsNone(self.plane.finish_step(task.id, 0, detail="late ok", failed=False))

    def test_clean_failure_runs_fallback_but_ambiguous_side_effect_does_not(self):
        ran = []

        def clean_fail_runner(instruction, context, authorize=None, token=None):
            ran.append(instruction)
            if instruction == "Primary":
                return {"ok": False, "error": "clean miss"}
            return {"ok": True, "output": "fallback ok"}

        task = self.plane.create_task(
            "Fallback clean",
            steps=[{"label": "Primary", "fallback_label": "Backup"}],
            origin="desktop",
        )
        ex = TaskExecutor(plane=self.plane, runner=clean_fail_runner, max_attempts=1, backoff=0, approval_timeout=1)
        ex.run(task.id)
        self.assertEqual(ran, ["Primary", "Backup"])
        self.assertEqual(self.plane.get_task(task.id).status, TaskStatus.COMPLETED)
        self.assertEqual(self.store.list_steps(task.id)[0].status, StepStatus.DONE)

        # Ambiguous side effect must NOT trigger fallback!
        ran_amb = []
        allowed_seen = []

        def amb_runner(instruction, context, authorize=None, token=None):
            ran_amb.append(instruction)
            allowed, _ = authorize("write_file")
            allowed_seen.append(allowed)
            raise RuntimeError("disk interrupted mid-write")

        t2 = self.plane.create_task(
            "No fallback on ambiguous",
            steps=[{"label": "PrimaryWrite", "fallback_label": "BackupWrite"}],
            origin="desktop",
        )
        self.plane.grant("filesystem.write", ["filesystem.write"], task_id=t2.id)
        ex2 = TaskExecutor(plane=self.plane, runner=amb_runner, max_attempts=2, backoff=0, approval_timeout=1)
        ex2.run(t2.id)
        self.assertEqual(allowed_seen, [True])
        self.assertEqual(ran_amb, ["PrimaryWrite"])
        self.assertEqual(self.plane.get_task(t2.id).status, TaskStatus.FAILED)


if __name__ == "__main__":
    unittest.main()
