"""Chat channels: one inbound router, thin adapters.

Every channel says the same two things - who sent it, and what they said -
and lands in the same place: `route_text` applies the shared role gate,
answers recall questions from chat memory, and hands anything else to the
single command queue. Replies come back through `deliver_reply`, which
routes by the "channel:sender" chat id. The command queue and the reminder
firer live here (`start_workers`/`stop_workers`); the API entry point and
the desktop controller start them.

Adapters are opt-in: with their settings off they never touch the network.
WhatsApp uses the Cloud API (a Meta app token and a webhook), SMS uses
Twilio. Neither speaks first: a message is only ever sent because someone
in that chat wrote first (reminders aside, which were asked for there).
"""

from assistant.channels.base import (  # noqa: F401
    ChannelError,
    CommandChannel,
    deliver_reply,
    peers_for,
    register,
    route_text,
    start_workers,
    stop_workers,
)

# Adapters register themselves so deliver_reply can find them by name.
from assistant.channels.local import LocalChannel  # noqa: E402
from assistant.channels.whatsapp import WhatsAppChannel  # noqa: E402
from assistant.channels.sms_twilio import SmsChannel  # noqa: E402

register(LocalChannel())
register(WhatsAppChannel())
register(SmsChannel())
