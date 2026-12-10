"""Run the suite, fast or full.

The full suite takes about six minutes because a dozen modules open Tk
windows, start API servers, drive Chromium or call the local model. That is
the right gate for a release and the wrong wait for a one-line fix, so the
same tests are available in two sets:

    python scripts/run_tests.py --fast    # skips the slow, environment-heavy modules
    python scripts/run_tests.py           # everything, exactly as CI runs it

The fast set is chosen by module name, not by a second copy of the tests:
there is nothing to keep in sync when a test is added.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Anything that builds a window, binds a port, launches a browser or calls a
# model. Prefix match, so test_gui_cloud_layout and test_gui_wizard follow
# test_gui without being listed twice.
SLOW_PREFIXES = (
    "test_gui",
    "test_api",
    "test_chaos",
    "test_browser",
    "test_chromium_click_path",
    "test_mobile_pwa",
    "test_local_server",
    "test_drive_indexer",
    "test_google_api",
    "test_gmail_verified",
    "test_workspace",
    "test_usefulness",
    "test_orchestrator",
    "test_model_routing",
    "test_cloud_brain",
    "test_doctor",
    "test_media_and_window",
    "test_ocr_click",
    "test_region_select",
)


# A dependency whose absence turns one import error into hundreds of unrelated
# ones, because most of the suite imports the control plane (cryptography) or the
# API (fastapi, httpx). Listed by module name, not requirement name: this is an
# import probe, not a second copy of requirements.txt.
CORE_MODULES = ("cryptography", "fastapi", "httpx", "psutil", "PIL")


def project_venv_python():
    """The venv interpreter beside this checkout, or None when there is none."""
    candidate = ROOT / (
        "venv/Scripts/python.exe" if os.name == "nt" else "venv/bin/python"
    )
    return candidate if candidate.exists() else None


def relaunch_in_venv(argv) -> int | None:
    """Run again under the project venv when this interpreter is not it.

    Returns the child's exit status, or None when this interpreter is already
    the right one. A global Python without the project's dependencies turns one
    ordinary import error into hundreds of unrelated ones, so the common
    mistake is fixed here instead of reported. ``VAVE_TEST_REEXEC`` stops a venv
    that is itself missing packages from relaunching forever.
    """
    if os.environ.get("VAVE_TEST_REEXEC") == "1":
        return None
    if sys.prefix != sys.base_prefix:  # already inside a virtualenv
        return None
    venv_python = project_venv_python()
    if venv_python is None:
        return None
    print(
        f"[tests] this interpreter is not the project venv ({sys.executable});",
        f"running {venv_python} instead",
        flush=True,
    )
    environment = dict(os.environ, VAVE_TEST_REEXEC="1")
    command = [str(venv_python), str(Path(__file__).resolve()), *argv]
    return subprocess.call(command, cwd=ROOT, env=environment)


def interpreter_warnings() -> list[str]:
    """Sentences to print when this interpreter cannot run the suite.

    Running the suite with a Python outside the project venv reports ~200
    import errors that all reduce to "wrong interpreter". Saying so once, up
    front, is the difference between a one-line fix and an afternoon.
    """
    import importlib.util

    warnings = []
    venv_python = project_venv_python()
    missing = [
        name for name in CORE_MODULES
        if importlib.util.find_spec(name) is None
    ]
    if sys.prefix == sys.base_prefix and venv_python is not None:
        warnings.append(
            f"this interpreter is not the project venv: {sys.executable}"
        )
        warnings.append(f"run instead: {venv_python} scripts/run_tests.py")
    if missing:
        warnings.append(
            "missing packages the suite imports: " + ", ".join(missing)
        )
        warnings.append(
            "install them with: python -m pip install -r requirements.txt"
        )
    return warnings


def modules(fast: bool) -> list[str]:
    chosen = []
    for path in sorted((ROOT / "tests").glob("test_*.py")):
        if fast and path.stem.startswith(SLOW_PREFIXES):
            continue
        chosen.append(f"tests.{path.stem}")
    return chosen


# Files the suite is allowed to create in the real data folder: sidecar locks
# and the runner's own records. Anything else a run writes there is test state
# leaking into user state, which is worth seeing. A live VAVE writing its own
# stores is the reason this is a report, not a failure.
ALLOWED_DATA_SUFFIXES = (".lock", ".pid")
ALLOWED_DATA_NAMES = {"coverage.json", "test_history.json", "startup.json",
                      "test_quarantine.json"}

# Lines a clean run never prints. They mean a thread, socket or Tcl object
# outlived the test that made it - the suite is green, and something leaked.
# QA found two of these inside a green run, so they are counted now.
TEARDOWN_MARKERS = (
    "Exception ignored in",
    "Tcl_AsyncDelete",
    "ResourceWarning: unclosed",
)

_FAILED_RE = re.compile(r"^(?:FAIL|ERROR): .+ \((?P<where>[^()]+)\)\s*$")
_RAN_RE = re.compile(r"^Ran (\d+) tests? in ")


def data_dir() -> Path:
    override = os.environ.get("VAVE_DATA_DIR", "").strip()
    if override:
        return Path(override)
    try:
        cfg_file = ROOT / "config.json"
        if cfg_file.exists():
            raw = json.loads(cfg_file.read_text(encoding="utf-8"))
            configured = str((raw or {}).get("vave_data_dir") or "").strip()
            if configured:
                return Path(configured)
    except (OSError, ValueError):
        pass
    try:
        from assistant import paths
        return paths.data_root()
    except Exception:
        return ROOT / "data"


def data_snapshot(directory=None) -> set:
    """Names in the real data folder: files, and folders with a trailing /.

    Folders count: a test that leaves a whole `chroma_db/` behind is the same
    kind of leak as a stray JSON store, and a name-only listing would miss it.
    """
    folder = Path(directory) if directory else data_dir()
    try:
        return {path.name + ("/" if path.is_dir() else "")
                for path in folder.iterdir()}
    except OSError:
        return set()


def unexpected_new_files(before, after) -> list:
    """New files in the data folder that no runtime sidecar explains."""
    return sorted(
        name for name in set(after) - set(before)
        if name not in ALLOWED_DATA_NAMES
        and not name.endswith(ALLOWED_DATA_SUFFIXES)
    )


def data_state(directory=None) -> dict:
    """Name -> (size, mtime) for every entry in the real data folder.

    A name-only snapshot misses the leak that a test overwrites a store the
    user already had: the file was there before, so it never shows up as new.
    Two leakers (the phone chat log and the reminder store) hid exactly that
    way, so a run now compares content size and time as well as the name.
    """
    folder = Path(directory) if directory else data_dir()
    state = {}
    try:
        for path in folder.iterdir():
            name = path.name + ("/" if path.is_dir() else "")
            try:
                info = path.stat()
                state[name] = (info.st_size, info.st_mtime_ns)
            except OSError:
                state[name] = None
    except OSError:
        return {}
    return state


def unexpected_changed_files(before, after) -> list:
    """Files in the data folder that existed before and a run rewrote.

    Folders are skipped: a folder's own time moves whenever a child changes,
    and the child is the thing worth naming.
    """
    changed = []
    for name, state in sorted(after.items()):
        if name.endswith("/") or state is None:
            continue
        if name in before and before[name] == state:
            continue
        if name in ALLOWED_DATA_NAMES or name.endswith(ALLOWED_DATA_SUFFIXES):
            continue
        if name not in before and state is not None:
            continue  # a new file is reported by unexpected_new_files
        changed.append(name)
    return changed


def run_lock_path() -> Path:
    """The one lock that keeps two suite runs off this machine at once."""
    override = os.environ.get("VAVE_TEST_RUN_LOCK", "").strip()
    if override:
        return Path(override)
    return Path(tempfile.gettempdir()) / "vave-test-run.lock"


@contextlib.contextmanager
def test_run_lock(timeout: float = 1800.0):
    """Hold the machine-wide test-run lock for one run.

    The suite opens real windows, binds ports and launches Chromium. Two runs
    at the same time, for example from two checkouts, close each other's
    windows and fail tests for reasons that read as flakiness. The lock is the
    same OS-held file lock the runtime stores use, so a killed run releases it.
    When it cannot be taken, the run continues as before rather than refusing
    to test: a possible clash is better than no result at all.
    """
    try:
        from assistant.filelock import hold
    except Exception:
        yield
        return
    try:
        with hold(run_lock_path(), timeout=timeout):
            yield
    except TimeoutError:
        print("[tests] note: another run held the test lock for "
              f"{int(timeout)}s; running anyway", flush=True)
        yield
    except OSError:
        yield


def failed_test_ids(lines) -> list:
    """The failing test ids from unittest's output, as `module.Class.test`."""
    found = set()
    for line in lines:
        match = _FAILED_RE.match(str(line).strip())
        if match:
            found.add(match.group("where").strip())
    return sorted(found)


def tests_run(lines) -> int:
    for line in lines:
        match = _RAN_RE.match(str(line).strip())
        if match:
            return int(match.group(1))
    return 0


def history_path() -> Path:
    return data_dir() / "test_history.json"


def load_history(path=None) -> list:
    path = Path(path) if path else history_path()
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    runs = document.get("runs") if isinstance(document, dict) else document
    return runs if isinstance(runs, list) else []


def record_run(label: str, ran: int, failed, status: int = 0, path=None,
               keep: int = 50) -> list:
    """Append one run to the history and return the stored runs.

    ``status`` matters: a run that dies before unittest prints its summary has
    no failing test to name, and recording only "0 tests, 0 failing" would make
    a crashed gate look green in the doctor.
    """
    path = Path(path) if path else history_path()
    runs = load_history(path)
    runs.append({
        "when": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "set": label,
        "ran": int(ran),
        "failed": list(failed),
        "status": int(status),
    })
    runs = runs[-keep:]
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text(json.dumps({"runs": runs}, indent=2),
                             encoding="utf-8")
        os.replace(temporary, path)
    except OSError:
        pass  # a missing history file is not a test failure
    return runs


def flaky_tests(runs, lookback: int = 10) -> list:
    """Tests that failed in a recent run and passed in the newest one.

    The suite has no per-test timing, so "flaky" here means exactly that: it
    has failed before and it passes now. A test that fails every run is broken,
    not flaky, and is not listed.
    """
    recent = [run for run in runs[-lookback:] if isinstance(run, dict)]
    if len(recent) < 2:
        return []
    latest = set(recent[-1].get("failed") or [])
    earlier = {test for run in recent[:-1] for test in (run.get("failed") or [])}
    return sorted(earlier - latest)


def quarantine_path() -> Path:
    return data_dir() / "test_quarantine.json"


def load_quarantine(path=None) -> list:
    """Entries that may fail without failing the gate, each with a reason.

    Shape: {"quarantined": [{"test": "tests.x.C.t", "reason": "...",
    "until": "YYYY-MM-DD"}]}. A malformed entry is dropped rather than
    trusted: the gate must never be weakened by a typo.
    """
    path = Path(path) if path else quarantine_path()
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    entries = document.get("quarantined") if isinstance(document, dict) else document
    kept = []
    for entry in entries or []:
        if not isinstance(entry, dict):
            continue
        test = str(entry.get("test") or "").strip()
        reason = str(entry.get("reason") or "").strip()
        until = str(entry.get("until") or "").strip()
        if test and reason and len(until) == 10:
            kept.append({"test": test, "reason": reason, "until": until})
    return kept


def quarantined_ids(entries) -> set:
    return {entry["test"] for entry in entries}


def expired_quarantine(entries, today=None) -> list:
    """Entries whose date has passed. A quarantine is a deadline, not a home."""
    today = today or time.strftime("%Y-%m-%d")
    return [entry for entry in entries if entry["until"] < today]


def teardown_noise(lines) -> list:
    """Output lines that name a resource outliving its test."""
    found = []
    for line in lines:
        text = str(line).strip()
        if any(marker in text for marker in TEARDOWN_MARKERS):
            found.append(text[:200])
    return found


def run_suite(command, env=None):
    """Run unittest, echo its output, and return (status, output lines)."""
    # Console code pages cannot hold every character a test prints; a
    # replaced character must not take the whole run's output down.
    # ``reconfigure`` is missing on wrappers that only look like stdout.
    try:
        sys.stdout.reconfigure(errors="replace")
    except (AttributeError, ValueError):
        pass
    process = subprocess.Popen(
        command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", bufsize=1, env=env,
    )
    lines = []
    stream = process.stdout
    if stream is not None:
        for line in stream:
            lines.append(line.rstrip("\n"))
            sys.stdout.write(line)
            sys.stdout.flush()
        stream.close()
    return process.wait(), lines


def main(argv=None) -> int:
    arguments = sys.argv[1:] if argv is None else list(argv)
    relaunched = relaunch_in_venv(arguments)
    if relaunched is not None:
        return relaunched

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fast", action="store_true",
                        help="skip GUI, API, browser and model modules")
    parser.add_argument("--allow-teardown-noise", action="store_true",
                        help="do not fail the gate on leaked threads/sockets")
    parser.add_argument("--strict-warnings", action="store_true",
                        help="fail the run on an unclosed file or socket "
                             "warning (PYTHONWARNINGS=error::ResourceWarning)")
    parser.add_argument("extra", nargs="*",
                        help="extra arguments passed to unittest")
    args = parser.parse_args(argv)

    for warning in interpreter_warnings():
        print(f"[tests] warning: {warning}", flush=True)

    chosen = modules(args.fast)
    label = "fast" if args.fast else "full"
    print(f"[tests] {label}: {len(chosen)} modules", flush=True)
    command = [sys.executable, "-m", "unittest", *chosen, *args.extra]

    child_env = dict(os.environ)
    if args.strict_warnings:
        child_env["PYTHONWARNINGS"] = "error::ResourceWarning"

    before = data_snapshot()
    before_state = data_state()
    with test_run_lock():
        status, lines = run_suite(command, env=child_env)
    after = data_snapshot()
    after_state = data_state()

    leaked = unexpected_new_files(before, after)
    if leaked:
        print("[tests] note: this run added files to the real data folder: "
              + ", ".join(leaked), flush=True)
        print("[tests]       expected only sidecar locks; a live VAVE writes its "
              "own stores, a test writing them is a leak", flush=True)

    rewritten = unexpected_changed_files(before_state, after_state)
    if rewritten:
        print("[tests] note: this run rewrote files in the real data folder: "
              + ", ".join(rewritten), flush=True)
        print("[tests]       a store that was already there was changed, so the "
              "run used the user's data instead of its own folder", flush=True)

    ran = tests_run(lines)
    failed = failed_test_ids(lines)

    # A quarantined test is a named, dated exception, never a silent skip: it
    # still runs, the reason is printed, and the doctor flags an expired or
    # stale entry. Anything not listed still fails the gate.
    entries = load_quarantine()
    known = quarantined_ids(entries)
    excused = [test for test in failed if test in known]
    unexcused = [test for test in failed if test not in known]
    if excused:
        print(f"[tests] quarantine: {len(excused)} listed failure(s) not "
              "failing the gate:", flush=True)
        for test in excused[:5]:
            reason = next(e["reason"] for e in entries if e["test"] == test)
            print(f"[tests]   {test} -- {reason}", flush=True)
    if failed and not unexcused and status != 0:
        status = 0  # every remaining failure is accounted for
    stale = sorted(known - set(failed)) if ran else []
    if stale:
        print(f"[tests] quarantine stale: {len(stale)} listed test(s) no "
              "longer fail; remove the entry:", flush=True)
        for test in stale[:5]:
            print(f"[tests]   {test}", flush=True)

    noise = teardown_noise(lines)
    if noise:
        print(f"[tests] teardown: {len(noise)} line(s) show a resource "
              "outliving its test:", flush=True)
        for line in noise[:3]:
            print(f"[tests]   {line}", flush=True)
        if not args.allow_teardown_noise and status == 0:
            status = 1  # green suite, leaked resource: not a pass

    runs = record_run(label, ran, failed, status=status)
    flaky = flaky_tests(runs)
    if flaky:
        print(f"[tests] flaky: {len(flaky)} test(s) failed in a recent run and "
              "passed now:", flush=True)
        for test in flaky[:5]:
            print(f"[tests]   {test}", flush=True)
    return status


if __name__ == "__main__":
    raise SystemExit(main())
