"""An agent credential expires, and the owner can see what was issued.

A credential with no end date outlives the agent it was made for: a retired
helper, a machine that changed hands, a token copied into a note. It also had
no way to be inspected without revoking it, so "is that still valid" needed a
guess. These pin the expiry, the hygiene of a token that is presented after it
expires, and the status an owner can read.
"""

import time

from assistant import config
from assistant.control.models import EventType
from assistant.control.service import ControlPlane
from assistant.control.store import ControlStore
from tests.support import VaveTestCase


class AgentTokenExpiryTests(VaveTestCase):
    def setUp(self):
        super().setUp()
        self.store = ControlStore(self.temp_dir + "/control.db")
        self.addCleanup(self.store.close)
        self.plane = ControlPlane(store=self.store)
        self.helper = self.plane.register_helper("scout", ["web.search"])

    def test_an_expired_credential_stops_working(self):
        token = self.plane.issue_agent_token(self.helper.id, ttl_seconds=0.05)
        self.assertIsNotNone(self.plane.authenticate_agent(token))

        time.sleep(0.1)

        self.assertIsNone(self.plane.authenticate_agent(token))

    def test_expiry_revokes_the_row_instead_of_leaving_it(self):
        token = self.plane.issue_agent_token(self.helper.id, ttl_seconds=0.05)
        time.sleep(0.1)

        self.plane.authenticate_agent(token)

        self.assertEqual([], self.store._rows("SELECT * FROM agent_tokens"))

    def test_expiry_is_explained_in_the_activity_trail(self):
        token = self.plane.issue_agent_token(self.helper.id, ttl_seconds=0.05)
        time.sleep(0.1)

        self.plane.authenticate_agent(token)

        messages = [event.message for event in self.plane.list_events(limit=20)]
        self.assertTrue(any("expired" in message.lower() for message in messages),
                        messages)

    def test_the_default_lifetime_comes_from_the_setting(self):
        config.update_setting("agent_token_ttl_seconds", 120)

        self.plane.issue_agent_token(self.helper.id)

        status = self.plane.agent_token_status(self.helper.id)
        self.assertAlmostEqual(time.time() + 120, status["expires_at"], delta=10)

    def test_zero_means_no_expiry_for_a_deliberate_setup(self):
        token = self.plane.issue_agent_token(self.helper.id, ttl_seconds=0)

        self.assertIsNotNone(self.plane.authenticate_agent(token))
        self.assertEqual(0.0, self.plane.agent_token_status(self.helper.id)["expires_at"])

    def test_the_owner_can_see_the_credential_without_its_value(self):
        token = self.plane.issue_agent_token(self.helper.id)
        self.plane.authenticate_agent(token)

        status = self.plane.agent_token_status(self.helper.id)

        self.assertEqual(self.helper.id, status["agent_id"])
        self.assertEqual(["web.search"], status["capabilities"])
        self.assertTrue(status["last_used"])
        self.assertNotIn(token, str(status))

    def test_revoking_is_recorded(self):
        self.plane.issue_agent_token(self.helper.id)

        self.plane.revoke_agent_tokens(self.helper.id)

        messages = [event.message for event in self.plane.list_events(limit=20)]
        self.assertTrue(any("revoked" in message.lower() for message in messages),
                        messages)
        self.assertIsNone(self.plane.agent_token_status(self.helper.id))

    def test_minting_records_that_it_happened(self):
        self.plane.issue_agent_token(self.helper.id)

        events = self.plane.list_events(limit=20)

        self.assertTrue(any(event.type == EventType.AGENT_REGISTERED
                            for event in events))


class AgentTokenApiTests(VaveTestCase):
    def setUp(self):
        super().setUp()
        from fastapi.testclient import TestClient

        from assistant.api import create_app
        from assistant.api.auth import ApiSecurity

        self.store = ControlStore(self.temp_dir + "/control.db")
        self.addCleanup(self.store.close)
        self.plane = ControlPlane(store=self.store)
        self.helper = self.plane.register_helper("scout", ["web.search"])
        security = ApiSecurity(self.store, require_auth=True, trust_local=True,
                               trusted_hosts=("testclient",),
                               rate_limit_per_minute=1000)
        self.client = TestClient(create_app(control=self.plane, security=security))

    def test_minting_answers_with_the_expiry(self):
        response = self.client.post(f"/api/agents/{self.helper.id}/token")

        self.assertEqual(201, response.status_code)
        self.assertGreater(response.json()["expires_at"], time.time())

    def test_the_status_endpoint_reports_an_expired_credential(self):
        self.plane.issue_agent_token(self.helper.id, ttl_seconds=0.05)
        time.sleep(0.1)

        body = self.client.get(f"/api/agents/{self.helper.id}/token").json()

        self.assertTrue(body["expired"])

    def test_an_agent_with_no_credential_is_a_404(self):
        response = self.client.get(f"/api/agents/{self.helper.id}/token")

        self.assertEqual(404, response.status_code)
