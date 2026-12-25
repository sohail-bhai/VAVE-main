"""Twilio SMS adapter. Opt-in: off means it never touches the network.

Config keys: sms_enabled, twilio_account_sid (secret://),
twilio_auth_token (secret://), twilio_from_number. The webhook lives at
/api/webhooks/sms and rejects posts whose X-Twilio-Signature does not
verify against the auth token when one is configured.
"""

import base64
import hashlib
import hmac
import json
import logging
import urllib.parse
import urllib.request

logger = logging.getLogger(__name__)


def _config():
    from assistant.config import get_setting
    from assistant.control.secrets import resolve_setting
    return {
        "enabled": bool(get_setting("sms_enabled", False)),
        "sid": resolve_setting(get_setting("twilio_account_sid", ""), capability="channels.sms.send"),
        "token": resolve_setting(get_setting("twilio_auth_token", ""), capability="channels.sms.send"),
        "from": str(get_setting("twilio_from_number", "")),
    }


def send(chat_id, text):
    """One SMS to one number. True when Twilio accepted it."""
    cfg = _config()
    if not cfg["enabled"] or not cfg["sid"] or not cfg["token"] or not cfg["from"]:
        return False
    if str(cfg["token"]).startswith("secret://") or str(cfg["sid"]).startswith("secret://"):
        return False
    url = (f"https://api.twilio.com/2010-04-01/Accounts/"
           f"{cfg['sid']}/Messages.json")
    body = urllib.parse.urlencode({
        "Body": str(text)[:1500],
        "From": cfg["from"],
        "To": str(chat_id),
    }).encode("utf-8")
    auth = base64.b64encode(
        f"{cfg['sid']}:{cfg['token']}".encode("utf-8")).decode("ascii")
    req = urllib.request.Request(url, data=body, headers={
        "Authorization": f"Basic {auth}",
        "Content-Type": "application/x-www-form-urlencoded",
    })
    try:
        from assistant.web_api import open_checked, sanitize_http_error
        with open_checked(
            req,
            timeout=15,
            allow_private=False,
            block_downgrade=True,
            reject_cross_origin_credentials=True,
            allowed_hosts=("api.twilio.com",),
        ) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return bool(data.get("sid"))
    except Exception as error:
        from assistant.web_api import sanitize_http_error
        logger.info("SMS send failed: %s", sanitize_http_error(error, cfg["token"], auth))
        return False


def parse_inbound(form):
    """[(sender, text)] from a Twilio webhook form."""
    form = form or {}
    sender = str(form.get("From", "")).strip()
    body = str(form.get("Body", "")).strip()
    return [(sender, body)] if sender and body else []


def validate_signature(auth_token, url, params, signature):
    """Twilio's X-Twilio-Signature check (HMAC-SHA1 over url + sorted params)."""
    if not auth_token or not signature:
        return False
    joined = "".join(f"{key}{value}"
                     for key, value in sorted((params or {}).items()))
    digest = hmac.new(
        str(auth_token).encode("utf-8"),
        (str(url) + joined).encode("utf-8"),
        hashlib.sha1).digest()
    expected = base64.b64encode(digest).decode("ascii")
    return hmac.compare_digest(expected, str(signature))


class SmsChannel:
    name = "sms"

    def send(self, chat_id, text):
        return send(chat_id, text)
