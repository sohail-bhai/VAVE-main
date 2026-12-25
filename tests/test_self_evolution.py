"""Unit tests for VAVE Self-Evolution and Capability Gap Discovery (Phase 3)."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from assistant.self_evolution import (
    CapabilityGap,
    approve_and_implement_gap_tool,
    approve_gap,
    generate_eod_summary,
    get_capability_gap,
    implement_all_approved_gaps,
    implement_capability,
    list_capability_gaps,
    list_capability_gaps_tool,
    record_capability_gap,
    record_capability_gap_tool,
    reject_gap,
    update_gap_status,
)
import assistant.self_evolution.gaps as gaps_mod


class TestSelfEvolution(unittest.TestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp()
        self.orig_gaps_file = gaps_mod.GAPS_FILE
        gaps_mod.GAPS_FILE = os.path.join(self.test_dir, "capability_gaps.json")
        # DEF-16: self_evolution_enabled defaults to False on fresh installs.
        # Opt in explicitly here for unit tests that exercise the build pipeline;
        # freeze/override tests pop or override this env variable explicitly.
        self.enterContext(patch.dict(os.environ, {"VAVE_DISABLE_SELF_MODIFICATION": "0"}))

    def tearDown(self):
        gaps_mod.GAPS_FILE = self.orig_gaps_file
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_record_and_list_gaps(self):
        gap = record_capability_gap(
            task_description="Upload PDF to Telegram channel",
            missing_capability="Telegram Document Uploader",
            reason="Current telegram_sync only handles text and screenshots",
            proposed_solution="Add send_document endpoint using python-telegram-bot",
        )
        self.assertTrue(gap.id.startswith("gap_"))
        self.assertEqual(gap.status, "pending")

        pending = list_capability_gaps(status="pending")
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0].id, gap.id)

        retrieved = get_capability_gap(gap.id)
        self.assertIsNotNone(retrieved)
        self.assertEqual(retrieved.missing_capability, "Telegram Document Uploader")

    def test_gap_registry_redacts_credentials(self):
        gap = record_capability_gap(
            task_description="Call API with Bearer abcdefgh12345678",
            missing_capability="Private API client",
            reason="Token secret://private_api was unavailable",
            proposed_solution="Use scoped credential",
        )
        stored = get_capability_gap(gap.id)
        self.assertNotIn("abcdefgh12345678", stored.task_description)
        self.assertNotIn("secret://private_api", stored.reason)
        self.assertIn("***", stored.task_description)

    def test_duplicate_pending_gap_is_not_recorded_twice(self):
        kwargs = {
            "task_description": "Unsupported operation",
            "missing_capability": "Missing adapter",
            "reason": "No adapter",
            "proposed_solution": "Build adapter",
        }
        first = record_capability_gap(**kwargs)
        second = record_capability_gap(**kwargs)
        self.assertEqual(first.id, second.id)
        self.assertEqual(1, len(list_capability_gaps()))

    def test_capability_gap_intent_selects_gap_tools(self):
        from assistant.ai_brain import select_tools

        names = {
            item["function"]["name"]
            for item in select_tools("show my capability gaps")
        }
        self.assertIn("list_capability_gaps", names)
        self.assertIn("record_capability_gap", names)

    @patch("assistant.self_evolution.record_capability_gap")
    def test_runtime_step_exhaustion_records_gap(self, mock_record):
        from assistant.ai_brain import _record_runtime_capability_gap

        _record_runtime_capability_gap(
            "do unsupported thing",
            "Exceeded maximum steps",
            ["read_screen", "click_element"],
        )
        mock_record.assert_called_once()
        kwargs = mock_record.call_args.kwargs
        self.assertIn("do unsupported thing", kwargs["task_description"])
        self.assertIn("click_element", kwargs["reason"])

    def test_eod_summary_empty_and_filled(self):
        empty_msg = generate_eod_summary()
        self.assertIn("No pending capability gaps logged today", empty_msg)

        gap = record_capability_gap(
            task_description="Query PostgreSQL database",
            missing_capability="PostgreSQL Client Tool",
            reason="No psql or asyncpg tool available",
            proposed_solution="Create postgres_query tool in assistant/db.py",
        )
        filled_msg = generate_eod_summary()
        self.assertIn("PostgreSQL Client Tool", filled_msg)
        self.assertIn(gap.id, filled_msg)
        self.assertIn(f"/approve_gap {gap.id}", filled_msg)

    def test_approve_and_reject_gap(self):
        gap = record_capability_gap(
            task_description="Task A",
            missing_capability="Feature A",
            reason="Missing A",
            proposed_solution="Build A",
        )
        app_res = approve_gap(gap.id)
        self.assertTrue(app_res["ok"])
        self.assertEqual(get_capability_gap(gap.id).status, "approved")

        rej_res = reject_gap(gap.id, reason="Not necessary")
        self.assertTrue(rej_res["ok"])
        updated = get_capability_gap(gap.id)
        self.assertEqual(updated.status, "rejected")
        self.assertIn("Not necessary", updated.implementation_log)

    @patch("assistant.self_evolution.auto_implementer.ProjectManager")
    def test_pending_gap_cannot_implement_without_approval(self, mock_pm_cls):
        gap = record_capability_gap(
            task_description="Task P",
            missing_capability="Feature P",
            reason="Missing P",
            proposed_solution="Build P",
        )
        result = implement_capability(gap.id)
        self.assertFalse(result["ok"])
        self.assertIn("explicitly approved", result["error"])
        mock_pm_cls.assert_not_called()

    @patch("assistant.self_evolution.auto_implementer.ProjectManager")
    def test_stabilization_freeze_refuses_an_approved_gap(self, mock_pm_cls):
        # Phase 0: with self-modification frozen, even an approved gap is
        # refused before any status change, workspace, or ProjectManager.
        gap = record_capability_gap(
            task_description="Task freeze", missing_capability="Feature freeze",
            reason="Missing freeze", proposed_solution="Build freeze",
        )
        approve_gap(gap.id)
        with patch.dict(os.environ, {"VAVE_DISABLE_SELF_MODIFICATION": "1"}):
            result = implement_capability(gap.id)
        self.assertFalse(result["ok"])
        self.assertTrue(result["disabled"])
        self.assertIn("disabled during stabilization", result["error"])
        self.assertEqual("approved", get_capability_gap(gap.id).status)
        mock_pm_cls.assert_not_called()

    @patch("assistant.self_evolution.auto_implementer.ProjectManager")
    def test_stabilization_freeze_blocks_the_batch(self, mock_pm_cls):
        gap = record_capability_gap(
            task_description="Task batch freeze", missing_capability="Feature batch",
            reason="Missing batch", proposed_solution="Build batch",
        )
        approve_gap(gap.id)
        with patch.dict(os.environ, {"VAVE_DISABLE_SELF_MODIFICATION": "1"}):
            result = implement_all_approved_gaps()
        self.assertFalse(result["ok"])
        self.assertTrue(result["disabled"])
        self.assertEqual([], result["results"])
        self.assertEqual("approved", get_capability_gap(gap.id).status)
        mock_pm_cls.assert_not_called()

    @patch("assistant.self_evolution.auto_implementer.ProjectManager")
    def test_freeze_from_config_and_env_override(self, mock_pm_cls):
        # The config key freezes too, and an explicit env 0 unfreezes this
        # process out loud (the pending-gap approval error proves the gate
        # was passed, and the reason names the config when frozen).
        from assistant.self_evolution.auto_implementer import self_modification_disabled

        gap = record_capability_gap(
            task_description="Task cfg freeze", missing_capability="Feature cfg",
            reason="Missing cfg", proposed_solution="Build cfg",
        )
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("VAVE_DISABLE_SELF_MODIFICATION", None)
            with patch("assistant.config.get_setting", return_value=False):
                disabled, reason = self_modification_disabled()
                self.assertTrue(disabled)
                self.assertIn("self_evolution_enabled", reason)
                with patch.dict(os.environ, {"VAVE_DISABLE_SELF_MODIFICATION": "0"}):
                    disabled, _reason = self_modification_disabled()
                    self.assertFalse(disabled)
                    result = implement_capability(gap.id)
        self.assertIn("explicitly approved", result["error"])
        mock_pm_cls.assert_not_called()

    @patch("assistant.self_evolution.implement_capability")
    def test_tool_cannot_approve_a_pending_gap(self, mock_implement):
        gap = record_capability_gap(
            task_description="Task tool boundary",
            missing_capability="Feature tool boundary",
            reason="Missing",
            proposed_solution="Build it",
        )
        result = json.loads(approve_and_implement_gap_tool(gap.id))
        self.assertFalse(result["ok"])
        self.assertIn("explicit approval", result["error"])
        self.assertEqual("pending", get_capability_gap(gap.id).status)
        mock_implement.assert_not_called()

    @patch("assistant.self_evolution.auto_implementer.ProjectManager")
    def test_implementing_gap_cannot_start_twice(self, mock_pm_cls):
        gap = record_capability_gap(
            task_description="Task D",
            missing_capability="Feature D",
            reason="Missing D",
            proposed_solution="Build D",
        )
        approve_gap(gap.id)
        update_gap_status(
            gap.id,
            "implementing",
            expected_statuses=["approved"],
        )
        result = implement_capability(gap.id)
        self.assertFalse(result["ok"])
        self.assertIn("current status: 'implementing'", result["error"])
        mock_pm_cls.assert_not_called()

    def test_failed_gap_can_be_reapproved(self):
        gap = record_capability_gap(
            task_description="Task retry",
            missing_capability="Retry feature",
            reason="First attempt failed",
            proposed_solution="Try corrected blueprint",
        )
        update_gap_status(gap.id, "failed", expected_statuses=["pending"])
        result = approve_gap(gap.id)
        self.assertTrue(result["ok"])
        self.assertEqual("approved", get_capability_gap(gap.id).status)

    def _isolated_workspace(self, workspace=None):
        """A stand-in for a worktree, so these tests stay off real git."""
        return workspace if workspace is not None else MagicMock(
            path="/tmp/vave-evo-worktree", branch="evo/gap",
            integrate=MagicMock(return_value=True))

    @patch("assistant.self_evolution.auto_implementer.run_test_gate")
    @patch("assistant.self_evolution.auto_implementer.open_isolated_workspace")
    @patch("assistant.self_evolution.auto_implementer.ProjectManager")
    def test_implement_capability_success(self, mock_pm_cls, mock_workspace,
                                          mock_gate):
        mock_instance = MagicMock()
        mock_instance.run_managed_project.return_value = {
            "ok": True,
            "cycles_run": 1,
            "summary": "Built Feature B successfully.",
        }
        mock_pm_cls.return_value = mock_instance
        mock_workspace.return_value = self._isolated_workspace()
        mock_gate.return_value = {"ok": True, "command": "tests", "exit_code": 0}

        gap = record_capability_gap(
            task_description="Task B",
            missing_capability="Feature B",
            reason="Missing B",
            proposed_solution="Build B",
        )
        approve_gap(gap.id)

        res = implement_capability(gap.id)
        self.assertTrue(res["ok"])
        self.assertEqual(res["status"], "implemented")

        updated = get_capability_gap(gap.id)
        self.assertEqual(updated.status, "implemented")
        self.assertIn("Built Feature B", updated.implementation_log)
        # The work went to the isolated workspace, not the live checkout.
        self.assertEqual(
            str(mock_workspace.return_value.path),
            mock_instance.run_managed_project.call_args.kwargs["project_path"])
        mock_workspace.return_value.integrate.assert_called_once()

    @patch("assistant.self_evolution.auto_implementer.run_test_gate")
    @patch("assistant.self_evolution.auto_implementer.open_isolated_workspace")
    @patch("assistant.self_evolution.auto_implementer.ProjectManager")
    def test_implement_capability_failure(self, mock_pm_cls, mock_workspace,
                                          mock_gate):
        mock_instance = MagicMock()
        mock_instance.run_managed_project.return_value = {
            "ok": False,
            "cycles_run": 3,
            "summary": "Tests failed to pass.",
        }
        mock_pm_cls.return_value = mock_instance
        mock_workspace.return_value = self._isolated_workspace()
        mock_gate.return_value = {"ok": True, "command": "tests", "exit_code": 0}

        gap = record_capability_gap(
            task_description="Task C",
            missing_capability="Feature C",
            reason="Missing C",
            proposed_solution="Build C",
        )
        approve_gap(gap.id)

        res = implement_capability(gap.id)
        self.assertFalse(res["ok"])
        self.assertEqual(res["status"], "failed")

        updated = get_capability_gap(gap.id)
        self.assertEqual(updated.status, "failed")

    @patch("assistant.self_evolution.auto_implementer.ProjectManager")
    def test_work_without_an_isolated_workspace_is_refused(self, mock_pm_cls):
        gap = record_capability_gap(
            task_description="Task E",
            missing_capability="Feature E",
            reason="Missing E",
            proposed_solution="Build E",
        )
        approve_gap(gap.id)

        # A directory that is not a git checkout cannot isolate anything, so
        # the engine refuses instead of writing in it.
        res = implement_capability(gap.id, project_path=self.test_dir)
        self.assertFalse(res["ok"])
        self.assertIn("isolated workspace", res["message"])
        mock_pm_cls.assert_not_called()
        self.assertEqual("failed", get_capability_gap(gap.id).status)

    @patch("assistant.self_evolution.auto_implementer.run_test_gate")
    @patch("assistant.self_evolution.auto_implementer.open_isolated_workspace")
    @patch("assistant.self_evolution.auto_implementer.ProjectManager")
    def test_a_failed_gate_leaves_the_live_checkout_alone(self, mock_pm_cls,
                                                          mock_workspace,
                                                          mock_gate):
        mock_instance = MagicMock()
        mock_instance.run_managed_project.return_value = {
            "ok": True,
            "cycles_run": 1,
            "summary": "Built it.",
        }
        mock_pm_cls.return_value = mock_instance
        mock_workspace.return_value = self._isolated_workspace()
        mock_gate.return_value = {"ok": False, "command": "tests",
                                  "exit_code": 1, "output": "boom"}

        gap = record_capability_gap(
            task_description="Task F",
            missing_capability="Feature F",
            reason="Missing F",
            proposed_solution="Build F",
        )
        approve_gap(gap.id)

        res = implement_capability(gap.id)
        self.assertFalse(res["ok"])
        self.assertIn("test gate", res["message"])
        self.assertEqual("failed", get_capability_gap(gap.id).status)
        mock_workspace.return_value.integrate.assert_not_called()

    @patch("assistant.self_evolution.auto_implementer.run_test_gate")
    @patch("assistant.self_evolution.auto_implementer.open_isolated_workspace")
    @patch("assistant.self_evolution.auto_implementer.ProjectManager")
    def test_the_live_checkout_is_merged_only_after_the_gate(self, mock_pm_cls,
                                                             mock_workspace,
                                                             mock_gate):
        mock_instance = MagicMock()
        mock_instance.run_managed_project.return_value = {
            "ok": True,
            "cycles_run": 1,
            "summary": "Built it.",
        }
        mock_pm_cls.return_value = mock_instance
        workspace = self._isolated_workspace()
        mock_workspace.return_value = workspace
        mock_gate.return_value = {"ok": True, "command": "tests",
                                  "exit_code": 0, "output": ""}

        gap = record_capability_gap(
            task_description="Task G",
            missing_capability="Feature G",
            reason="Missing G",
            proposed_solution="Build G",
        )
        approve_gap(gap.id)

        res = implement_capability(gap.id)
        self.assertTrue(res["ok"])
        self.assertTrue(res["merged"])
        self.assertEqual("evo/gap", res["branch"])
        workspace.integrate.assert_called_once()

    def test_tool_helpers(self):
        raw = record_capability_gap_tool(
            task_description="Deploy to AWS",
            missing_capability="AWS Deployer",
            reason="No boto3",
            proposed_solution="Add boto3 wrapper",
        )
        data = json.loads(raw)
        self.assertEqual(data["status"], "recorded")
        gap_id = data["gap_id"]

        list_raw = list_capability_gaps_tool(status="pending")
        gaps_list = json.loads(list_raw)
        self.assertEqual(len(gaps_list), 1)
        self.assertEqual(gaps_list[0]["id"], gap_id)


@unittest.skipUnless(shutil.which("git"), "worktree isolation needs git")
class WorktreeIsolationTests(unittest.TestCase):
    """Self-evolution works on a branch, somewhere other than the checkout."""

    def setUp(self):
        # This disposable repo sets its own identity. On Windows an environment
        # restore can drop empty GIT_CONFIG_VALUE_n entries but leave the count,
        # making even "git init" fail before isolation can be exercised.
        self.enterContext(patch.dict(os.environ))
        os.environ.pop("GIT_CONFIG_COUNT", None)
        self.repo = Path(tempfile.mkdtemp(prefix="vave-evo-repo-"))
        self.addCleanup(shutil.rmtree, self.repo, ignore_errors=True)
        self._git("init")
        self._git("config", "user.email", "vave-tests@example.com")
        self._git("config", "user.name", "VAVE tests")
        (self.repo / "feature.txt").write_text("v1", encoding="utf-8")
        self._git("add", "feature.txt")
        self._git("commit", "-m", "start")

        from assistant.self_evolution import auto_implementer
        self.ai = auto_implementer
        self.root = Path(tempfile.mkdtemp(prefix="vave-evo-work-"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        patcher = patch.object(auto_implementer, "_worktree_root",
                               lambda: self.root)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _git(self, *args, cwd=None):
        proc = subprocess.run(["git", *args], cwd=str(cwd or self.repo),
                              capture_output=True, text=True)
        self.assertEqual(0, proc.returncode, proc.stderr)
        return proc.stdout.strip()

    def test_the_work_branch_is_away_from_the_live_checkout(self):
        workspace = self.ai.open_isolated_workspace(self.repo, "gap_1")
        self.addCleanup(workspace.close)

        self.assertEqual("evo/gap_1", workspace.branch)
        self.assertTrue((Path(workspace.path) / "feature.txt").is_file())
        self.assertFalse(str(Path(workspace.path).resolve()).startswith(
            str(self.repo.resolve())))
        self.assertEqual("evo/gap_1", self._git("rev-parse", "--abbrev-ref",
                                               "HEAD", cwd=workspace.path))
        # The live checkout is exactly as it was.
        self.assertEqual("", self._git("status", "--porcelain"))

    def test_the_worktree_is_taken_away_again(self):
        workspace = self.ai.open_isolated_workspace(self.repo, "gap_2")
        workspace.close()

        self.assertFalse(Path(workspace.path).exists())
        self.assertEqual("", self._git("branch", "--list", "evo/gap_2"))

    def test_work_in_the_worktree_stays_out_of_the_live_checkout(self):
        workspace = self.ai.open_isolated_workspace(self.repo, "gap_3")
        self.addCleanup(workspace.close)
        (Path(workspace.path) / "new-thing.txt").write_text("x", encoding="utf-8")

        self.assertFalse((self.repo / "new-thing.txt").exists())
        self.assertEqual("", self._git("status", "--porcelain"))

    def test_the_gate_runs_in_the_worktree_and_can_fail(self):
        workspace = self.ai.open_isolated_workspace(self.repo, "gap_4")
        self.addCleanup(workspace.close)

        good = self.ai.run_test_gate(
            workspace.path, [sys.executable, "-c", "import sys; sys.exit(0)"])
        self.assertTrue(good["ok"])

        bad = self.ai.run_test_gate(
            workspace.path, [sys.executable, "-c", "import sys; sys.exit(3)"])
        self.assertFalse(bad["ok"])
        self.assertEqual(3, bad["exit_code"])

    def test_a_gate_that_cannot_run_is_a_failed_gate(self):
        empty = Path(tempfile.mkdtemp(prefix="vave-evo-empty-"))
        self.addCleanup(shutil.rmtree, empty, ignore_errors=True)

        self.assertFalse(self.ai.run_test_gate(empty)["ok"])

    def test_integration_merges_the_tested_branch(self):
        workspace = self.ai.open_isolated_workspace(self.repo, "gap_5")
        self.addCleanup(workspace.close)
        (Path(workspace.path) / "feature.txt").write_text("v2", encoding="utf-8")
        self._git("add", "feature.txt", cwd=workspace.path)
        self._git("commit", "-m", "v2", cwd=workspace.path)

        self.assertTrue(workspace.integrate())
        self.assertEqual("v2", (self.repo / "feature.txt").read_text(
            encoding="utf-8"))

    def test_a_checkout_holding_work_of_its_own_is_not_merged_into(self):
        workspace = self.ai.open_isolated_workspace(self.repo, "gap_6")
        self.addCleanup(workspace.close)
        (Path(workspace.path) / "feature.txt").write_text("v2", encoding="utf-8")
        self._git("add", "feature.txt", cwd=workspace.path)
        self._git("commit", "-m", "v2", cwd=workspace.path)

        # Somebody else's uncommitted work is never swept into a merge commit.
        (self.repo / "uncommitted.txt").write_text("not mine", encoding="utf-8")
        self.assertFalse(workspace.integrate())
        self.assertEqual("v1", (self.repo / "feature.txt").read_text(
            encoding="utf-8"))


    def test_a_checkout_that_moved_is_not_merged_into(self):
        # The branch and the checkout are two lines that were never tested
        # together; the merge that combines them does not happen. The branch
        # stays, for a rebase or a rebuild.
        workspace = self.ai.open_isolated_workspace(self.repo, "gap_7")
        self.addCleanup(workspace.close)
        (Path(workspace.path) / "feature.txt").write_text("v2", encoding="utf-8")
        self._git("add", "feature.txt", cwd=workspace.path)
        self._git("commit", "-m", "v2", cwd=workspace.path)

        (self.repo / "other.txt").write_text("someone else", encoding="utf-8")
        self._git("add", "other.txt")
        self._git("commit", "-m", "someone else")

        self.assertFalse(workspace.integrate())
        self.assertEqual("v1", (self.repo / "feature.txt").read_text(
            encoding="utf-8"))
        self.assertIn("evo/gap_7", self._git("branch", "--list", "evo/gap_7"))

    def test_a_stale_workspace_is_swept_and_its_branch_kept(self):
        workspace = self.ai.open_isolated_workspace(self.repo, "gap_8")
        (Path(workspace.path) / "feature.txt").write_text("v2", encoding="utf-8")
        self._git("add", "feature.txt", cwd=workspace.path)
        self._git("commit", "-m", "v2", cwd=workspace.path)
        # No close(): this is what a crash leaves behind.

        self.assertEqual(1, self.ai.sweep_stale_workspaces(
            self.repo, max_age_hours=0))
        self.assertFalse(Path(workspace.path).exists())
        # The work is on the branch, and the branch is not swept.
        self.assertIn("evo/gap_8", self._git("branch", "--list", "evo/gap_8"))

    def test_the_number_of_worktrees_is_capped(self):
        for index in range(self.ai.MAX_LIVE_WORKTREES):
            workspace = self.ai.open_isolated_workspace(
                self.repo, f"gap_cap{index}")
            self.addCleanup(workspace.close)

        with self.assertRaises(self.ai.IsolationError):
            self.ai.open_isolated_workspace(self.repo, "gap_cap_extra")

if __name__ == "__main__":
    unittest.main()
