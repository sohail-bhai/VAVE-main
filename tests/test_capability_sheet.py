"""The generated capability sheet must describe the real catalog.

A hand-written "what can VAVE do" page is wrong the next time a tool lands.
These tests keep the generator honest: every tool in the security map appears,
an unmapped capability is visible rather than hidden, and the committed file is
current.
"""

import unittest
from pathlib import Path
from unittest import mock

from assistant import capability_sheet
from assistant import doctor
from assistant.control import capabilities


class SheetContentTests(unittest.TestCase):
    def setUp(self):
        self.text = capability_sheet.render()

    def test_every_capability_in_the_catalog_is_listed(self):
        for name in capabilities.CATALOG:
            self.assertIn(f"`{name}`", self.text)

    def test_every_tool_in_the_security_map_is_listed(self):
        missing = [tool for tool in capabilities.TOOL_CAPABILITIES
                   if f"`{tool}`" not in self.text]
        self.assertEqual([], missing)

    def test_an_unmapped_capability_is_shown_as_unmapped(self):
        rows = capability_sheet._tool_rows()
        # Not every catalog name has a tool, so patch one in to prove the label.
        with mock.patch.dict(capabilities.TOOL_CAPABILITIES,
                             {"fake_tool": "not.a.real.capability"}):
            rendered = capability_sheet.render()
        self.assertIn("unmapped", rendered)
        self.assertTrue(rows)


class SheetFreshnessTests(unittest.TestCase):
    def test_the_committed_sheet_is_current(self):
        path = capability_sheet.SHEET_PATH
        self.assertTrue(path.exists(), "docs/capabilities.md is missing")
        self.assertTrue(capability_sheet.is_current(path),
                        "run: python -m assistant.capability_sheet --write")

    def test_a_missing_sheet_is_a_warning(self):
        with mock.patch.object(Path, "exists", return_value=False):
            result = doctor.check_capability_sheet()
        self.assertEqual(doctor.WARN, result["status"])

    def test_a_stale_sheet_is_a_warning(self):
        with mock.patch.object(capability_sheet, "is_current", return_value=False):
            result = doctor.check_capability_sheet()
        self.assertEqual(doctor.WARN, result["status"])
        self.assertIn("--write", result["fix"])


class SheetCommandTests(unittest.TestCase):
    def test_write_then_check_passes_in_a_temporary_folder(self):
        import tempfile

        with tempfile.TemporaryDirectory(prefix="vave-sheet-") as root:
            target = Path(root) / "capabilities.md"
            capability_sheet.write(target)
            self.assertTrue(capability_sheet.is_current(target))

            target.write_text("hand-edited\n", encoding="utf-8")
            self.assertFalse(capability_sheet.is_current(target))


if __name__ == "__main__":
    unittest.main()
