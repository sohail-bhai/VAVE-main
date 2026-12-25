"""One timeline for everything VAVE did, from real records only.

Two sources feed it: the task journal (what ALINA was asked to do and how it
ended) and the tasks the control plane is actually working on. Both are
normalised here so the Activity page has a single ordering and a single shape
instead of each page inventing its own list.

Items are plain dictionaries::

    {"ts": 1699999999.0, "time": "14:03", "title": "...", "detail": "...",
     "category": "Journal" | "Web", "tone": "success" | "danger" | "info"}

`tone` is a word rather than a colour so this module stays headless.
"""

from __future__ import annotations

import datetime
from typing import Any, Dict, List, Optional

PAGE_SIZE = 40


def _clock(ts: Any) -> str:
    try:
        value = float(ts)
    except (TypeError, ValueError):
        return "--:--"
    # Timestamp 0 is "no time recorded", not midnight in 1970.
    if value <= 0:
        return "--:--"
    try:
        return datetime.datetime.fromtimestamp(value).strftime("%H:%M")
    except (OSError, OverflowError, ValueError):
        return "--:--"


def journal_items(limit: int = 50) -> List[Dict[str, Any]]:
    """Journal records as timeline items, newest first. Never raises."""
    try:
        from assistant import task_journal
        entries = task_journal.recent_entries(
            max(1, int(limit)), include_backups=True)
    except Exception:
        return []

    try:
        from assistant.explain import outcome_text
    except Exception:  # pragma: no cover - only if the ledger module is broken
        def outcome_text(value):
            return str(value or "completed").replace("_", " ")

    items: List[Dict[str, Any]] = []
    for entry in entries:
        outcome = str(entry.get("outcome") or "completed")
        # Internal codes like out_of_steps never reach the screen.
        bits = [outcome_text(outcome)]
        tools = entry.get("tools_run") or []
        if tools:
            shown = ", ".join(str(tool) for tool in tools[:4])
            extra = f" +{len(tools) - 4} more" if len(tools) > 4 else ""
            bits.append(f"{len(tools)} tool{'s' if len(tools) != 1 else ''}: "
                        f"{shown}{extra}")
        steps = entry.get("step_count") or 0
        if steps:
            bits.append(f"{steps} steps")
        reason = str(entry.get("reason") or "")
        if reason:
            bits.append(reason)
        elif outcome != "completed":
            # Every red card must name what broke. When the journal holds no
            # reason, the last tool that ran is what broke; a card that says
            # only "failed" sends the user to guess.
            if tools:
                bits.append(f"stopped at {str(tools[-1])}")
            else:
                bits.append("stopped before any tool ran")

        reply = str(entry.get("reply") or "")
        if reply:
            bits.append(f"Replied: {reply[:120]}")

        ts = float(entry.get("ts") or 0)
        items.append({
            "ts": ts,
            "time": _clock(ts),
            "title": str(entry.get("request") or "Untitled")[:80],
            "detail": " · ".join(bits),
            "category": "Journal",
            "tone": "success" if outcome == "completed" else "danger",
            "outcome": outcome,
            "reason": reason,
            "reply": reply,
            "tools": [str(tool) for tool in tools],
        })
    return items


def chain_items(limit: int = 50) -> List[Dict[str, Any]]:
    """Desktop chains as timeline cards, one card per chain.

    Each step keeps its verified/attempted/blocked status, the reason it
    earned that status, and how long it took, so a card shows where the chain
    stopped instead of only that it did. Anything not verified is labelled
    "unverified" on the card, because that is the question a reader is
    asking: did this part actually happen?
    """
    try:
        from assistant import task_journal
        records = task_journal.recent_chain_steps(max(4, int(limit) * 4))
    except Exception:
        return []

    # Group by chain id, keeping each chain's steps in the order they ran.
    groups: List[List[Dict[str, Any]]] = []
    by_id: Dict[str, List[Dict[str, Any]]] = {}
    for record in records:
        chain = str(record.get("chain") or "")
        if chain not in by_id:
            by_id[chain] = []
            groups.append(by_id[chain])
        by_id[chain].append(record)

    items: List[Dict[str, Any]] = []
    for group in groups[:max(1, int(limit))]:
        ordered = list(reversed(group))
        lines = []
        for step in ordered:
            name = str(step.get("name") or "step")
            status = str(step.get("status") or "")
            elapsed = float(step.get("elapsed") or 0.0)
            if status in {"verified", "completed"}:
                lines.append(f"{name} \u2014 {status} ({elapsed:g}s)")
            elif status == "paused":
                reason = str(step.get("reason") or "")
                lines.append(f"{name} \u2014 paused ({elapsed:g}s)" + (f": {reason}" if reason else ""))
            elif status == "cancelled":
                reason = str(step.get("reason") or "")
                lines.append(f"{name} \u2014 cancelled ({elapsed:g}s)" + (f": {reason}" if reason else ""))
            else:
                reason = str(step.get("reason") or "")
                tail = f": {reason}" if reason else ""
                lines.append(
                    f"{name} \u2014 {status or 'stopped'}, unverified ({elapsed:g}s){tail}")
        terminal = ordered[-1].get("status")
        paused = terminal == "paused"
        cancelled = terminal == "cancelled"
        verified = terminal == "completed" or all(
            str(step.get("status")) == "verified" for step in ordered)
        ts = float(ordered[-1].get("ts") or 0)
        items.append({
            "ts": ts,
            "time": _clock(ts),
            "title": f"Desktop chain \u00b7 {len(ordered)} step"
                     f"{'s' if len(ordered) != 1 else ''}",
            "detail": "\n".join(lines),
            "category": "Journal",
            "tone": ("success" if verified else
                     "warning" if paused or cancelled else "danger"),
            "outcome": ("completed" if verified else
                        "paused" if paused else
                        "cancelled" if cancelled else "stopped"),
            "reason": next(
                (str(step.get("reason") or "") for step in reversed(ordered)
                 if not verified and str(step.get("status")) != "verified" and step.get("reason")), ""),
            "steps": [dict(step) for step in ordered],
        })
    return items


def paused_items() -> List[Dict[str, Any]]:
    """Paused desktop tasks, with what each one needs and what to do next.

    This is live state, not history: it is listed whether or not the journal
    has caught up, and an expired task stays listed so the user sees that it
    lapsed instead of finding it silently gone.
    """
    try:
        from assistant import netflix_task
        tasks = netflix_task.paused_tasks()
    except Exception:
        return []

    items: List[Dict[str, Any]] = []
    for task in tasks:
        profile = str(task.get("profile") or "Netflix")
        step = str(task.get("step") or "the next step")
        needs = str(task.get("needs") or "the Netflix window in front")
        expired = bool(task.get("expired"))
        ts = float(task.get("paused_at") or 0)
        if expired:
            detail = (f"Expired while paused at {step}; nothing is waiting to run. "
                      f"Ask me to open the '{profile}' profile again, or cancel it.")
            tone, outcome = "danger", "expired"
        else:
            minutes = int(task.get("expires_in_minutes") or 1)
            detail = (f"Paused at {step} and needs {needs}. Resume with "
                      f"'continue Netflix for {profile}' within {minutes} min, "
                      f"or cancel it.")
            tone, outcome = "warning", "paused"
        items.append({
            "ts": ts,
            "time": _clock(ts),
            "title": f"Paused Netflix task \u00b7 {profile}",
            "detail": detail,
            "category": "Paused",
            "tone": tone,
            "outcome": outcome,
            "profile": profile,
            "needs": needs,
            "step": step,
            "expired": expired,
        })
    return items


def conversation_items(limit: int = 50) -> List[Dict[str, Any]]:
    """The last exchanges as request and reply, newest first. Read-only.

    Replies and requests are redacted when the journal writes them, so this
    only reads what is already stored.
    """
    rows: List[Dict[str, Any]] = []
    for item in journal_items(limit):
        reply = item.get("reply") or ""
        tools = item.get("tools") or []
        bits = [f"ALINA: {reply}" if reply else "No reply recorded"]
        if tools:
            extra = f" +{len(tools) - 4} more" if len(tools) > 4 else ""
            bits.append("used " + ", ".join(tools[:4]) + extra)
        bits.append(str(item.get("outcome") or "completed").replace("_", " "))
        if item.get("reason"):
            bits.append(str(item["reason"]))
        rows.append({**item, "category": "Conversation", "detail": " · ".join(bits)})
    return rows


def web_items(tasks: Optional[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """Control-plane tasks in the same shape as journal items."""
    items: List[Dict[str, Any]] = []
    for task in tasks or []:
        if not isinstance(task, dict):
            continue
        status = str(task.get("status") or "")
        lowered = status.lower()
        done = lowered in ("completed", "done")
        failed = lowered in ("failed", "cancelled", "stopped")
        ts = float(task.get("ts") or 0)
        items.append({
            "ts": ts,
            "time": task.get("time") or _clock(ts),
            "title": str(task.get("query") or task.get("goal") or "Web task")[:80],
            "detail": f"Web task · {status}" if status else "Web task",
            "category": "Web",
            "tone": "success" if done else ("danger" if failed else "info"),
            "outcome": lowered,
        })
    return items


def collect(web_tasks: Optional[List[Dict[str, Any]]] = None,
            journal_limit: int = 50,
            limit: Optional[int] = None) -> List[Dict[str, Any]]:
    """All sources in one list, newest first by recorded timestamp."""
    items = (journal_items(journal_limit) + chain_items(journal_limit)
             + paused_items() + web_items(web_tasks))
    items.sort(key=lambda item: item.get("ts") or 0, reverse=True)
    if limit is not None:
        return items[:max(0, int(limit))]
    return items


def visible(items: List[Dict[str, Any]], shown: int) -> List[Dict[str, Any]]:
    """The page of items to draw for a 'show more' counter."""
    return items[:max(0, int(shown))]
