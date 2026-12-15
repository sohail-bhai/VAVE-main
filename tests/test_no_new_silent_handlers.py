"""Guard against new silently swallowed exceptions.

A bare ``except ...: pass`` turns a real failure into silence, which looks the
same as a command that was never heard. The existing handlers are recorded in
silent_handler_baseline.json; this test fails when a new one appears or an
existing file gains another of the same kind. Removing them is always fine.
"""
from __future__ import annotations

import ast
import json
import pathlib
import unittest
from collections import Counter

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASELINE = ROOT / "tests" / "silent_handler_baseline.json"


def scan():
    counts = Counter()
    locations = {}
    for folder in ("assistant", "gui"):
        for path in (ROOT / folder).rglob("*.py"):
            source = path.read_text(encoding="utf-8", errors="ignore")
            try:
                tree = ast.parse(source)
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if (isinstance(node, ast.ExceptHandler)
                        and len(node.body) == 1
                        and isinstance(node.body[0], ast.Pass)):
                    kind = ast.unparse(node.type) if node.type else ""
                    key = f"{path.relative_to(ROOT).as_posix()}|{kind}"
                    counts[key] += 1
                    locations.setdefault(key, []).append(node.lineno)
    return counts, locations


class NoNewSilentHandlersTests(unittest.TestCase):
    def test_no_new_bare_except_pass_handlers(self):
        baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
        counts, locations = scan()
        added = {}
        for key, count in counts.items():
            allowed = int(baseline.get(key, 0))
            if count > allowed:
                added[key] = {
                    "found": count,
                    "allowed": allowed,
                    "lines": locations.get(key, []),
                }
        self.assertEqual(
            {}, added,
            "log it, say it, or remove the silent handler: " + str(added))


if __name__ == "__main__":
    unittest.main()
