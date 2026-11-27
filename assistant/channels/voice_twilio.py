"""Twilio voice calls: talk to TEJAS by phone. Opt-in and call-first.

Nothing here ever dials out. When `voice_calls_enabled` is on and Twilio is
configured, an incoming call is answered with one question ("What should I
do?"), the speech result goes through the shared chat router (same roles:
an unknown caller is a guest and gets words only), and the reply is spoken
back. The same Twilio signature check guards the webhooks as for SMS.
"""

import logging

from assistant.channels.sms_twilio import validate_signature  # noqa: F401

logger = logging.getLogger(__name__)


def enabled():
    from assistant.config import get_setting
    return bool(get_setting("voice_calls_enabled", False))


def gather_twiml(prompt="TEJAS here. What should I do?"):
    """The TwiML that answers a call and listens for one instruction."""
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response><Gather input=\"speech\" action=\"/api/webhooks/voice/answer\""
        " method=\"POST\" speechTimeout=\"auto\">"
        f"<Say>{prompt}</Say></Gather></Response>")


def answer_twiml(reply):
    """The TwiML that speaks the answer and ends the call."""
    from html import escape
    text = escape(str(reply or "I have no answer for that."))
    return ('<?xml version="1.0" encoding="UTF-8"?>'
            f"<Response><Say>{text}</Say></Response>")


def handle_speech(caller, speech):
    """One spoken instruction through the shared router. Returns the reply."""
    from assistant.channels.base import route_text
    caller = str(caller or "").strip()
    speech = str(speech or "").strip()
    if not caller or not speech:
        return "I did not catch that."
    return route_text("voice", caller, speech) or "Done."
