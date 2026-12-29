"""The shared inbound router and the channel registry.

SMS, WhatsApp and inbound voice calls land here. One role gate decides
what each sender may ask for; owner commands run one at a time on the
channel worker (the same single-queue discipline the removed Telegram
bridge used); reminders asked for in a chat fire back to that chat.
"""

import logging
import queue
from assistant.reliability import lifecycle
import threading
import time

logger = logging.getLogger(__name__)

_registry = {}
_registry_lock = threading.Lock()

# Owner commands from chats run one at a time: two agent loops driving the
# same mouse and keyboard the moment two texts arrive together is the
# failure this queue exists to prevent. A stuck loop plus an impatient
# chat user must not grow the queue forever.
MAX_QUEUED_COMMANDS = 20
_command_queue: "queue.Queue" = queue.Queue(maxsize=MAX_QUEUED_COMMANDS)
_workers_stop = threading.Event()
_command_thread = None
_reminder_thread = None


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


def deliver_reply(chat_id, text, *, dedup_key: str = ""):
    """Send a reply to "channel:sender" or the reserved "local" destination.

    Plain unprefixed chat ids other than ``"local"`` have no channel to deliver
    on (Telegram is decommissioned) and are dropped honestly rather than
    misrouted.
    """
    if not text:
        return False
    chat_id = str(chat_id or "")
    if chat_id == "local":
        name, sender = "local", "desktop"
    else:
        name, _, sender = chat_id.partition(":")
        if not sender:
            logger.debug("Reply dropped: chat id %r has no channel prefix", chat_id)
            return False
    channel = _channel_for(name)
    if channel is None:
        logger.debug("No channel named %s; reply dropped", name)
        return False
    try:
        if dedup_key and callable(getattr(channel, "send_deduped", None)):
            return bool(channel.send_deduped(sender, text, dedup_key=dedup_key))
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


# --- Chat roles and command classification -------------------------------
# Moved here from the decommissioned Telegram bridge: the gate is channel
# policy, not Telegram policy, and SMS/WhatsApp/voice still need it.
_ROLE_DEFAULTS = {
    "owner": {"kill", "approvals", "settings", "peers", "screen.view",
              "screen.act", "files", "remind", "digest", "forget", "whoami",
              "question", "photo", "command"},
    "family": {"screen.view", "files", "remind", "digest", "forget",
               "whoami", "question", "photo"},
    "guest": {"forget", "whoami", "question"},
}


def _command_action(text_lower):
    """Name the capability one chat line needs, for the role gate."""
    text_lower = str(text_lower or "").strip().lower()
    if text_lower == "/kill":
        return "kill"
    if text_lower.startswith(("/approve ", "/deny ", "/yes ", "/no ")) \
            or text_lower in ("/approvals", "approvals"):
        return "approvals"
    if text_lower.startswith("/policy") or text_lower.startswith("/quiet"):
        return "settings"
    if text_lower.startswith(("/allow ", "/remove ")) or text_lower == "/peers":
        return "peers"
    if text_lower == "/whoami":
        return "whoami"
    if text_lower in ("/screen", "/readscreen") or "screenshot" in text_lower:
        return "screen.view"
    if text_lower.startswith(("/tap ", "/scroll ")):
        return "screen.act"
    if text_lower.startswith("/file"):
        return "files"
    if text_lower.startswith("/remind") or text_lower.startswith("remind me"):
        return "remind"
    if text_lower == "/digest":
        return "digest"
    if text_lower == "/forget":
        return "forget"
    return "question"


def _role_allows(role, action):
    return action in _ROLE_DEFAULTS.get(role, set())


def _question_answer(text):
    """Answer for a family/guest chat: words only, no tools, no machine."""
    try:
        from assistant.ai_brain import query_local_llm_chat
        from assistant.config import get_setting
        reply = query_local_llm_chat(
            [{"role": "user", "content": str(text)}],
            model=get_setting("llm_model", "qwen2.5:3b"))
        return str(reply.get("content") if isinstance(reply, dict)
                   else reply or "").strip() or "I have no answer for that."
    except Exception:
        return "I could not reach my local brain just now."


# --- Channel workers -----------------------------------------------------
def _enqueue_command(text, chat_id=""):
    """Hand a command to the single worker. Returns how many are waiting,
    or None when the queue is at its cap - the caller must tell the person
    instead of silently dropping work."""
    if _command_queue.qsize() >= MAX_QUEUED_COMMANDS:
        return None
    try:
        _command_queue.put_nowait((str(chat_id), text) if chat_id else text)
    except queue.Full:
        return None
    return _command_queue.qsize()


# Wire prefix -> closed-enum origin (Phase 2D census). The chat-id
# format itself ("<prefix>:<sender>") is unchanged: deliver_reply and
# the channel registry route on it.
_ORIGIN_FOR_PREFIX = {
    "sms": "sms",
    "whatsapp": "whatsapp",
    "voice": "voice_call",
}


def _command_worker():
    """Run queued chat commands one after another, forever."""
    from assistant import call_context
    from assistant import chat_memory
    from assistant.commands import execute_command
    call_context.set_origin("channel")
    while not _workers_stop.is_set():
        try:
            item = _command_queue.get(timeout=1)
        except queue.Empty:
            continue
        chat_id, command = item if isinstance(item, tuple) else ("", item)
        # Phase 2D: map the wire prefix to a closed-enum origin. Voice
        # calls were labelled "voice" (the local mic principal) until
        # now; they are a remote channel and get "voice_call". An
        # unprefixed/unknown chat id keeps "channel", which has no
        # safety block and therefore deny-safe limits in the guard.
        _prefix = chat_id.split(":", 1)[0] if ":" in chat_id else ""
        call_context.set_origin(
            _ORIGIN_FOR_PREFIX.get(_prefix, "channel"))
        try:
            if chat_id:
                call_context.set_chat_context(chat_memory.context(chat_id))
            result = execute_command(command, auto_confirm=True)
            if chat_id and isinstance(result, str) and result.strip():
                chat_memory.remember(chat_id, "assistant", result)
                if ":" in chat_id:
                    deliver_reply(chat_id, result)
        except Exception as error:
            logger.error("Channel command error: %s", error)
            if ":" in chat_id:
                deliver_reply(chat_id, f"Error executing command: {error}")
        finally:
            call_context.clear_chat_context()
            _command_queue.task_done()


MAX_PERSIST_RETRIES = 20
_MAX_PENDING_PERSIST = 500
_pending_persist: dict = {}
_in_flight: set = set()
_reminder_stats = {
    "attempted": 0,
    "delivered": 0,
    "delivery_failed": 0,
    "persisted": 0,
    "persist_failed": 0,
    "persist_recovered": 0,
    "uncertain": 0,
}
_delivered_lock = threading.Lock()


def reminder_delivery_stats() -> dict:
    """Snapshot of reminder delivery and persistence-recovery counters."""
    with _delivered_lock:
        out = dict(_reminder_stats)
        out["pending_persist"] = len(_pending_persist)
        out["in_flight"] = len(_in_flight)
        return out


def _reset_reminder_delivery_state() -> None:
    """Reset in-memory reminder delivery/recovery state (used by tests)."""
    with _delivered_lock:
        _pending_persist.clear()
        _in_flight.clear()
        for k in _reminder_stats:
            _reminder_stats[k] = 0


def _retry_pending_persist(reminders_mod) -> int:
    """Retry persisting ``fire()`` independently of delivery (WP-3F.3A, DEF-74).

    Claims each occurrence in ``_in_flight`` so concurrent workers cannot race
    on persistence recovery for the same occurrence.
    """
    with _delivered_lock:
        snapshot = list(_pending_persist.items())
    recovered = 0
    for key, rec in snapshot:
        if rec.get("status") == "uncertain":
            continue
        with _delivered_lock:
            if key in _in_flight or key not in _pending_persist:
                continue
            _in_flight.add(key)
        try:
            persisted = reminders_mod.fire(rec["entry"])
            if persisted is not None:
                with _delivered_lock:
                    _pending_persist.pop(key, None)
                    _reminder_stats["persisted"] += 1
                    _reminder_stats["persist_recovered"] += 1
                recovered += 1
            else:
                with _delivered_lock:
                    current = _pending_persist.get(key)
                    if current is not None:
                        current["attempts"] = int(current.get("attempts", 0)) + 1
                        current["last_attempt"] = time.time()
                        _reminder_stats["persist_failed"] += 1
                        if current["attempts"] >= MAX_PERSIST_RETRIES:
                            current["status"] = "uncertain"
                            _reminder_stats["uncertain"] += 1
                            logger.warning(
                                "Reminder %s exceeded %d persistence retries after delivery; marked uncertain.",
                                rec["entry"].get("id"), MAX_PERSIST_RETRIES,
                            )
        finally:
            with _delivered_lock:
                _in_flight.discard(key)
    return recovered


def _deliver_due_reminders(now=None) -> int:
    """Deliver due reminders, revalidate occurrences, retry persistence, and guard concurrency.

    - Retries ``fire()`` persistence for already-delivered reminders first
      (WITHOUT re-delivering!).
    - Claims each occurrence in ``_in_flight`` so concurrent workers cannot
      deliver the same occurrence twice.
    - Revalidates each occurrence against authoritative store state immediately
      before dispatch so stale snapshots and cancellations never dispatch (DEF-72/73).
    - Marks fired ONLY after confirmed delivery (occurrence-idempotent).
    """
    from assistant import reminders
    completed = _retry_pending_persist(reminders)
    for entry in reminders.due(now=now):
        key = (
            str(entry.get("chat_id", "")),
            str(entry.get("id", "")),
            float(entry.get("fire_at", 0) or 0),
        )
        dedup_key = f"reminder:{key[0]}:{key[1]}:{key[2]}"
        with _delivered_lock:
            if key in _pending_persist or key in _in_flight:
                continue
            _in_flight.add(key)
        delivered = False
        try:
            # Revalidate authoritative state after claiming in-flight and
            # BEFORE any external notification or speech call (no lock held).
            live_entry = reminders.get_due_occurrence(entry, now=now)
            if live_entry is None:
                continue
            with _delivered_lock:
                _reminder_stats["attempted"] += 1
            try:
                delivered = bool(deliver_reply(
                    live_entry.get("chat_id", ""),
                    f"⏰ Reminder: {live_entry.get('text', '')}",
                    dedup_key=dedup_key,
                ))
            except Exception:
                logger.warning("Reminder delivery raised for %s", live_entry.get("id"), exc_info=True)
            if not delivered:
                with _delivered_lock:
                    _reminder_stats["delivery_failed"] += 1
                logger.warning("Reminder %s not delivered; keeping pending for retry.", live_entry.get("id"))
                continue
            with _delivered_lock:
                _reminder_stats["delivered"] += 1
            persisted = reminders.fire(live_entry)
            if persisted is not None:
                with _delivered_lock:
                    _reminder_stats["persisted"] += 1
                completed += 1
            else:
                logger.warning(
                    "Reminder %s delivered but fire() failed to persist; scheduling persistence-only retry.",
                    live_entry.get("id"),
                )
                with _delivered_lock:
                    _reminder_stats["persist_failed"] += 1
                    if len(_pending_persist) >= _MAX_PENDING_PERSIST:
                        oldest = next(
                            (k for k, v in _pending_persist.items() if v.get("status") == "uncertain"),
                            next(iter(_pending_persist), None),
                        )
                        if oldest is not None:
                            _pending_persist.pop(oldest, None)
                    _pending_persist[key] = {
                        "entry": dict(live_entry),
                        "attempts": 1,
                        "status": "delivered_unpersisted",
                        "last_attempt": time.time(),
                    }
        finally:
            with _delivered_lock:
                _in_flight.discard(key)
    return completed


def _reminder_worker():
    """Fire reminders the person asked for, back to the chat that asked.

    Only /remind-style commands ever create these entries through this
    module, so every message here is something the person scheduled
    themselves - the quiet policy does not apply to promises VAVE was
    asked to keep.
    """
    while not _workers_stop.is_set():
        try:
            _deliver_due_reminders()
        except Exception:
            logger.debug("Reminder firing failed this round", exc_info=True)
        _workers_stop.wait(15)


_worker_lock = threading.RLock()


def start_workers():
    """Serialize creation and roll back if the second worker fails."""
    global _command_thread, _reminder_thread
    with _worker_lock:
        workers = (_command_thread, _reminder_thread)
        if _workers_stop.is_set() and any(t and t.is_alive() for t in workers):
            return False
        _workers_stop.clear()
        try:
            if _command_thread is None or not _command_thread.is_alive():
                _command_thread = threading.Thread(target=_command_worker, daemon=True, name="channel-commands")
                lifecycle.start_thread("channel_commands", _command_thread, _workers_stop.set)
            if _reminder_thread is None or not _reminder_thread.is_alive():
                _reminder_thread = threading.Thread(target=_reminder_worker, daemon=True, name="channel-reminders")
                lifecycle.start_thread("channel_reminders", _reminder_thread, _workers_stop.set)
        except BaseException:
            stop_workers()
            raise
    return True


def stop_workers():
    with _worker_lock:
        _workers_stop.set()
        workers = (("channel_commands", _command_thread), ("channel_reminders", _reminder_thread))
    for name, thread in workers:
        if thread is not None and thread is not threading.current_thread():
            if thread.is_alive():
                thread.join(timeout=5)
            if not thread.is_alive():
                lifecycle.unregister(name, thread)


def route_text(channel_name, sender, text):
    """Handle one inbound line. Returns the reply to send back, or None.

    Role decides the action, recall questions are answered from this
    chat's memory, and family/guest chats get words with no tools. Owner
    commands go to the single queue. A few cheap actions (remind, forget,
    whoami, kill) are handled right here so a lean channel stays useful;
    the richer verbs answer honestly that this channel cannot do them -
    the mobile app and PWA are the full remote surface.
    """
    import re
    from assistant import chat_memory

    text = str(text or "").strip()
    if not text:
        return None
    chat_id = f"{channel_name}:{sender}"
    role = peers_for(channel_name, sender)

    action = _command_action(text.lower())
    if not _role_allows(role, action):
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
            if entry is None:
                reply = "I could not save that reminder right now. Please try again later."
            else:
                stamp = time.strftime("%a %H:%M", time.localtime(entry["fire_at"]))
                daily = " every day" if entry.get("repeat") == "daily" else ""
                reply = f"⏰ Reminder set for {stamp}{daily}: {what}"
    elif action == "kill":
        from assistant.safety_stop import hard_stop
        hard_stop(source=str(channel_name))
        reply = "🚨 Kill switch activated. All tasks halted."
    elif role != "owner":
        # Family and guests get words, never the machine.
        reply = _question_answer(text)
    elif action != "question" and action != "command":
        # The richer verbs (screen taps, approvals, policies) live in the
        # mobile app / PWA; say so instead of feeding them to the AI.
        reply = "That one isn't available on this channel. Use the VAVE app or PWA."
    else:
        queued = _enqueue_command(text, chat_id)
        reply = ("On it." if queued is not None else
                 "I'm still working through earlier commands. Try again in a bit.")

    if reply:
        chat_memory.remember(chat_id, "assistant", reply)
    return reply
