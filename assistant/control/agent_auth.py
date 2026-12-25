"""Proving an agent sent a request - and spending what it was handed.

The adapter that delegates work (``assistant.control.adapters``) signs what it
sends: ``X-VAVE-Signature`` is HMAC-SHA256 over ``timestamp.body``, and
``X-VAVE-Timestamp`` keeps the signature inside a window so a captured request
cannot be replayed tomorrow. It also hands the other side one-time secret
grants (``X-VAVE-Grants``) to spend at the broker (``X-VAVE-Broker-Url``).

This module is both halves of that. One signing function the two sides share;
the check the receiver makes before it believes a request; and the redemption
the agent makes with what it was handed. Nothing here reads the vault: a grant
is spent once, or it is refused.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import time

logger = logging.getLogger(__name__)

# How far a signed request may travel before it is too old to believe. Both
# directions: a request stamped into the future is as suspicious.
REPLAY_WINDOW_SECONDS = 300

class AgentAuthError(PermissionError):
    """The request did not come from who it says it came from."""

def _to_bytes(value) -> bytes:
    return value if isinstance(value, bytes) else str(value or "").encode("utf-8")

def sign(secret, timestamp, body) -> str:
    """The signature for one request. Both sides compute it the same way.

    The format on the wire is ``sha256=<hexdigest>``: the name of what made
    it travels with it.
    """
    key = _to_bytes(secret)
    if not key:
        raise AgentAuthError("There is no shared key to sign with.")
    message = _to_bytes(timestamp) + b"." + _to_bytes(body)
    digest = hmac.new(key, message, hashlib.sha256).hexdigest()
    return f"sha256={digest}"

def verify(secret, timestamp, body, signature,
           max_age: float = REPLAY_WINDOW_SECONDS, now=None) -> None:
    """Raise AgentAuthError unless this request is signed and inside its window."""
    stamp = str(timestamp or "").strip()
    moment = time.time() if now is None else float(now)
    if not stamp.isdigit():
        raise AgentAuthError("The request carries no usable timestamp.")
    age = moment - int(stamp)
    window = abs(float(max_age))
    if age > window or age < -window:
        raise AgentAuthError(
            "The request is outside its replay window, so it is refused "
            "rather than believed.")
    expected = sign(secret, stamp, body)
    if not hmac.compare_digest(expected, str(signature or "")):
        raise AgentAuthError("The request signature does not match.")

def encode_grants(grants) -> str:
    """What X-VAVE-Grants carries: a compact list of one-time grants.

    A pair with no id or no secret is left out rather than written: what is
    encoded here is exactly what decode_grants will read back. (It used to
    write incomplete pairs as they came, and decode_grants - rightly strict -
    refused the whole header for one bad item, silently taking every valid
    grant down with it.)
    """
    items = []
    for grant in list(grants or []):
        if not isinstance(grant, dict):
            # A grant that is not even a mapping is skipped like an
            # incomplete one: one bad item must not take the header down.
            continue
        grant_id = str(grant.get("grant_id") or "")
        grant_secret = str(grant.get("grant_secret") or "")
        if not grant_id or not grant_secret:
            continue
        items.append({
            "grant_id": grant_id,
            "grant_secret": grant_secret,
        })
    raw = json.dumps(items, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")

def decode_grants(value) -> list:
    """The grants a header carries, or an empty list when it carries none.

    Anything that is not exactly a list of id/secret pairs is refused here
    rather than half-understood later.
    """
    try:
        raw = base64.urlsafe_b64decode(str(value or "").encode("ascii"))
        items = json.loads(raw.decode("utf-8"))
    except Exception:
        return []
    grants = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            return []
        grant_id = str(item.get("grant_id") or "")
        grant_secret = str(item.get("grant_secret") or "")
        if not grant_id or not grant_secret:
            return []
        grants.append({"grant_id": grant_id, "grant_secret": grant_secret})
    return grants

def _post_json(url, payload, timeout=30):
    """One JSON POST. The default transport; tests pass their own."""
    import urllib.request

    from assistant.web_api import open_checked
    import urllib.parse

    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST")
    with open_checked(
        request,
        timeout=timeout,
        allow_private=False,
        block_downgrade=True,
        reject_cross_origin_credentials=True,
        allowed_hosts=(urllib.parse.urlparse(url).hostname,),
    ) as response:
        return json.loads(response.read().decode("utf-8"))

def redeem_grants(broker_url, grants, agent_id: str = "", http=None) -> dict:
    """Spend each grant at the broker and return what it revealed.

    ``{secret_name: value}`` is the whole session: the caller keeps it in
    memory and it is never written down here. A grant the broker refuses is
    logged and left out; the others still work. The broker address is checked
    like every other address VAVE calls.
    """
    from assistant.web_api import check_address

    items = decode_grants(encode_grants(grants))
    if not items:
        return {}
    base = str(broker_url or "").strip().rstrip("/")
    if not base:
        raise AgentAuthError("No broker was named to redeem the grants at.")
    redeem_url = f"{base}/api/secrets/redeem"
    check_address(redeem_url)

    send = http or _post_json
    revealed = {}
    for grant in items:
        try:
            answer = send(redeem_url, {
                "grant_id": grant["grant_id"],
                "grant_secret": grant["grant_secret"],
                "agent_id": str(agent_id or ""),
            })
        except Exception:
            logger.info("A one-time grant could not be redeemed", exc_info=True)
            continue
        name = str((answer or {}).get("secret_name") or "")
        value = (answer or {}).get("value")
        if name and value is not None:
            revealed[name] = value
    return revealed