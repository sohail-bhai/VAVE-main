"""Tests for the dry-run plan preview (no task is created, nothing runs)."""

import unittest
from unittest import mock

from gui.tasks import preview_plan


class PreviewPlanTests(unittest.TestCase):
    def test_returns_the_planned_steps(self):
        executor = mock.Mock()
        executor.planner.plan.return_value = [
            {"label": "Finding the files", "depends_on": []},
            {"label": "Running the tests", "depends_on": [0]},
        ]

        steps = preview_plan("prepare my project", executor=executor)

        self.assertEqual(2, len(steps))
        self.assertEqual("Finding the files", steps[0]["label"])
        executor.planner.plan.assert_called_once_with("prepare my project")

    def test_blank_goal_plans_nothing(self):
        executor = mock.Mock()
        self.assertEqual([], preview_plan("   ", executor=executor))
        executor.planner.plan.assert_not_called()

    def test_planner_failure_returns_no_steps_instead_of_guessing(self):
        executor = mock.Mock()
        executor.planner.plan.side_effect = RuntimeError("no model")
        self.assertEqual([], preview_plan("do the thing", executor=executor))

    def test_remote_plan_is_used_when_a_server_is_configured(self):
        remote = mock.Mock()
        remote.plan.return_value = {"goal": "g", "steps": [{"label": "Remote step"}]}

        with mock.patch("gui.tasks.get_remote_plane", return_value=remote):
            steps = preview_plan("g")

        self.assertEqual([{"label": "Remote step"}], steps)
        remote.plan.assert_called_once_with("g")


if __name__ == "__main__":
    unittest.main()
