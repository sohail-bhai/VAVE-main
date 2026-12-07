"""Task journal recording every high-level user request and step outcome.

Reuses assistant.audit infrastructure for append-only storage, log rotation,
thread-safety, and recursive secret redaction.
"""

import datetime
import json
from pathlib import Path
from typing import List, Dict, Any, Optional

from assistant import audit
import logging

logger = logging.getLogger(__name__)

def record_task_attempt(
    request: str,
    origin: str = "voice",
    model: str = "",
    tools_run: Optional[List[str]] = None,
    step_count: int = 0,
    outcome: str = "completed",
    reason: str = "",
    task_id: str = "",
    reply: str = "",
) -> str:
    """Records one user request outcome to the audit ledger."""
    clean_tools = [str(t) for t in (tools_run or [])]
    # Filter out arguments, preserving clean tool names only
    tool_names = [t.split("(")[0].strip() if "(" in t else t for t in clean_tools]

    entry = {
        "event": "task_journal",
        "task_id": task_id,
        "request": audit.redact(request, max_len=300),
        "origin": origin,
        "model": model,
        "tools_run": tool_names,
        "step_count": step_count,
        "outcome": outcome,  # completed, out_of_steps, error, cancelled, stopped_short
        "reason": audit.redact(reason, max_len=200) if reason else "",
        # What VAVE actually said back, so the transcript answers "what did
        # it tell me" and not only "what did it run". Redacted like the
        # request: a tool result quoted in a reply can hold a secret.
        "reply": audit.redact(str(reply or ""), max_len=400),
    }
    return audit.append(entry)


def record_chain_step(chain: str, name: str, status: str, reason: str = "",
                      elapsed: float = 0.0) -> str:
    """Records one step of a desktop chain as the chain runs.

    The journal is where a person reads to see what a chain actually did, so
    each step keeps its verified/attempted/blocked status, the reason it
    earned that status, and how long it took. The chain id groups one run's
    steps; the steps are written as they happen because a chain that stops
    never reaches a summary.
    """
    entry = {
        "event": "chain_step",
        "chain": str(chain or ""),
        "name": audit.redact(str(name or ""), max_len=120),
        "status": str(status or ""),
        "reason": audit.redact(str(reason or ""), max_len=200) if reason else "",
        "elapsed": round(float(elapsed or 0.0), 2),
    }
    return audit.append(entry)


def recent_chain_steps(limit: int = 100, max_lines: int = 800) -> List[Dict[str, Any]]:
    """Newest chain steps, newest first.

    Same tail-reading rules as ``recent_entries``, with backups included so
    the Activity page can still show a chain that ran before a rotation.
    """
    entries: List[Dict[str, Any]] = []
    path = audit._audit_path
    if not path or not Path(path).exists():
        return entries

    wanted = max(1, int(limit))
    for ledger in _ledger_files(Path(path), include_backups=True):
        try:
            with open(ledger, "r", encoding="utf-8") as f:
                tail = f.readlines()[-max(1, int(max_lines)):]
        except Exception:
            continue

        for line in reversed(tail):
            line = line.strip()
            if not line or '"chain_step"' not in line:
                continue
            try:
                record = json.loads(line)
            except Exception:
                continue
            if record.get("event") != "chain_step":
                continue
            entries.append({
                "ts": record.get("ts", 0),
                "chain": record.get("chain", ""),
                "name": record.get("name", ""),
                "status": record.get("status", ""),
                "reason": record.get("reason", ""),
                "elapsed": float(record.get("elapsed") or 0.0),
            })
            if len(entries) >= wanted:
                return entries
    return entries


def get_weekly_failure_summary(days: int = 7) -> Dict[str, Any]:
    """Parses task_journal records from the audit ledger and aggregates failures."""
    path = audit._audit_path
    if not path or not Path(path).exists():
        return {"total_tasks": 0, "failures_by_outcome": {}, "failures_by_tool": {}}

    cutoff = datetime.datetime.now().timestamp() - (days * 86400)
    total_tasks = 0
    failures_by_outcome: Dict[str, int] = {}
    failures_by_tool: Dict[str, int] = {}

    # Read active audit log and backups
    log_files = [Path(path)]
    for i in range(1, audit._backup_count + 1):
        bfn = Path(path).with_name(f"{Path(path).name}.{i}")
        if bfn.exists():
            log_files.append(bfn)

    for lf in log_files:
        try:
            with open(lf, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line or '"task_journal"' not in line:
                        continue
                    try:
                        record = json.loads(line)
                    except Exception:
                        continue

                    if record.get("event") != "task_journal":
                        continue

                    ts = record.get("ts", 0)
                    if ts < cutoff:
                        continue

                    total_tasks += 1
                    outcome = record.get("outcome", "completed")
                    if outcome != "completed":
                        failures_by_outcome[outcome] = failures_by_outcome.get(outcome, 0) + 1
                        tools = record.get("tools_run") or []
                        failing_tool = tools[-1] if tools else "none"
                        failures_by_tool[failing_tool] = failures_by_tool.get(failing_tool, 0) + 1
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)

    return {
        "total_tasks": total_tasks,
        "failures_by_outcome": failures_by_outcome,
        "failures_by_tool": failures_by_tool,
    }


def _ledger_files(path: Path, include_backups: bool) -> List[Path]:
    """The live ledger first, then rotated backups newest to oldest."""
    files = [path]
    if include_backups:
        for index in range(1, max(1, int(audit._backup_count)) + 1):
            backup = path.with_name(f"{path.name}.{index}")
            if backup.exists():
                files.append(backup)
    return files


def recent_entries(limit: int = 50, max_lines: int = 500,
                   include_backups: bool = False) -> List[Dict[str, Any]]:
    """Newest task_journal records, newest first.

    Only the tail of each file is parsed, so this stays fast enough for a GUI
    refresh. ``include_backups`` also reads rotated ledger files, which is what
    lets Activity and the failure explanation find a task that happened before
    the last rotation; stuck-task detection deliberately stays on the live
    file, where a current task lives.

    ``max_lines`` bounds how far back each file is read; the daily brief asks
    for a larger window so a busy morning does not silently fall off the end.
    """
    entries: List[Dict[str, Any]] = []
    path = audit._audit_path
    if not path or not Path(path).exists():
        return entries

    wanted = max(1, int(limit))
    for ledger in _ledger_files(Path(path), include_backups):
        try:
            with open(ledger, "r", encoding="utf-8") as f:
                tail = f.readlines()[-max(1, int(max_lines)):]
        except Exception:
            continue

        for line in reversed(tail):
            line = line.strip()
            if not line or '"task_journal"' not in line:
                continue
            try:
                record = json.loads(line)
            except Exception:
                continue
            if record.get("event") != "task_journal":
                continue
            entries.append({
                "ts": record.get("ts", 0),
                "request": record.get("request", ""),
                "origin": record.get("origin", ""),
                "tools_run": record.get("tools_run") or [],
                "reply": record.get("reply", ""),
                "step_count": record.get("step_count", 0),
                "outcome": record.get("outcome", "completed"),
                "reason": record.get("reason", ""),
            })
            if len(entries) >= wanted:
                return entries
    return entries
