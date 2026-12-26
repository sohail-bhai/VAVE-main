"""How the control plane actually talks to an agent.

An agent is a capability and an address, not a framework. The orchestrator
hands work to an adapter and gets text back; whether that ran in this process,
over HTTP, or inside a container is the adapter's business.

Keeping this seam narrow is what lets MCP, LangGraph or a Dockerised agent join
later without the orchestrator learning anything about them.
"""

import base64
import hashlib
import hmac
import inspect
import json
import logging
import ssl
import time
import urllib.error
import urllib.request

from assistant.control.models import StepResult
from assistant.web_api import (
    BlockedAddress,
    WebApiError,
    _CheckedRedirectHandler,
    check_address,
)

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 180

# What a remote agent is told about who is calling and what it may redeem.
AGENT_HEADER = "X-VAVE-Agent-Id"
BROKER_HEADER = "X-VAVE-Broker-Url"
GRANTS_HEADER = "X-VAVE-Grants"
SIGNATURE_HEADER = "X-VAVE-Signature"
TIMESTAMP_HEADER = "X-VAVE-Timestamp"


class AgentUnavailable(Exception):
    """The agent could not be reached or refused the work."""


class NativeAdapter:
    """Runs the step in this process, through the VAVE agent loop.

    `token` lets the step stop between tool calls, and `authorize` decides per
    tool whether the capability behind it was actually granted.
    """

    framework = "native"

    def __init__(self, runner=None):
        self._runner = runner
        # A runner may accept (instruction, context, authorize=..., token=...)
        # so tests can drive the real authorization path; plain two-argument
        # runners keep working. Decided once - a TypeError fallback would be
        # able to run a failing runner twice.
        self._rich_runner = False
        if runner is not None:
            try:
                self._rich_runner = "authorize" in inspect.signature(runner).parameters
            except (TypeError, ValueError):
                self._rich_runner = False

    def run_step(self, instruction, context="", agent=None, token=None,
                 authorize=None, resolve_secrets=None):
        if self._runner is not None:
            if self._rich_runner:
                return self._runner(instruction, context,
                                    authorize=authorize, token=token)
            return self._runner(instruction, context)

        # Imported late so the control plane stays importable without the
        # assistant's heavier runtime dependencies.
        from assistant import ai_brain, call_context

        with call_context.cancellation_scope(token):
            return ai_brain.run_task_step(instruction, context=context,
                                          should_continue=token, authorize=authorize,
                                          resolve_secrets=resolve_secrets)


class HttpAdapter:
    """Posts the step to an agent that speaks HTTP.

    The contract is deliberately small - `{"instruction", "context"}` in,
    `{"output"}` out - so an agent written in any framework can satisfy it.

    The endpoint is someone else's code asking to be reached, so it is checked
    like any other address a model can influence: http or https only, and
    never this machine, the local network, or a cloud metadata service unless
    the owner registered the agent with `allow_private_endpoint` in its
    metadata (and even then metadata stays refused). Signing and TLS come from
    the agent's metadata too, and its broker grants travel as handoff headers -
    a remote agent is handed the means to redeem a secret once, never the
    secret resolved into its prompt.
    """

    framework = "http"

    def __init__(self, transport=None, timeout=DEFAULT_TIMEOUT, resolver=None):
        self._transport = transport or _post_json
        self.timeout = timeout
        # For the tests: stands in for DNS the way web_api's resolver does.
        self._resolver = resolver
        # A transport may take (url, payload, timeout) only, in which case it
        # is a stand-in for the network and gets no request options. Decided
        # once, like the runner above - a TypeError fallback would be able to
        # send a signed request twice.
        self._rich_transport = False
        if transport is not None:
            try:
                self._rich_transport = "options" in inspect.signature(transport).parameters
            except (TypeError, ValueError):
                self._rich_transport = False

    def run_step(self, instruction, context="", agent=None, token=None,
                 authorize=None, resolve_secrets=None):
        # A remote agent never receives resolved values: it gets the same
        # references, and asks the control plane if it needs them.
        if token is not None and token.cancelled:
            raise AgentUnavailable("Stopped before the agent was called.")

        endpoint = str(getattr(agent, "endpoint", "") or "").strip()
        if not endpoint:
            raise AgentUnavailable("This agent has no endpoint to call.")

        meta = dict(getattr(agent, "metadata", None) or {})
        allow_private = bool(meta.get("allow_private_endpoint"))
        try:
            check_address(endpoint, allow_private=allow_private,
                          resolver=self._resolver)
        except (BlockedAddress, WebApiError) as error:
            raise AgentUnavailable(
                f"Refusing to call {endpoint}: {error}") from error

        body = json.dumps({"instruction": instruction,
                           "context": context}).encode("utf-8")
        options = {
            "headers": _request_headers(agent, meta, body, resolve_secrets),
            "tls": _tls_options(meta),
            "allow_private": allow_private,
        }

        try:
            if self._rich_transport:
                response = self._transport(endpoint,
                                           {"instruction": instruction,
                                            "context": context},
                                           self.timeout, options=options)
            else:
                response = self._transport(endpoint,
                                           {"instruction": instruction,
                                            "context": context},
                                           self.timeout)
        except Exception as error:
            raise AgentUnavailable(f"Could not reach {endpoint}: {error}") from error

        if not isinstance(response, dict):
            raise AgentUnavailable("The agent replied with something unreadable.")
        # A remote agent may answer with artifacts, or say it could not do the
        # work; pass status/ok strictly through StepResult.of (never coerce "false" -> True).
        payload = {
            "output": response.get("output", ""),
            "artifacts": response.get("artifacts", []),
            "error": response.get("error", ""),
        }
        if "ok" in response:
            payload["ok"] = response["ok"]
        if "status" in response:
            payload["status"] = response["status"]
        if "outcome" in response:
            payload["outcome"] = response["outcome"]
        parsed = StepResult.of(payload)
        if response.get("error") and parsed.ok:
            # An error message paired with ok=True (or missing ok) means the call itself failed.
            raise AgentUnavailable(str(response["error"]))
        return parsed


def _request_headers(agent, meta, body, resolve_secrets):
    """Who is calling, what may be redeemed, and proof the call is ours.

    The grants here are the broker's one-time handoff: the remote agent redeems
    them against the control plane for the value itself. Nothing resolved from
    the vault is put on the wire, and nothing here is put in the payload where
    it would end up in an agent's logs.
    """
    headers = {"Content-Type": "application/json"}

    agent_id = str(getattr(agent, "id", "") or "")
    if agent_id:
        headers[AGENT_HEADER] = agent_id
    broker_url = str(meta.get("broker_url") or "").strip()
    if broker_url:
        headers[BROKER_HEADER] = broker_url

    grants = meta.get("secret_grants") or []
    if isinstance(grants, dict):
        grants = [grants]
    clean = []
    for grant in grants:
        if not isinstance(grant, dict):
            continue
        entry = {
            "grant_id": str(grant.get("grant_id") or ""),
            "grant_secret": str(grant.get("grant_secret") or ""),
        }
        if not entry["grant_id"] or not entry["grant_secret"]:
            continue
        for key in ("secret_name", "task_id"):
            if grant.get(key):
                entry[key] = str(grant[key])
        clean.append(entry)
    if clean:
        headers[GRANTS_HEADER] = base64.b64encode(
            json.dumps(clean).encode("utf-8")).decode("ascii")

    reference = str(meta.get("signing_secret") or "").strip()
    if reference:
        if resolve_secrets is None:
            raise AgentUnavailable(
                "This agent's requests must be signed, and no key is "
                "available to sign them with.")
        # The key is used here and never sent: the signature is what travels.
        # It is computed by the module the receiving side checks it with, so
        # the two cannot drift apart.
        key = resolve_secrets(reference)
        if not key or str(key).startswith("secret://"):
            raise AgentUnavailable(
                "The signing key for this agent is not stored.")
        from assistant.control import agent_auth
        timestamp = str(int(time.time()))
        headers[TIMESTAMP_HEADER] = timestamp
        headers[SIGNATURE_HEADER] = agent_auth.sign(key, timestamp, body)

    return headers


def _tls_options(meta):
    """How strictly the agent's endpoint is verified."""
    raw = meta.get("tls") or {}
    if not isinstance(raw, dict):
        raw = {}
    ca_file = str(raw.get("ca_file") or "").strip()
    return {
        "verify": bool(raw.get("verify", True)),
        "ca_file": ca_file or None,
        "allow_private": bool(meta.get("allow_private_endpoint")),
    }


class _AgentRedirectHandler(_CheckedRedirectHandler):
    """Same redirect rules as a web call, with the agent's own credentials."""

    _CREDENTIAL_HEADERS = _CheckedRedirectHandler._CREDENTIAL_HEADERS + (
        "x-vave-agent-id", "x-vave-broker-url", "x-vave-grants",
        "x-vave-signature", "x-vave-timestamp",
    )

    def __init__(self, allow_private=False):
        self.allow_private = allow_private


def _post_json(url, payload, timeout, options=None):
    options = options or {}
    headers = dict(options.get("headers") or {})
    headers.setdefault("Content-Type", "application/json")
    tls = options.get("tls") or {}

    request = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"), headers=headers)

    handlers = [_AgentRedirectHandler(
        allow_private=bool(options.get("allow_private")))]
    if not tls.get("verify", True) or tls.get("ca_file"):
        context = ssl.create_default_context(cafile=tls.get("ca_file"))
        if not tls.get("verify", True):
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
        handlers.append(urllib.request.HTTPSHandler(context=context))

    opener = urllib.request.build_opener(*handlers)
    with opener.open(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


class AdapterRegistry:
    """Maps an agent's framework onto the adapter that can drive it."""

    def __init__(self, default=None):
        self._adapters = {}
        self.default = default or NativeAdapter()
        self.register(self.default)
        self.register(HttpAdapter())

    def register(self, adapter, framework=None):
        self._adapters[framework or adapter.framework] = adapter
        return adapter

    def for_agent(self, agent):
        """The adapter for this agent, falling back to running it locally."""
        if agent is None:
            return self.default
        return self._adapters.get(agent.framework, self.default)

    def frameworks(self):
        return sorted(self._adapters)
