"""Line coverage of ``assistant/`` using nothing but the standard library.

``coverage.py`` is not installed and adding it to requirements just to answer
"how much of this is tested" is a poor trade. ``trace`` ships with Python, and
a line count is enough for a baseline: the number matters as a trend, not to
the percentage point.

    python scripts/coverage_report.py --fast      # ~1 minute
    python scripts/coverage_report.py             # full suite, ~6 minutes

Writes ``data/coverage.json`` (or ``--out``) with the per-file numbers and the
overall percentage, and prints the modules with the largest number of unrun
lines. Run it before and after a change to see whether coverage moved.
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import time
import trace
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Kept in step with scripts/run_tests.py by importing its list rather than
# keeping a second copy.
from scripts.run_tests import SLOW_PREFIXES  # noqa: E402

# One number for a whole tree hides the module that stopped being tested: ten
# new untested modules could raise the total slightly and still leave the
# safety layer at nothing. A floor names the files whose coverage is a promise,
# set below today's number so ordinary editing does not trip it, and the report
# and the doctor both name a module that fell under.
#
# Measured on the --fast set, so a full run can only be higher. A floor that
# names no file is reported too: a renamed module must not leave a promise
# applying to nothing.
FLOORS = {
    "assistant/notes.py": 77.0,
    "assistant/audit.py": 53.0,
    "assistant/task_journal.py": 57.0,
    "assistant/receipts.py": 55.0,
    "assistant/latency.py": 61.0,
    "assistant/files.py": 60.0,
    "assistant/secrets_backup.py": 66.0,
    "assistant/file_handoff.py": 69.0,
    # The control plane's behaviour moved into its domain halves; the promise
    # moved with it, and service.py keeps its own (the lifecycle, the event
    # trail and the emergency stop it still holds).
    "assistant/control/service.py": 45.0,
    "assistant/control/plane_helpers.py": 58.0,
    "assistant/control/plane_tasks.py": 62.0,
    "assistant/control/plane_access.py": 60.0,
    "assistant/control/agent_auth.py": 60.0,
    "assistant/uri_actions.py": 48.0,
    "assistant/tasks_files.py": 60.0,
    "assistant/approvals.py": 53.0,
    "assistant/web_api.py": 44.0,
    # Safety-core modules pinned so a test gap here never hides inside an average.
    "assistant/control/policy.py": 45.0,
    "assistant/guard.py": 45.0,
    "assistant/notify_policy.py": 48.0,
    "assistant/control/executor.py": 40.0,
    "assistant/shell_guard.py": 40.0,
    "assistant/api/auth.py": 30.0,
}


def evaluate_floors(files, floors=None):
    """Which promised modules fell under, and which promises name nothing."""
    floors = FLOORS if floors is None else floors
    below = []
    stale = []
    for module, floor in sorted(floors.items()):
        numbers = files.get(module) or {}
        executable = int(numbers.get("executable") or 0)
        if not executable:
            stale.append(module)
            continue
        percent = round(100.0 * int(numbers.get("covered") or 0) / executable, 1)
        if percent < float(floor):
            below.append({"module": module, "percent": percent,
                          "floor": float(floor)})
    return {"below": below, "stale": stale}


def _suite(fast: bool):
    loader = unittest.TestLoader()
    discovered = loader.discover(str(ROOT / "tests"), pattern="test_*.py",
                                 top_level_dir=str(ROOT))
    if not fast:
        return discovered

    def keep(suite):
        tests = unittest.TestSuite()
        for item in suite:
            if isinstance(item, unittest.TestSuite):
                tests.addTest(keep(item))
                continue
            module = item.__class__.__module__.split(".")[-1]
            if module.startswith(SLOW_PREFIXES):
                continue
            tests.addTest(item)
        return tests

    return keep(discovered)


def _default_out_path() -> Path:
    try:
        from assistant.memory import get_data_dir
        return Path(get_data_dir()) / "coverage.json"
    except Exception:
        from scripts.run_tests import data_dir
        return data_dir() / "coverage.json"


def _executable_lines(path: Path):
    lines = set()
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return lines
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        lines.add(number)
    return lines


def _history(target: Path, payload) -> list:
    """Previous runs for the same test set, oldest first, newest 30 kept."""
    previous = []
    try:
        document = json.loads(target.read_text(encoding="utf-8"))
        previous = [row for row in document.get("history") or []
                    if isinstance(row, dict)]
    except (OSError, ValueError):
        previous = []
    previous.append({
        "when": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "set": payload["set"],
        "tests": payload["tests"],
        "failures": payload["failures"],
        "percent": payload["lines"]["percent"],
    })
    return previous[-30:]


def report(fast=True, out=None):
    # Resolve the report path before the suite runs: a test that moves the data
    # folder and is interrupted can leave VAVE_DATA_DIR pointing at a temp
    # directory, and the numbers must not land somewhere nobody reads.
    target = Path(out) if out else _default_out_path()
    if not target.is_absolute():
        target = ROOT / target

    tracer = trace.Trace(count=1, trace=0,
                         ignoredirs=[sys.prefix, sys.exec_prefix])
    started = time.time()
    stream = io.StringIO()
    # A few tests build the real CLI parser, which reads sys.argv. Running the
    # suite from a script that takes its own flags (--fast) then failed inside
    # those tests, so the arguments seen by the suite are neutralised here.
    saved_argv = sys.argv
    sys.argv = [saved_argv[0]]
    try:
        result = tracer.runfunc(
            unittest.TextTestRunner(stream=stream, verbosity=0).run, _suite(fast))
    finally:
        sys.argv = saved_argv
    elapsed = time.time() - started

    hits = {}
    for (filename, lineno), count in tracer.results().counts.items():
        if not count:
            continue
        try:
            path = Path(filename).resolve()
        except OSError:
            continue
        hits.setdefault(path, set()).add(lineno)

    files = {}
    total = covered = 0
    for path in sorted((ROOT / "assistant").rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        executable = _executable_lines(path)
        if not executable:
            continue
        ran = len(executable & hits.get(path.resolve(), set()))
        files[str(path.relative_to(ROOT)).replace("\\", "/")] = {
            "executable": len(executable), "covered": ran}
        total += len(executable)
        covered += ran

    payload = {
        "generated": time.time(),
        "set": "fast" if fast else "full",
        "seconds": round(elapsed, 1),
        "tests": result.testsRun,
        "failures": len(result.failures) + len(result.errors),
        "lines": {"executable": total, "covered": covered,
                  "percent": round(100.0 * covered / total, 1) if total else 0.0},
        "files": files,
        "module_floors": evaluate_floors(files),
    }

    target.parent.mkdir(parents=True, exist_ok=True)

    # Keep the trend, not just the newest number: a percentage nobody compares
    # against last week is a percentage nobody notices falling. The doctor reads
    # this history and warns on a drop.
    payload["history"] = _history(target, payload)
    target.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    print(f"[coverage] {payload['set']} set: {payload['tests']} tests, "
          f"{payload['failures']} failures, {elapsed:.0f}s")
    # The trace run reports through a StringIO, so a failure would otherwise be
    # only a number: name it, or the percentage is impossible to trust.
    for test, _detail in list(result.failures) + list(result.errors):
        print(f"[coverage] FAILED: {test.id()}")
    print(f"[coverage] assistant/: {covered}/{total} lines "
          f"({payload['lines']['percent']}%) -> {target}")

    worst = sorted(files.items(),
                   key=lambda item: item[1]["covered"] - item[1]["executable"])
    for name, numbers in worst[:10]:
        gap = numbers["executable"] - numbers["covered"]
        if gap:
            print(f"  {gap:5d} unrun  {name}")

    floors = payload["module_floors"]
    for miss in floors["below"]:
        print(f"[coverage] UNDER FLOOR: {miss['module']} at {miss['percent']}% "
              f"(floor {miss['floor']}%)")
    for module in floors["stale"]:
        print(f"[coverage] STALE FLOOR: {module} has no lines in this report")
    return payload


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--fast", action="store_true",
                        help="skip GUI, API, browser and model modules")
    parser.add_argument("--out", help="where to write the JSON report")
    args = parser.parse_args(argv)
    payload = report(fast=args.fast, out=args.out)
    # A floor that can be missed without a failure is a comment, not a gate.
    floors = payload.get("module_floors") or {}
    return 1 if (floors.get("below") or floors.get("stale")) else 0


if __name__ == "__main__":
    raise SystemExit(main())
