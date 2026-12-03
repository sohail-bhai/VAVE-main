"""How often the wake word fires, and how often nothing follows.

`assistant/wakeword.py` records every detection and what came of it in
`<data>/wakeword.jsonl`. A detection followed by a command is a real one; a
detection followed by silence is the shape of a false accept. The rate is what
decides whether `wakeword_threshold` should move - 0.6 is a guess until there
is a number behind it.

    python scripts/wakeword_report.py
    python scripts/wakeword_report.py --json
    python scripts/wakeword_report.py --days 7
    python scripts/wakeword_report.py --window 30

Read-only, and separate from the app on purpose: importing the wake-word
module loads PyAudio and openwakeword, which a report must not need.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Kept in step with assistant/wakeword.py without importing it.
DEFAULT_WINDOW = 20.0


def _log_path():
    from assistant import paths
    return paths.data_dir() / "wakeword.jsonl"


def read_events(path):
    events = []
    try:
        handle = open(path, "r", encoding="utf-8", errors="replace")
    except OSError:
        return events
    with handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if isinstance(record, dict) and record.get("event") in ("detected", "outcome"):
                events.append(record)
    return events


def summarize(events, window=DEFAULT_WINDOW, days=0, now=None):
    """The same arithmetic as the module, usable without its imports."""
    current = now or time.time()
    if days:
        events = [record for record in events
                  if float(record.get("ts") or 0) >= current - days * 86400]
    ordered = sorted(events, key=lambda record: float(record.get("ts") or 0))
    detections = [r for r in ordered if r.get("event") == "detected"]
    outcomes = [r for r in ordered if r.get("event") == "outcome"]
    used = set()
    accepted = rejected = pending = 0
    for detection in detections:
        started = float(detection.get("ts") or 0)
        match = None
        for index, outcome in enumerate(outcomes):
            if index in used:
                continue
            when = float(outcome.get("ts") or 0)
            if started <= when <= started + float(window):
                match = index
                break
        if match is None:
            pending += 1
            continue
        used.add(match)
        if outcomes[match].get("heard"):
            accepted += 1
        else:
            rejected += 1
    span = (float(detections[-1].get("ts") or 0) - float(detections[0].get("ts") or 0)
            if detections else 0.0)
    resolved = accepted + rejected
    scores = [float(r.get("score") or 0) for r in detections]
    return {
        "detections": len(detections),
        "commands": accepted,
        "false_accepts": rejected,
        "unresolved": pending,
        "false_accept_rate": round(rejected / resolved, 3) if resolved else 0.0,
        "hours": round(span / 3600.0, 2),
        "per_hour": round(len(detections) / (span / 3600.0), 2) if span else 0.0,
        "mean_score": round(sum(scores) / len(scores), 3) if scores else 0.0,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--days", type=int, default=0,
                        help="window in days, 0 for everything")
    parser.add_argument("--window", type=float, default=DEFAULT_WINDOW,
                        help=f"seconds after a detection that a command still "
                             f"counts (default {DEFAULT_WINDOW:.0f})")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    report = summarize(read_events(_log_path()), window=args.window,
                       days=args.days)
    if args.json:
        print(json.dumps(report, indent=2))
        return 0
    if not report["detections"]:
        print("No wake-word detections recorded yet.")
        return 0
    print(f"{report['detections']} detection(s) over {report['hours']} h "
          f"({report['per_hour']}/h), mean score {report['mean_score']}.")
    print(f"  real: {report['commands']}")
    print(f"  nothing followed: {report['false_accepts']}")
    print(f"  still waiting: {report['unresolved']}")
    print(f"  false-accept rate: {report['false_accept_rate']:.0%}")
    if report["false_accept_rate"] > 0.2 and report["commands"]:
        print("  Consider raising wakeword_threshold in config.json.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
