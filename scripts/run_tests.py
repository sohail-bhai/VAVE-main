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
import hashlib
import json
import os
import re
import shutil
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


def modules(fast: bool = False, slow: bool = False) -> list[str]:
    """The module list for one of the three sets.

    ``fast`` and ``slow`` are the two halves of the full set, chosen by the
    same prefix list, so splitting the gate across two CI jobs needs no second
    copy of the test names.
    """
    chosen = []
    for path in sorted((ROOT / "tests").glob("test_*.py")):
        is_slow = path.stem.startswith(SLOW_PREFIXES)
        if fast and is_slow:
            continue
        if slow and not is_slow:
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
    "Exception in thread ",
    "Leftover managed threads:",
    "Tcl_AsyncDelete",
    "ResourceWarning: unclosed",
)

# `.+?` and the first parenthesis group, not the last: a subTest failure reads
# `FAIL: test_x (tests.a.Case.test_x) (instruction='...')`, and a greedy match
# recorded the subTest argument as the test id - so the flaky list and the
# quarantine compared values that are not test names at all.
_FAILED_RE = re.compile(r"^(?:FAIL|ERROR): .+? \((?P<where>[^()\s]+)\)")
_RAN_RE = re.compile(r"^Ran (\d+) tests? in ")
_TEST_HEADER_RE = re.compile(
    r"^\S+ \((?P<where>[^()\s]+)\) \.\.\.(?:\s*(?P<tail>.*))?$"
)
_SKIP_TAIL_RE = re.compile(r"^skipped\s+(?P<reason>.+?)\s*$")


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


def config_fingerprint() -> dict:
    """SHA-256 (and size) of the real configuration files, keyed by name.

    Phase 2E WP0: a gate run canonicalized the user's config.json once
    (an endpoint under test called update_setting through a code path
    with no CONFIG_FILE redirect). The runner now points the child at a
    temporary state root AND verifies the real files byte-for-byte, so
    a leak fails loudly instead of landing silently in user settings.
    """
    fingerprints = {}
    for name in ("config.json", "config.local.json"):
        path = ROOT / name
        try:
            data = path.read_bytes()
        except OSError:
            continue
        fingerprints[name] = (hashlib.sha256(data).hexdigest(), len(data))
    return fingerprints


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


def directory_manifest(directory: Path | str) -> dict:
    """Recursive manifest mapping relative POSIX path -> (size, sha256)."""
    import hashlib
    root = Path(directory)
    out = {}
    if not root.exists():
        return out
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        try:
            rel = path.relative_to(root).as_posix()
            data = path.read_bytes()
            out[rel] = (len(data), hashlib.sha256(data).hexdigest())
        except OSError:
            continue
    return out


def diff_directory_manifests(before: dict, after: dict, ignore=None) -> dict:
    """Compare two recursive directory manifests (added, modified, deleted)."""
    ignored = set(ignore or ())
    def _is_ignored(rel: str) -> bool:
        leaf = rel.rsplit("/", 1)[-1]
        return rel in ignored or leaf in ignored or leaf.endswith(ALLOWED_DATA_SUFFIXES)
    before_keys = {k for k in before if not _is_ignored(k)}
    after_keys = {k for k in after if not _is_ignored(k)}
    return {
        "added": sorted(after_keys - before_keys),
        "modified": sorted(k for k in (before_keys & after_keys) if before[k] != after[k]),
        "deleted": sorted(before_keys - after_keys),
    }


def evaluate_isolation_diff(manifest_diff: dict, *, config_changed: bool = False) -> dict:
    """Enforce zero unexpected added, modified, or deleted entries in data/."""
    added = list(manifest_diff.get("added") or ())
    modified = list(manifest_diff.get("modified") or ())
    deleted = list(manifest_diff.get("deleted") or ())
    reasons = []
    if config_changed:
        reasons.append("real configuration modified")
    if added:
        reasons.append(f"unexpected added files: {', '.join(added)}")
    if modified:
        reasons.append(f"unexpected modified files: {', '.join(modified)}")
    if deleted:
        reasons.append(f"unexpected deleted files: {', '.join(deleted)}")
    return {
        "ok": not reasons,
        "unexpected_added": added,
        "unexpected_modified": modified,
        "unexpected_deleted": deleted,
        "reasons": reasons,
    }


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


def lock_is_held(path=None) -> bool:
    """True when another process holds the test-run lock right now."""
    try:
        from assistant.filelock import hold
    except Exception:
        return False
    try:
        with hold(path or run_lock_path(), timeout=0):
            return False
    except TimeoutError:
        return True
    except OSError:
        return False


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
    if lock_is_held():
        # Said out loud: a gate that sits quiet for half an hour looks hung,
        # and the reason is another run, not a broken suite.
        print(f"[tests] waiting: another run holds {run_lock_path()}",
              flush=True)
        print("[tests]          two suites close each other's windows, so this "
              "one starts when that run ends", flush=True)
    try:
        with hold(run_lock_path(), timeout=timeout):
            yield
    except TimeoutError:
        print("[tests] note: another run held the test lock for "
              f"{int(timeout)}s; running anyway", flush=True)
        yield
    except OSError:
        yield


def _unquote_skip_reason(raw: str) -> str:
    text = str(raw or "").strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in ("'", '"'):
        return text[1:-1]
    return text


def skipped_tests(lines) -> list[dict]:
    """Skipped test ids and reasons from verbose unittest output."""
    found = []
    seen = set()
    current = None
    for raw in lines:
        text = str(raw).rstrip()
        stripped = text.strip()
        header = _TEST_HEADER_RE.match(stripped)
        if header:
            where = header.group("where").strip()
            tail = (header.group("tail") or "").strip()
            skip_match = _SKIP_TAIL_RE.match(tail)
            if skip_match:
                if where not in seen:
                    seen.add(where)
                    found.append({
                        "test": where,
                        "reason": _unquote_skip_reason(skip_match.group("reason"))[:300],
                    })
                current = None
            elif tail.startswith(("ok", "FAIL", "ERROR", "expected failure", "unexpected success")):
                current = None
            else:
                current = where
            continue
        if current is not None:
            skip_match = _SKIP_TAIL_RE.match(stripped)
            if skip_match:
                if current not in seen:
                    seen.add(current)
                    found.append({
                        "test": current,
                        "reason": _unquote_skip_reason(skip_match.group("reason"))[:300],
                    })
                current = None
                continue
            if (stripped in ("ok", "FAIL", "ERROR", "expected failure", "unexpected success")
                    or _RAN_RE.match(stripped)
                    or stripped.startswith(("----", "===="))):
                current = None
    return sorted(found, key=lambda item: item["test"])


def failed_test_ids(lines) -> list:
    """The failing test ids from unittest's output, as `module.Class.test`."""
    found = set()
    for line in lines:
        match = _FAILED_RE.match(str(line).strip())
        if match:
            found.add(match.group("where").strip())
    return sorted(found)


DETAIL_KEYS = 5
DETAIL_LINES = 4


def failure_details(lines, limit: int = DETAIL_LINES) -> dict:
    """The last lines of each failure's traceback, keyed by test id.

    A test id alone says what broke, never why. The reason is in the output
    that run already printed and then threw away, so the next person pays for
    a whole suite run to see it again. Keeping the tail of each traceback
    makes the history answer "why" as well as "what".
    """
    details: dict = {}
    current = None
    for raw in lines:
        text = str(raw)
        stripped = text.strip()
        match = _FAILED_RE.match(stripped)
        if match:
            current = match.group("where").strip()
            details.setdefault(current, [])
            continue
        if _RAN_RE.match(stripped) or stripped.startswith(("OK", "FAILED")):
            current = None
            continue
        if current is None:
            continue
        if not stripped or stripped.startswith(("----", "====")):
            continue
        details[current].append(stripped[:300])
    trimmed = {}
    for test, collected in details.items():
        if collected:
            trimmed[test] = "\n".join(collected[-limit:])[:600]
    return trimmed


def tests_run(lines) -> int:
    for line in lines:
        match = _RAN_RE.match(str(line).strip())
        if match:
            return int(match.group(1))
    return 0


def dead_run_note(lines, status) -> str:
    """Why a run with no test summary ended, in one line.

    A run killed by a timeout, a crash or a closed console records "0 tests"
    and nothing else, which reads like a green run in the history and tells
    nobody what happened. The exit status and the last line of output are the
    two facts a person needs to start looking.
    """
    if int(status or 0) == 0:
        return ""
    spoken = [str(line).strip() for line in lines if str(line).strip()]
    tail = spoken[-1][:200] if spoken else ""
    note = f"no test summary; exit {int(status)}"
    return f"{note}; last line: {tail}" if tail else note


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
               keep: int = 50, note: str = "", details=None,
               skipped=None) -> list:
    """Append one run to the history and return the stored runs.

    ``status`` matters: a run that dies before unittest prints its summary has
    no failing test to name, and recording only "0 tests, 0 failing" would make
    a crashed gate look green in the doctor.
    """
    path = Path(path) if path else history_path()
    runs = load_history(path)
    entry = {
        "when": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "set": label,
        "ran": int(ran),
        "failed": list(failed),
        "status": int(status),
    }
    if note:
        entry["note"] = str(note)[:300]
    kept = {test: str(text)[:600]
            for test, text in list((details or {}).items())[:DETAIL_KEYS]}
    if kept:
        entry["details"] = kept
    cleaned_skips = [
        {"test": str(item.get("test") or ""), "reason": str(item.get("reason") or "")[:300]}
        for item in (skipped or [])
        if isinstance(item, dict) and item.get("test")
    ]
    if cleaned_skips:
        entry["skipped"] = cleaned_skips
    runs.append(entry)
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
    parser.add_argument("--slow", action="store_true",
                        help="run only the slow modules --fast skips, as the "
                             "second CI job does")
    parser.add_argument("--allow-teardown-noise", action="store_true",
                        help="do not fail the gate on leaked threads/sockets")
    parser.add_argument("--strict-warnings", action="store_true",
                        help="fail the run on an unclosed file or socket "
                             "warning (PYTHONWARNINGS=error::ResourceWarning)")
    parser.add_argument("--json-report", default="",
                        help="optional path to write a machine-readable JSON "
                             "summary including skip reasons, failures and "
                             "isolation status (DEF-15)")
    parser.add_argument("extra", nargs="*",
                        help="extra arguments passed to unittest")
    args = parser.parse_args(argv)

    for warning in interpreter_warnings():
        print(f"[tests] warning: {warning}", flush=True)

    if args.fast and args.slow:
        parser.error("--fast and --slow are the two halves of the full set; "
                     "pick one, or run with neither for everything")

    chosen = modules(args.fast, args.slow)
    label = "slow" if args.slow else ("fast" if args.fast else "full")
    print(f"[tests] {label}: {len(chosen)} modules", flush=True)
    extra = list(args.extra)
    verbose_flag = ["-v"] if "-v" not in extra and "--verbose" not in extra else []
    command = [sys.executable, "-m", "unittest", *chosen, *verbose_flag, *extra]

    child_env = dict(os.environ)
    # Tell the tests they are inside a run that already owns this desktop, so
    # a real-window test does not try to take the lock its own runner holds.
    child_env["VAVE_TEST_UNDER_RUNNER"] = "1"
    # Isolated state root (Phase 2E WP0): config, data and logs resolve
    # under a throwaway directory for the child process, so no test can
    # write the real config.json/data even through a plain TestCase with
    # no fixture redirect. The runner's own snapshots above still read
    # the real files directly and are unaffected (env is child-only).
    state_root = tempfile.mkdtemp(prefix="vave-test-state-")
    child_env["VAVE_STATE_ROOT"] = state_root
    # Always redirect the child suite's VAVE_DATA_DIR into state_root so even
    # when the caller passed a custom VAVE_DATA_DIR, the runner's real-folder
    # leak detector never compares a scratch directory against itself.
    child_data_dir = os.path.join(state_root, "data")
    os.makedirs(child_data_dir, exist_ok=True)
    child_env["VAVE_DATA_DIR"] = child_data_dir
    if args.strict_warnings:
        child_env["PYTHONWARNINGS"] = "error::ResourceWarning"

    before = data_snapshot()
    before_state = data_state()
    before_manifest = directory_manifest(data_dir())
    config_before = config_fingerprint()
    try:
        with test_run_lock():
            status, lines = run_suite(command, env=child_env)
    finally:
        shutil.rmtree(state_root, ignore_errors=True)
    after = data_snapshot()
    after_state = data_state()
    after_manifest = directory_manifest(data_dir())
    manifest_diff = diff_directory_manifests(
        before_manifest, after_manifest,
        ignore=ALLOWED_DATA_NAMES | {"test_history.json"},
    )
    if manifest_diff["added"]:
        print("[tests] FAIL: this run added files to the real data folder: "
              + ", ".join(manifest_diff["added"]), flush=True)
    if manifest_diff["modified"]:
        print("[tests] FAIL: this run modified files in the real data folder: "
              + ", ".join(manifest_diff["modified"]), flush=True)
    if manifest_diff["deleted"]:
        print("[tests] FAIL: this run deleted files from the real data folder: "
              + ", ".join(manifest_diff["deleted"]), flush=True)

    config_after = config_fingerprint()
    config_changed = config_after != config_before
    isolation = evaluate_isolation_diff(manifest_diff, config_changed=config_changed)
    if config_changed:
        changed = sorted(
            name for name in set(config_before) | set(config_after)
            if config_before.get(name) != config_after.get(name))
        print("[tests] FAIL: this run modified the real configuration: "
              + ", ".join(changed), flush=True)
        print("[tests]       tests must run under the isolated state root; "
              "a write here reached user settings", flush=True)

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

    print(f"[tests] real config unchanged: "
          f"{config_after == config_before}", flush=True)
    ran = tests_run(lines)
    failed = failed_test_ids(lines)
    skipped = skipped_tests(lines)
    if skipped:
        print(f"[tests] skipped: {len(skipped)} test(s):", flush=True)
        for item in skipped:
            reason = item["reason"] or "no reason given"
            print(f"[tests]   {item['test']} -- {reason}", flush=True)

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

    if config_changed or not isolation["ok"]:
        status = 1  # config writes and unexpected data/ mutations are never quarantinable
    runs = record_run(label, ran, failed, status=status,
                      note=dead_run_note(lines, status),
                      details=failure_details(lines),
                      skipped=skipped)
    flaky = flaky_tests(runs)
    if flaky:
        print(f"[tests] flaky: {len(flaky)} test(s) failed in a recent run and "
              "passed now:", flush=True)
        for test in flaky[:5]:
            print(f"[tests]   {test}", flush=True)
    if args.json_report:
        report = {
            "when": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "set": label,
            "ran": int(ran),
            "status": int(status),
            "failed": list(failed),
            "skipped": [
                {"test": str(item.get("test") or ""),
                 "reason": str(item.get("reason") or "")}
                for item in (skipped or [])
                if isinstance(item, dict) and item.get("test")
            ],
            "flaky": list(flaky),
            "teardown_noise_count": len(noise),
            "config_unchanged": not bool(config_changed),
            "isolation": isolation,
        }
        report_path = Path(args.json_report)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_tmp = report_path.with_name(report_path.name + ".tmp")
        report_tmp.write_text(json.dumps(report, indent=2), encoding="utf-8")
        os.replace(report_tmp, report_path)
    return status


if __name__ == "__main__":
    raise SystemExit(main())
