"""Every route on the API, and who may reach it.

The API drives a real computer. Routes were added in four modules across two
sessions and nothing enumerated them as a whole, so an endpoint could land
outside the auth middleware or outside the agent allowlist and no test would
notice. This pins the complete surface: adding, renaming or removing a route
fails here until someone updates the list on purpose.

It also probes each protected route with no credential, which catches a path
that was added to an open-prefix check by accident.
"""

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from assistant.api import create_app
from assistant.api.app import OPEN_PATHS, _agent_path_allowed
from assistant.api.auth import ApiSecurity
from assistant.control.service import ControlPlane
from assistant.control.store import ControlStore

# Every (method, path) the API serves. WS marks a websocket or a static mount.
ROUTE_INVENTORY = {
    ("GET", "/"),
    ("GET", "/api/activity"),
    ("GET", "/api/agents"),
    ("POST", "/api/agents"),
    ("GET", "/api/agents/health"),
    ("GET", "/api/agents/{agent_id}"),
    ("POST", "/api/agents/{agent_id}/disable"),
    ("POST", "/api/agents/{agent_id}/enable"),
    ("POST", "/api/agents/{agent_id}/heartbeat"),
    ("POST", "/api/agents/{agent_id}/kill"),
    ("DELETE", "/api/agents/{agent_id}/token"),
    ("GET", "/api/agents/{agent_id}/token"),
    ("POST", "/api/agents/{agent_id}/token"),
    ("GET", "/api/approvals"),
    ("POST", "/api/approvals/{approval_id}"),
    ("GET", "/api/auth/audit/rotations"),
    ("POST", "/api/auth/rotate"),
    ("GET", "/api/capabilities"),
    ("POST", "/api/capabilities/request"),
    ("GET", "/api/commands/frequent"),
    ("GET", "/api/commands/shortcuts"),
    ("POST", "/api/commands/shortcuts"),
    ("DELETE", "/api/commands/shortcuts/{trigger}"),
    ("GET", "/api/confirmations"),
    ("POST", "/api/confirmations/{req_id}"),
    ("GET", "/api/devices"),
    ("POST", "/api/devices"),
    ("POST", "/api/devices/{device_id}/heartbeat"),
    ("DELETE", "/api/devices/{device_id}/token"),
    ("POST", "/api/emergency-stop"),
    ("GET", "/api/event-types"),
    ("GET", "/api/events/stream"),
    ("POST", "/api/events/ticket"),
    ("DELETE", "/api/files"),
    ("GET", "/api/files"),
    ("GET", "/api/files/download"),
    ("POST", "/api/files/folder"),
    ("POST", "/api/files/move"),
    ("GET", "/api/files/search"),
    ("GET", "/api/files/shares"),
    ("POST", "/api/files/upload"),
    ("GET", "/api/google/calendar"),
    ("POST", "/api/google/calendar/events"),
    ("POST", "/api/google/connect"),
    ("POST", "/api/google/disconnect"),
    ("POST", "/api/google/docs"),
    ("GET", "/api/google/drive"),
    ("POST", "/api/google/drive/export"),
    ("GET", "/api/google/drive/search"),
    ("GET", "/api/google/drive/semantic-search"),
    ("POST", "/api/google/drive/sync"),
    ("POST", "/api/google/drive/upload"),
    ("GET", "/api/google/gmail"),
    ("POST", "/api/google/gmail/draft"),
    ("POST", "/api/google/gmail/send"),
    ("POST", "/api/google/slides"),
    ("GET", "/api/google/status"),
    ("GET", "/api/health"),
    ("GET", "/api/helpers"),
    ("POST", "/api/helpers"),
    ("POST", "/api/home/control"),
    ("GET", "/api/home/devices"),
    ("GET", "/api/notifications"),
    ("POST", "/api/notifications/{notification_id}/read"),
    ("POST", "/api/pair"),
    ("POST", "/api/pair/code"),
    ("GET", "/api/permissions"),
    ("POST", "/api/permissions"),
    ("DELETE", "/api/permissions/{permission_id}"),
    ("GET", "/api/policies"),
    ("POST", "/api/policies"),
    ("DELETE", "/api/policies/{rule_id}"),
    ("POST", "/api/push/subscribe"),
    ("POST", "/api/push/unsubscribe"),
    ("GET", "/api/push/vapid-public-key"),
    ("POST", "/api/resume"),
    ("GET", "/api/secrets"),
    ("POST", "/api/secrets/grants"),
    ("POST", "/api/secrets/grants/{grant_id}/approve"),
    ("POST", "/api/secrets/grants/{grant_id}/deny"),
    ("POST", "/api/secrets/import-config"),
    ("POST", "/api/secrets/redeem"),
    ("DELETE", "/api/secrets/{name}"),
    ("PUT", "/api/secrets/{name}"),
    ("GET", "/api/status"),
    ("POST", "/api/system/focus"),
    ("POST", "/api/system/notify-test"),
    ("GET", "/api/system/overview"),
    ("POST", "/api/system/remote-input"),
    ("GET", "/api/system/screenshot"),
    ("GET", "/api/system/clipboard"),
    ("POST", "/api/system/clipboard"),
    ("POST", "/api/system/voice"),
    ("GET", "/api/system/watchers"),
    ("POST", "/api/system/watchers"),
    ("DELETE", "/api/system/watchers/{watch_id}"),
    ("GET", "/api/tasks"),
    ("POST", "/api/tasks"),
    ("POST", "/api/tasks/plan"),
    ("POST", "/api/tasks/resume"),
    ("GET", "/api/tasks/{task_id}"),
    ("POST", "/api/tasks/{task_id}/cancel"),
    ("POST", "/api/tasks/{task_id}/complete"),
    ("POST", "/api/tasks/{task_id}/delegate"),
    ("POST", "/api/tasks/{task_id}/run"),
    ("POST", "/api/tasks/{task_id}/steps/finish"),
    ("POST", "/api/tasks/{task_id}/steps/start"),
    ("POST", "/api/webhooks/sms"),
    ("POST", "/api/webhooks/voice"),
    ("POST", "/api/webhooks/voice/answer"),
    ("GET", "/api/webhooks/whatsapp"),
    ("POST", "/api/webhooks/whatsapp"),
    ("GET", "/docs"),
    ("GET", "/docs/oauth2-redirect"),
    ("GET", "/handoff/{token}"),
    ("GET", "/health"),
    ("WS", "/m"),
    ("GET", "/openapi.json"),
    ("GET", "/redoc"),
    ("WS", "/ws/activity"),
    ("WS", "/ws/events"),
    ("WS", "/ws/notifications"),
}

# What an agent's own credential may reach. Kept as a literal so widening it is
# a visible decision rather than a side effect of adding a route.
AGENT_PATHS = {
    ("GET", "/"),
    ("GET", "/health"),
    ("GET", "/api/health"),
    ("GET", "/api/capabilities"),
    ("POST", "/api/capabilities/request"),
    ("POST", "/api/tasks"),
    ("POST", "/api/secrets/grants"),
    ("POST", "/api/secrets/redeem"),
    ("POST", "/api/agents/{agent_id}/heartbeat"),
}

PROTECTED_PREFIXES = ("/api/",)
OPEN_PREFIXES = ("/docs", "/static", "/m/", "/handoff/")


def _filled(path):
    """A concrete URL for a templated route."""
    parts = [part if not part.startswith("{") else "x"
             for part in path.split("/")]
    return "/".join(parts) or "/"


def _is_open(method, path):
    if path in OPEN_PATHS or path == "/m" or path in ("/", "/health"):
        return True
    return any(path.startswith(prefix) for prefix in OPEN_PREFIXES)


class ApiRouteInventoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from assistant import confirm as _confirm
        cls._orig_broker_bus = _confirm._broker._bus
        _confirm._broker._bus = None
        cls.addClassCleanup(setattr, _confirm._broker, "_bus",
                            cls._orig_broker_bus)
        cls.root = Path(tempfile.mkdtemp(prefix="vave-route-inventory-"))
        cls.store = ControlStore(cls.root / "control.db")
        cls.plane = ControlPlane(store=cls.store)
        security = ApiSecurity(cls.store, require_auth=True, trust_local=False,
                               rate_limit_per_minute=100000,
                               trusted_hosts=())
        cls.app = create_app(control=cls.plane, security=security)
        cls.client = TestClient(cls.app)

    @classmethod
    def tearDownClass(cls):
        cls.store.close()

    def _inventory(self):
        rows = set()
        for route in self.app.routes:
            path = getattr(route, "path", "")
            if not path:
                continue
            methods = getattr(route, "methods", None)
            if methods is None:
                rows.add(("WS", path))
                continue
            for method in methods:
                if method in ("HEAD", "OPTIONS"):
                    continue
                rows.add((method, path))
        return rows

    def test_the_route_surface_is_exactly_what_is_reviewed(self):
        served = self._inventory()

        self.assertEqual(sorted(ROUTE_INVENTORY), sorted(served))

    def test_nothing_protected_answers_without_a_credential(self):
        for method, path in sorted(ROUTE_INVENTORY):
            if method == "WS" or _is_open(method, path):
                continue
            if not path.startswith(PROTECTED_PREFIXES):
                continue
            with self.subTest(method=method, path=path):
                response = self.client.request(method, _filled(path))
                self.assertEqual(
                    401, response.status_code,
                    f"{method} {path} answered {response.status_code} "
                    "without a credential")

    def test_the_open_list_is_pinned(self):
        # Opening a path is a trust decision. This fails when one is added.
        self.assertEqual(
            ("/", "/health", "/docs", "/redoc", "/openapi.json",
             "/api/pair", "/api/pair/code",
             "/api/webhooks/whatsapp", "/api/webhooks/sms",
             "/api/webhooks/voice", "/api/webhooks/voice/answer"),
            tuple(OPEN_PATHS))

    def test_an_agent_credential_reaches_only_agent_endpoints(self):
        allowed = set()
        for method, path in ROUTE_INVENTORY:
            if method == "WS":
                continue
            if _agent_path_allowed(path, method):
                allowed.add((method, path))

        self.assertEqual(AGENT_PATHS, allowed)

    def test_the_owner_only_endpoints_are_not_agent_paths(self):
        for path, method in (
            ("/api/devices", "GET"),
            ("/api/secrets", "GET"),
            ("/api/secrets/vault", "PUT"),
            ("/api/tasks/x/run", "POST"),
            ("/api/emergency-stop", "POST"),
            ("/api/system/overview", "GET"),
            ("/api/system/screenshot", "GET"),
            ("/api/system/focus", "POST"),
            ("/api/system/remote-input", "POST"),
            ("/api/system/clipboard", "GET"),
            ("/api/system/clipboard", "POST"),
            ("/api/system/voice", "POST"),
            ("/api/files/download", "GET"),
            ("/api/google/gmail/send", "POST"),
            ("/api/agents/x/token", "POST"),
        ):
            with self.subTest(path=path, method=method):
                self.assertFalse(_agent_path_allowed(path, method))


if __name__ == "__main__":
    unittest.main()
