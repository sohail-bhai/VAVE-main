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


def _serve_in_thread(server):
    """Run uvicorn's serve loop in a thread, closing leftover transports.

    uvicorn can leave an accepted connection's transport unclosed when the
    loop stops while a request task is still finishing (seen with the mobile
    PWA's SSE stream under the Playwright browser). Close them on this loop
    before the loop goes away, so teardown emits no ResourceWarning.
    """
    import asyncio
    import gc
    import threading

    def run():
        loop_factory = getattr(asyncio, "SelectorEventLoop", asyncio.new_event_loop)
        loop = loop_factory()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(server.serve())
        finally:
            try:
                loop.run_until_complete(loop.shutdown_asyncgens())
            except Exception:
                pass
            for _ in range(4):
                for obj in gc.get_objects():
                    if (isinstance(obj, asyncio.BaseTransport)
                            and getattr(obj, "_loop", None) is loop
                            and getattr(obj, "_sock", None) is not None
                            and not obj.is_closing()):
                        obj.close()
                try:
                    loop.run_until_complete(asyncio.sleep(0.02))
                except Exception:
                    break
            loop.close()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread


class MobilePwaTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.mkdtemp(prefix="vave-mobile-test-")
        self.store = ControlStore(Path(self.tempdir) / "control.db")
        self.plane = ControlPlane(store=self.store)
        self.guard = ApiSecurity(self.store, require_auth=True, trust_local=False)
        self.client = TestClient(create_app(control=self.plane, security=self.guard))

    def tearDown(self):
        self.client.close()
        self.store.close()
        # Credential lookups during requests open the shared vault store;
        # close it with the test so no connection outlives the module.
        from assistant.control.secrets import reset_shared_store
        reset_shared_store()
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
        self.client.close()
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
        config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning",
                                lifespan="off", timeout_graceful_shutdown=1,
                                timeout_keep_alive=1, http="h11")
        server = uvicorn.Server(config)
        server.install_signal_handlers = lambda: None
        thread = _serve_in_thread(server)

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
            # Let the server loop observe the browser's closed connections and
            # close their transports before the loop stops (teardown hygiene).
            time.sleep(0.5)
            server.should_exit = True
            thread.join(timeout=5)

    def test_mobile_pwa_remote_deck_pc_control_files_and_responsive_layout(self):
        import base64
        import importlib.util
        import threading
        import uvicorn

        if importlib.util.find_spec("playwright") is None:
            self.skipTest("playwright is not installed")

        from playwright.sync_api import sync_playwright
        from assistant import files as files_mod
        from assistant.control.planner import Planner

        share_dir = Path(self.tempdir).resolve() / "RemoteShare"
        share_dir.mkdir(parents=True, exist_ok=True)
        (share_dir / "notes.txt").write_text("Remote test file content", encoding="utf-8")
        focus_file = Path(self.tempdir) / "focus.json"
        tiny_png = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a8fcAAAAASUVORK5CYII="
        )

        planner = Planner(ask=lambda _goal: '[{"label": "Execute remote prompt", "depends_on": []}]')
        runner = TaskExecutor(
            plane=self.plane,
            planner=planner,
            runner=lambda instruction, _ctx: f"Done: {instruction}",
        )
        app = create_app(control=self.plane, security=self.guard, executor=runner)
        config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning",
                                lifespan="off", timeout_graceful_shutdown=1,
                                timeout_keep_alive=1, http="h11")
        server = uvicorn.Server(config)
        server.install_signal_handlers = lambda: None
        thread = _serve_in_thread(server)

        console_errors = []
        page_errors = []

        try:
            deadline = time.monotonic() + 10.0
            while not server.started and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertTrue(server.started, "uvicorn failed to start")
            port = server.servers[0].sockets[0].getsockname()[1]
            base_url = f"http://127.0.0.1:{port}"
            code = self.guard.issue_pairing_code()["code"]

            with mock.patch.object(files_mod, "shares", return_value=[share_dir]), \
                 mock.patch("assistant.api.routes_system.capture_screen_png", return_value=tiny_png), \
                 mock.patch("assistant.api.routes_system._probe_ollama",
                            return_value={"online": True, "models": ["qwen3:4b"], "loaded_models": []}), \
                 mock.patch("assistant.api.routes_system._probe_tailscale",
                            return_value={"installed": True, "connected": True,
                                          "ip": "100.88.1.2", "dns_name": "sohail-pc.tail.ts.net"}), \
                 mock.patch("assistant.focus_mode._state_path", return_value=focus_file):
                with sync_playwright() as p:
                    browser = p.chromium.launch(headless=True)
                    try:
                        page = browser.new_page(viewport={"width": 390, "height": 844})
                        page.set_default_timeout(5000)
                        page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
                        page.on("pageerror", lambda err: page_errors.append(str(err)))

                        page.goto(f"{base_url}/m/#pair={code}", wait_until="domcontentloaded")
                        page.wait_for_function("() => document.getElementById('login-host').value !== ''")
                        page.click("#btn-pair")
                        page.wait_for_selector("#view-app:not([hidden])")

                        # 1. Direct Run without extra preview click
                        page.fill("#goal-input", "run direct prompt")
                        page.click("#run-now")
                        page.wait_for_function(
                            "() => document.getElementById('task-list').innerText.includes('Done:')"
                        )

                        # 2. Custom Shortcut saved and reusable
                        page.click("#toggle-shortcuts")
                        page.fill("#shortcut-trigger", "morning")
                        page.fill("#shortcut-expansion", "summarize inbox and calendar")
                        page.click("#btn-add-shortcut")
                        page.wait_for_function(
                            "() => document.getElementById('shortcut-chips').innerText.includes('morning')"
                        )

                        # 3. PC tab: system vitals, Tailscale IP, Focus toggle, Live Screen view, Emergency Stop
                        page.click('.tabs .tab[data-tab="control"]')
                        page.wait_for_selector("#tab-control:not([hidden])")
                        page.wait_for_function(
                            "() => document.getElementById('pc-overview').innerText.includes('100.88.1.2')"
                        )
                        page.click("#btn-focus")
                        page.wait_for_function(
                            "() => document.getElementById('pc-overview').innerText.includes('Focus')"
                        )
                        page.click("#btn-screen")
                        page.wait_for_selector("#screen-img:not([hidden])")
                        page.wait_for_function(
                            "() => document.getElementById('screen-img').src.startsWith('blob:')"
                        )
                        page.click("#btn-estop")
                        page.wait_for_selector("#btn-resume:not([hidden])")
                        page.click("#btn-resume")
                        page.wait_for_selector("#btn-estop:not([hidden])")

                        # 4. Files tab: shared directory listing and folder creation
                        page.click('.tabs .tab[data-tab="files"]')
                        page.wait_for_selector("#tab-files:not([hidden])")
                        page.wait_for_function(
                            "() => document.getElementById('file-list').innerText.includes('notes.txt')"
                        )

                        # 5. Activity & Alerts tab + mobile overflow check
                        page.click('.tabs .tab[data-tab="alerts"]')
                        page.wait_for_selector("#tab-alerts:not([hidden])")
                        overflow = page.evaluate(
                            "() => document.documentElement.scrollWidth > window.innerWidth"
                        )
                        self.assertFalse(overflow, "Mobile viewport overflowed horizontally")
                    finally:
                        browser.close()
        finally:
            # Let the server loop observe the browser's closed connections and
            # close their transports before the loop stops (teardown hygiene).
            time.sleep(0.5)
            server.should_exit = True
            thread.join(timeout=5)

        self.assertEqual([], page_errors)
        self.assertEqual([], console_errors)



if __name__ == "__main__":
    unittest.main()
