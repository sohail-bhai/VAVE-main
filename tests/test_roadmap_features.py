"""Tests for the Phase 14/15 additions.

These cover the headless logic behind the new interface pieces: the unified
timeline, connectivity, measured latency, health score, daily brief, scheduled
routines, undo, handoff links, doctor JSON and failure explanation.
"""

import contextlib
import io
import json
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.support import VaveTestCase


class ActivityTests(unittest.TestCase):
    def test_collect_orders_journal_and_web_by_time(self):
        from assistant import activity

        journal = [
            {"ts": 100.0, "request": "old request", "outcome": "completed",
             "tools_run": [], "step_count": 0, "reason": ""},
            {"ts": 300.0, "request": "new request", "outcome": "error",
             "tools_run": ["press_key"], "step_count": 2, "reason": "boom"},
        ]
        # One timeline orders all three sources by real time: the journal,
        # a desktop chain's card, and the control plane's web tasks.
        chain = [
            {"ts": 250.0, "chain": "cafe1234", "name": "click 'Sohail'",
             "status": "verified", "reason": "", "elapsed": 0.5},
        ]
        with mock.patch("assistant.task_journal.recent_entries",
                        return_value=list(reversed(journal))), \
             mock.patch("assistant.task_journal.recent_chain_steps",
                        return_value=chain):
            items = activity.collect(
                [{"id": "t1", "query": "web goal", "status": "Completed",
                  "ts": 200.0, "time": "10:00"}])
        self.assertEqual([item["title"] for item in items],
                         ["new request", "Desktop chain \u00b7 1 step",
                          "web goal", "old request"])
        self.assertEqual(items[0]["tone"], "danger")
        self.assertEqual(items[2]["category"], "Web")

    def test_zero_timestamp_is_not_midnight_1970(self):
        from assistant import activity

        self.assertEqual(activity._clock(0), "--:--")
        self.assertEqual(activity._clock(None), "--:--")
        self.assertNotEqual(activity._clock(time.time()), "--:--")

    def test_paging_returns_a_prefix(self):
        from assistant import activity

        items = [{"title": str(index)} for index in range(90)]
        self.assertEqual(len(activity.visible(items, 40)), 40)
        self.assertEqual(len(activity.visible(items, 500)), 90)


class StoreWebTaskTests(VaveTestCase):
    def test_web_tasks_are_read_back_from_the_plane(self):
        from assistant.control.service import get_control_plane
        from gui.store import store

        plane = get_control_plane()
        plane.create_task("find the docs")
        store.refresh_web_tasks()

        self.assertTrue(any(item.get("query") == "find the docs"
                            for item in store.web_tasks))
        self.assertTrue(all("status" in item for item in store.web_tasks))


class NetworkTests(unittest.TestCase):
    def tearDown(self):
        from assistant import network
        network.reset_cache()

    def test_answer_is_cached_until_reset(self):
        from assistant import network

        network.reset_cache()
        with mock.patch.object(network, "_probe", return_value=True) as probe:
            self.assertTrue(network.is_online())
            self.assertTrue(network.is_online())
            self.assertEqual(probe.call_count, 1)
        network.reset_cache()
        with mock.patch.object(network, "_probe", return_value=False):
            state = network.status(refresh=True)
        self.assertFalse(state["online"])
        self.assertEqual(state["label"], "Offline")


class ModelStatsTests(VaveTestCase):
    def test_latency_is_measured_and_sorted(self):
        from assistant import model_stats
        model_stats.reset()
        model_stats.record("small", 1.0)
        model_stats.record("small", 3.0)
        model_stats.record("big", 8.0, ok=False)

        rows = model_stats.table()
        self.assertEqual(rows[0]["model"], "big")
        self.assertEqual(rows[0]["failures"], 1)
        small = next(row for row in rows if row["model"] == "small")
        self.assertEqual(small["average"], 2.0)
        self.assertEqual(small["calls"], 2)


class HealthTests(unittest.TestCase):
    def test_perfect_health_needs_clean_checks_and_tasks(self):
        from assistant.health import score

        clean = [{"status": "ok"}, {"status": "ok"}]
        self.assertEqual(score(clean, 0, 10)["score"], 100)

        broken = [{"status": "fail"}, {"status": "warn"}]
        result = score(broken, 2, 10)
        self.assertLess(result["score"], 100)
        self.assertEqual(result["checks"], {"failed": 1, "warnings": 1})
        self.assertEqual(result["tasks"]["failed"], 2)
        self.assertTrue(result["reasons"])

    def test_never_outside_zero_to_hundred(self):
        from assistant.health import score

        result = score([{"status": "fail"}] * 20, 50, 50)
        self.assertEqual(result["score"], 0)


class DailyBriefTests(unittest.TestCase):
    def test_only_today_is_counted(self):
        from assistant import daily_brief

        yesterday = time.time() - 2 * 86400
        entries = [
            {"ts": time.time(), "request": "write report",
             "outcome": "completed"},
            {"ts": time.time() - 60, "request": "broken thing",
             "outcome": "error"},
            {"ts": yesterday, "request": "old work", "outcome": "completed"},
        ]
        with mock.patch("assistant.task_journal.recent_entries",
                        return_value=entries):
            text = daily_brief.build_brief()
        self.assertIn("2 requests", text)
        self.assertIn("1 finished", text)
        self.assertIn("1 did not", text)
        self.assertNotIn("old work", text)

    def test_empty_record_says_so(self):
        from assistant import daily_brief

        with mock.patch("assistant.task_journal.recent_entries",
                        return_value=[]):
            text = daily_brief.build_brief()
        self.assertIn("Nothing is recorded for today", text)


class RoutineTests(VaveTestCase):
    def _patch_config(self, routines):
        return mock.patch(
            "assistant.config.get_setting",
            side_effect=lambda key, default=None:
                routines if key == "scheduled_routines" else default)

    def test_never_run_routine_is_due_and_runs_once(self):
        from assistant import routines

        items = [{"name": "backup", "command": "back up",
                  "every_minutes": 60}]
        with self._patch_config(items):
            ran = routines.run_due(lambda command: None, now=1000.0)
            self.assertEqual(ran, ["backup"])
            # Immediately again: not due yet.
            self.assertEqual(routines.run_due(lambda command: None,
                                             now=1000.0), [])
            # After the interval: due again.
            self.assertEqual(routines.run_due(lambda command: None,
                                             now=1000.0 + 3601), ["backup"])

    def test_malformed_entries_are_skipped(self):
        from assistant import routines

        items = [
            {"name": "", "command": "x", "every_minutes": 5},
            {"name": "zero", "command": "x", "every_minutes": 0},
            {"name": "disabled", "command": "x", "every_minutes": 5,
             "enabled": False},
            {"name": "good", "command": "x", "every_minutes": 5},
        ]
        with self._patch_config(items):
            self.assertEqual([item["name"] for item in routines.load_routines()],
                             ["good"])

    def test_duplicate_names_are_skipped(self):
        from assistant import routines

        items = [
            {"name": "same", "command": "a", "every_minutes": 5},
            {"name": "same", "command": "b", "every_minutes": 5},
        ]
        with self._patch_config(items):
            loaded = routines.load_routines()
        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0]["command"], "a")

    def test_next_run_text_is_empty_when_unconfigured(self):
        from assistant import routines

        with self._patch_config([]):
            self.assertIn("No scheduled routines", routines.next_run_text())


class UndoTests(unittest.TestCase):
    def tearDown(self):
        from assistant import undo
        undo.clear()

    def test_undo_reverses_the_last_action(self):
        from assistant import undo

        state = {"value": "gone"}
        undo.register("deleting a memory",
                      lambda: state.__setitem__("value", "back") or True)
        self.assertEqual(undo.last_description(), "deleting a memory")
        self.assertIn("Undid", undo.undo_last())
        self.assertEqual(state["value"], "back")
        self.assertIn("nothing I can undo", undo.undo_last())

    def test_failed_undo_is_reported(self):
        from assistant import undo

        undo.register("a broken action", lambda: False)
        self.assertIn("could not undo", undo.undo_last())


class HandoffTests(VaveTestCase):
    def test_create_and_resolve_a_link(self):
        from assistant import file_handoff

        source = Path(self.temp_dir) / "report.txt"
        source.write_text("hello", encoding="utf-8")

        result = file_handoff.create(source, "http://127.0.0.1:8765")
        token = result["url"].rsplit("/", 1)[-1]
        resolved = file_handoff.resolve(token)
        self.assertIsNotNone(resolved)
        self.assertEqual(resolved.read_text(encoding="utf-8"), "hello")

    def test_expired_and_unknown_tokens_are_refused(self):
        from assistant import file_handoff

        source = Path(self.temp_dir) / "report.txt"
        source.write_text("hello", encoding="utf-8")
        result = file_handoff.create(source, "http://x", ttl_seconds=60)
        token = result["url"].rsplit("/", 1)[-1]

        meta = file_handoff.handoff_dir() / f"{token}.json"
        data = json.loads(meta.read_text(encoding="utf-8"))
        data["expires_at"] = time.time() - 1
        meta.write_text(json.dumps(data), encoding="utf-8")

        self.assertIsNone(file_handoff.resolve(token))
        self.assertIsNone(file_handoff.resolve("../../etc/passwd"))
        self.assertIsNone(file_handoff.resolve("nope"))

    def test_a_link_is_revoked_when_it_was_shared_to_the_wrong_place(self):
        from assistant import file_handoff

        source = Path(self.temp_dir) / "report.txt"
        source.write_text("hello", encoding="utf-8")
        result = file_handoff.create(source, "http://127.0.0.1:8765")
        token = result["url"].rsplit("/", 1)[-1]

        # The whole link is what the person has in front of them.
        self.assertTrue(file_handoff.purge_token(file_handoff.token_from(result["url"])))
        self.assertIsNone(file_handoff.resolve(token))
        self.assertFalse(file_handoff.purge_token(token),
                         "the second revoke finds nothing left")

    def test_a_revoke_reads_the_token_out_of_a_link(self):
        from assistant import file_handoff

        token = "3f9a1c-Ab_c"
        self.assertEqual(token, file_handoff.token_from(
            f"http://192.168.1.20:8765/api/files/handoff/{token}?x=1"))
        self.assertEqual(token, file_handoff.token_from(token))
        self.assertEqual("", file_handoff.token_from("not a token"))
        self.assertEqual("", file_handoff.token_from(""))

    def test_base_without_scheme_becomes_an_openable_url(self):
        from assistant import file_handoff

        source = Path(self.temp_dir) / "notes.txt"
        source.write_text("hello", encoding="utf-8")
        result = file_handoff.create(source, "192.168.1.20:8765")
        self.assertTrue(result["url"].startswith("http://192.168.1.20:8765/"))

        with self.assertRaises(ValueError):
            file_handoff.create(source, "javascript:alert(1)")

    def test_expired_handoffs_are_purged_when_a_new_one_is_made(self):
        from assistant import file_handoff

        first = Path(self.temp_dir) / "first.txt"
        first.write_text("one", encoding="utf-8")
        result = file_handoff.create(first, "http://x")
        token = result["url"].rsplit("/", 1)[-1]

        meta = file_handoff.handoff_dir() / f"{token}.json"
        data = json.loads(meta.read_text(encoding="utf-8"))
        data["expires_at"] = time.time() - 1
        meta.write_text(json.dumps(data), encoding="utf-8")

        second = Path(self.temp_dir) / "second.txt"
        second.write_text("two", encoding="utf-8")
        file_handoff.create(second, "http://x")
        self.assertFalse(meta.exists())

    def test_tampered_metadata_cannot_delete_outside_the_folder(self):
        from assistant import file_handoff

        outside = Path(self.temp_dir) / "do-not-delete.txt"
        outside.write_text("keep me", encoding="utf-8")

        token = "abcDEF123"
        folder = file_handoff.handoff_dir()
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{token}.json").write_text(json.dumps({
            "token": token,
            "stored": str(outside),
            "expires_at": time.time() - 1,
        }), encoding="utf-8")

        self.assertIsNone(file_handoff.resolve(token))
        file_handoff.purge_token(token)
        self.assertTrue(outside.exists())
        self.assertFalse((folder / f"{token}.json").exists())

    def test_missing_file_is_reported(self):
        from assistant import file_handoff

        with self.assertRaises(FileNotFoundError):
            file_handoff.create(Path(self.temp_dir) / "absent.txt", "http://x")

    def test_a_link_burns_on_the_first_download(self):
        from assistant import file_handoff

        source = Path(self.temp_dir) / "report.txt"
        source.write_text("hello", encoding="utf-8")
        result = file_handoff.create(source, "http://x")
        token = result["url"].rsplit("/", 1)[-1]

        first = file_handoff.take(token)
        self.assertIsNotNone(first)
        self.assertEqual(first["path"].read_text(encoding="utf-8"), "hello")

        # The second open of the same link finds a dead one.
        self.assertIsNone(file_handoff.take(token))
        self.assertIsNone(file_handoff.resolve(token))

    def test_a_spent_link_is_cleared_away_after_the_send(self):
        from assistant import file_handoff

        source = Path(self.temp_dir) / "report.txt"
        source.write_text("hello", encoding="utf-8")
        result = file_handoff.create(source, "http://x")
        token = result["url"].rsplit("/", 1)[-1]

        taken = file_handoff.take(token)
        self.assertTrue(file_handoff.after_send(token))
        self.assertFalse(Path(taken["path"]).exists())
        self.assertFalse((file_handoff.handoff_dir() / f"{token}.json").exists())

    def test_a_link_keeps_serving_until_its_downloads_are_used_up(self):
        from assistant import file_handoff

        source = Path(self.temp_dir) / "report.txt"
        source.write_text("hello", encoding="utf-8")
        result = file_handoff.create(source, "http://x", max_downloads=2)
        token = result["url"].rsplit("/", 1)[-1]

        self.assertEqual(1, file_handoff.take(token)["remaining"])
        self.assertFalse(file_handoff.after_send(token))
        self.assertIsNotNone(file_handoff.resolve(token))
        self.assertEqual(0, file_handoff.take(token)["remaining"])
        self.assertIsNone(file_handoff.take(token))
        self.assertTrue(file_handoff.after_send(token))


class FileSearchTests(VaveTestCase):
    def _patch_roots(self, folders):
        return mock.patch(
            "assistant.file_search.get_setting",
            side_effect=lambda key, default=None: (
                [str(folder) for folder in folders]
                if key == "knowledge_folders" else
                ([] if key == "file_shares" else default)))

    def test_search_finds_files_in_opted_in_folders(self):
        from assistant import file_search

        root = Path(self.temp_dir) / "docs"
        root.mkdir()
        (root / "budget-2026.pdf").write_bytes(b"x")
        (root / "notes.txt").write_text("hi", encoding="utf-8")
        elsewhere = Path(self.temp_dir) / "private"
        elsewhere.mkdir()
        (elsewhere / "budget-secret.pdf").write_bytes(b"x")

        with self._patch_roots([root]):
            results = file_search.search("budget")

        self.assertEqual(1, len(results))
        self.assertEqual("budget-2026.pdf", results[0]["name"])
        self.assertEqual("Computer", results[0]["source"])
        self.assertTrue(str(results[0]["size"]).endswith("B"))

    def test_search_skips_hidden_and_ignored(self):
        from assistant import file_search

        root = Path(self.temp_dir) / "work"
        (root / "node_modules").mkdir(parents=True)
        (root / "node_modules" / "report.js").write_text("x", encoding="utf-8")
        (root / ".env").write_text("secret", encoding="utf-8")
        (root / "report.md").write_text("x", encoding="utf-8")

        with self._patch_roots([root]):
            results = file_search.search("report")
            hidden = file_search.search("env")

        self.assertEqual(["report.md"], [item["name"] for item in results])
        self.assertEqual([], hidden)

    def test_empty_query_does_not_walk(self):
        from assistant import file_search

        with mock.patch("assistant.file_search.os.walk") as walk:
            self.assertEqual([], file_search.search("  "))
        walk.assert_not_called()


class RoutineSchedulerTests(VaveTestCase):
    def test_scheduler_starts_without_configured_routines(self):
        from assistant import routines

        self.addCleanup(routines.stop)
        with mock.patch.object(routines, "load_routines", return_value=[]):
            self.assertTrue(routines.start(lambda command: None))


class ApprovalHistoryTests(VaveTestCase):
    def test_refresh_merges_persisted_approvals(self):
        from gui.store import AppStore
        from assistant.control.models import Approval
        from assistant.control.service import get_control_plane

        plane = get_control_plane()
        plane.store.save_approval(Approval(action="Send email",
                                           question="Send the draft?"))
        view = AppStore()
        view.approval_history.append({
            "title": "Session only", "description": "", "time": "1:00 PM",
            "status": "Waiting", "session": True,
        })

        view.refresh_approvals()

        titles = [entry["title"] for entry in view.approval_history]
        self.assertIn("Session only", titles)
        self.assertIn("Send email", titles)
        self.assertEqual("Waiting", view.approval_history[-1]["status"])


class BackupSideEffectTests(VaveTestCase):
    def test_backup_does_not_create_a_database(self):
        from assistant import secrets_backup

        from cryptography.fernet import Fernet

        data = Path(self.temp_dir)
        # Phase 2G L8: export validates the key file, so use a real key shape.
        (data / "secret.key").write_bytes(Fernet.generate_key())
        result = secrets_backup.export_bundle(
            str(data / "backup.vault"), "pw", str(data))

        self.assertEqual(result["secrets"], 0)
        self.assertTrue((data / "backup.vault").exists())
        self.assertFalse((data / "control.db").exists())


class DoctorJsonTests(unittest.TestCase):
    def test_json_flag_prints_machine_readable_results(self):
        from assistant import doctor

        fake = [{"name": "Python version", "status": "ok",
                 "detail": "3.11", "fix": ""}]
        buffer = io.StringIO()
        with mock.patch.object(doctor, "run_checks", return_value=fake):
            with contextlib.redirect_stdout(buffer):
                code = doctor.main(["--json"])
        payload = json.loads(buffer.getvalue())
        self.assertEqual(code, 0)
        self.assertEqual(payload["results"], fake)
        self.assertEqual(payload["summary"]["ok"], 1)


class ExplainFailureTests(unittest.TestCase):
    def test_reports_the_last_non_completed_record(self):
        from assistant import explain

        actions = [
            {"time": "10:02", "request": "open the report",
             "outcome": "completed", "tools": [], "reason": ""},
            {"time": "10:01", "request": "send the email",
             "outcome": "error", "tools": ["web_api_call"],
             "reason": "recipient rejected"},
        ]
        with mock.patch.object(explain, "recent_actions", return_value=actions):
            text = explain.explain_last_failure()
        self.assertIn("send the email", text)
        self.assertIn("failed", text)
        self.assertIn("recipient rejected", text)
        self.assertNotIn("open the report", text)

    def test_no_failure_says_so(self):
        from assistant import explain

        actions = [{"time": "10:02", "request": "ok", "outcome": "completed",
                    "tools": [], "reason": ""}]
        with mock.patch.object(explain, "recent_actions", return_value=actions):
            text = explain.explain_last_failure()
        self.assertIn("Nothing in the recent record failed", text)


class ModelStatsCorruptionTests(VaveTestCase):
    def test_malformed_stats_do_not_break_the_table(self):
        from assistant import model_stats

        path = Path(self.temp_dir) / "model_stats.json"
        path.write_text(json.dumps({
            "good": {"samples": [1.0, "bad", 3.0], "failures": 0},
            "broken": "not an entry",
            "wrong": {"samples": "nope"},
        }), encoding="utf-8")

        rows = model_stats.table()
        self.assertEqual([row["model"] for row in rows], ["good"])
        self.assertEqual(rows[0]["calls"], 2)
        model_stats.record("good", 2.0)
        self.assertEqual(model_stats.table()[0]["calls"], 3)


class KnowledgeRefreshStateTests(VaveTestCase):
    def test_busy_refresh_says_it_is_already_running(self):
        from assistant import knowledge_refresh

        with mock.patch.object(knowledge_refresh, "configured_folders",
                               return_value=[Path(self.temp_dir)]):
            knowledge_refresh.reset_state()
            knowledge_refresh._indexing.set()
            try:
                result = knowledge_refresh.refresh_now()
            finally:
                knowledge_refresh._indexing.clear()
        self.assertFalse(result["ran"])
        self.assertIn("already running", result["message"])
    def test_refresh_without_folders_is_honest(self):
        from assistant import knowledge_refresh

        with mock.patch.object(knowledge_refresh, "configured_folders",
                               return_value=[]):
            result = knowledge_refresh.refresh_now()
        self.assertFalse(result["ran"])
        self.assertIn("No knowledge folders", result["message"])
        self.assertIn("at", knowledge_refresh.last_run())


class DevicesCheckTests(VaveTestCase):
    def test_check_reports_a_missing_pairing(self):
        from gui.store import store

        self.assertFalse(store.test_device("not-a-device")["ok"])


if __name__ == "__main__":
    unittest.main()
