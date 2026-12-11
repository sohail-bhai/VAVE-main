"""Tests for backend performance improvements (overview cache, JPEG screen, compact prompt, 409 backoff)."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from assistant import brain_prompts, telegram_worker
from assistant.api.app import create_app
from assistant.api.auth import ApiSecurity
from assistant.api.routes_system import capture_screen_jpeg
from assistant.control.service import ControlPlane
from assistant.control.store import ControlStore


class SystemOverviewCacheAndJpegTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.mkdtemp(prefix="vave-perf-test-")
        self.store = ControlStore(Path(self.tempdir) / "control.db")
        self.plane = ControlPlane(store=self.store)
        self.guard = ApiSecurity(self.store, require_auth=False, trust_local=True)
        self.client = TestClient(create_app(control=self.plane, security=self.guard))

    def tearDown(self):
        self.store.close()
        import shutil
        shutil.rmtree(self.tempdir, ignore_errors=True)

    def test_overview_caches_heavy_probes_and_keeps_live_focus_stopped_fresh(self):
        with mock.patch(
            "assistant.api.routes_system._probe_ollama",
            return_value={"online": True, "models": ["qwen2.5:3b"], "loaded_models": []},
        ) as probe_ol, mock.patch(
            "assistant.api.routes_system._probe_tailscale",
            return_value={"installed": True, "connected": True, "ip": "100.64.0.9", "dns_name": ""},
        ) as probe_ts, mock.patch(
            "assistant.api.routes_system._host_metrics",
            return_value={"hostname": "MSI", "uptime_seconds": 100, "cpu_percent": 12.0, "memory": None, "battery": None, "disk": None},
        ) as probe_hm:
            r1 = self.client.get("/api/system/overview")
            r2 = self.client.get("/api/system/overview")

        self.assertEqual(200, r1.status_code)
        self.assertEqual(200, r2.status_code)
        self.assertEqual(1, probe_ol.call_count)
        self.assertEqual(1, probe_ts.call_count)
        self.assertEqual(1, probe_hm.call_count)

        # Mutating stop/focus reflects immediately even while probes are cached.
        self.client.post("/api/emergency-stop")
        try:
            with mock.patch("assistant.api.routes_system._probe_ollama") as p_ol:
                r3 = self.client.get("/api/system/overview")
            self.assertEqual(200, r3.status_code)
            self.assertTrue(r3.json()["stopped"])
            self.assertEqual(0, p_ol.call_count)
        finally:
            self.client.post("/api/resume")

        # Explicit ?refresh=1 forces re-probing.
        with mock.patch(
            "assistant.api.routes_system._probe_ollama",
            return_value={"online": True, "models": ["phi4:latest"], "loaded_models": []},
        ) as forced_ol:
            r4 = self.client.get("/api/system/overview?refresh=1")
        self.assertEqual(200, r4.status_code)
        self.assertEqual(1, forced_ol.call_count)
        self.assertEqual(["phi4:latest"], r4.json()["ollama"]["models"])

    def test_screenshot_supports_jpeg_format_and_preserves_png_default(self):
        with mock.patch("assistant.api.routes_system.capture_screen_jpeg", return_value=b"\xff\xd8\xff\xe0fakejpg") as jpg_fn:
            res = self.client.get("/api/system/screenshot?format=jpeg&max_width=1280")
        self.assertEqual(200, res.status_code)
        self.assertEqual("image/jpeg", res.headers["content-type"])
        self.assertTrue(res.content.startswith(b"\xff\xd8\xff"))
        jpg_fn.assert_called_once()

    def test_capture_screen_jpeg_encodes_resized_jpeg_bytes(self):
        from PIL import Image

        img = Image.new("RGB", (1920, 1080), color=(24, 24, 24))
        with mock.patch("PIL.ImageGrab.grab", return_value=img):
            data = capture_screen_jpeg(max_width=960, quality=75)
        self.assertTrue(data.startswith(b"\xff\xd8\xff"))
        self.assertLess(len(data), 50_000)


class ScopedSystemPromptTests(unittest.TestCase):
    def test_narrow_readonly_tool_set_uses_compact_system_prompt(self):
        full = brain_prompts.get_system_prompt()
        compact = brain_prompts.get_system_prompt_for_tools(["analyze_screen", "read_screen", "list_windows", "take_screenshot"])
        self.assertLess(len(compact), 2200)
        self.assertLess(len(compact), len(full) // 3)
        self.assertIn("VAVE", compact)

    def test_broad_tool_set_keeps_full_system_prompt(self):
        full = brain_prompts.get_system_prompt()
        broad = brain_prompts.get_system_prompt_for_tools(["browse", "browser_click", "gitlab_read_file", "open_app"])
        self.assertEqual(full, broad)

    def test_run_task_step_uses_compact_prompt_for_screen_query(self):
        from assistant import ai_brain

        captured = {}

        def fake_loop(conversation, **kwargs):
            captured["system"] = conversation[0]["content"]
            captured["tools"] = [t["function"]["name"] for t in (kwargs.get("tools") or [])]
            return {"outcome": "completed", "output": "Desktop visible.", "tools": ["analyze_screen"], "steps": 1}

        with mock.patch.object(ai_brain, "_agent_loop", side_effect=fake_loop), \
             mock.patch.object(ai_brain, "_memory_message", return_value={"role": "system", "content": ""}):
            out = ai_brain.run_task_step("what is on my screen right now")

        self.assertEqual("Desktop visible.", out)
        self.assertEqual(["analyze_screen", "read_screen", "list_windows", "take_screenshot"], captured["tools"])
        self.assertLess(len(captured["system"]), 2200)


class TelegramConflictBackoffTests(unittest.TestCase):
    def test_conflict_backoff_grows_exponentially_with_cap(self):
        delays = [telegram_worker._next_conflict_delay(n) for n in (1, 2, 3, 4, 5, 6)]
        self.assertEqual([30.0, 60.0, 120.0, 240.0, 300.0, 300.0], delays)


if __name__ == "__main__":
    unittest.main()
