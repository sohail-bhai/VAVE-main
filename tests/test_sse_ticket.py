"""The event stream's credential: a ticket, not the device token.

EventSource cannot set an Authorization header, so the token went in the URL -
into browser history, proxy logs and any Referer the page sends. A ticket is
minted by an authenticated call, lasts 30 seconds, is spent by the first
connection and is refused on every other path.
"""

import unittest

from fastapi.testclient import TestClient

from assistant import config
from assistant.api import create_app
from assistant.api.auth import ApiSecurity
from assistant.control.service import ControlPlane
from assistant.control.store import ControlStore
from tests.support import VaveTestCase


class StreamTicketTests(VaveTestCase):
    def setUp(self):
        super().setUp()
        self.store = ControlStore(self.temp_dir + "/control.db")
        self.addCleanup(self.store.close)
        self.plane = ControlPlane(store=self.store)
        self.security = ApiSecurity(self.store, require_auth=True,
                                    trust_local=True,
                                    trusted_hosts=("testclient",),
                                    rate_limit_per_minute=10000)
        self.client = TestClient(create_app(control=self.plane,
                                            security=self.security))

    def _ticket(self):
        response = self.client.post("/api/events/ticket")
        self.assertEqual(200, response.status_code)
        return response.json()["ticket"]

    def test_a_ticket_opens_the_stream(self):
        ticket = self._ticket()

        response = self.client.get(
            f"/api/events/stream?ticket={ticket}&limit=1")

        self.assertEqual(200, response.status_code)
        self.assertIn("event: connected", response.text)

    def test_a_ticket_works_exactly_once(self):
        ticket = self._ticket()
        self.client.get(f"/api/events/stream?ticket={ticket}&limit=1")

        second = self.client.get(f"/api/events/stream?ticket={ticket}&limit=1")

        self.assertEqual(401, second.status_code)

    def test_an_invented_ticket_is_refused(self):
        response = self.client.get("/api/events/stream?ticket=not-a-ticket")

        self.assertEqual(401, response.status_code)

    def test_a_ticket_opens_nothing_else(self):
        # A remote caller with a ticket and nothing else: the ticket is only
        # read on the stream path, so it is no credential anywhere else.
        ticket = self._ticket()
        strict = ApiSecurity(self.store, require_auth=True, trust_local=False,
                             trusted_hosts=(), rate_limit_per_minute=10000)
        client = TestClient(create_app(control=self.plane, security=strict))

        response = client.get(f"/api/status?ticket={ticket}")

        self.assertEqual(401, response.status_code)

    def _remote_client(self):
        """A caller with no loopback trust: the URL is its only credential.

        With local trust on, an empty token authenticates anyway, and the
        stream would open for a reason that has nothing to do with the query
        token being tested.
        """
        strict = ApiSecurity(self.store, require_auth=True, trust_local=False,
                             trusted_hosts=(), rate_limit_per_minute=10000)
        client = TestClient(create_app(control=self.plane, security=strict))
        _, token = strict.pair(strict.issue_pairing_code()["code"], "Phone")
        return client, token

    def test_the_old_query_token_is_off_by_default(self):
        client, token = self._remote_client()

        response = client.get(f"/api/events/stream?token={token}")

        self.assertEqual(401, response.status_code)

    def test_the_old_query_token_still_works_when_deliberately_enabled(self):
        config.update_setting("api_sse_query_token", True)
        client, token = self._remote_client()

        response = client.get(
            f"/api/events/stream?token={token}&limit=1")

        self.assertEqual(200, response.status_code)

    def test_minting_needs_a_credential(self):
        strict = ApiSecurity(self.store, require_auth=True, trust_local=False,
                             trusted_hosts=(), rate_limit_per_minute=10000)
        client = TestClient(create_app(control=self.plane, security=strict))

        self.assertEqual(401, client.post("/api/events/ticket").status_code)


class TicketScopeTests(unittest.TestCase):
    """A stream ticket belongs to the app instance that minted it."""

    def setUp(self):
        import os
        import shutil
        import tempfile
        from fastapi.testclient import TestClient
        from assistant.api.app import create_app
        from assistant.api.auth import ApiSecurity
        from assistant.control.service import ControlPlane
        from assistant.control.store import ControlStore

        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.store = ControlStore(os.path.join(self.tmp, "control.db"))
        self.addCleanup(self.store.close)
        self.plane = ControlPlane(store=self.store)
        self.security = ApiSecurity(self.store, require_auth=True,
                                    trust_local=True,
                                    trusted_hosts=("testclient",),
                                    rate_limit_per_minute=10000)
        self.client = TestClient(create_app(control=self.plane,
                                            security=self.security))

    def test_a_ticket_minted_on_one_app_is_useless_on_another(self):
        # The store used to be module-level: two create_app() calls shared
        # one dictionary, so a ticket minted on one server could be spent on
        # another.
        from fastapi.testclient import TestClient
        from assistant.api.app import create_app

        other = TestClient(create_app(control=self.plane,
                                      security=self.security))
        response = self.client.post("/api/events/ticket")
        self.assertEqual(200, response.status_code)
        ticket = response.json()["ticket"]
        self.assertEqual(401, other.get(
            f"/api/events/stream?ticket={ticket}&limit=1").status_code)

    def test_stream_ticket_requests_are_rate_limited(self):
        from fastapi.testclient import TestClient
        from assistant.api.app import create_app
        from assistant.api.auth import ApiSecurity

        limited = ApiSecurity(self.store, require_auth=True, trust_local=False,
                              trusted_hosts=(), rate_limit_per_minute=3)
        client = TestClient(create_app(control=self.plane, security=limited))

        statuses = [
            client.get(f"/api/events/stream?ticket=guess-{i}").status_code
            for i in range(6)
        ]

        self.assertIn(429, statuses)
        resp = client.get("/api/events/stream?ticket=guess-final")
        self.assertEqual(429, resp.status_code)
        self.assertEqual("rate_limited", resp.json()["error"]["kind"])
        self.assertIn("retry-after", {k.lower() for k in resp.headers})

    def test_unauthenticated_auth_failures_hit_rate_limit(self):
        from fastapi.testclient import TestClient
        from assistant.api.app import create_app
        from assistant.api.auth import ApiSecurity

        limited = ApiSecurity(self.store, require_auth=True, trust_local=False,
                              trusted_hosts=(), rate_limit_per_minute=3)
        client = TestClient(create_app(control=self.plane, security=limited))

        statuses = [
            client.get("/api/status", headers={"Authorization": f"Bearer bad-{i}"}).status_code
            for i in range(6)
        ]

        self.assertIn(429, statuses)


if __name__ == "__main__":
    unittest.main()
