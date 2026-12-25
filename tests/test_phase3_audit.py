"""Focused tests for the Phase 3A.1 audit consistency checker.

The checker is a documentation gate, not a runtime component. These tests pin
that it fails visibly on each invariant it claims to enforce, so a future edit
cannot make `--check` always pass.
"""

import importlib.util
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("phase3_audit", ROOT / "scripts" / "phase3_audit.py")
audit = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(audit)


def row(**over):
    base = dict(id="T-001", name="demo - Demo", type="Model tool", impl="demo.py",
                evidence="test_demo", ev="E2", scope="isolated",
                status="VERIFIED WORKING", remaining="none", defects="-",
                priority="-", wp="WP-3B.1")
    base.update(over)
    return base


class MatrixInvariantTests(unittest.TestCase):
    def test_clean_row_passes(self):
        problems = audit.validate_matrix([row()])
        self.assertEqual({}, {k: v for k, v in problems.items() if v})

    def test_duplicate_id_is_reported(self):
        problems = audit.validate_matrix([row(), row()])
        self.assertTrue(problems["unique_ids"])

    def test_static_evidence_cannot_be_verified(self):
        problems = audit.validate_matrix([row(ev="E1", evidence="source only")])
        self.assertTrue(problems["status_evidence"])

    def test_high_evidence_needs_a_named_test(self):
        problems = audit.validate_matrix([row(ev="E2", evidence="registry mention")])
        self.assertTrue(problems["unsupported_evidence"])

    def test_missing_work_package_is_reported(self):
        problems = audit.validate_matrix([row(wp="later")])
        self.assertTrue(problems["work_package"])

    def test_unknown_defect_is_reported(self):
        problems = audit.validate_matrix([row(defects="DEF-99")], defect_ids={"DEF-01"})
        self.assertTrue(problems["defect_refs"])

    def test_legacy_ids_are_accepted(self):
        problems = audit.validate_matrix([row(defects="DEF-01, F-07, 2H-09")], defect_ids={"DEF-01"})
        self.assertFalse(problems["defect_refs"])


class RepositoryTests(unittest.TestCase):
    def test_repository_matrix_has_no_status_evidence_violation(self):
        rows = audit.parse_matrix()
        self.assertGreater(len(rows), 400)
        problems = audit.validate_matrix(rows)
        self.assertFalse(problems["status_evidence"])
        self.assertFalse(problems["evidence_levels"])

    def test_repository_check_passes(self):
        self.assertEqual(0, audit.run_checks())


class EnvIsolationTests(unittest.TestCase):
    def test_import_does_not_mutate_env(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("VAVE_DISABLE_SELF_MODIFICATION", None)
            os.environ.pop("VAVE_STATE_ROOT", None)
            prev_bytecode = sys.dont_write_bytecode
            spec = importlib.util.spec_from_file_location(
                "phase3_audit_isolated_check", ROOT / "scripts" / "phase3_audit.py"
            )
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            self.assertNotIn("VAVE_DISABLE_SELF_MODIFICATION", os.environ)
            self.assertNotIn("VAVE_STATE_ROOT", os.environ)
            self.assertEqual(sys.dont_write_bytecode, prev_bytecode)

    def test_audit_env_sets_defaults_and_restores_on_exception(self):
        prev_bytecode = sys.dont_write_bytecode
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("VAVE_DISABLE_SELF_MODIFICATION", None)
            os.environ.pop("VAVE_STATE_ROOT", None)
            with self.assertRaisesRegex(RuntimeError, "boom"):
                with audit._audit_env():
                    self.assertEqual(os.environ.get("VAVE_DISABLE_SELF_MODIFICATION"), "1")
                    self.assertTrue(os.environ.get("VAVE_STATE_ROOT"))
                    self.assertTrue(sys.dont_write_bytecode)
                    raise RuntimeError("boom")
            self.assertNotIn("VAVE_DISABLE_SELF_MODIFICATION", os.environ)
            self.assertNotIn("VAVE_STATE_ROOT", os.environ)
            self.assertEqual(sys.dont_write_bytecode, prev_bytecode)

    def test_audit_env_preserves_external_values(self):
        with mock.patch.dict(
            os.environ,
            {"VAVE_DISABLE_SELF_MODIFICATION": "custom", "VAVE_STATE_ROOT": "X:\\external"},
            clear=False,
        ):
            with audit._audit_env():
                self.assertEqual(os.environ.get("VAVE_DISABLE_SELF_MODIFICATION"), "custom")
                self.assertEqual(os.environ.get("VAVE_STATE_ROOT"), "X:\\external")
            self.assertEqual(os.environ.get("VAVE_DISABLE_SELF_MODIFICATION"), "custom")
            self.assertEqual(os.environ.get("VAVE_STATE_ROOT"), "X:\\external")

    def test_run_checks_restores_env_after_completion(self):
        prev_bytecode = sys.dont_write_bytecode
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("VAVE_DISABLE_SELF_MODIFICATION", None)
            os.environ.pop("VAVE_STATE_ROOT", None)
            self.assertEqual(0, audit.run_checks())
            self.assertNotIn("VAVE_DISABLE_SELF_MODIFICATION", os.environ)
            self.assertNotIn("VAVE_STATE_ROOT", os.environ)
            self.assertEqual(sys.dont_write_bytecode, prev_bytecode)


if __name__ == "__main__":
    unittest.main()
