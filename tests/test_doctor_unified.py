"""One doctor, one verdict.

`main.py --doctor` ran ten probes and `python -m assistant.doctor` ran thirty,
with different rules: Ollama unreachable was a failure in one and a warning in
the other, so a release gate and a support answer disagreed about one machine.
These pin the agreement rather than the wording.
"""

import unittest
from unittest import mock

from assistant.reliability import diagnostics
from assistant.reliability.models import CheckStatus


class DoctorAgreementTests(unittest.TestCase):
    def test_the_release_cli_runs_the_deep_checks(self):
        names = [name for name, _critical, _probe in diagnostics.DOCTOR_PROBES]

        self.assertIn("ecosystem", names)

    def test_the_deep_cli_runs_the_runtime_probes(self):
        from assistant import doctor

        names = [item["name"] for item in
                 doctor.run_checks(include_packages=False, include_runtime=True)]

        self.assertIn("Runtime checks", names)

    def test_an_unreachable_ollama_is_degraded_not_failed(self):
        with mock.patch("urllib.request.urlopen", side_effect=OSError("refused")):
            check = diagnostics.check_ollama()

        self.assertEqual(CheckStatus.WARNING, check.status)
        self.assertFalse(check.critical)

    def test_both_verdicts_are_warnings_for_an_offline_brain(self):
        from assistant import doctor
        from assistant.reliability.models import HealthReport

        with mock.patch("urllib.request.urlopen", side_effect=OSError("refused")):
            deep = doctor.check_ollama()
            report = HealthReport([diagnostics.check_ollama()])

        self.assertEqual(doctor.WARN, deep["status"])
        self.assertEqual(0, report.exit_code)

    def test_the_ecosystem_probe_reports_deep_findings(self):
        fake = [
            {"name": "Coverage", "status": "warn", "detail": "30% of 10 lines",
             "fix": ""},
            {"name": "Python version", "status": "ok", "detail": "3.13", "fix": ""},
        ]
        with mock.patch("assistant.doctor.run_checks", return_value=fake):
            check = diagnostics.check_ecosystem()

        self.assertEqual(CheckStatus.WARNING, check.status)
        self.assertIn("Coverage", check.details["warnings"])
        self.assertTrue(any("30% of 10 lines" in line
                            for line in check.details["findings"]))

    def test_a_deep_failure_still_fails_the_gate(self):
        fake = [{"name": "config.json", "status": "fail", "detail": "invalid",
                 "fix": ""}]
        with mock.patch("assistant.doctor.run_checks", return_value=fake):
            check = diagnostics.check_ecosystem()

        self.assertEqual(CheckStatus.FAILED, check.status)
        self.assertTrue(check.critical)


if __name__ == "__main__":
    unittest.main()
