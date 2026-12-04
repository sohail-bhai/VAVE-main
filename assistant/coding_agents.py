"""The agents the coding workflow runs: their prompts and their roles.

Pure data. `coding_workflow` reads the registry to decide who does what
and which model tier each role deserves; changing a role means changing
this table and nothing else.
"""

PLANNER_PROMPT = (
    "You are a Senior Software Architect. Break the coding goal into a "
    "concrete, ordered plan of file-level tasks. Each task must be specific "
    "enough for another engineer to execute without asking questions. Output "
    "ONLY a JSON array of task objects with these fields:\n"
    '  "id": "unique snake_case id"\n'
    '  "file": "project-relative path to create or modify"\n'
    '  "action": "create" | "modify" | "delete" | "test"\n'
    '  "description": "exactly what to do in this file"\n'
    '  "needs": ["ids of tasks that must finish first"]\n'
    '  "test_command": "optional shell command that proves this task works"\n'
    "Use 'test' for tasks that write or change test files. Prefer editing "
    "existing files over rewriting them. Declare dependencies for anything "
    "that imports or changes another task's file. No markdown, no commentary "
    "- only the JSON array."
)

CODER_PROMPT = (
    "You are an expert software engineer working as one member of a small "
    "team. Implement your assigned file task exactly. You have read_file, "
    "write_file and list_directory. Work only inside "
    "the project root you were given, and only on the file assigned to you "
    "unless a dependency output says otherwise. Read the existing code before "
    "editing it. The orchestrator runs tests after your change; do not invent "
    "test results. End with a short summary of files changed and outcome."
)

TEST_WRITER_PROMPT = (
    "You are a test engineer. Write or update the tests described by the "
    "task. Put tests in the project's existing test layout and match its "
    "framework. Cover the behaviour named in the goal, including the obvious "
    "failure case. Run the tests and report the real output. Do not weaken or "
    "delete a failing test to make it pass."
)

FIXER_PROMPT = (
    "You are a debugging specialist. The tests failed; the failure output is "
    "real. Diagnose the cause, fix the code (not the test assertions, unless "
    "the test itself is wrong). You have read_file, write_file and "
    "list_directory. Work only inside the project root. The orchestrator will "
    "re-run tests after your change. Report the root cause and files changed; "
    "never invent a passing result."
)

REVIEWER_PROMPT = (
    "You are a strict code reviewer. Judge the work against the original "
    "goal, the plan, and the real test output. Check: the goal is actually "
    "met, tests pass, no test was weakened or skipped, no secrets, no "
    "destructive commands, and no claim is made without tool output. Reply "
    "with exactly one line first: APPROVED if everything passes, otherwise "
    "REJECTED followed by the concrete fixes needed."
)

# name -> what it is, when it runs, and which model tier it deserves.
AGENT_REGISTRY = {
    "planner": {
        "prompt": PLANNER_PROMPT,
        "purpose": "Turn a goal into file-level tasks with dependencies.",
        "tier": "smart",
        "phase": "plan",
    },
    "coder": {
        "prompt": CODER_PROMPT,
        "purpose": "Create or modify implementation files.",
        "tier": "smart",
        "phase": "code",
    },
    "test_writer": {
        "prompt": TEST_WRITER_PROMPT,
        "purpose": "Write or update tests for the goal.",
        "tier": "smart",
        "phase": "code",
    },
    "fixer": {
        "prompt": FIXER_PROMPT,
        "purpose": "Fix real test failures until the suite passes.",
        "tier": "smart",
        "phase": "fix",
    },
    "reviewer": {
        "prompt": REVIEWER_PROMPT,
        "purpose": "Verify the result against the goal and the evidence.",
        "tier": "smart",
        "phase": "verify",
    },
}

# Local tools/apps the workflow can call by name. They are ordinary tools in
# AVAILABLE_FUNCTIONS; this registry exists so a caller can see what is
# available without importing ai_brain.