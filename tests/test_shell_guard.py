"""shell_guard blocklist: PowerShell recursive deletes read like rm -rf."""
import unittest


class PowerShellRecursiveDeleteTests(unittest.TestCase):
    """Remove-Item/-Recurse is rm -rf in PowerShell clothing."""

    def _check(self, command):
        from assistant.shell_guard import check
        return check(command)

    def test_drive_root_recurse_is_refused(self):
        ok, reason = self._check(r"Remove-Item C:\ -Recurse -Force")
        self.assertFalse(ok)

    def test_absolute_recurse_is_refused(self):
        ok, _ = self._check(r"Remove-Item C:\Users -Recurse")
        self.assertFalse(ok)

    def test_alias_and_segmented_forms_are_refused(self):
        for command in (r"rm C:\Users -Recurse -Force",
                        r"ri D:\ -Recurse",
                        r"Get-Content x; Remove-Item C:\ -Recurse -Force"):
            with self.subTest(command=command):
                ok, _ = self._check(command)
                self.assertFalse(ok)

    def test_relative_recurse_is_still_allowed(self):
        ok, _ = self._check(r"Remove-Item .\cache -Recurse")
        self.assertTrue(ok)

    def test_single_file_removal_is_allowed(self):
        ok, _ = self._check("Remove-Item temp.log")
        self.assertTrue(ok)


if __name__ == "__main__":
    unittest.main()