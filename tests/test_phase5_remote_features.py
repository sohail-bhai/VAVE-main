"""Phase 5 TDD tests: remote scroll/drag, safe PC clipboard sync,
offline phone voice transcription, Ntfy push channel, and startup console log split.
"""

import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from assistant.api.app import create_app
from assistant.api.auth import ApiSecurity
from assistant.control.models import ActivityEvent, EventType
from assistant.control.notifier import Notification
from assistant.control.service import ControlPlane
from assistant.control.store import ControlStore


class StartupLogSeparationTests(unittest.TestCase):
    def test_ensure_vave_server_uses_console_log_to_avoid_rotating_handler_lock(self):
        scripts_dir = str(Path(__file__).resolve().parent.parent / "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        import start_remote_host

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scripts = root / "venv" / "Scripts"
            scripts.mkdir(parents=True)
            (scripts / "pythonw.exe").write_bytes(b"")
            (root / "main.py").write_text("# stub", encoding="utf-8")

            with mock.patch.object(start_remote_host, "is_port_open", return_value=False), \
                 mock.patch.object(start_remote_host, "_open_log_handles", return_value=mock.MagicMock()) as log_open, \
                 mock.patch("subprocess.Popen"):
                start_remote_host.ensure_vave_server(root)

        log_arg = log_open.call_args[0][0]
        self.assertEqual("remote-host.console.log", log_arg.name)


class NtfyChannelTests(unittest.TestCase):
    def test_ntfy_channel_delivers_when_enabled_and_policy_permits(self):
        from assistant.control.notifier import NtfyChannel

        sent = []

        def fake_post(url, body, headers):
            sent.append((url, body, headers))

        ev = ActivityEvent(type=EventType.APP_WATCH_FINISHED, message="ChatGPT finished in Brave")
        note = Notification(ev, urgency="done")

        ch = NtfyChannel(send=fake_post, topic="vave-test-topic", server="https://ntfy.sh", enabled=True)
        with mock.patch("assistant.notify_policy.decide", return_value="send"):
            ch.deliver(note)

        self.assertEqual(1, len(sent))
        self.assertEqual("https://ntfy.sh/vave-test-topic", sent[0][0])
        self.assertIn("ChatGPT finished", sent[0][1])

    def test_ntfy_channel_skips_when_disabled_or_policy_holds(self):
        from assistant.control.notifier import NtfyChannel

        sent = []
        ev = ActivityEvent(type=EventType.APP_WATCH_FINISHED, message="Done")
        note = Notification(ev, urgency="done")

        ch_off = NtfyChannel(send=lambda *a: sent.append(a), topic="abc", enabled=False)
        ch_off.deliver(note)
        self.assertEqual(0, len(sent))

        ch_hold = NtfyChannel(send=lambda *a: sent.append(a), topic="abc", enabled=True)
        with mock.patch("assistant.notify_policy.decide", return_value="digest"), \
             mock.patch("assistant.notify_policy.digest_add") as digest_mock:
            ch_hold.deliver(note)
        self.assertEqual(0, len(sent))
        digest_mock.assert_called_once()


class RemoteControlExtendedTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.mkdtemp(prefix="vave-phase5-api-")
        self.store = ControlStore(Path(self.tempdir) / "control.db")
        self.plane = ControlPlane(store=self.store)
        self.guard = ApiSecurity(self.store, require_auth=False, trust_local=True)
        self.app = create_app(control=self.plane, security=self.guard)
        self.client = TestClient(self.app)

    def tearDown(self):
        self.app.state.app_watcher.stop_all()
        self.store.close()
        import shutil
        shutil.rmtree(self.tempdir, ignore_errors=True)

    def test_scroll_and_drag_actions_delegate_safely(self):
        with mock.patch("assistant.guard.dry_run_active", return_value=False), \
             mock.patch("assistant.api.routes_system._screen_dimensions", return_value=(1920, 1080)), \
             mock.patch("assistant.tasks_windows.scroll", return_value="Scrolled -5 units.") as scroll_mock, \
             mock.patch("assistant.tasks_windows.drag_and_drop", return_value="Dragged.") as drag_mock:
            r_scroll = self.client.post("/api/system/remote-input", json={"action": "scroll", "clicks": -5})
            r_drag = self.client.post(
                "/api/system/remote-input",
                json={"action": "drag", "x_ratio": 0.1, "y_ratio": 0.2, "end_x_ratio": 0.6, "end_y_ratio": 0.7},
            )

        self.assertEqual(200, r_scroll.status_code, r_scroll.text)
        scroll_mock.assert_called_once_with(-5)
        self.assertEqual(200, r_drag.status_code, r_drag.text)
        drag_mock.assert_called_once()

    def test_clipboard_get_redacts_secrets_and_post_sets_clipboard(self):
        fake_pyperclip = mock.MagicMock()
        fake_pyperclip.paste.side_effect = ["sk-proj-supersecretkey1234567890abcd", "hello world"]
        with mock.patch.dict("sys.modules", {"pyperclip": fake_pyperclip}), \
             mock.patch("assistant.guard.dry_run_active", return_value=False), \
             mock.patch("assistant.tasks_windows.press_key", return_value="Pressed ctrl+v.") as paste_key:
            secret_res = self.client.get("/api/system/clipboard")
            self.assertEqual(200, secret_res.status_code)
            self.assertTrue(secret_res.json()["redacted"])
            self.assertEqual("", secret_res.json()["text"])

            plain_res = self.client.get("/api/system/clipboard")
            self.assertEqual(200, plain_res.status_code)
            self.assertFalse(plain_res.json()["redacted"])
            self.assertEqual("hello world", plain_res.json()["text"])

            set_res = self.client.post("/api/system/clipboard", json={"text": "copied note", "paste": True})
            self.assertEqual(200, set_res.status_code)
            self.assertTrue(set_res.json()["ok"])
            fake_pyperclip.copy.assert_called_once_with("copied note")
            paste_key.assert_called_once_with("ctrl+v")

    def test_voice_endpoint_transcribes_uploaded_audio_and_rejects_empty(self):
        empty_res = self.client.post(
            "/api/system/voice",
            files={"file": ("empty.wav", b"", "audio/wav")},
        )
        self.assertEqual(400, empty_res.status_code)

        fake_wav = b"RIFF$\x00\x00\x00WAVEfmt " + (b"\x00" * 64)
        with mock.patch("assistant.api.routes_system._transcribe_audio_bytes", return_value=("open notepad", "whisper")) as tr_mock:
            ok_res = self.client.post(
                "/api/system/voice",
                files={"file": ("note.wav", io.BytesIO(fake_wav), "audio/wav")},
            )
        self.assertEqual(200, ok_res.status_code, ok_res.text)
        self.assertEqual("open notepad", ok_res.json()["text"])
        self.assertEqual("whisper", ok_res.json()["engine"])
        tr_mock.assert_called_once()


class AppLaunchStdioDetachmentTests(unittest.TestCase):
    def test_win32_open_app_detaches_stdio_so_gui_children_cannot_hang(self):
        import subprocess
        from types import SimpleNamespace
        from assistant import system_tasks

        recorded = {}

        def fake_run(cmd, **kwargs):
            recorded["cmd"] = cmd
            recorded["kwargs"] = kwargs
            return SimpleNamespace(returncode=0)

        with mock.patch("assistant.system_tasks.get_os", return_value="windows"), \
             mock.patch("assistant.system_tasks._ensure_com"), \
             mock.patch("assistant.system_tasks.speak"), \
             mock.patch("assistant.system_tasks._find_window", return_value=None), \
             mock.patch("subprocess.run", side_effect=fake_run), \
             mock.patch("time.sleep"):
            system_tasks.open_app("notepad")

        kwargs = recorded.get("kwargs", {})
        self.assertFalse(kwargs.get("capture_output", False))
        self.assertEqual(subprocess.DEVNULL, kwargs.get("stdin"))
        self.assertEqual(subprocess.DEVNULL, kwargs.get("stdout"))
        self.assertEqual(subprocess.DEVNULL, kwargs.get("stderr"))
        self.assertTrue(kwargs.get("close_fds"))


if __name__ == "__main__":
    unittest.main()
