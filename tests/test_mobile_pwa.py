"""Unit tests for the mobile PWA client served at /m."""

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from assistant.api.app import create_app
from assistant.api.auth import ApiSecurity
from assistant.control.service import ControlPlane
from assistant.control.executor import TaskExecutor
from assistant.control.store import ControlStore

MOBILE_DIR = Path(__file__).resolve().parent.parent / "mobile" / "pwa"


class MobilePwaTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.mkdtemp(prefix="vave-mobile-test-")
        self.store = ControlStore(Path(self.tempdir) / "control.db")
        self.plane = ControlPlane(store=self.store)
        self.guard = ApiSecurity(self.store, require_auth=True, trust_local=False)
        self.client = TestClient(create_app(control=self.plane, security=self.guard))

    def tearDown(self):
        self.store.close()
        import shutil
        shutil.rmtree(self.tempdir, ignore_errors=True)

    def _headers(self):
        code = self.guard.issue_pairing_code()["code"]
        claim = self.client.post("/api/pair", json={"code": code, "name": "TestPhone"})
        self.assertEqual(201, claim.status_code)
        return {"Authorization": f"Bearer {claim.json()['token']}"}

    def test_shell_files_served(self):
        index = self.client.get("/m/")
        self.assertEqual(200, index.status_code)
        self.assertIn("VAVE Mobile", index.text)

        for asset in ("styles.css", "app.js", "sw.js",
                      "manifest.webmanifest", "icon-192.svg", "icon-512.svg"):
            res = self.client.get(f"/m/{asset}")
            self.assertEqual(200, res.status_code, f"/m/{asset}")

    def test_manifest_is_valid_json(self):
        raw = (MOBILE_DIR / "manifest.webmanifest").read_text(encoding="utf-8")
        manifest = json.loads(raw)
        self.assertIn("name", manifest)
        self.assertEqual("standalone", manifest.get("display"))
        for icon in manifest["icons"]:
            self.assertTrue((MOBILE_DIR / icon["src"]).is_file())

    def test_service_worker_never_caches_api(self):
        sw = (MOBILE_DIR / "sw.js").read_text(encoding="utf-8")
        self.assertIn("/api/", sw)

    def test_mobile_paths_are_public_but_api_is_not(self):
        self.assertEqual(200, self.client.get("/m/").status_code)
        self.assertEqual(401, self.client.get("/api/tasks").status_code)
        self.assertEqual(401, self.client.post("/api/tasks", json={"goal": "hi"}).status_code)

    def test_goal_lifecycle_api_used_by_the_app(self):
        headers = self._headers()

        created = self.client.post(
            "/api/tasks",
            json={"goal": "what time is it", "autoplan": False, "run": False,
                  "steps": ["Tell the time"]},
            headers=headers,
        )
        self.assertEqual(201, created.status_code)
        task_id = created.json()["id"]
        detail = self.client.get(f"/api/tasks/{task_id}", headers=headers)
        self.assertEqual(200, detail.status_code)
        self.assertEqual("what time is it", detail.json()["goal"])
        self.assertEqual(1, len(detail.json()["steps"]))
        self.assertEqual("pending", detail.json()["steps"][0]["status"].lower())

        approvals = self.client.get("/api/approvals?pending_only=true", headers=headers)
        self.assertEqual(200, approvals.status_code)

        notifications = self.client.get("/api/notifications?limit=30", headers=headers)
        self.assertEqual(200, notifications.status_code)

    def test_phone_preview_approval_and_verified_artifact(self):
        from assistant import audit, files

        directory = Path(self.tempdir).resolve()
        source = directory / "Agenda.txt"
        source.write_text("Demo on Friday.", encoding="utf-8")
        output = directory / "Agenda - summary.md"
        runner = TaskExecutor(plane=self.plane, approval_timeout=5, max_attempts=1)
        self.plane.add_policy_rule("filesystem.read", "allow")
        self.plane.add_policy_rule("filesystem.write", "require_approval")
        self.client = TestClient(create_app(control=self.plane, security=self.guard, executor=runner))
        headers = self._headers()
        goal = "summarize Agenda.txt and save the summary"

        with mock.patch.object(files, "shares", return_value=[directory]), \
             mock.patch.object(audit, "_audit_path", directory / "audit.jsonl"), \
             mock.patch("assistant.file_summary._summarize", return_value="Demo on Friday.") as model:
            preview = self.client.post("/api/tasks/plan", json={"goal": goal}, headers=headers)
            self.assertEqual(200, preview.status_code)
            self.assertEqual([], self.client.get("/api/tasks", headers=headers).json())
            model.assert_not_called()

            task = self.client.post("/api/tasks", headers=headers, json={
                "goal": goal, "plan": preview.json()["steps"], "run": True,
            })
            self.assertEqual(201, task.status_code, task.text)
            task_id = task.json()["id"]
            path = f"/api/tasks/{task_id}"
            deadline = time.monotonic() + 4
            pending = []
            while not pending and time.monotonic() < deadline:
                pending = self.client.get("/api/approvals?pending_only=true", headers=headers).json()
                if not pending:
                    time.sleep(0.05)
            self.assertEqual(["filesystem.write"], [item["capability"] for item in pending],
                             self.client.get(path, headers=headers).json())
            self.assertFalse(output.exists())
            approved = self.client.post(f"/api/approvals/{pending[0]['id']}",
                                        json={"approved": True}, headers=headers)
            self.assertEqual(200, approved.status_code, approved.text)
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline:
                detail = self.client.get(path, headers=headers).json()
                if detail["status"] in {"completed", "failed", "cancelled"}:
                    break
                time.sleep(0.02)

            self.assertEqual("completed", detail["status"], detail)
            self.assertIn("Verified summary saved", detail["summary"])
            self.assertIn("Verified summary saved", detail["steps"][0]["detail"])
            self.assertIn("Demo on Friday.", output.read_text(encoding="utf-8"))

    def test_mobile_pwa_prefills_origin_and_pairs_and_prompts_in_browser(self):
        import importlib.util
        import threading
        import uvicorn

        if importlib.util.find_spec("playwright") is None:
            self.skipTest("playwright is not installed")

        from playwright.sync_api import sync_playwright
        from assistant.control.planner import Planner

        planner = Planner(ask=lambda _goal: '[{"label": "Compute answer", "depends_on": []}]')
        runner = TaskExecutor(
            plane=self.plane,
            planner=planner,
            runner=lambda instruction, _ctx: "The answer is 4.",
        )
        app = create_app(control=self.plane, security=self.guard, executor=runner)
        config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning", lifespan="off")
        server = uvicorn.Server(config)
        server.install_signal_handlers = lambda: None
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()

        try:
            deadline = time.monotonic() + 10.0
            while not server.started and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertTrue(server.started, "uvicorn failed to start")
            port = server.servers[0].sockets[0].getsockname()[1]
            base_url = f"http://127.0.0.1:{port}"
            code = self.guard.issue_pairing_code()["code"]

            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                try:
                    page = browser.new_page()
                    page.set_default_timeout(5000)
                    page.goto(f"{base_url}/m/#pair={code}", wait_until="domcontentloaded")
                    page.wait_for_function(
                        "() => document.getElementById('login-host').value !== ''"
                    )
                    self.assertEqual(base_url, page.input_value("#login-host"))
                    self.assertFalse(page.is_hidden("#pane-pair"))
                    self.assertEqual(code, page.input_value("#login-code"))
                    self.assertNotIn(code, page.url)

                    page.click("#btn-pair")
                    page.wait_for_selector("#view-app:not([hidden])")

                    page.fill("#goal-input", "what is 2 + 2?")
                    page.click("#preview-goal")
                    page.wait_for_selector("#goal-preview:not([hidden])")
                    page.click("#run-plan")

                    page.wait_for_function(
                        "() => document.getElementById('task-list').innerText.includes('The answer is 4.')"
                    )

                    page.click("#btn-logout")
                    page.wait_for_selector("#view-login:not([hidden])")
                    self.assertEqual(base_url, page.input_value("#login-host"))
                    self.assertFalse(page.is_hidden("#pane-pair"))
                finally:
                    browser.close()
        finally:
            server.should_exit = True
            thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
