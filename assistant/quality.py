"""The self-testing brain: run the usefulness eval, compare, flag regressions.

`python -m assistant.quality [--limit N]` runs one eval through the
production path and appends a line to data/quality_log.json. The point is
not the score, it is the delta: a pass rate that drops meaningfully from
the previous run is called out with an honest summary, so a change that
quietly made VAVE worse gets noticed instead of averaged away.

This calls a model (see assistant.usefulness_eval). It is meant for a
scheduled moment - not inside tests, and not behind anyone's back.
"""

import argparse
import json
import logging
import os
import time

logger = logging.getLogger(__name__)

LOG_PATH = os.path.join(os.path.dirname(__file__), "..", "data",
                        "quality_log.json")
# Legacy location, kept as a module attribute because callers (and tests)
# pin it. `_path()` below is what actually decides where the log lives.
_LEGACY_LOG_PATH = LOG_PATH

# A pass-rate drop bigger than this is a regression worth saying out loud.
REGRESSION_DROP = 0.15
KEEP_ENTRIES = 90


def regression(current, previous, drop=REGRESSION_DROP):
    """True when the pass rate fell meaningfully from the previous run."""
    try:
        current, previous = float(current), float(previous)
    except (TypeError, ValueError):
        return False
    return previous - current >= drop


def run_check(limit=5, model=None, evaluator=None, path=None):
    """Run one eval and record it. Returns the entry, with the comparison."""
    if evaluator is None:
        from assistant.usefulness_eval import run_eval
        evaluator = run_eval
    document = evaluator(limit=limit, model=model)
    entries = _read(path)
    previous = entries[-1] if entries else None
    entry = {
        "ran_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "model": str(document.get("model") or model or ""),
        "total": document.get("total", 0),
        "passed": document.get("passed", 0),
        "pass_rate": document.get("pass_rate", 0.0),
        "previous_pass_rate": (previous or {}).get("pass_rate"),
        "regression": regression(document.get("pass_rate", 0.0),
                                (previous or {}).get("pass_rate")),
    }
    entries = entries + [entry]
    _write(entries[-KEEP_ENTRIES:], path)
    return entry


def summarise(entry):
    """One honest paragraph about this run."""
    model = entry.get("model") or "the model"
    line = (f"{model}: {entry.get('passed', 0)}/{entry.get('total', 0)} passed "
            f"({entry.get('pass_rate', 0.0):.0%})")
    previous = entry.get("previous_pass_rate")
    if previous is None:
        return f"{line}. First recorded run - nothing to compare against yet."
    if entry.get("regression"):
        return (f"{line}. REGRESSION: down from {previous:.0%} last run. "
                "Recent changes to the assistant are the first suspect.")
    return f"{line}. Previous run: {previous:.0%}."


def _path():
    """The quality log, in the data folder this machine really uses.

    A fixed path relative to the package wrote into the program folder on an
    installed copy and ignored a profile set by VAVE_DATA_DIR or
    `vave_data_dir`. A pinned LOG_PATH still wins, which is how the tests
    isolate it.
    """
    if LOG_PATH != _LEGACY_LOG_PATH:
        return LOG_PATH
    from assistant import paths
    return str(paths.data_dir() / "quality_log.json")


def _read(path=None):
    try:
        with open(path or _path(), "r", encoding="utf-8") as handle:
            data = json.load(handle)
        return [e for e in data if isinstance(e, dict)]
    except Exception:
        return []


def _write(entries, path=None):
    path = path or _path()
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(entries, handle, ensure_ascii=False)
    os.replace(tmp, path)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Run one usefulness eval and record it.")
    parser.add_argument("--limit", type=int, default=5,
                        help="how many eval cases to run (default 5)")
    parser.add_argument("--model", default=None,
                        help="which model to test (default: the configured one)")
    args = parser.parse_args(argv)
    entry = run_check(limit=args.limit, model=args.model)
    print(summarise(entry))
    return 2 if entry.get("regression") else 0


if __name__ == "__main__":
    raise SystemExit(main())
