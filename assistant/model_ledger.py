"""One line per model call: which model ran, why, how long, and the outcome.

`model_stats` answers "how fast is this model". It cannot answer the two
questions that decide whether routing is working: why this model was chosen
(routed by complexity, named by the user, or a fallback), and how often that
path ends in a fallback at all. Escalation, `_unfit`, `too_slow` and the cloud
chain all act on numbers nobody could inspect afterwards.

The ledger is an append-only JSONL file, rotated once it grows, read back as a
small 24-hour summary by the doctor and the dashboard. Recording never raises:
a telemetry problem must not fail a tool call.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

_lock = threading.Lock()
MAX_BYTES = 2_000_000
_SUFFIX = ".1"
_SOURCES = ("local", "cloud")


def _path() -> Path:
    from assistant.memory import get_data_dir

    return get_data_dir() / "model_ledger.jsonl"


def _rotate(path: Path) -> None:
    try:
        if path.exists() and path.stat().st_size > MAX_BYTES:
            os.replace(path, path.with_name(path.name + _SUFFIX))
    except OSError:
        pass  # losing history beats failing the call


def record(model: str, reason: str, seconds: float, ok: bool,
           source: str = "local") -> None:
    """Append one call. `reason` is why this model was asked, in plain words."""
    entry = {
        "when": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "at": round(time.time(), 3),
        "model": str(model or "?"),
        "reason": str(reason or "routed"),
        "source": source if source in _SOURCES else "local",
        "seconds": round(float(seconds or 0.0), 3),
        "ok": bool(ok),
    }
    path = _path()
    with _lock:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            _rotate(path)
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry) + "\n")
        except OSError:
            return


def _entries() -> list:
    path = _path()
    rows = []
    for candidate in (path.with_name(path.name + _SUFFIX), path):
        try:
            text = candidate.read_text(encoding="utf-8")
        except OSError:
            continue
        for line in text.splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and row.get("model"):
                rows.append(row)
    return rows


def recent(hours: float = 24.0) -> list:
    cutoff = time.time() - hours * 3600
    return [row for row in _entries()
            if float(row.get("at", 0) or 0) >= cutoff]


def summary(hours: float = 24.0) -> dict:
    """Counts the routing decisions can be judged against.

    `fallback_share` is the number that matters: a routed model that keeps
    being replaced means the routing table, the hardware or the model list is
    off, and no single call shows it.
    """
    rows = recent(hours)
    if not rows:
        return {"calls": 0, "failures": 0, "fallbacks": 0,
                "fallback_share": 0.0, "by_model": {}, "by_reason": {},
                "cloud": 0, "slowest": 0.0}
    failures = [row for row in rows if not row.get("ok")]
    fallbacks = [row for row in rows
                 if str(row.get("reason", "")).startswith("fallback")
                 or row.get("reason") == "escalation"]
    by_model = {}
    by_reason = {}
    for row in rows:
        by_model[row["model"]] = by_model.get(row["model"], 0) + 1
        key = str(row.get("reason", "routed"))
        by_reason[key] = by_reason.get(key, 0) + 1
    return {
        "calls": len(rows),
        "failures": len(failures),
        "fallbacks": len(fallbacks),
        "fallback_share": round(len(fallbacks) / len(rows), 3),
        "by_model": dict(sorted(by_model.items())),
        "by_reason": dict(sorted(by_reason.items())),
        "cloud": len([row for row in rows if row.get("source") == "cloud"]),
        "slowest": max(float(row.get("seconds", 0) or 0) for row in rows),
    }


def format_line(summary_data) -> str:
    """One honest sentence for the doctor and the dashboard."""
    if not summary_data.get("calls"):
        return "no model calls recorded yet"
    return (f"{summary_data['calls']} call(s) in 24h, "
            f"{summary_data['fallbacks']} fallback(s), "
            f"{summary_data['failures']} failure(s), slowest "
            f"{summary_data['slowest']:.1f}s")
