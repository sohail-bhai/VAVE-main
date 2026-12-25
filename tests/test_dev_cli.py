"""Unit tests for scripts/dev.py and .agents/skills/ workspace skill integrity."""
from __future__ import annotations

import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import scripts.dev as dev


class DevCliAndSkillsTests(unittest.TestCase):
    def test_redact_strips_secret_patterns(self):
        sample = "token=abc123 sk-1234567890abcdefghijklmnop nvapi-1234567890abcdefgh"
        cleaned = dev.redact(sample)
        self.assertNotIn("abc123", cleaned)
        self.assertNotIn("1234567890abcdefghijklmnop", cleaned)
        self.assertNotIn("1234567890abcdefgh", cleaned)

    def test_failures_extractor_collapses_and_redacts(self):
        with tempfile.TemporaryDirectory(prefix="alina-dev-log-") as tmp:
            log = Path(tmp) / "run.log"
            lines = [
                "test_a ... FAIL",
                "FAIL: test_a (tests.test_x.X.test_a)",
                "AssertionError: api_key=supersecretvalue failed",
                "-" * 40,
                "FAIL: test_b (tests.test_x.X.test_b)",
                "AssertionError: api_key=supersecretvalue failed",
                "-" * 40,
                "Ran 2 tests in 0.1s",
                "FAILED (failures=2)",
            ]
            log.write_text("\n".join(lines), encoding="utf-8")
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = dev.main(["failures", str(log)])
            out = buf.getvalue()
            self.assertEqual(0, rc)
            self.assertIn("failures/errors (2)", out)
            self.assertIn("(2x)", out)
            self.assertNotIn("supersecretvalue", out)

    def test_index_is_cached_and_stored_outside_repo(self):
        idx_file = dev._index_path()
        self.assertFalse(str(idx_file.resolve()).startswith(str(dev.REPO_ROOT.resolve())))
        idx = dev.load_index()
        self.assertIn("assistant/config.py", idx["files"])
        self.assertIn("scripts/dev.py", idx["files"])
        self.assertTrue(idx_file.is_file())

    def test_workspace_skills_have_valid_frontmatter_and_are_compact(self):
        skills_root = dev.REPO_ROOT / ".agents" / "skills"
        found = sorted(p.parent.name for p in skills_root.glob("*/SKILL.md"))
        self.assertGreaterEqual(len(found), 10)
        total_desc_chars = 0
        for name in found:
            text = (skills_root / name / "SKILL.md").read_text(encoding="utf-8")
            self.assertTrue(text.startswith("---\n"), name)
            front = text.split("---", 2)[1]
            self.assertIn(f"name: {name}", front)
            self.assertIn("description:", front)
            desc = next(l for l in front.splitlines() if l.startswith("description:"))
            total_desc_chars += len(desc)
            # Keep descriptions crisp (<= 240 chars each) so always-loaded metadata stays tiny.
            self.assertLessEqual(len(desc), 240, name)
            self.assertNotIn("Use this skill for every task", text)
        self.assertLess(total_desc_chars, 2400)


if __name__ == "__main__":
    unittest.main()
