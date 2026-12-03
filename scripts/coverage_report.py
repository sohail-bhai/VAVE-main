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
    }

    target = Path(out) if out else _default_out_path()
    if not target.is_absolute():
        target = ROOT / target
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
    return payload


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--fast", action="store_true",
                        help="skip GUI, API, browser and model modules")
    parser.add_argument("--out", help="where to write the JSON report")
    args = parser.parse_args(argv)
    report(fast=args.fast, out=args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
