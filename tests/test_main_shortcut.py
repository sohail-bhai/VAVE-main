import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from scripts import main_shortcut


@unittest.skipUnless(shutil.which("git"), "the desktop shortcut needs Git")
class MainShortcutTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.repository = root / "source checkout"
        self.repository.mkdir()
        self.builds = root / "cached builds"
        self.git = shutil.which("git")
        self.enterContext(mock.patch.dict(os.environ))
        os.environ.pop("GIT_CONFIG_COUNT", None)
        self.run_git("init", "-b", "main")
        self.run_git("config", "user.name", "VAVE fixture")
        self.run_git("config", "user.email", "fixture@example.invalid")

    def run_git(self, *args):
        return main_shortcut._git(self.git, self.repository, *args)

    def save_entry(self, text):
        (self.repository / "vave_gui.py").write_text(text, encoding="utf-8")
        self.run_git("add", "--", "vave_gui.py")
        self.run_git("commit", "-m", "fixture build")
        return self.run_git("rev-parse", "HEAD")

    def test_build_follows_main_while_the_source_checkout_is_dirty(self):
        first = self.save_entry("# first build\n")
        self.run_git("switch", "-c", "feature")
        second = self.save_entry("# newer build\n")
        (self.repository / "vave_gui.py").write_text("# uncommitted edit\n", encoding="utf-8")

        revision, entry = main_shortcut.prepare_build(self.repository, self.builds, self.git)
        self.assertEqual(first, revision)
        self.assertEqual("# first build\n", entry.read_text(encoding="utf-8"))
        self.assertEqual((revision, entry), main_shortcut.prepare_build(self.repository, self.builds, self.git))

        self.run_git("update-ref", "refs/heads/main", second, first)
        revision, entry = main_shortcut.prepare_build(self.repository, self.builds, self.git)
        self.assertEqual(second, revision)
        self.assertEqual("# newer build\n", entry.read_text(encoding="utf-8"))
        self.assertEqual("feature", self.run_git("branch", "--show-current"))
        self.assertEqual("# uncommitted edit\n", (self.repository / "vave_gui.py").read_text(encoding="utf-8"))

    def test_a_windowed_launch_passes_the_original_state_root(self):
        build = self.builds / "revision" / "vave_gui.py"
        with mock.patch.object(main_shortcut, "prepare_build", return_value=("revision", build)), \
             mock.patch.object(main_shortcut.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run, \
             mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.builds)}):
            self.assertEqual(0, main_shortcut.main([str(self.repository), "--git", self.git]))

        self.assertEqual(str(build), run.call_args.args[0][-1])
        self.assertEqual(self.repository, run.call_args.kwargs["cwd"])
        self.assertEqual(str(self.repository), run.call_args.kwargs["env"]["VAVE_STATE_ROOT"])
