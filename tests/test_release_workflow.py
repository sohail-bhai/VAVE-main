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
BUILD_RUN = r".\build.bat --installer"
INSTALLER_RUN = r'& "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" .\build\installer.iss'


class ReleaseWorkflowTests(unittest.TestCase):

    def setUp(self):
        self.text = WORKFLOW.read_text(encoding="utf-8")

    def test_runs_only_on_version_tags(self):
        self.assertRegex(self.text, r'on:\s*\n\s*push:\s*\n\s*tags:\s*\["v\*"\]')
        self.assertNotIn("branches:", self.text)

    def test_build_and_installer_steps_match_the_runbook(self):
        runbook = RUNBOOK.read_text(encoding="utf-8")
        self.assertIn("build.bat --installer", runbook)
        self.assertIn(r"build\installer.iss", runbook)
        self.assertIn(f"run: {BUILD_RUN}", self.text)
        self.assertIn(f"run: '{INSTALLER_RUN}'", self.text)

    def test_installer_is_uploaded(self):
        self.assertIn("actions/upload-artifact@v4", self.text)
        installer = (ROOT / "build" / "installer.iss").read_text(encoding="utf-8")
        artifact = re.search(r"(?m)^OutputBaseFilename=(.+)$", installer)
        self.assertIsNotNone(artifact)
        self.assertIn(f"build/output/{artifact[1]}.exe", self.text)
        self.assertIn(r"..\dist\VAVE\*", installer)
        build_script = (ROOT / "build.bat").read_text(encoding="utf-8")
        self.assertIn('if /i "%~1"=="--installer" set "BUNDLE_NAME=VAVE"', build_script)
        self.assertIn('--name "%BUNDLE_NAME%"', build_script)

    def test_yaml_parses_when_pyyaml_is_available(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML not installed; text checks above cover it")
        data = yaml.safe_load(self.text)
        self.assertEqual(["v*"], data[True]["push"]["tags"])
        steps = data["jobs"]["installer"]["steps"]
        runs = [step.get("run", "") for step in steps]
        self.assertIn(BUILD_RUN, runs)
        self.assertIn(INSTALLER_RUN, runs)
        self.assertTrue(any(re.search(r"upload-artifact", step.get("uses", ""))
                            for step in steps))


if __name__ == "__main__":
    unittest.main()
