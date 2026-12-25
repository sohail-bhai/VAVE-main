"""WhatsApp Cloud API adapter. Opt-in: off means it never touches the network.

Config keys: whatsapp_enabled, whatsapp_access_token (secret://),
whatsapp_phone_number_id, whatsapp_verify_token (secret://),
whatsapp_api_version. The webhook lives at /api/webhooks/whatsapp and only
answers Meta's subscribe handshake when the verify token matches.
"""

import json
import logging
import urllib.parse
import urllib.request

logger = logging.getLogger(__name__)

GRAPH_URL = "https://graph.facebook.com"


def _config():
    from assistant.config import get_setting
    from assistant.control.secrets import resolve_setting
    return {
        "enabled": bool(get_setting("whatsapp_enabled", False)),
        "token": resolve_setting(get_setting("whatsapp_access_token", ""), capability="channels.whatsapp.send"),
        "phone_id": str(get_setting("whatsapp_phone_number_id", "")),
        "verify": resolve_setting(get_setting("whatsapp_verify_token", ""), capability="channels.whatsapp.verify"),
        "version": str(get_setting("whatsapp_api_version", "v20.0")),
    }


def send(chat_id, text):
    """One text to one WhatsApp number. True when it went out."""
    cfg = _config()
    if not cfg["enabled"] or not cfg["token"] or not cfg["phone_id"]:
        return False
    if str(cfg["token"]).startswith("secret://"):
        return False
    url = f"{GRAPH_URL}/{cfg['version']}/{cfg['phone_id']}/messages"
    body = json.dumps({
        "messaging_product": "whatsapp",
        "to": str(chat_id),
        "type": "text",
        "text": {"preview_url": False, "body": str(text)[:4000]},
    }).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={
        "Authorization": f"Bearer {cfg['token']}",
        "Content-Type": "application/json",
    })
    try:
        from assistant.web_api import open_checked, sanitize_http_error
        with open_checked(
            req,
            timeout=15,
            allow_private=False,
            block_downgrade=True,
            reject_cross_origin_credentials=True,
            allowed_hosts=(urllib.parse.urlparse(GRAPH_URL).hostname or "graph.facebook.com",),
        ) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return bool(data.get("messages"))
    except Exception as error:
        from assistant.web_api import sanitize_http_error
        logger.info("WhatsApp send failed: %s", sanitize_http_error(error, cfg["token"]))
        return False


def parse_inbound(payload):
    """[(sender, text)] from a Cloud API webhook payload."""
    out = []
    for entry in (payload or {}).get("entry", []) or []:
        for change in entry.get("changes", []) or []:
            value = change.get("value", {}) or {}
            for message in value.get("messages", []) or []:
                if message.get("type") != "text":
                    continue
                sender = str(message.get("from", "")).strip()
                body = str((message.get("text") or {}).get("body", "")).strip()
                if sender and body:
                    out.append((sender, body))
    return out


def check_verify_token(mode, token, challenge, expected=None):
    """Meta's webhook handshake: the challenge comes back only on a match."""
    if expected is None:
        expected = _config()["verify"]
    import hmac
    if (str(mode) == "subscribe" and expected and
            not str(expected).startswith("secret://") and
            hmac.compare_digest(str(token).encode(), str(expected).encode())):
        return str(challenge or "")
    return None


class WhatsAppChannel:
    name = "whatsapp"

    def send(self, chat_id, text):
        return send(chat_id, text)
