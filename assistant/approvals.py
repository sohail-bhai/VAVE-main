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
import time
import uuid
from pathlib import Path

from assistant import store_recovery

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


def _path() -> Path:
    override = os.environ.get("TEJAS_DATA_DIR")
    base = Path(override) if override else Path(__file__).resolve().parent.parent / "data"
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
        logger.info("[TEJAS] could not save pending approvals: %s", error)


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
    with _lock:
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
        }
        data["entries"].append(entry)
        _save(data)
    return entry


def entries():
    """Every question still waiting, oldest first."""
    with _lock:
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


def approve(approval_id, scope="once"):
    """Take one entry out of the queue and grant what the user chose.

    ``scope="once"`` is the default: one exact action, consumed by the next
    matching call. ``scope="tool"`` is the "stop asking for this tool" answer:
    every call of that tool is allowed for an hour, and it is still limited to
    one tool, still counted in the audit log, and still expires.
    """
    wanted = str(approval_id or "").strip().lower()
    with _lock:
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
        data["entries"] = keep
        duration = TOOL_GRANT_SECONDS if str(scope).lower() == "tool" else GRANT_SECONDS
        data["grants"][_grant_key(found.get("action"))] = {
            "until": time.time() + duration,
            "scope": "tool" if str(scope).lower() == "tool" else "once",
            "tool": str(found.get("tool") or ""),
        }
        _save(data)
    return found


def deny(approval_id):
    """Drop one entry. Nothing is granted."""
    wanted = str(approval_id or "").strip().lower()
    with _lock:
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
        data["entries"] = keep
        _save(data)
    return found


def consume_grant(message, tool=""):
    """True for an approved action. One-shot grants are used up; a tool-wide
    grant stays until it expires, which is what the user asked for."""
    key = _grant_key(message)
    with _lock:
        data = _prune(_load())
        grant = data["grants"].get(key)
        if isinstance(grant, dict) and grant.get("scope") != "tool":
            del data["grants"][key]
            _save(data)
            return True
        if tool:
            for row in data["grants"].values():
                if (isinstance(row, dict) and row.get("scope") == "tool"
                        and row.get("tool") == str(tool)):
                    return True
    return False


def _short(text, limit=110):
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def format_pending():
    """The list `--approvals` prints, with the command to answer it."""
    live = entries()
    if not live:
        return "No approvals are waiting."
    lines = ["Approvals waiting:"]
    for entry in live:
        lines.append(f"  {entry.get('id', '?')}  {_short(entry.get('action'))}")
    lines.append("")
    lines.append("Approve with: python main.py --approve <id>")
    lines.append("Stop asking for that tool: python main.py --approve <id> --always")
    lines.append("Cancel with:  python main.py --deny <id>")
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
        logger.info("[TEJAS] could not send approvals to Telegram: %s", error)
        return False
    return str(sent).startswith("Message sent")
