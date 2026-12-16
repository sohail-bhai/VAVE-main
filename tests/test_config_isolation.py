"""Phase 2E WP0: automated tests must never write the real configuration.

A gate run once canonicalized the user's config.json through an endpoint
that calls update_setting() from a plain TestCase with no fixture
redirect. scripts/run_tests.py now isolates the child under a temporary
VAVE_STATE_ROOT and fingerprints the real files; these tests pin the
mechanism itself in a subprocess, where the import-time CONFIG_FILE
binding can be observed the same way the runner sets it up.
"""
import hashlib
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class StateRootIsolationTests(unittest.TestCase):
    def _probe(self, code, extra_env):
        env = dict(os.environ, **extra_env)
        return subprocess.run(
            [sys.executable, "-c", code], cwd=str(ROOT), env=env,
            capture_output=True, text=True, timeout=120)

    def test_state_root_env_redirects_config_and_data(self):
        with tempfile.TemporaryDirectory(prefix="vave-state-probe-") as temp:
            result = self._probe(
                "from assistant import config, paths\n"
                "print(config.CONFIG_FILE)\n"
                "print(paths.data_root())\n",
                {"VAVE_STATE_ROOT": temp})
            self.assertEqual(result.returncode, 0, result.stderr)
            lines = result.stdout.strip().splitlines()[-2:]
            for line in lines:
                self.assertTrue(
                    Path(line).resolve().is_relative_to(Path(temp).resolve()),
                    f"{line} escaped the isolated state root {temp}")

    def test_update_setting_under_isolation_leaves_real_config_untouched(self):
        real_config = ROOT / "config.json"
        before = _sha256(real_config) if real_config.exists() else None
        with tempfile.TemporaryDirectory(prefix="vave-state-probe-") as temp:
            result = self._probe(
                "from assistant.config import update_setting\n"
                "update_setting('user_name', 'probe-user')\n"
                "print('saved')\n",
                {"VAVE_STATE_ROOT": temp})
            self.assertEqual(result.returncode, 0, result.stderr)
            isolated = Path(temp) / "config.json"
            self.assertTrue(isolated.exists(), "probe wrote no config")
            self.assertIn("probe-user", isolated.read_text(encoding="utf-8"))
        after = _sha256(real_config) if real_config.exists() else None
        self.assertEqual(before, after,
                         "isolated probe modified the real config.json")


if __name__ == "__main__":
    unittest.main()
