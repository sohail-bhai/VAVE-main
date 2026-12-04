"""Approvals for a run that has no mouth to say yes.

`main.py --text` and a cron job have no microphone in front of a person, so a
destructive step used to be denied outright: the task stopped, and nothing
could be done about it after the fact. This stores the question instead and
lets a person answer it from a real terminal:

    python main.py --approvals
    python main.py --approve 3f9a1c
    python main.py --deny 3f9a1c

An approval is one exact action, not a blank cheque. The store keeps a grant
keyed by a hash of the confirmation message - tool, tier and arguments - and
the first call that matches consumes it. Grants last ten minutes; a request
nobody answers expires after a day.

`--approve` also re-runs the request it was recorded from, because the original
process is long gone by then. If the model picks different arguments on the
second run, the grant will not match and a fresh approval is recorded rather
than silently approving something the user never saw.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import hmac
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from assistant import filelock, store_recovery

logger = logging.getLogger(__name__)

# A question nobody answers stops being a question.
TTL_SECONDS = 24 * 3600
# An approved action is used within minutes or not at all.
GRANT_SECONDS = 600
# "Stop asking about this tool" lasts long enough for one sitting, not a day.
TOOL_GRANT_SECONDS = 3600
# Enough for a day of headless writes, small enough to read on one screen.
MAX_ENTRIES = 20

_lock = threading.Lock()


@contextmanager
def _store():
    """One read-modify-write at a time, in this process and across processes.

    The dashboard, the voice loop and `python main.py --approve` are separate
    processes sharing pending_approvals.json. A process-local lock let two of
    them both read the same one-use grant and both spend it. A TimeoutError
    means another VAVE held the store too long; callers treat it as a failure,
    so a grant that cannot be checked does not authorize anything.
    """
    with _lock:
        with filelock.hold(_path().with_suffix(".lock")):
            yield


def _path() -> Path:
    override = os.environ.get("VAVE_DATA_DIR")
    if override:
        base = Path(override)
    else:
        from assistant import paths
        base = paths.data_root()
    return base / "pending_approvals.json"


def _load():
    """The store, tolerating a hand-edited or truncated file."""
    data = store_recovery.read_json(_path(), {})
    if not isinstance(data, dict):
        data = {}
    entries = data.get("entries")
    grants = data.get("grants")
    return {"entries": entries if isinstance(entries, list) else [],
            "grants": grants if isinstance(grants, dict) else {}}


def _save(data):
    path = _path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    except OSError as error:
        # Losing a pending approval is a log line, never a crash in the guard.
        logger.info("[VAVE] could not save pending approvals: %s", error)


def _prune(data, now=None):
    now = time.time() if now is None else now
    live = []
    for entry in data["entries"]:
        try:
            expires = float(entry.get("expires", 0))
        except (TypeError, ValueError, AttributeError):
            continue
        if expires > now and isinstance(entry, dict):
            live.append(entry)
    data["entries"] = live[-MAX_ENTRIES:]
    grants = {}
    for key, grant in data["grants"].items():
        # Grants written before scopes existed are a bare expiry float.
        if isinstance(grant, dict):
            try:
                until = float(grant.get("until") or 0)
            except (TypeError, ValueError):
                continue
            row = {"until": until,
                   "scope": str(grant.get("scope") or "once"),
                   "tool": str(grant.get("tool") or "")}
        else:
            try:
                until = float(grant or 0)
            except (TypeError, ValueError):
                continue
            row = {"until": until, "scope": "once", "tool": ""}
        if until > now:
            grants[key] = row
    data["grants"] = grants
    return data


def record(message, origin="voice", instruction="", tool="", tier=""):
    """Store one question and return its entry, id included."""
    message = str(message or "").strip()
    now = time.time()
    with _store():
        data = _prune(_load(), now)
        # A retrying agent asks the identical question several times in one
        # turn. That is one decision for the user, not five, so the existing
        # entry is refreshed and its id handed back.
        for existing in data["entries"]:
            if existing.get("action") == message:
                existing["expires"] = now + TTL_SECONDS
                if instruction:
                    existing["instruction"] = str(instruction).strip()
                _save(data)
                return existing
        taken = {entry.get("id") for entry in data["entries"]}
        token = uuid.uuid4().hex[:6]
        while token in taken:
            token = uuid.uuid4().hex[:6]
        entry = {
            "id": token,
            "action": message,
            "origin": str(origin or "voice"),
            "instruction": str(instruction or "").strip(),
            "created": now,
            "expires": now + TTL_SECONDS,
            "tool": str(tool or ""),
            "tier": str(tier or ""),
            # The handle a notification link carries. The id is short enough
            # to read out loud; this one is not, and without it a guessed id
            # is not an answer.
            "nonce": uuid.uuid4().hex,
        }
        data["entries"].append(entry)
        _save(data)
    return entry


def entries():
    """Every question still waiting, oldest first."""
    with _store():
        return _prune(_load())["entries"]


def load_error():
    """Why the store cannot be read, or '' when it is fine or absent.

    "Empty" and "unreadable" are different answers: the GUI and the doctor
    must not report "nothing waiting" for a corrupt file.
    """
    path = _path()
    set_aside = store_recovery.problem(path)
    if set_aside:
        return set_aside
    if not path.exists():
        return ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        return f"{path.name} could not be read: {error}"
    if not isinstance(data, dict):
        return f"{path.name} does not contain an approval store"
    return ""


def get(approval_id):
    wanted = str(approval_id or "").strip().lower()
    for entry in entries():
        if str(entry.get("id", "")).lower() == wanted:
            return entry
    return None


def _grant_key(message):
    return hashlib.sha256(str(message or "").encode("utf-8")).hexdigest()[:24]


def _link_answers_only_its_own_question(entry, via, nonce):
    """A notification link may answer the question it was made for, no other.

    A toast button carries the entry's nonce; anything arriving through a link
    (`via` of "toast") must present the matching one, so a page that fires
    `vave://` links at random ids - or a screenshot that leaked one - is not an
    approval channel. The owner at the terminal (`main.py --approve <id>`)
    runs as this machine and needs no nonce; an entry with no nonce at all is
    from before this rule and answers either way.
    """
    if str(via or "").strip().lower() not in ("toast", "uri"):
        return True
    wanted = str((entry or {}).get("nonce") or "")
    if not wanted:
        return True
    return hmac.compare_digest(wanted, str(nonce or ""))

def _audit_answer(entry, answer, via, refused=False):
    """Record who answered, and how. The question text stays out of it."""
    try:
        from assistant import audit
        audit.append({
            "event": ("approval.refused" if refused else "approval.answered"),
            "approval_id": str((entry or {}).get("id") or ""),
            "answer": str(answer or ""),
            "via": str(via or "").strip().lower() or "terminal",
            "tool": str((entry or {}).get("tool") or ""),
            "tier": str((entry or {}).get("tier") or ""),
            "origin": str((entry or {}).get("origin") or ""),
        })
    except Exception:
        logger.debug("Could not write the approval answer to the ledger",
                     exc_info=True)

def approve(approval_id, scope="once", via="", nonce=""):
    """Take one entry out of the queue and grant what the user chose.

    ``scope="once"`` is the default: one exact action, consumed by the next
    matching call. ``scope="tool"`` is the "stop asking for this tool" answer:
    every call of that tool is allowed for an hour, and it is still limited to
    one tool, still counted in the audit log, and still expires.
    """
    wanted = str(approval_id or "").strip().lower()
    with _store():
        data = _prune(_load())
        found = None
        keep = []
        for entry in data["entries"]:
            if found is None and str(entry.get("id", "")).lower() == wanted:
                found = entry
            else:
                keep.append(entry)
        if found is None:
            return None
        if not _link_answers_only_its_own_question(found, via, nonce):
            _audit_answer(found, "approve", via, refused=True)
            return None
        data["entries"] = keep
        duration = TOOL_GRANT_SECONDS if str(scope).lower() == "tool" else GRANT_SECONDS
        data["grants"][_grant_key(found.get("action"))] = {
            "until": time.time() + duration,
            "scope": "tool" if str(scope).lower() == "tool" else "once",
            "tool": str(found.get("tool") or ""),
            # The grant carries the identity it was approved for, so it can
            # only answer a call of that tool and tier. A question is one
            # exact action; a matching sentence must not widen it.
            "tier": str(found.get("tier") or ""),
            "origin": str(found.get("origin") or ""),
            "answered_via": str(via or "").strip().lower() or "terminal",
            "created": time.time(),
        }
        _save(data)
    _audit_answer(found, "approve", via)
    return found


def deny(approval_id, via="", nonce=""):
    """Drop one entry. Nothing is granted."""
    wanted = str(approval_id or "").strip().lower()
    with _store():
        data = _prune(_load())
        found = None
        keep = []
        for entry in data["entries"]:
            if found is None and str(entry.get("id", "")).lower() == wanted:
                found = entry
            else:
                keep.append(entry)
        if found is None:
            return None
        if not _link_answers_only_its_own_question(found, via, nonce):
            _audit_answer(found, "deny", via, refused=True)
            return None
        data["entries"] = keep
        _save(data)
    _audit_answer(found, "deny", via)
    return found


def _grant_matches(row, tool="", tier=""):
    """Whether a grant's recorded identity covers this call.

    Empty fields on either side mean "not recorded", which keeps grants written
    by an older version working. When both sides name a tool or tier, they must
    agree: a sentence that happens to match must not spend somebody else's
    approval.
    """
    granted_tool = str(row.get("tool") or "")
    granted_tier = str(row.get("tier") or "")
    if granted_tool and tool and granted_tool != str(tool):
        return False
    if granted_tier and tier and granted_tier != str(tier):
        return False
    return True


def consume_grant(message, tool="", tier=""):
    """True for an approved action. One-shot grants are used up; a tool-wide
    grant stays until it expires, which is what the user asked for."""
    key = _grant_key(message)
    with _store():
        data = _prune(_load())
        grant = data["grants"].get(key)
        if isinstance(grant, dict) and grant.get("scope") != "tool":
            if not _grant_matches(grant, tool, tier):
                return False
            del data["grants"][key]
            _save(data)
            return True
        if tool:
            for row in data["grants"].values():
                if (isinstance(row, dict) and row.get("scope") == "tool"
                        and row.get("tool") == str(tool)
                        and _grant_matches(row, tool, tier)):
                    return True
    return False


def _short(text, limit=110):
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def control_plane_waiting(plane=None):
    """Approvals the control plane holds, in the same shape as this store.

    There are two queues because they answer different questions: this file
    holds a tool call a headless run could not confirm, and the control plane
    holds a capability a task needs. One command should still show both, or a
    person sees "nothing waiting" while a task sits at `waiting_approval`.
    Read-only: answering a control-plane approval belongs to the plane (the
    dashboard or the phone), which also releases the capability.
    """
    try:
        if plane is None:
            # Never start a control plane just to list a queue: that opens a
            # database and seeds a device, which is a surprising side effect
            # of `--approvals`. Only an already-running plane is read.
            from assistant.control import service
            plane = getattr(service, "_control_plane", None)
            if plane is None:
                return []
        rows = plane.list_approvals(pending_only=True)
    except Exception as error:
        logger.debug("Could not read control-plane approvals: %s", error)
        return []

    waiting = []
    for row in rows or []:
        try:
            waiting.append({
                "id": str(getattr(row, "id", "") or ""),
                "action": str(getattr(row, "question", "")
                              or getattr(row, "action", "")),
                "task_id": str(getattr(row, "task_id", "") or ""),
                "created": float(getattr(row, "created_at", 0) or 0),
                "origin": "control",
            })
        except (TypeError, ValueError):
            continue
    return waiting


def format_pending(plane=None, include_control=True):
    """The list `--approvals` prints, with the command to answer it.

    Both queues are shown, because either one can be holding a task. Only the
    file-backed entries can be answered from the terminal; a control-plane
    entry says where to answer it instead of pretending `--approve` works.
    """
    live = entries()
    control = control_plane_waiting(plane) if include_control else []
    if not live and not control:
        return "No approvals are waiting."

    lines = ["Approvals waiting:"]
    for entry in live:
        lines.append(f"  {entry.get('id', '?')}  {_short(entry.get('action'))}")
    for entry in control:
        lines.append(f"  {entry.get('id', '?')}  [task] "
                     f"{_short(entry.get('action'))}")
    lines.append("")
    if live:
        lines.append("Approve with: python main.py --approve <id>")
        lines.append("Stop asking for that tool: python main.py --approve <id> --always")
        lines.append("Cancel with:  python main.py --deny <id>")
    if control:
        lines.append("Task approvals: answer in Settings -> Security, or on "
                     "the phone.")
    return "\n".join(lines)


def notify_pending():
    """Send the waiting list to Telegram. False when it is not configured."""
    live = entries()
    if not live:
        return False
    try:
        from assistant.system_tasks import send_telegram_update
        sent = send_telegram_update(format_pending())
    except Exception as error:
        logger.info("[VAVE] could not send approvals to Telegram: %s", error)
        return False
    return str(sent).startswith("Message sent")
