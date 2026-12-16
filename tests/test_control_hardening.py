"""Tests for control-plane hardening: capability scheduling, step fallback, and secret broker."""

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from assistant.api.app import create_app
from assistant.api.auth import ApiSecurity
from assistant.control.executor import TaskExecutor
from assistant.control.models import TaskStatus
from assistant.control.secrets import KEY_ENVIRONMENT_VARIABLE
from assistant.control.service import ControlPlane
from assistant.control.store import ControlStore


class ControlPlaneHardeningTests(unittest.TestCase):
    def setUp(self):
        from assistant import confirm as _confirm
        self._orig_broker_bus = _confirm._broker._bus
        _confirm._broker._bus = None
        self.addCleanup(setattr, _confirm._broker, "_bus",
                        self._orig_broker_bus)
        self.tempdir = tempfile.mkdtemp(prefix="vave-cp-hardening-")
        self.db_path = Path(self.tempdir) / "control.db"
        self.store = ControlStore(self.db_path)
        self.env_patch = mock.patch.dict(
            "os.environ",
            {KEY_ENVIRONMENT_VARIABLE: Fernet.generate_key().decode()},
        )
        self.env_patch.start()
        self.plane = ControlPlane(store=self.store)
        self.security = ApiSecurity(self.store)

    def tearDown(self):
        self.env_patch.stop()
        self.plane.close()
        shutil.rmtree(self.tempdir, ignore_errors=True)

    def test_load_and_cost_aware_agent_selection(self):
        expensive = self.plane.register_helper(
            "Cloud Worker", capabilities=["research"], framework="http",
            metadata={"cost_weight": 5.0},
        )
        cheap_busy = self.plane.register_helper(
            "Local Busy", capabilities=["research"], framework="native",
            metadata={"cost_weight": 0.4},
        )
        cheap_idle = self.plane.register_helper(
            "Local Idle", capabilities=["research"], framework="native",
            metadata={"cost_weight": 0.4},
        )
        # Give cheap_busy an active task so cheap_idle wins load balancing
        active_task = self.plane.create_task("Ongoing job")
        active_task.helper_id = cheap_busy.id
        self.store.save_task(active_task)

        picked = self.plane.find_helper_for("research")
        self.assertEqual(cheap_idle.id, picked.id)
        self.assertNotEqual(expensive.id, picked.id)

        # Explicitly delegating with a missing capability is denied
        self.assertIsNone(
            self.plane.delegate(active_task.id, "Deploy app", capability="system.exec", agent_id=cheap_idle.id)
        )

    def test_step_fallback_branch_runs_once_when_primary_exhausts_cleanly(self):
        attempts = []

        def runner(instruction, context="", agent=None, authorize=None, **kwargs):
            attempts.append(instruction)
            if instruction == "Fetch from flaky primary mirror":
                raise RuntimeError("503 upstream down")
            return f"Succeeded via {instruction}"

        ex = TaskExecutor(plane=self.plane, runner=runner, max_attempts=2, backoff=0.0)
        task = self.plane.create_task(
            "Fetch docs with fallback",
            steps=[{
                "label": "Fetch from flaky primary mirror",
                "fallback_label": "Fetch from local mirror",
            }],
            origin="desktop",
        )
        done = ex.run(task.id)
        self.assertEqual(TaskStatus.COMPLETED, done.status)
        self.assertEqual(
            [
                "Fetch from flaky primary mirror",
                "Fetch from flaky primary mirror",
                "Fetch from local mirror",
            ],
            attempts,
        )
        steps = self.store.list_steps(task.id)
        self.assertTrue(steps[0].used_fallback)
        self.assertEqual("Succeeded via Fetch from local mirror", steps[0].detail)

    def test_fallback_capability_denial_blocks_unauthorized_fallback(self):
        self.plane.add_policy_rule("system.shell", "deny", reason="Blocked by test policy")

        def runner(instruction, context="", **kwargs):
            raise RuntimeError("primary failed")

        ex = TaskExecutor(plane=self.plane, runner=runner, max_attempts=1, backoff=0.0)
        task = self.plane.create_task(
            "Disallowed fallback test",
            steps=[{
                "label": "Read page",
                "fallback_label": "Run unsafe shell",
                "fallback_capability": "system.shell",
            }],
            origin="desktop",
        )
        failed = ex.run(task.id)
        self.assertEqual(TaskStatus.FAILED, failed.status)
        steps = self.store.list_steps(task.id)
        self.assertFalse(steps[0].used_fallback)

    def test_agent_api_enforces_capabilities_and_secret_broker_lifecycle(self):
        helper = self.plane.register_helper("Drive Agent", capabilities=["google.drive.read"])
        other = self.plane.register_helper("Other Agent", capabilities=["google.drive.read"])
        token_a = self.plane.issue_agent_token(helper.id)
        token_b = self.plane.issue_agent_token(other.id)
        headers_a = {"Authorization": f"Bearer {token_a}"}
        headers_b = {"Authorization": f"Bearer {token_b}"}

        self.plane.secrets.put(
            "drive_api_key", "super-secret-value-42",
            allowed_capabilities="google.drive.*",
        )
        app = create_app(control=self.plane, security=self.security)
        client = TestClient(app)
        pairing = self.security.issue_pairing_code()
        owner_token = client.post(
            "/api/pair", json={"code": pairing["code"], "name": "Owner"},
        ).json()["token"]
        headers_owner = {"Authorization": f"Bearer {owner_token}"}

        # Capability mismatch on /api/tasks is rejected with 403
        denied_task = client.post(
            "/api/tasks",
            json={"goal": "Wipe shell", "capability": "system.exec", "run": False},
            headers=headers_a,
        )
        self.assertEqual(403, denied_task.status_code)

        # Matching capability is allowed
        allowed_task = client.post(
            "/api/tasks",
            json={"goal": "List drive files", "capability": "google.drive.read", "run": False},
            headers=headers_a,
        )
        self.assertEqual(201, allowed_task.status_code)

        # Agent requests temporary secret grant -> pending
        grant_resp = client.post(
            "/api/secrets/grants",
            json={"secret_name": "drive_api_key", "ttl_seconds": 60, "reason": "Sync index"},
            headers=headers_a,
        )
        self.assertEqual(202, grant_resp.status_code, grant_resp.text)
        grant = grant_resp.json()
        self.assertEqual("pending", grant["status"])

        # Agent cannot approve its own grant (403)
        self_approve = client.post(
            f"/api/secrets/grants/{grant['grant_id']}/approve",
            headers=headers_a,
        )
        self.assertEqual(403, self_approve.status_code)

        # Agent cannot redeem before approval (403)
        early_redeem = client.post(
            "/api/secrets/redeem",
            json={"grant_id": grant["grant_id"], "grant_secret": grant["grant_secret"]},
            headers=headers_a,
        )
        self.assertEqual(403, early_redeem.status_code)

        # Owner approves grant
        owner_approve = client.post(
            f"/api/secrets/grants/{grant['grant_id']}/approve",
            headers=headers_owner,
        )
        self.assertEqual(200, owner_approve.status_code, owner_approve.text)
        self.assertEqual("approved", owner_approve.json()["status"])

        # Wrong agent cannot steal approved grant
        wrong_agent = client.post(
            "/api/secrets/redeem",
            json={"grant_id": grant["grant_id"], "grant_secret": grant["grant_secret"]},
            headers=headers_b,
        )
        self.assertEqual(403, wrong_agent.status_code)

        # Right agent redeems once -> gets secret value
        redeem = client.post(
            "/api/secrets/redeem",
            json={"grant_id": grant["grant_id"], "grant_secret": grant["grant_secret"]},
            headers=headers_a,
        )
        self.assertEqual(200, redeem.status_code, redeem.text)
        self.assertEqual("super-secret-value-42", redeem.json()["value"])

        # Replay fails cleanly (single-use)
        replay = client.post(
            "/api/secrets/redeem",
            json={"grant_id": grant["grant_id"], "grant_secret": grant["grant_secret"]},
            headers=headers_a,
        )
        self.assertEqual(403, replay.status_code)


if __name__ == "__main__":
    unittest.main()
