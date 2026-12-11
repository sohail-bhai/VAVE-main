"""Phase 2 TDD tests: SQLite WAL checkpointing, UTF-8 server logging,
Google OAuth revoked-state surfacing in overview, and Ollama tier inventory.
"""

import logging
import tempfile
import unittest
from pathlib import Path
from unittest import mock


class WalCheckpointTests(unittest.TestCase):
    def test_checkpoint_and_close_truncate_wal_file(self):
        from assistant.control.store import ControlStore
        from assistant.control.models import ActivityEvent, EventType

        with tempfile.TemporaryDirectory(prefix="vave-wal-") as tmp:
            db_path = Path(tmp) / "control.db"
            wal_path = Path(tmp) / "control.db-wal"
            store = ControlStore(db_path=db_path)
            try:
                for i in range(40):
                    store.save_event(
                        ActivityEvent(
                            type=EventType.NOTE,
                            message=f"WAL write entry #{i} " + ("x" * 200),
                        )
                    )
                self.assertTrue(wal_path.exists())
                self.assertGreater(wal_path.stat().st_size, 0)
                result = store.checkpoint("TRUNCATE")
                self.assertIsNotNone(result)
                self.assertEqual(wal_path.stat().st_size, 0)

                # Write again so close() must flush and truncate WAL automatically.
                store.save_event(ActivityEvent(type=EventType.NOTE, message="more wal " * 50))
                self.assertGreater(wal_path.stat().st_size, 0)
            finally:
                store.close()
            if wal_path.exists():
                self.assertEqual(wal_path.stat().st_size, 0)

    def test_maybe_checkpoint_only_truncates_when_wal_exceeds_threshold(self):
        from assistant.control.store import ControlStore
        from assistant.control.models import ActivityEvent, EventType

        with tempfile.TemporaryDirectory(prefix="vave-wal-thresh-") as tmp:
            db_path = Path(tmp) / "control.db"
            wal_path = Path(tmp) / "control.db-wal"
            store = ControlStore(db_path=db_path)
            try:
                store.save_event(ActivityEvent(type=EventType.NOTE, message="small " * 40))
                size = wal_path.stat().st_size
                self.assertGreater(size, 0)
                self.assertFalse(store.maybe_checkpoint(max_wal_bytes=size + 10_000))
                self.assertEqual(wal_path.stat().st_size, size)

                self.assertTrue(store.maybe_checkpoint(max_wal_bytes=10))
                self.assertEqual(wal_path.stat().st_size, 0)
            finally:
                store.close()


class ServerLoggingConfigTests(unittest.TestCase):
    def test_access_log_config_keeps_token_redaction_and_adds_utf8_file_handler(self):
        from assistant.api.app import access_log_config

        cfg = access_log_config()
        self.assertIn("redact_token", cfg["loggers"]["uvicorn.access"]["filters"])
        self.assertIn("remote_file", cfg["handlers"])
        handler = cfg["handlers"]["remote_file"]
        self.assertEqual(handler.get("encoding"), "utf-8")
        self.assertIn("remote_file", cfg["loggers"]["uvicorn.access"]["handlers"])
        self.assertIn("remote_default_file", cfg["loggers"]["uvicorn"]["handlers"])


class GoogleConnectionStateTests(unittest.TestCase):
    def test_revoked_refresh_surfaces_explicit_revoked_reason(self):
        from assistant.workspace import auth

        with mock.patch.object(auth, "google_libraries_available", return_value=True), \
             mock.patch.object(auth, "has_client_secrets", return_value=True), \
             mock.patch.object(auth, "has_token", return_value=True), \
             mock.patch.object(auth, "load_saved_credentials", return_value=None), \
             mock.patch.object(auth, "_refresh_permanent_failure", True):
            state = auth.connection_state()

        self.assertEqual(state["state"], auth.NEEDS_AUTHORIZATION)
        self.assertTrue(state.get("revoked"))
        self.assertEqual(state.get("reason"), "invalid_grant")
        self.assertIn("revoked", state["detail"].lower())

    def test_overview_exposes_google_status_from_connection_state(self):
        from fastapi.testclient import TestClient
        from assistant.api.app import create_app
        from assistant.api.auth import ApiSecurity
        from assistant.control.service import ControlPlane
        from assistant.control.store import ControlStore
        from assistant.workspace import auth

        with tempfile.TemporaryDirectory(prefix="vave-overview-google-") as tmp:
            store = ControlStore(Path(tmp) / "control.db")
            plane = ControlPlane(store=store)
            app = None
            try:
                fake_google = {
                    "state": auth.NEEDS_AUTHORIZATION,
                    "revoked": True,
                    "reason": "invalid_grant",
                    "detail": "Google access expired or was revoked. Reconnect Google to sign in again.",
                }
                guard = ApiSecurity(store, require_auth=False, trust_local=True)
                with mock.patch("assistant.api.routes_system._probe_ollama", return_value={"online": False, "models": [], "loaded_models": []}), \
                     mock.patch("assistant.api.routes_system._probe_tailscale", return_value={"installed": False, "running": False, "ip": "", "dns_name": "", "peers_online": 0}), \
                     mock.patch("assistant.api.routes_system._probe_google", return_value=fake_google):
                    app = create_app(control=plane, security=guard)
                    client = TestClient(app)
                    res = client.get("/api/system/overview?refresh=true")
                self.assertEqual(res.status_code, 200)
                body = res.json()
                self.assertEqual(body["google"], fake_google)
                self.assertFalse(body["integrations"]["google"])
            finally:
                if app is not None:
                    app.state.app_watcher.stop_all()
                plane.close()


class ModelInventoryTests(unittest.TestCase):
    def test_available_model_inventory_reports_tiers_and_unassigned_models(self):
        from assistant import model_selection

        def fake_setting(key, default=None):
            mapping = {
                "llm_model_fast": "qwen2.5:3b",
                "llm_model_smart": "qwen3:4b",
                "llm_model_deep": "",
                "llm_model_vision": "moondream:latest",
                "model_route_simple": "",
                "model_route_standard": "",
                "model_route_complex": "",
            }
            return mapping.get(key, default)

        with mock.patch.object(
            model_selection,
            "installed_models",
            return_value={"qwen2.5:3b", "qwen3:4b", "qwen3.5:9b", "phi4:latest", "moondream:latest"},
        ), mock.patch.object(model_selection, "get_setting", side_effect=fake_setting):
            inv = model_selection.available_model_inventory()

        self.assertTrue(inv["ollama_reachable"])
        self.assertEqual(inv["tiers"]["simple"], "qwen2.5:3b")
        self.assertEqual(inv["tiers"]["standard"], "qwen3:4b")
        self.assertEqual(inv["missing_tiers"], [])
        self.assertEqual(inv["unassigned_installed"], ["phi4:latest", "qwen3.5:9b"])

    def test_probe_ollama_includes_configured_tiers(self):
        from assistant.api import routes_system
        from assistant import model_selection

        class _FakeResp:
            def __init__(self, body):
                self._body = body

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                import json
                return json.dumps(self._body).encode("utf-8")

        def fake_urlopen(url, timeout=0.5):
            if url.endswith("/api/tags"):
                return _FakeResp({"models": [{"name": "qwen2.5:3b"}, {"name": "qwen3.5:9b"}]})
            return _FakeResp({"models": []})

        with mock.patch("assistant.api.routes_system.urllib.request.urlopen", side_effect=fake_urlopen), \
             mock.patch.object(model_selection, "_tier_models", return_value=("qwen2.5:3b", "qwen3:4b", "qwen3.5:9b")):
            out = routes_system._probe_ollama()

        self.assertTrue(out["online"])
        self.assertEqual(
            out.get("tiers"),
            {"simple": "qwen2.5:3b", "standard": "qwen3:4b", "complex": "qwen3.5:9b"},
        )


if __name__ == "__main__":
    unittest.main()
