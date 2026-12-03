"""Per-module coverage floors: the number has to have teeth.

A single tree-wide percentage hides the module that stopped being tested, and
a floor that is written down but never checked is a comment. These pin the
evaluation, the stale-floor report, and the doctor's warning.
"""

import json
import unittest
from unittest import mock

from scripts.coverage_report import FLOORS, evaluate_floors
from tests.support import VaveTestCase


class EvaluateFloorsTests(unittest.TestCase):
    def _files(self, **modules):
        return {name: {"executable": 100, "covered": percent}
                for name, percent in modules.items()}

    def test_a_module_at_its_floor_passes(self):
        result = evaluate_floors(self._files(**{"a.py": 70}),
                                 floors={"a.py": 70.0})

        self.assertEqual([], result["below"])
        self.assertEqual([], result["stale"])

    def test_a_module_under_its_floor_is_named(self):
        result = evaluate_floors(self._files(**{"a.py": 40}),
                                 floors={"a.py": 70.0})

        self.assertEqual([{"module": "a.py", "percent": 40.0, "floor": 70.0}],
                         result["below"])

    def test_a_floor_with_no_file_is_stale_not_silent(self):
        result = evaluate_floors(self._files(**{"b.py": 90}),
                                 floors={"a.py": 70.0})

        self.assertEqual(["a.py"], result["stale"])

    def test_the_committed_floors_name_real_files(self):
        from pathlib import Path

        root = Path(__file__).resolve().parent.parent
        for module in FLOORS:
            with self.subTest(module=module):
                self.assertTrue((root / module).exists(), module)
        self.assertTrue(FLOORS)
        for floor in FLOORS.values():
            self.assertGreater(floor, 0)
            self.assertLessEqual(floor, 100)


class DoctorCoverageFloorTests(VaveTestCase):
    def _check(self, document):
        from assistant import doctor
        from assistant import paths

        # profile-isolated: writing into the shared run folder here would
        # delete the report the rest of the run reads.
        target = paths.data_dir() / "coverage.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(document), encoding="utf-8")
        try:
            return doctor.check_coverage()
        finally:
            target.unlink(missing_ok=True)

    def _document(self, **extra):
        document = {
            "set": "fast", "failures": 0,
            "lines": {"executable": 1000, "covered": 400, "percent": 40.0},
            "history": [],
        }
        document.update(extra)
        return document

    def test_a_module_under_floor_is_a_warning(self):
        result = self._check(self._document(module_floors={
            "below": [{"module": "assistant/guard.py", "percent": 30.0,
                       "floor": 55.0}],
            "stale": []}))

        self.assertEqual("warn", result["status"])
        self.assertIn("assistant/guard.py", result["detail"])

    def test_a_stale_floor_is_a_warning(self):
        result = self._check(self._document(module_floors={
            "below": [], "stale": ["assistant/gone.py"]}))

        self.assertEqual("warn", result["status"])
        self.assertIn("assistant/gone.py", result["detail"])

    def test_clean_floors_pass(self):
        result = self._check(self._document(module_floors={
            "below": [], "stale": []}))

        self.assertEqual("ok", result["status"])

    def test_an_older_report_without_floors_still_reads(self):
        result = self._check(self._document())

        self.assertEqual("ok", result["status"])


if __name__ == "__main__":
    unittest.main()
