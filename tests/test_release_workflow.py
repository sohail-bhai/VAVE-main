"""Release workflow check (R-a).

`.github/workflows/release.yml` must run only on `v*` tags and must run the
same commands as docs/release.md (build.bat, then ISCC on build\\installer.iss),
then upload the installer. The YAML is parsed when PyYAML is installed; the
text checks always run, so the test still holds on a machine without it.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "release.yml"
RUNBOOK = ROOT / "docs" / "release.md"


class ReleaseWorkflowTests(unittest.TestCase):

    def setUp(self):
        self.text = WORKFLOW.read_text(encoding="utf-8")

    def test_runs_only_on_version_tags(self):
        self.assertRegex(self.text, r'on:\s*\n\s*push:\s*\n\s*tags:\s*\["v\*"\]')
        self.assertNotIn("branches:", self.text)

    def test_build_and_installer_steps_match_the_runbook(self):
        runbook = RUNBOOK.read_text(encoding="utf-8")
        self.assertIn("build.bat", runbook)
        self.assertIn(r"build\installer.iss", runbook)
        self.assertIn("run: build.bat", self.text)
        self.assertIn(r"ISCC.exe" + '" build\\installer.iss', self.text)

    def test_installer_is_uploaded(self):
        self.assertIn("actions/upload-artifact@v4", self.text)
        self.assertIn("build/output/*-Setup.exe", self.text)

    def test_yaml_parses_when_pyyaml_is_available(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML not installed; text checks above cover it")
        data = yaml.safe_load(self.text)
        self.assertEqual(["v*"], data[True]["push"]["tags"])
        steps = data["jobs"]["installer"]["steps"]
        runs = [step.get("run", "") for step in steps]
        self.assertIn("build.bat", runs)
        self.assertTrue(any("installer.iss" in run for run in runs))
        self.assertTrue(any(re.search(r"upload-artifact", step.get("uses", ""))
                            for step in steps))


if __name__ == "__main__":
    unittest.main()
