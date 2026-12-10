"""Tests for scripts/start_remote_host.py startup launcher."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))


class RemoteHostStartupTests(unittest.TestCase):
    def test_ensure_ollama_skips_when_port_already_open(self):
        import start_remote_host

        with mock.patch.object(start_remote_host, "is_port_open", return_value=True), \
             mock.patch("subprocess.Popen") as popen:
            result = start_remote_host.ensure_ollama_serving()

        self.assertEqual("already_running", result["status"])
        popen.assert_not_called()

    def test_ensure_ollama_starts_detached_with_models_dir_on_e_drive(self):
        import start_remote_host

        with tempfile.TemporaryDirectory() as tmp:
            fake_exe = Path(tmp) / "ollama.exe"
            fake_exe.write_bytes(b"")
            log_file = Path(tmp) / "logs" / "ollama.log"

            with mock.patch.object(start_remote_host, "is_port_open", return_value=False), \
                 mock.patch.object(start_remote_host, "find_ollama_exe", return_value=fake_exe), \
                 mock.patch("subprocess.Popen") as popen:
                result = start_remote_host.ensure_ollama_serving(
                    models_dir=r"E:\ollama\models",
                    log_path=log_file,
                )

            self.assertEqual("started", result["status"])
            popen.assert_called_once()
            cmd, kwargs = popen.call_args[0][0], popen.call_args[1]
            self.assertEqual([str(fake_exe), "serve"], cmd)
            self.assertEqual(r"E:\ollama\models", kwargs["env"]["OLLAMA_MODELS"])

    def test_ensure_vave_server_skips_when_port_open(self):
        import start_remote_host

        with mock.patch.object(start_remote_host, "is_port_open", return_value=True), \
             mock.patch("subprocess.Popen") as popen:
            result = start_remote_host.ensure_vave_server(REPO_ROOT)

        self.assertEqual("already_running", result["status"])
        popen.assert_not_called()

    def test_ensure_vave_server_spawns_server_bound_for_phone_access(self):
        import start_remote_host

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scripts = root / "venv" / "Scripts"
            scripts.mkdir(parents=True)
            pyw = scripts / "pythonw.exe"
            pyw.write_bytes(b"")
            (root / "main.py").write_text("# stub", encoding="utf-8")

            with mock.patch.object(start_remote_host, "is_port_open", return_value=False), \
                 mock.patch("subprocess.Popen") as popen:
                result = start_remote_host.ensure_vave_server(root, host="0.0.0.0", port=8765)

            self.assertEqual("started", result["status"])
            popen.assert_called_once()
            cmd, kwargs = popen.call_args[0][0], popen.call_args[1]
            self.assertEqual(str(pyw), cmd[0])
            self.assertIn("--server", cmd)
            self.assertIn("0.0.0.0", cmd)
            self.assertIn("8765", cmd)
            self.assertEqual(str(root), kwargs["cwd"])
            self.assertEqual(r"E:\programs\ms-playwright", kwargs["env"]["PLAYWRIGHT_BROWSERS_PATH"])

    def test_build_status_report_handles_ports_and_shortcut(self):
        import start_remote_host

        with tempfile.TemporaryDirectory() as tmp:
            shortcut = Path(tmp) / "VAVE Remote Host.lnk"
            shortcut.write_bytes(b"")
            with mock.patch.object(start_remote_host, "is_port_open", side_effect=[True, False]), \
                 mock.patch.object(start_remote_host, "startup_shortcut_path", return_value=shortcut):
                status = start_remote_host.collect_status()

        self.assertTrue(status["ollama_listening"])
        self.assertFalse(status["vave_listening"])
        self.assertTrue(status["startup_installed"])


if __name__ == "__main__":
    unittest.main()
