import queue
import re
import threading
import uuid
import logging
from assistant import events
from assistant import speech

logger = logging.getLogger(__name__)

# How long a channel with a bus (phone, dashboard) may wait for an answer
# before the question is stored for later instead of dropped.
WAIT_SECONDS = 60

# The one affirmative list for both spoken confirmers (this broker and
# commands.confirm_action). They used to differ - "confirm" denied at the
# broker but confirmed at the command router, "proceed" the reverse - and
# both matched 'yes' as a substring, so "yesterday" confirmed. Word
# boundaries now, one list.
AFFIRMATIVE_RE = re.compile(
    r"\b(?:yes|yeah|yep|confirm(?:ed)?|sure|do it|proceed|go ahead|"
    r"okay|ok|affirmative)\b", re.IGNORECASE)


def is_affirmative(text: str) -> bool:
    """True when the answer means go, by the shared list."""
    return bool(AFFIRMATIVE_RE.search(str(text or "")))

def _is_security_alert(tool: str, tier: str) -> bool:
    """Whether a question is about something security-relevant.

    A destructive or sensitive action is a security alert: silencing it is how
    something happens that nobody wanted. Anything less waits out Focus Mode.
    """
    return str(tier or "").strip().lower() in ("destructive", "sensitive")

def _toast_stored_approval(entry, message, tool="", tier="") -> None:
    """Tell the person at the machine, with buttons that answer the question.

    A headless run has nobody to ask, so the question is stored and used to
    wait for a terminal or a phone. A toast with Approve and Deny answers it
    where the person already is. Focus Mode silences the notice, never the
    question - except for a security alert, which breaks through.
    """
    import os
    if os.environ.get("VAVE_TEST_QUIET"):
        # A test run has nobody at the machine: announcing here would put a
        # real notification on the desktop of whoever ran the suite and
        # register the vave:// handler. tests/__init__.py sets this; the
        # tests that exercise the announcement itself clear it.
        return
    try:
        approval_id = str((entry or {}).get("id") or "").strip()
        if not approval_id:
            return
        from assistant import focus_mode
        if focus_mode.is_focus_active() and not _is_security_alert(tool, tier):
            logger.debug("Focus Mode: holding the approval notice for %s",
                         approval_id)
            return
        from assistant import system_tasks, uri_actions
        uri_actions.ensure_registered()
        text = str(message or "").strip()[:240]
        nonce = str((entry or {}).get("nonce") or "")
        actions = [
            ("Approve", uri_actions.build_uri("approve", approval_id, nonce)),
            ("Deny", uri_actions.build_uri("deny", approval_id, nonce)),
        ]
        if not system_tasks.notify_actions("VAVE needs approval", text,
                                          actions):
            # No actionable toast here: the question is still waiting in the
            # approvals queue, and a plain notice says where to find it.
            system_tasks.notify_user(
                "VAVE needs approval",
                f"{text}\nAnswer it with: python main.py --approve {approval_id}")
    except Exception as error:
        logger.debug("Could not announce the stored approval: %s", error)

class ConfirmationBroker:
    def __init__(self):
        self._pending = {}
        self._resolved_ids = set()
        self._lock = threading.Lock()
        self._bus = None
        
    def configure(self, bus: events.EventBus):
        self._bus = bus
        
    def request_confirmation(self, message: str, origin: str,
                             tool: str = "", tier: str = "") -> bool:
        if origin == "voice":
            return self._ask_voice(message, tool, tier)
            
        return self._ask_async_channel(message, origin, tool, tier)
    
    def _ask_voice(self, message: str, tool: str = "", tier: str = "") -> bool:
        if not _interactive:
            # No mouth to ask. An approval given in an earlier run is used
            # once; otherwise the question is stored so a person can answer it
            # from a real terminal instead of the action being lost.
            if _auto_approve_safe and _is_safe_tier(tier):
                logger.info("[VAVE] auto-approving a safe action: %s",
                            message[:120])
                return True
            from assistant import approvals
            if approvals.consume_grant(message, tool, tier):
                logger.info("[VAVE] acting on an approval given in another run")
                return True
            entry = approvals.record(message, "voice", _instruction,
                                     tool=tool, tier=tier)
            logger.warning("[VAVE] approval %s needed: %s", entry["id"],
                           message[:120])
            logger.warning("[VAVE] nothing was run. See: python main.py --approvals")
            _toast_stored_approval(entry, message, tool, tier)
            return False
        speech.speak(message)
        response = speech.listen()
        return is_affirmative(response) if response else False
        
    def _ask_async_channel(self, message: str, origin: str,
                            tool: str = "", tier: str = "") -> bool:
        if not self._bus:
            logger.warning("ConfirmationBroker has no EventBus. Denying.")
            return False

        # A stored grant answers this exact question whichever channel asks
        # it. Without this, "--approve <id> --always" stopped the terminal
        # asking but the phone kept prompting for the same tool. Checked
        # after the bus, so a process with nowhere to ask does not burn it.
        from assistant import approvals
        if approvals.consume_grant(message, tool, tier):
            logger.info("[VAVE] acting on a stored approval (%s)", origin)
            return True

        # Short enough to type back on a phone. Only one phone command runs at a
        # time, so a 6-character id is plenty to avoid a clash.
        req_id = uuid.uuid4().hex[:6]
        q = queue.Queue(maxsize=1)

        with self._lock:
            self._pending[req_id] = q

        self._bus.emit(
            events.EVENT_CONFIRM_REQUEST,
            message,
            req_id=req_id,
            origin=origin
        )

        # The bus event drives the GUI approval card. A phone command has no GUI
        # in front of the user, so the request is also sent to Telegram, where
        # "/yes <id>" and "/no <id>" resolve it. Without this the request was
        # invisible and every phone command timed out after 60s.
        if origin == "telegram":
            self._send_to_telegram(message, req_id)

        try:
            return q.get(timeout=WAIT_SECONDS)
        except queue.Empty:
            logger.warning(f"Confirmation {req_id} timed out.")
            # A question nobody answered in the window is not a no. Keep it
            # where it can still be answered instead of dropping it.
            try:
                entry = approvals.record(message, origin, "", tool=tool, tier=tier)
                logger.warning("[VAVE] nothing was run; the question is in "
                               "data/pending_approvals.json")
                _toast_stored_approval(entry, message, tool, tier)
            except Exception as error:
                logger.debug("Could not store the timed-out approval: %s", error)
            return False
        finally:
            with self._lock:
                self._pending.pop(req_id, None)
                already_emitted = req_id in self._resolved_ids
                self._resolved_ids.discard(req_id)
            if self._bus and not already_emitted:
                self._bus.emit(
                    events.EVENT_CONFIRM_RESOLVED,
                    "Confirmation closed",
                    req_id=req_id,
                    approved=False,
                    timed_out=True,
                )

    def _send_to_telegram(self, message: str, req_id: str) -> None:
        try:
            from assistant.config import get_setting
            from assistant.control.secrets import resolve_setting
            from assistant.telegram_sync import send_telegram_message
            token = resolve_setting(get_setting("telegram_bot_token", ""))
            chat_id = get_setting("telegram_chat_id", "")
            if token and chat_id:
                reply_markup = {
                    "inline_keyboard": [
                        [
                            {"text": "✅ Approve", "callback_data": f"/yes {req_id}"},
                            {"text": "❌ Deny", "callback_data": f"/no {req_id}"}
                        ]
                    ]
                }
                text = (
                    f"VAVE needs your approval:\n{message}\n\n"
                    f"Tap a button below, or reply  /yes {req_id}  to approve,  /no {req_id}  to cancel."
                )
                try:
                    send_telegram_message(token, chat_id, text, reply_markup=reply_markup)
                except TypeError:
                    send_telegram_message(token, chat_id, text)
        except Exception as e:
            # Not debug: the owner must be able to see in the log why the
            # phone never rang.
            logger.info(f"Could not forward confirmation to Telegram: {e}")
                
    def resolve(self, req_id: str, approved: bool) -> bool:
        with self._lock:
            q = self._pending.get(req_id)
            if q is not None:
                self._resolved_ids.add(req_id)
            
        if q:
            try:
                q.put_nowait(approved)
                if self._bus:
                    self._bus.emit(
                        events.EVENT_CONFIRM_RESOLVED,
                        f"Confirmation {'approved' if approved else 'denied'}",
                        req_id=req_id,
                        approved=bool(approved),
                    )
                return True
            except queue.Full:
                # The answer is lost here, so say so: a dropped approval
                # must not leave the owner wondering why nothing happened.
                logger.warning(
                    "Approval answer for %s could not be delivered: "
                    "its waiter queue is full.", req_id)
        return False

    def list_pending(self) -> list:
        with self._lock:
            return list(self._pending.keys())
        
# Whether a person is actually present to answer a spoken yes/no. A one-shot
# `main.py --text` run has no microphones loop and no listener, so asking was a
# guaranteed "I could not understand" and every destructive tool looped.
_interactive = True

# The request this process is working on. `--text` sets it so a stored
# approval can be re-run later; without it an approval would be an id and a
# question with no way to act on the original ask.
_instruction = ""


# `main.py --text "..." --auto-approve-safe` lets a script answer the questions
# the guard asks for tools it already classifies as safe. Nothing sensitive or
# destructive is ever auto-approved: those still wait in the approvals queue,
# because the classification is the same one the guard refused to trust.
_auto_approve_safe = False


def set_auto_approve_safe(active: bool) -> None:
    """Answer safe-tier confirmations without a person (opt-in per run)."""
    global _auto_approve_safe
    _auto_approve_safe = bool(active)


def _is_safe_tier(tier: str) -> bool:
    return str(tier or "").strip().lower() == "safe"


def set_interactive(active: bool) -> None:
    """Tell the broker whether a spoken confirmation can be answered."""
    global _interactive
    _interactive = bool(active)


def is_interactive() -> bool:
    return _interactive


def set_instruction(text: str) -> None:
    """Remember the request behind any confirmation this process asks."""
    global _instruction
    _instruction = str(text or "").strip()


def instruction() -> str:
    return _instruction


_broker = ConfirmationBroker()

def configure(event_bus: events.EventBus) -> None:
    _broker.configure(event_bus)

def ask(message: str, origin: str, tool: str = "", tier: str = "") -> bool:
    return _broker.request_confirmation(message, origin, tool=tool, tier=tier)

def resolve(req_id: str, approved: bool) -> bool:
    return _broker.resolve(req_id, approved)

def list_pending() -> list:
    return _broker.list_pending()
