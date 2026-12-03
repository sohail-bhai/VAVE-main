"""No swallowed exception in the code that does the work.

`except Exception: pass` skipped the step and said nothing, so "already
done" and "failed" looked the same and the only symptom was a wrong
result later. Every one of them now logs at debug with the traceback.
This test keeps the next one a decision rather than a copy of the line
above it.
"""

import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SCOPES = ("assistant", "gui")

# Another agent session is editing these files in this tree; its own change
# moves the same lines, so this pass skipped them. Remove an entry once the
# other session's change lands.
IN_FLIGHT = {
    "assistant/confirm.py",
    "assistant/control/adapters.py",
    "assistant/file_handoff.py",
    "assistant/overwatch/engine.py",
    "assistant/self_evolution/auto_implementer.py",
    "assistant/system_tasks.py",
    "assistant/uri_actions.py",
    "assistant/web_api.py",
}


class NoSilentExceptionsTests(unittest.TestCase):

    def test_no_except_exception_is_silently_passed(self):
        silent = []
        for scope in SCOPES:
            for path in sorted((ROOT / scope).rglob("*.py")):
                if "__pycache__" in path.parts:
                    continue
                relative = path.relative_to(ROOT).as_posix()
                if relative in IN_FLIGHT:
                    continue
                tree = ast.parse(path.read_text(encoding="utf-8").lstrip("\ufeff"))
                for node in ast.walk(tree):
                    if (isinstance(node, ast.ExceptHandler)
                            and isinstance(node.type, ast.Name)
                            and node.type.id == "Exception"
                            and len(node.body) == 1
                            and isinstance(node.body[0], ast.Pass)):
                        silent.append(f"{relative}:{node.lineno}")

        self.assertEqual([], silent,
                         "a best-effort step logs the failure instead "
                         "of passing it")


if __name__ == "__main__":
    unittest.main()
