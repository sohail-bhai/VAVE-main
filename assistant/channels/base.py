"""The shared inbound router and the channel registry."""

import logging
import threading

logger = logging.getLogger(__name__)

_registry = {}
_registry_lock = threading.Lock()


class ChannelError(Exception):
    """A channel could not deliver. Contained; never stops other channels."""


class CommandChannel:
    """One way to reach a person's phone. Subclasses fill in send()."""

    name = "channel"

    def send(self, chat_id, text):
        """Deliver one text to one chat. Returns True when it went out."""
        raise NotImplementedError

    def send_file(self, chat_id, path, caption=None):
        """Optional; returns False when this channel cannot carry files."""
        return False


def register(channel):
    """Make an adapter the target for its chat ids ("name:sender")."""
    with _registry_lock:
        _registry[channel.name] = channel
    return channel


def _channel_for(name):
    with _registry_lock:
        return _registry.get(str(name or ""))


def deliver_reply(chat_id, text):
    """Send a reply to "channel:sender" (or a plain Telegram chat id)."""
    if not text:
        return False
    chat_id = str(chat_id or "")
    name, _, sender = chat_id.partition(":")
    if not sender:
        # No channel prefix: the ordinary Telegram bridge owns it.
        from assistant import telegram_sync
        from assistant.control.secrets import resolve_setting
        from assistant.config import get_setting
        token = resolve_setting(get_setting("telegram_bot_token", ""))
        chat = get_setting("telegram_chat_id", "")
        if not token or not chat:
            return False
        return bool(telegram_sync.send_telegram_message(token, chat, text))
    channel = _channel_for(name)
    if channel is None:
        logger.debug("No channel named %s; reply dropped", name)
        return False
    try:
        return bool(channel.send(sender, text))
    except Exception:
        logger.exception("Channel %s failed to deliver", name)
        return False


def peers_for(channel_name, sender):
    """The role for one sender on one channel.

    Unknown senders get "guest" - words only, no machine - and nothing at
    all reaches the router without a role this function assigns.
    """
    from assistant.config import get_setting
    sender = str(sender or "").strip()
    if not sender:
        return None
    for peer in get_setting("channel_peers", []) or []:
        if (str(peer.get("channel", "")) == str(channel_name)
                and str(peer.get("from", "")) == sender):
            role = str(peer.get("role", ""))
            return role if role in ("owner", "family", "guest") else "guest"
    return "guest"


def route_text(channel_name, sender, text):
    """Handle one inbound line. Returns the reply to send back, or None.

    The same gate as the Telegram bridge: role decides the action, recall
    questions are answered from this chat's memory, and family/guest chats
    get words with no tools. Owner commands go to the single queue. A few
    cheap actions (remind, forget, whoami, kill) are handled right here so
    a lean channel stays useful; the rest of the bridge's verbs answer
    honestly that they need the Telegram bridge.
    """
    import re
    import time
    from assistant import chat_memory
    from assistant import telegram_sync

    text = str(text or "").strip()
    if not text:
        return None
    chat_id = f"{channel_name}:{sender}"
    role = peers_for(channel_name, sender)

    action = telegram_sync._command_action(text.lower())
    if not telegram_sync._role_allows(role, action):
        return "That one isn't available to this chat."

    chat_memory.remember(chat_id, "user", text)

    recalled = chat_memory.recall(chat_id, text)
    if recalled:
        chat_memory.remember(chat_id, "assistant", recalled)
        return recalled

    reply = None
    if action == "forget":
        dropped = chat_memory.forget(chat_id)
        reply = (f"Forgot this chat's history ({dropped} lines)."
                 if dropped else "This chat has no history yet.")
    elif action == "whoami":
        reply = f"This chat is: {role} ({sender} on {channel_name})"
    elif action == "remind":
        from assistant import reminders
        lowered = text.lower()
        body = (text.split(" ", 1)[1].strip()
                if lowered.startswith("/remind ") else
                re.sub(r"^remind me (to |that )?", "", text,
                       flags=re.IGNORECASE).strip())
        when, what = reminders.parse_when(body)
        if when is None or not what:
            reply = "Tell me when and what, like: remind me in 20 minutes tea"
        else:
            entry = reminders.add(chat_id, what, when)
            stamp = time.strftime("%a %H:%M", time.localtime(entry["fire_at"]))
            daily = " every day" if entry.get("repeat") == "daily" else ""
            reply = f"⏰ Reminder set for {stamp}{daily}: {what}"
    elif action == "kill":
        from assistant.safety_stop import hard_stop
        hard_stop(source=str(channel_name))
        reply = "🚨 Kill switch activated. All tasks halted."
    elif role != "owner":
        # Family and guests get words, never the machine.
        reply = telegram_sync._question_answer(text)
    elif action != "question" and action != "command":
        # The richer verbs (screen taps, approvals, policies) live in the
        # Telegram bridge; say so instead of feeding them to the AI.
        reply = "That one needs the TEJAS Telegram bridge for now."
    else:
        queued = telegram_sync._enqueue_command(text, chat_id)
        reply = ("On it." if queued is not None else
                 "I'm still working through earlier commands. Try again in a bit.")

    if reply:
        chat_memory.remember(chat_id, "assistant", reply)
    return reply
