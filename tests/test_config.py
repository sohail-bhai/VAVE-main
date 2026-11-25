"""Concurrency of the config store: two processes must not lose updates."""
import json
import subprocess
import sys
import tempfile
import shutil
import unittest
from pathlib import Path


class CrossProcessConfigTests(unittest.TestCase):
    """A GUI and a CLI run share config.json; a read-modify-write with only
    the threading lock could lose one side's change to the other's."""

    def test_concurrent_updates_of_different_keys_both_survive(self):
        tmpdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmpdir, ignore_errors=True)
        config_file = Path(tmpdir) / "config.json"

        def child(key, value):
            code = (
                "import sys; sys.path.insert(0, '.'); "
                "from assistant import config; "
                f"config.CONFIG_FILE = __import__('pathlib').Path({str(tmpdir)!r}) / 'config.json'; "
                "config._config_mtime = 0; "
                f"config.update_setting({key!r}, {value!r})"
            )
            return subprocess.Popen([sys.executable, "-c", code])

        a = child("volume_test_a", "A" * 5000)
        b = child("volume_test_b", "B" * 5000)
        a.wait()
        b.wait()
        data = json.loads(config_file.read_text(encoding="utf-8"))
        self.assertEqual("A" * 5000, data.get("volume_test_a"))
        self.assertEqual("B" * 5000, data.get("volume_test_b"))


if __name__ == "__main__":
    unittest.main()
