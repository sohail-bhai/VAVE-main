"""An agent gets its own credential, and it reaches only agent endpoints.

Before this, a remote worker borrowed a paired device's token, so every helper
was indistinguishable from the owner. These pin the identity, the hash-only
storage, revocation, and the path allowlist that keeps the credential narrow.
"""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from assistant.control.service import ControlPlane
from assistant.control.store import ControlStore


class AgentCredentialTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="vave-agents-"))
        patcher = mock.patch.dict("os.environ", {"VAVE_DATA_DIR": str(self.root)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.store = ControlStore(self.root / "control.db")
        self.addCleanup(self.store.close)
        self.plane = ControlPlane(store=self.store)
        self.helper = self.plane.register_helper("scout", ["web.search"])

    def test_a_token_names_its_agent(self):
        token = self.plane.issue_agent_token(self.helper.id)

        agent = self.plane.authenticate_agent(token)

        self.assertIsNotNone(agent)
        self.assertEqual(self.helper.id, agent["agent_id"])
        self.assertEqual(["web.search"], agent["capabilities"])

    def test_only_the_hash_is_stored(self):
        token = self.plane.issue_agent_token(self.helper.id)

        rows = self.store._rows("SELECT token_hash FROM agent_tokens")

        self.assertEqual(1, len(rows))
        self.assertNotEqual(token, rows[0]["token_hash"])
        self.assertEqual(64, len(rows[0]["token_hash"]))

    def test_a_wrong_or_empty_token_is_refused(self):
        self.plane.issue_agent_token(self.helper.id)

        self.assertIsNone(self.plane.authenticate_agent("not-a-token"))
        self.assertIsNone(self.plane.authenticate_agent(""))

    def test_revoking_ends_the_credential(self):
        token = self.plane.issue_agent_token(self.helper.id)

        self.plane.revoke_agent_tokens(self.helper.id)

        self.assertIsNone(self.plane.authenticate_agent(token))

    def test_an_unknown_agent_gets_no_token(self):
        self.assertIsNone(self.plane.issue_agent_token("no-such-agent"))

    def test_the_credential_is_returned_once_and_is_not_derivable(self):
        first = self.plane.issue_agent_token(self.helper.id)
        second = self.plane.issue_agent_token(self.helper.id)

        self.assertNotEqual(first, second)
        self.assertIsNotNone(self.plane.authenticate_agent(second))


class AgentPathAllowlistTests(unittest.TestCase):
    def setUp(self):
        from assistant.api import app as app_module

        self.allowed = app_module._agent_path_allowed

    def test_agent_paths_are_reachable(self):
        self.assertTrue(self.allowed("/api/capabilities", "GET"))
        self.assertTrue(self.allowed("/api/capabilities/request", "POST"))
        self.assertTrue(self.allowed("/api/tasks", "POST"))
        self.assertTrue(self.allowed("/api/agents/abc/heartbeat", "POST"))
        self.assertTrue(self.allowed("/api/health", "GET"))

    def test_owner_paths_are_not(self):
        for path, method in [
            ("/api/pair/code", "POST"),
            ("/api/files/download", "GET"),
            ("/api/secrets", "GET"),
            ("/api/tasks", "GET"),
            ("/api/agents", "POST"),
            ("/api/devices", "GET"),
            ("/api/policies", "POST"),
        ]:
            self.assertFalse(self.allowed(path, method), f"{method} {path}")


if __name__ == "__main__":
    unittest.main()
