import queue
import re
import secrets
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


_DIGIT_WORDS = {"zero": "0", "oh": "0", "one": "1", "two": "2",
               "three": "3", "four": "4", "five": "5", "six": "6",
               "seven": "7", "eight": "8", "nine": "9"}


def _echoes_nonce(text: str, nonce: str) -> bool:
    """True when the spoken answer contains the nonce, as digits or digit
    words ("47", "four seven"). Anything else — including a bare
    affirmative overheard from the room — is not consent."""
    if not text:
        return False
    cleaned = str(text).lower()
    if nonce in re.sub(r"\D", "", cleaned):
        return True
    words = re.findall(r"[a-z]+", cleaned)
    spelled = "".join(_DIGIT_WORDS.get(word, "") for word in words)
    return bool(spelled) and nonce in spelled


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
        if not system_tasks.notify_actions("ALINA needs approval", text,
                                          actions):
            # No actionable toast here: the question is still waiting in the
            # approvals queue, and a plain notice says where to find it.
            system_tasks.notify_user(
                "ALINA needs approval",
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
        if _is_security_alert(tool, tier):
            # Ambient audio must not authorize a sensitive or destructive
            # action: a television or another person saying "yes" during
            # the listen window is not consent. The answer must echo a
            # one-time nonce chosen for this ask; overheard speech cannot
            # know it. (Phase 2E WP0 closure; 2D gate found the live-mic
            # affirmative path nondeterministic under test as well.)
            nonce = "".join(secrets.choice("0123456789") for _ in range(2))
            speech.speak(f"{message} Say '{nonce[0]} {nonce[1]}' to approve.")
            response = speech.listen()
            return _echoes_nonce(response, nonce)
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

        # Phase 2D (F-02): an MCP host cannot answer a broker question —
        # it has no user at a card or phone. Waiting out the full timeout
        # would stall the host protocol for a minute per denied call, so
        # mcp resolves here: stored/plane grant (above, and in guard
        # before the confirm tier) or an immediate honest deny.
        if origin == "mcp":
            logger.info("[VAVE] MCP confirmation denied without a grant: %s",
                        tool or message[:80])
            return False

        # Short enough to type back on a phone. Only one phone command runs at a
        # time, so a 6-character id is plenty to avoid a clash.
        req_id = uuid.uuid4().hex[:6]
        entry = {
            "queue": queue.Queue(maxsize=1),
            "state": "pending",
            "approved": None,
        }

        with self._lock:
            self._pending[req_id] = entry

        self._bus.emit(
            events.EVENT_CONFIRM_REQUEST,
            message,
            req_id=req_id,
            origin=origin
        )

        # The bus event drives the GUI approval card. A phone command has no
        # GUI in front of the user; unanswered requests are stored below and
        # answered from the mobile app / PWA approvals screens (or the CLI),
        # so they stay visible instead of timing out into the void.
        timed_out = False
        result = False
        try:
            result = bool(entry["queue"].get(timeout=WAIT_SECONDS))
        except queue.Empty:
            with self._lock:
                if entry["state"] == "resolved":
                    result = bool(entry["approved"])
                else:
                    entry["state"] = "timed_out"
                    self._pending.pop(req_id, None)
                    self._resolved_ids.discard(req_id)
                    timed_out = True
        finally:
            with self._lock:
                self._pending.pop(req_id, None)
                self._resolved_ids.discard(req_id)

        if not timed_out:
            return result

        logger.warning(f"Confirmation {req_id} timed out.")
        # Expiry is neither consent nor a denial. Retire only the expired card.
        try:
            self._bus.emit(events.EVENT_CONFIRM_EXPIRED, "Approval timed out", req_id=req_id)
        except Exception:
            logger.debug("Could not signal approval timeout", exc_info=True)
        # A question nobody answered in the window is not a no. Keep it
        # where it can still be answered instead of dropping it.
        try:
            stored = approvals.record(message, origin, "", tool=tool, tier=tier)
            logger.warning("[VAVE] nothing was run; the question is in "
                           "data/pending_approvals.json")
            _toast_stored_approval(stored, message, tool, tier)
        except Exception as error:
            logger.debug("Could not store the timed-out approval: %s", error)
        return False

    def resolve(self, req_id: str, approved: bool) -> bool:
        bus = None
        with self._lock:
            entry = self._pending.get(req_id)
            if entry is None or entry["state"] != "pending":
                return False
            entry["state"] = "resolved"
            entry["approved"] = bool(approved)
            self._resolved_ids.add(req_id)
            self._pending.pop(req_id, None)
            try:
                entry["queue"].put_nowait(bool(approved))
            except queue.Full:
                # The answer is lost here, so say so: a dropped approval
                # must not leave the owner wondering why nothing happened.
                logger.warning(
                    "Approval answer for %s could not be delivered: "
                    "its waiter queue is full.", req_id)
                return False
            bus = self._bus

        if bus:
            bus.emit(
                events.EVENT_CONFIRM_RESOLVED,
                f"Confirmation {'approved' if approved else 'denied'}",
                req_id=req_id,
                approved=bool(approved),
            )
        return True

    def list_pending(self) -> list:
        with self._lock:
            return [
                req_id for req_id, entry in self._pending.items()
                if entry.get("state") == "pending"
            ]
        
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

def cancel_pending():
    """Wake in-memory waiters with denial. Persisted approvals stay intact."""
    for request_id in _broker.list_pending():
        _broker.resolve(request_id, False)


def list_pending() -> list:
    return _broker.list_pending()
