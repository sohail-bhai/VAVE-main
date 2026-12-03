"""A short brief of what VAVE did today, from the task journal.

"Give me the daily brief" used to reach the model, which then invented a day.
This reads the same journal the Activity page reads, counts only work recorded
since local midnight, and says plainly when the record is empty.
"""

from __future__ import annotations

import datetime
from typing import Any, Dict, List, Optional

MAX_HIGHLIGHTS = 4


def _start_of_day(now: Optional[datetime.datetime] = None) -> float:
    now = now or datetime.datetime.now()
    return datetime.datetime(now.year, now.month, now.day).timestamp()


def entries_today(now: Optional[datetime.datetime] = None,
                  scans: int = 300) -> List[Dict[str, Any]]:
    """Journal records since midnight, newest first. Never raises."""
    try:
        from assistant import task_journal
        entries = task_journal.recent_entries(max(10, int(scans)),
                                              max_lines=5000,
                                              include_backups=True)
    except Exception:
        return []
    cutoff = _start_of_day(now)
    result = []
    for entry in entries:
        try:
            ts = float(entry.get("ts") or 0)
        except (TypeError, ValueError):
            continue
        if ts >= cutoff:
            result.append(entry)
    return result


def summarize(entries: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Counts and highlights from a list of journal records."""
    completed = [e for e in entries if str(e.get("outcome")) == "completed"]
    failed = [e for e in entries if str(e.get("outcome")) != "completed"]
    return {
        "total": len(entries),
        "completed": len(completed),
        "failed": len(failed),
        "highlights": [str(e.get("request") or "")[:80]
                       for e in completed[:MAX_HIGHLIGHTS] if e.get("request")],
        "failures": [str(e.get("request") or "")[:80]
                     for e in failed[:MAX_HIGHLIGHTS] if e.get("request")],
    }


def build_brief(now: Optional[datetime.datetime] = None) -> str:
    """A spoken-style brief. Says nothing happened when nothing did."""
    stats = summarize(entries_today(now))
    if not stats["total"]:
        return ("Nothing is recorded for today yet. Ask me to do something and "
                "the daily brief will have real work to report.")

    lines = [
        f"Today I recorded {stats['total']} request"
        f"{'s' if stats['total'] != 1 else ''}: "
        f"{stats['completed']} finished and {stats['failed']} did not."
    ]
    if stats["highlights"]:
        lines.append("Finished: " + "; ".join(stats["highlights"]) + ".")
    if stats["failures"]:
        lines.append("Needs another look: " + "; ".join(stats["failures"]) + ".")
    return "\n".join(lines)


def summarize_digest(
    now: Optional[datetime.datetime] = None,
    consume_notices: bool = False,
) -> Dict[str, Any]:
    """Structured daily digest combining journal work, held notices, and receipts."""
    stats = summarize(entries_today(now))
    try:
        from assistant import notify_policy
        notices = (
            notify_policy.digest_take() if consume_notices else notify_policy.digest_peek()
        )
    except Exception:
        notices = []
    try:
        from assistant import receipts
        undo_count = len(receipts.recent())
    except Exception:
        undo_count = 0
    try:
        from assistant import focus_mode
        focus = focus_mode.focus_status()
    except Exception:
        focus = {"active": False, "remaining_seconds": 0, "until": 0.0, "reason": ""}

    stats["deferred_notices"] = [str(n.get("text") or "")[:120] for n in notices if n.get("text")]
    stats["deferred_count"] = len(notices)
    stats["undo_available"] = undo_count
    stats["focus"] = focus
    return stats


def build_digest(
    now: Optional[datetime.datetime] = None,
    consume_notices: bool = False,
) -> str:
    """Enriched daily digest for voice/UI summary (R2.5)."""
    info = summarize_digest(now=now, consume_notices=consume_notices)
    base = build_brief(now=now)
    extras: List[str] = []
    if info["deferred_count"]:
        preview = "; ".join(info["deferred_notices"][:3])
        extras.append(f"Held notices ({info['deferred_count']}): {preview}.")
    if info["undo_available"]:
        n = info["undo_available"]
        extras.append(f"Undo history: {n} reversible change{'s' if n != 1 else ''} ready.")
    if info["focus"].get("active"):
        mins = max(1, info["focus"]["remaining_seconds"] // 60)
        extras.append(f"Focus mode active ({mins} min remaining).")
    if not extras:
        return base
    return base + "\n" + "\n".join(extras)
