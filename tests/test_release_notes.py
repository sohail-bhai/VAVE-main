"""Release notes generator (scripts/release_notes.py, R-b)."""

import importlib.util
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOTES_PATH = os.path.join(ROOT, "scripts", "release_notes.py")


def _load_notes():
    spec = importlib.util.spec_from_file_location("release_notes", NOTES_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


notes = _load_notes()


class GroupCommitsTests(unittest.TestCase):
    def test_prefixes_group_in_git_order_with_scopes_stripped(self):
        groups = notes.group_commits([
            "fix: first",
            "hunt(api): tokens stop reaching URLs",
            "fix(config): second",
        ])
        self.assertEqual(["first", "second"], groups["fix"])
        self.assertEqual(["tokens stop reaching URLs"], groups["hunt"])

    def test_unknown_or_unprefixed_subjects_land_under_other(self):
        groups = notes.group_commits(["Merge branch 'x'", "wip: thing"])
        self.assertEqual(["Merge branch 'x'", "wip: thing"], groups["other"])

    def test_breaking_bang_is_accepted(self):
        groups = notes.group_commits(["feat!: new routing"])
        self.assertEqual(["new routing"], groups["feat"])


class LastRunLineTests(unittest.TestCase):
    PLAN = (
        "## 6. Working\n- not a run\n\n"
        "## 7. Run log (append one line per run, newest last)\n\n"
        "- 2026-11-27 05:51 | run 3 | H2 | done | 747b157\n"
        "- 2026-11-27 08:01 | manual session | findings | suite 1,711 OK\n\n"
        "---\n\n## 8. Loop state\n- 2099-01-01 not in the log\n"
    )

    def test_returns_the_newest_run_line_in_section_seven(self):
        self.assertEqual(
            "2026-11-27 08:01 | manual session | findings | suite 1,711 OK",
            notes.last_run_line(self.PLAN))

    def test_no_run_log_returns_none(self):
        self.assertIsNone(notes.last_run_line("## 8. Loop state\n"))


class RenderTests(unittest.TestCase):
    def test_renders_groups_in_fixed_order_and_the_measured_line(self):
        text = notes.render(
            "v1.7.0",
            {"fix": ["b"], "feat": ["a"], "other": ["z"]},
            "2026-11-27 08:01 | suite 1,711 OK")
        self.assertLess(text.index("## feat"), text.index("## fix"))
        self.assertLess(text.index("## fix"), text.index("## other"))
        self.assertIn("- a", text)
        self.assertTrue(text.rstrip().endswith("- 2026-11-27 08:01 | suite 1,711 OK"))

    def test_empty_groups_are_skipped(self):
        text = notes.render("v1.7.0", {"docs": ["x"]}, None)
        self.assertIn("## docs", text)
        self.assertNotIn("## feat", text)
        self.assertNotIn("## Measured", text)


if __name__ == "__main__":
    unittest.main()
