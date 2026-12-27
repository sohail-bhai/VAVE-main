"""Which tools the model reaches for, and which it never does.

The tool surface is 142 entries in the schema and 144 capability mappings
(see `assistant/capability_sheet.py` for the generated live sheet). Every one
of them costs prompt budget on every request and one more thing the model can
pick wrongly, so "which of these has ever been used" is the question that
decides what to merge or retire. The audit ledger already answers it: every
call writes a `tool_call_attempt` line with the tool name.

    python scripts/tool_usage_report.py                 # last 30 days
    python scripts/tool_usage_report.py --days 7
    python scripts/tool_usage_report.py --json
    python scripts/tool_usage_report.py --ledger path/to/audit.jsonl

Read-only. The ledger is the redacted audit trail (`assistant/audit.py`); a
rotated `.1`..`.20` beside it is read too, so a report does not stop at the
newest 5 MB.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DEFAULT_DAYS = 30


def _schema_tools():
    from assistant.tool_schemas import LLM_TOOLS

    names = []
    for entry in LLM_TOOLS:
        function = entry.get("function") if isinstance(entry, dict) else None
        if isinstance(function, dict) and function.get("name"):
            names.append(function["name"])
    return names


def ledger_paths(explicit=None):
    """The ledger plus its rotations, oldest first."""
    if explicit:
        path = Path(explicit)
        base = [path]
    else:
        from assistant import paths
        path = paths.data_dir() / "audit.jsonl"
        if not path.exists() and paths.log_root().joinpath("audit.jsonl").exists():
            path = paths.log_root() / "audit.jsonl"
        base = [path]
    rotated = []
    for candidate in base:
        for index in range(20, 0, -1):
            sibling = candidate.with_name(f"{candidate.name}.{index}")
            if sibling.exists():
                rotated.append(sibling)
    return [path for path in rotated + base if path.exists()]


def read_attempts(paths, since=0.0):
    """One list of tool names, in the order the ledger recorded them."""
    attempts = []
    for path in paths:
        try:
            handle = open(path, "r", encoding="utf-8", errors="replace")
        except OSError:
            continue
        with handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(record, dict):
                    continue
                if record.get("event") != "tool_call_attempt":
                    continue
                try:
                    stamp = float(record.get("ts") or 0)
                except (TypeError, ValueError):
                    stamp = 0.0
                if since and stamp and stamp < since:
                    continue
                tool = str(record.get("tool") or "").strip()
                if tool:
                    attempts.append(tool)
    return attempts


def summarize(attempts, tools):
    """Counts, the schema tools nobody called, and names that are not in it.

    An off-schema name is worth seeing: it means the ledger recorded a tool the
    current schema no longer offers (a rename, a retired entry, a call from an
    older build), and a report that silently dropped it would hide the rename.
    """
    counts = Counter(attempts)
    offered = list(tools)
    offered_set = set(offered)
    unused = sorted(name for name in offered_set if name not in counts)
    off_schema = sorted(name for name in counts if name not in offered_set)
    by_capability = Counter()
    try:
        from assistant.control import capabilities
        for name in offered_set:
            by_capability[capabilities.capability_for_tool(name)
                          or "unmapped"] += counts.get(name, 0)
    except Exception:
        pass
    return {
        "calls": sum(counts.values()),
        "distinct": len(counts),
        "offered": len(offered_set),
        "counts": dict(counts.most_common()),
        "unused": unused,
        "off_schema": off_schema,
        "by_capability": dict(by_capability.most_common()),
    }


def build_report(days=DEFAULT_DAYS, explicit_ledger=None, tools=None, now=None):
    since = (now or time.time()) - max(1, int(days)) * 86400 if days else 0.0
    attempts = read_attempts(ledger_paths(explicit_ledger), since=since)
    return summarize(attempts, tools if tools is not None else _schema_tools())


def _print(report, days):
    print(f"Tool use, last {days} day(s): {report['calls']} call(s) across "
          f"{report['distinct']} tool(s), out of {report['offered']} offered.")
    if not report["calls"]:
        print("No calls recorded yet (the ledger fills as VAVE works).")
        return
    print("\nMost used:")
    for name, count in list(report["counts"].items())[:10]:
        print(f"  {count:5d}  {name}")
    if report["off_schema"]:
        print("\nCalled but no longer in the schema (rename or retirement):")
        for name in report["off_schema"][:15]:
            print(f"  {name}")
    print(f"\nNever called ({len(report['unused'])} of {report['offered']}):")
    for name in report["unused"]:
        print(f"  {name}")
    if report["by_capability"]:
        idle = [name for name, count in report["by_capability"].items()
                if not count and name != "unmapped"]
        if idle:
            print("\nCapabilities with no calls behind them:")
            for name in idle:
                print(f"  {name}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--days", type=int, default=DEFAULT_DAYS,
                        help=f"window in days, 0 for all of it (default {DEFAULT_DAYS})")
    parser.add_argument("--ledger", help="a specific audit.jsonl")
    parser.add_argument("--json", action="store_true",
                        help="print the report as JSON")
    args = parser.parse_args(argv)

    report = build_report(days=args.days, explicit_ledger=args.ledger)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        _print(report, args.days)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
