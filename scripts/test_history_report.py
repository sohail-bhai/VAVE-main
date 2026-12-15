"""One view of every test run on this machine, across git checkouts.

``data/test_history.json`` lives in the data folder of the checkout that ran
the suite, so the doctor in one copy sees only its own runs. A test that fails
in this checkout and passes in the next one is exactly the flake worth
finding, and until now that pair was invisible: each half sat in a different
folder.

This reads every worktree's history and prints them together. Read-only.

    python scripts/test_history_report.py            # runs, newest last
    python scripts/test_history_report.py --flaky    # tests that pass sometimes
    python scripts/test_history_report.py --limit 20 # newest N runs only

A checkout that sets ``vave_data_dir`` keeps its history there; this looks in
``data/`` of each worktree only, and says so instead of guessing.
"""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def worktree_paths(root=None) -> list:
    """Every checkout of this repository, this one first.

    ``git worktree list --porcelain`` is the only reliable answer: a plain
    folder walk would miss worktrees parked outside the repository.
    """
    root = Path(root) if root else ROOT
    try:
        output = subprocess.run(
            ["git", "-C", str(root), "worktree", "list", "--porcelain"],
            capture_output=True, text=True, timeout=20, check=False,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return [root]
    paths = []
    for line in output.splitlines():
        if line.startswith("worktree "):
            candidate = Path(line[len("worktree "):].strip())
            if candidate not in paths:
                paths.append(candidate)
    if root not in paths:
        paths.insert(0, root)
    return paths or [root]


def history_file(worktree) -> Path:
    return Path(worktree) / "data" / "test_history.json"


def load_runs(path) -> list:
    """The stored runs, or nothing when the file is missing or unreadable."""
    try:
        document = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    runs = document.get("runs") if isinstance(document, dict) else document
    if not isinstance(runs, list):
        return []
    return [run for run in runs if isinstance(run, dict)]


def collect(histories) -> list:
    """Merge ``[(where, runs)]`` into one list, oldest first.

    Two checkouts share a machine clock, so the stored time is enough to order
    them. A run with no time sorts first rather than being dropped: a crashed
    record is still evidence.
    """
    merged = []
    for where, runs in histories:
        for run in runs:
            entry = dict(run)
            entry["where"] = str(where)
            merged.append(entry)
    merged.sort(key=lambda run: str(run.get("when") or ""))
    return merged


def read_all(worktrees) -> list:
    """``[(where, runs)]`` for every worktree that has a history file."""
    found = []
    for worktree in worktrees:
        runs = load_runs(history_file(worktree))
        if runs:
            found.append((Path(worktree).name or str(worktree), runs))
    return found


def flaky_tests(runs) -> list:
    """Tests that failed in one run and passed in another.

    A test that fails in every run is broken, not flaky, and is not listed.
    """
    failed_in = {}
    passed_in = {}
    for index, run in enumerate(runs):
        failed = set(run.get("failed") or [])
        for test in failed:
            failed_in.setdefault(test, set()).add(index)
    for index, run in enumerate(runs):
        for test, seen in failed_in.items():
            if index not in seen:
                passed_in.setdefault(test, set()).add(index)
    flaky = [test for test in failed_in if passed_in.get(test)]
    return sorted(flaky)


def summarise(runs, limit=None) -> list:
    """Lines for the report: one per run, plus the flaky list."""
    shown = runs[-limit:] if limit else runs
    lines = [f"{len(runs)} run(s) found in "
             f"{len({r.get('where') for r in runs})} checkout(s)"]
    for run in shown:
        failed = len(run.get("failed") or [])
        state = "ok" if int(run.get("status") or 0) == 0 else "failed"
        note = str(run.get("note") or "").strip()
        lines.append(
            f"  {run.get('when') or '?'}  {run.get('set') or '?':<5} "
            f"{int(run.get('ran') or 0):>5} tests  {failed:>2} failed  "
            f"{state}  [{run.get('where') or '?'}]"
            + (f"  -- {note}" if note else "")
        )
    flaky = flaky_tests(runs)
    if flaky:
        lines.append(f"{len(flaky)} test(s) passed in some runs and failed in "
                     "others:")
        lines.extend(f"  {test}" for test in flaky[:20])
    else:
        lines.append("no test both passed and failed across these runs")
    return lines


def failure_lines(runs) -> list:
    """One line per failing test id, then the reason when it was recorded.

    The names come from the record, so finding a failure does not need the
    whole suite to run again - which is the expensive part on this machine.
    The indented lines under an id are the tail of its traceback.
    """
    lines = []
    for run in runs:
        details = run.get("details") or {}
        for test in run.get("failed") or []:
            lines.append(f"{run.get('when') or '?'}  "
                         f"{run.get('where') or '?'}  {test}")
            for detail in str(details.get(test) or "").splitlines():
                if detail.strip():
                    lines.append(f"    {detail}")
    return lines


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Test history across every checkout on this machine.")
    parser.add_argument("--flaky", action="store_true",
                        help="print only the tests that pass sometimes")
    parser.add_argument("--failed", action="store_true",
                        help="print every failing test id with the run it "
                             "failed in")
    parser.add_argument("--limit", type=int, default=None,
                        help="show only the newest N runs")
    args = parser.parse_args(argv)

    runs = collect(read_all(worktree_paths()))
    if not runs:
        print("[history] no test_history.json in any checkout yet; run the "
              "suite once", flush=True)
        return 0

    if args.failed:
        lines = failure_lines(runs)
        if not lines:
            print("[history] no failing test in any recorded run")
            return 0
        for line in lines:
            print(line)
        return 0

    if args.flaky:
        flaky = flaky_tests(runs)
        if not flaky:
            print("[history] no test both passed and failed across these runs")
            return 0
        for test in flaky:
            print(test)
        return 0

    for line in summarise(runs, args.limit):
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
