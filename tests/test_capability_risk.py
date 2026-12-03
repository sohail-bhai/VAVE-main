"""The risk tier on a tool has to match what the tool can do.

The catalog is what the approval screen shows and what a policy tier decides
on, so a tool that spawns agents or runs a shell while claiming to "search the
web" is not a cosmetic bug: it offers the user the wrong sentence and gives a
low-risk grant more reach than they agreed to. These pin the rule, not just the
four entries that were wrong.
"""

import unittest

from assistant.control import capabilities
from assistant.control.models import RiskLevel

ORDER = {
    RiskLevel.LOW: 0,
    RiskLevel.MEDIUM: 1,
    RiskLevel.HIGH: 2,
    RiskLevel.CRITICAL: 3,
}

# Tools that hand work to another agent which then calls tools itself.
DELEGATION_TOOLS = (
    "spawn_parallel_agents",
    "run_actor_critic_research",
    "run_swarm_dag",
    "run_actor_critic",
    "ask_openclaw",
    "run_coding_workflow",
    "manage_coding_project",
    "run_opencode_task",
)

# Tools whose implementation ends in a subprocess.
SHELL_TOOLS = (
    "run_terminal_command",
    "deep_test_project",
    "git_auto_commit_and_push",
    "run_openclaw_command",
)

# Tools that create, change or remove something the user owns.
WRITE_TOOLS = (
    "write_file",
    "create_spreadsheet",
    "scaffold_code",
    "add_note",
    "clear_notes",
    "send_email",
    "upload_google_drive_file",
    "browser_upload",
    "control_device",
    "gitlab_merge",
)

READ_ONLY_TOOLS = (
    "browser_read",
    "list_directory",
    "read_notes",
    "recall_memories",
    "list_windows",
    "get_device_state",
)


def risk(tool_name):
    capability = capabilities.capability_for_tool(tool_name)
    return capabilities.risk_for(capability)


class CapabilityRiskTests(unittest.TestCase):
    def test_every_mapped_capability_exists_in_the_catalog(self):
        # An unknown capability silently becomes CRITICAL, so a typo reads as
        # "denied" rather than "mis-spelled" and nobody notices for months.
        unknown = sorted({
            capability for capability in capabilities.TOOL_CAPABILITIES.values()
            if not capabilities.is_known(capability)
        })

        self.assertEqual([], unknown)

    def test_spawning_agents_is_not_a_low_risk_read(self):
        for name in DELEGATION_TOOLS:
            with self.subTest(tool=name):
                self.assertGreaterEqual(ORDER[risk(name)], ORDER[RiskLevel.HIGH])
                self.assertIn(capabilities.capability_for_tool(name),
                              ("agent.delegate", "coding.write"))

    def test_anything_that_runs_a_shell_is_critical(self):
        for name in SHELL_TOOLS:
            with self.subTest(tool=name):
                self.assertEqual(RiskLevel.CRITICAL, risk(name))

    def test_creating_or_removing_data_is_never_low(self):
        for name in WRITE_TOOLS:
            with self.subTest(tool=name):
                self.assertGreaterEqual(ORDER[risk(name)], ORDER[RiskLevel.HIGH])

    def test_reading_stays_low_or_medium(self):
        for name in READ_ONLY_TOOLS:
            with self.subTest(tool=name):
                self.assertLessEqual(ORDER[risk(name)], ORDER[RiskLevel.MEDIUM])

    def test_a_future_swarm_tool_cannot_slip_under_high(self):
        # The name is the contract the model sees; a new sub-agent entry point
        # spelled like the old ones should inherit the lesson, not repeat it.
        for name in capabilities.TOOL_CAPABILITIES:
            if name.startswith("spawn_") or name.startswith("run_swarm"):
                with self.subTest(tool=name):
                    self.assertGreaterEqual(ORDER[risk(name)], ORDER[RiskLevel.HIGH])

    def test_the_tiers_a_person_is_shown_are_pinned(self):
        expected = {
            "send_email": RiskLevel.HIGH,
            "delete_google_drive_file": RiskLevel.CRITICAL,
            "browser_click": RiskLevel.HIGH,
            "tell_time": RiskLevel.LOW,
            "run_terminal_command": RiskLevel.CRITICAL,
            "start_focus_mode": RiskLevel.MEDIUM,
        }
        for name, tier in expected.items():
            with self.subTest(tool=name):
                self.assertEqual(tier, risk(name))


if __name__ == "__main__":
    unittest.main()
