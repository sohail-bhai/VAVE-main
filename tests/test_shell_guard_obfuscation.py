"""shell_guard obfuscation: dangerous forms refused, harmless cousins allowed (H4).

Each dangerous form hides a root, home or drive delete behind cmd escapes,
environment variables, PowerShell syntax or a wrapper. Each harmless cousin
looks similar but only touches a relative path or a single file.
"""
import unittest


DANGEROUS = (
    # cmd ^ escapes
    r"del ^/s ^/q C:\\",
    r"rd ^/s ^/q C:\\",
    # environment variables: the real path is only known at run time
    r"del /s /q %SystemRoot%\*",
    r"rd /s /q %USERPROFILE%",
    # PowerShell variables, quoted and concatenated paths
    r"Remove-Item $env:USERPROFILE -Recurse -Force",
    r'Remove-Item "C:\" -Recurse -Force',
    r"Remove-Item 'C:\Users' -Recurse",
    r"Remove-Item ('C:' + '\') -Recurse -Force",
    r'Remove-Item "C:\Us"+"ers" -Recurse',
    # PowerShell backtick escape
    "Remove-Item C:`\\ -Recurse -Force",
    # cmd wrappers
    r"cmd /c del /s /q C:\\",
    r'cmd.exe /c "rd /s /q C:\"',
    r"start /wait cmd /c del /s C:\\",
    r'start "" rd /s /q %USERPROFILE%',
    r"echo ok & rd /s /q C:\\",
    r"dir & rm -rf ~",
    # PowerShell wrappers
    r'powershell -Command "Remove-Item C:\ -Recurse"',
    'powershell -NoProfile -Command "Remove-Item C:\\ -Recurse"',
    r"pwsh -c Remove-Item C:\ -Recurse -Force",
    r"cmd /c powershell -c Remove-Item C:\ -Recurse",
    # Unix root, home and whole-folder forms
    "rm -rf ~",
    "rm -rf $HOME",
    "rm -rf /",
    "rm -fr /*",
    "rm -r -f /",
    'rm -rf "/"',
    "sudo rm -rf /",
    "ls && rm -rf /",
    "rd /s /q \\",
    "rm -rf \\",
    "rm -rf .",
    "rm -rf ./*",
    r"rd /s .",
    r"Remove-Item . -Recurse",
    # drive paths through other flag spellings
    r"Remove-Item -Path C:\ -Recurse",
    r"Remove-Item C:\* -Recurse",
    r"del /s /q C:/",
    r"rmdir /s /q C:\\",
)

HARMLESS = (
    "clean up my desktop icons",
    "del temp.txt",
    "del /f temp.txt",
    "del %TEMP%\\file.log",
    "rd /s build",
    "rd /s build & dir",
    "rm -rf ./build",
    "rm temp.log",
    "rmdir /s /q build",
    'echo "rm -rf /"',
    'grep "rm -rf /" notes.txt',
    "echo ok & dir",
    "echo a ^& b",
    "cd build & rd /s build",
    "git status",
    "dir C:\\",
    "copy a.txt b.txt",
    "start notepad",
    "start chrome https://example.com",
    "cmd /c dir",
    "powershell -c Get-ChildItem",
    r"Remove-Item .\cache -Recurse",
    r"powershell -c Remove-Item .\build -Recurse",
    r"Remove-Item $env:TEMP\old.log",
)


class ObfuscatedDangerousTests(unittest.TestCase):
    def test_dangerous_forms_are_refused(self):
        from assistant.shell_guard import check
        for command in DANGEROUS:
            with self.subTest(command=command):
                ok, reason = check(command)
                self.assertFalse(ok, "expected refusal, got allowed")
                self.assertTrue(reason)

    def test_encoded_powershell_is_still_refused(self):
        from assistant.shell_guard import check
        for command in ("powershell -c -enc ZQBj", "powershell -EncodedCommand ZQBj"):
            with self.subTest(command=command):
                ok, _ = check(command)
                self.assertFalse(ok)


class HarmlessCousinTests(unittest.TestCase):
    def test_harmless_forms_are_allowed(self):
        from assistant.shell_guard import check
        for command in HARMLESS:
            with self.subTest(command=command):
                ok, reason = check(command)
                self.assertTrue(ok, f"over-refused: {reason}")


if __name__ == "__main__":
    unittest.main()
