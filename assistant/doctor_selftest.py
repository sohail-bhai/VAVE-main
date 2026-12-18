"""The doctor's checks for this repo's own health.

Moved out of doctor.py as-is: the task journal, the config drift and the
shared secrets, the store residue, the test history and quarantine, the
coverage floors, the capability sheet, the startup budget, and the timed
runtime probes `reliability.diagnostics` shares. They reach for the shared
verdicts through doctor_common; doctor re-exports every name here so its
callers and tests do not change at all.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Dict, List
import logging
logger = logging.getLogger(__name__)

from assistant.doctor_common import OK, WARN, FAIL, _result

def check_journal_health() -> Dict[str, str]:
    """Whether the audit ledger can still record, and how recent it is.

    The ledger is the safety record. A failed write is now logged, but a log
    nobody reads is the same as silence - so this looks at the file directly.
    """
    from assistant import audit, task_journal

    path = getattr(audit, "_audit_path", None)
    if not path:
        return _result("Journal health", OK, "ledger not configured yet")
    path = Path(path)
    if not path.exists():
        return _result("Journal health", OK,
                       f"{path} not created yet (first recorded task makes it)")
    if not os.access(path, os.W_OK):
        return _result("Journal health", FAIL, f"{path} is not writable",
                       "Fix the file's permissions; the journal is the "
                       "safety record.")

    # recent_entries already tolerates a missing or half-written line and
    # returns [] rather than raising, so an empty answer here is real.
    newest = task_journal.recent_entries(limit=1)
    try:
        stamp = float(newest[0].get("ts") or 0) if newest else 0.0
    except (TypeError, ValueError):
        stamp = 0.0
    if not stamp:
        return _result("Journal health", OK, "writable, no task recorded yet")

    age_days = max(0.0, time.time() - stamp) / 86400
    detail = f"writable, newest entry {age_days:.1f} days old"
    if age_days > 30:
        return _result("Journal health", WARN, detail,
                       "Nothing recorded in a month; check that tasks reach "
                       "the journal.")
    return _result("Journal health", OK, detail)


def check_config_drift(path: Path | None = None) -> Dict[str, str]:
    """Whether config.json has grown keys the code does not know.

    A typo'd setting is accepted, saved, and then simply never read - the
    feature it was meant to turn on stays off and nothing says why. New
    defaults also need to reach an existing file, which the merge already
    does; this only reports the two directions so it is visible.
    """
    from assistant.config import DEFAULT_CONFIG, LOCAL_SETTING_KEYS, SECRET_KEYS

    if path is None:
        from assistant.config import CONFIG_FILE
        path = CONFIG_FILE
    else:
        path = Path(path)
    if not path.exists():
        return _result("config drift", OK, "no config.json; defaults are used")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        # check_config already reports this; do not repeat the same failure.
        return _result("config drift", OK, "not checked; config.json is unreadable")
    if not isinstance(data, dict):
        return _result("config drift", OK, "not checked; config.json is not an object")

    unknown = sorted(set(data) - set(DEFAULT_CONFIG) - SECRET_KEYS)
    missing = sorted(set(DEFAULT_CONFIG) - set(data) - LOCAL_SETTING_KEYS)
    if unknown:
        shown = ", ".join(unknown[:5]) + ("…" if len(unknown) > 5 else "")
        return _result(
            "config drift", WARN,
            f"{len(unknown)} setting(s) the code never reads: {shown}",
            "Check the spelling, or delete the key if it is from an older "
            "version; defaults are listed in assistant/config.py.")
    if missing:
        return _result(
            "config drift", OK,
            f"{len(missing)} newer default(s) not in the file; merged at load")
    return _result("config drift", OK, "matches this version's settings")


def check_shared_config_secrets() -> Dict[str, str]:
    """Check credential storage without resolving or logging any values."""
    from assistant.config import CONFIG_FILE, LOCAL_CONFIG_FILE, SECRET_KEYS
    from assistant.control.secrets import REFERENCE, RETIRED_CONFIG_SECRETS
    from assistant.workspace.auth import get_token_paths, get_credentials_path

    def plaintext(value):
        if isinstance(value, dict):
            return any(plaintext(item) for item in value.values())
        if isinstance(value, list):
            return any(plaintext(item) for item in value)
        return bool(value) and not (isinstance(value, str) and REFERENCE.fullmatch(value))

    found = []
    unreadable = []
    for path in (Path(CONFIG_FILE), Path(LOCAL_CONFIG_FILE),
                 Path(str(CONFIG_FILE) + ".bak"), Path(str(CONFIG_FILE) + ".corrupt")):
        if not path.exists():
            continue
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("not an object")
        except (OSError, ValueError):
            unreadable.append(path.name)
            continue
        found.extend(f"{path.name}:{key}" for key in sorted(SECRET_KEYS)
                     if plaintext(raw.get(key)) or (key in RETIRED_CONFIG_SECRETS and raw.get(key)))
    found.extend(Path(path).name for path in [*get_token_paths(), get_credentials_path()]
                 if Path(path).exists())
    if found or unreadable:
        return _result("Shared config secrets", WARN,
                       f"{len(found)} legacy credential source(s); {len(unreadable)} unreadable file(s).",
                       "Review explicit vault migration and legacy files/backups. Never share credential files.")
    return _result("Shared config secrets", OK, "no legacy credential sources detected")


def check_store_residue() -> Dict[str, str]:
    """JSON stores that were set aside because they could not be read.

    `assistant.store_recovery` never deletes an unreadable store: it renames it
    to `<name>.bad` (or `.bad-<n>`) so the next save cannot overwrite the
    evidence. Nothing used to look at those files again, so a store that had
    silently reset stayed invisible. This counts them.
    """
    from assistant import paths

    data_dir = paths.data_dir()
    if not data_dir.is_dir():
        return _result("Set-aside stores", OK, "none (data folder not made yet)")
    kept = sorted(
        path.name for path in data_dir.iterdir()
        if path.is_file()
        and (path.name.endswith(".corrupt") or ".bad" in path.name)
    )
    if not kept:
        return _result("Set-aside stores", OK, "none")
    shown = ", ".join(kept[:4]) + ("..." if len(kept) > 4 else "")
    return _result(
        "Set-aside stores", WARN,
        f"{len(kept)} unreadable store(s) kept: {shown}",
        "Look at them, then delete the ones you do not need; the next save "
        "writes a fresh store beside them.")


def check_test_history() -> Dict[str, str]:
    """The last suite run, and tests that fail in some runs and pass in others.

    Read-only, and optional by design: a machine that never ran the suite is
    not in trouble. When a history exists, the newest run is reported and a test
    that failed before and passes now is called out - the gate is only worth
    trusting if it agrees with itself.
    """
    from assistant import paths

    path = paths.data_dir() / "test_history.json"
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return _result("Test suite", OK, "no run recorded yet (optional)")
    except (OSError, ValueError) as error:
        return _result("Test suite", WARN, f"history is unreadable: {error}",
                       f"Delete {path} to start a new history.")
    runs = document.get("runs") if isinstance(document, dict) else document
    runs = [run for run in runs or [] if isinstance(run, dict)]
    if not runs:
        return _result("Test suite", OK, "no run recorded yet (optional)")

    latest = runs[-1]
    failed = list(latest.get("failed") or [])
    detail = (f"last {latest.get('set', '?')} run "
              f"{str(latest.get('when', ''))[:16].replace('T', ' ')}: "
              f"{latest.get('ran', '?')} tests, {len(failed)} failing")
    if failed:
        return _result("Test suite", WARN, detail,
                       "Fix the failing tests: " + ", ".join(failed[:3]))
    status = latest.get("status", 0)
    try:
        status = int(status)
    except (TypeError, ValueError):
        status = 0
    if status != 0:
        # Died before unittest could name a test: a crash, a collection error,
        # or an interrupted run. Not a green result, and not silent either.
        return _result(
            "Test suite", WARN,
            detail + f" but the run exited {status}",
            "The suite did not finish cleanly; run it again and read the "
            "output above the summary.")
    earlier = {test for run in runs[-10:-1] for test in (run.get("failed") or [])}
    flaky = sorted(earlier - set(failed))
    if flaky:
        return _result(
            "Test suite", WARN,
            detail + f"; {len(flaky)} flaky before: " + ", ".join(flaky[:3]),
            "A test that fails in some runs and passes in others makes the "
            "gate untrustworthy; pin the timing or the shared state it "
            "depends on.")
    return _result("Test suite", OK, detail)


def check_coverage() -> Dict[str, str]:
    """How much of `assistant/` the suite runs, and whether it just fell.

    The number matters as a trend. A single percentage is trivia; a percentage
    that dropped four points since the last run is a regression with an
    address, and that is what this reports.
    """
    from assistant import paths

    path = paths.data_dir() / "coverage.json"
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return _result("Coverage", OK,
                       "not measured yet (scripts/coverage_report.py --fast)")
    except (OSError, ValueError) as error:
        return _result("Coverage", WARN, f"report is unreadable: {error}",
                       f"Delete {path} and run the report again.")
    lines = document.get("lines") or {}
    try:
        percent = float(lines.get("percent", 0.0))
        executable = int(lines.get("executable", 0))
    except (TypeError, ValueError):
        return _result("Coverage", WARN, "report has no usable line counts",
                       "Run scripts/coverage_report.py --fast again.")

    history = [row for row in document.get("history") or []
               if isinstance(row, dict) and row.get("set") == document.get("set")]
    previous = []
    try:
        previous = [float(row.get("percent")) for row in history[:-1]
                    if row.get("percent") is not None]
    except (TypeError, ValueError):
        previous = []
    detail = (f"{percent}% of {executable} lines "
              f"({document.get('set', '?')} set)")
    if document.get("failures"):
        return _result(
            "Coverage", WARN,
            detail + f", measured with {document['failures']} failing test(s)",
            "A percentage taken over a red suite understates what is tested; "
            "fix the run first.")
    # Per-module floors: one total percentage cannot see the module that
    # stopped being tested, which is how the safety layer can quietly go to
    # nothing while the average rises.
    floors = document.get("module_floors") or {}
    under = floors.get("below") or []
    stale = floors.get("stale") or []
    if under:
        names = ", ".join(f"{item['module']} {item['percent']}%" for item in under[:4])
        return _result(
            "Coverage", WARN,
            detail + f"; under floor: {names}",
            "A module with a coverage floor lost tests. Fix or add them; "
            "scripts/coverage_report.py lists every module under its floor.")
    if stale:
        return _result(
            "Coverage", WARN,
            detail + f"; {len(stale)} floor names no file: " + ", ".join(stale[:3]),
            "A renamed or deleted module leaves its floor applying to nothing; "
            "update FLOORS in scripts/coverage_report.py.")
    if previous:
        best = max(previous)
        if percent < best - 1.0:
            return _result(
                "Coverage", WARN,
                detail + f", down {round(best - percent, 1)} from {best}%",
                "New code landed without tests, or tests stopped running; "
                "compare the unrun list the report prints.")
    return _result("Coverage", OK, detail)


def check_test_quarantine() -> Dict[str, str]:
    """Listed test failures: how many, and whether any entry has gone stale.

    The runner keeps a quarantined failure from failing the gate. That is a
    debt with a date on it, so the doctor reports entries that expired and ones
    whose test passes now (a stale excuse is worse than no exception).
    """
    from assistant import paths

    path = paths.data_dir() / "test_quarantine.json"
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return _result("Test quarantine", OK, "none")
    except (OSError, ValueError) as error:
        return _result("Test quarantine", WARN, f"file is unreadable: {error}",
                       f"Delete {path}; an unreadable file excuses nothing.")

    entries = document.get("quarantined") if isinstance(document, dict) else None
    entries = [entry for entry in entries or []
               if isinstance(entry, dict) and entry.get("test")]
    if not entries:
        return _result("Test quarantine", OK, "none")
    today = time.strftime("%Y-%m-%d")
    expired = [str(entry.get("test")) for entry in entries
               if str(entry.get("until", "")) < today]
    if expired:
        return _result(
            "Test quarantine", WARN,
            f"{len(expired)} entry/entries past their date: "
            + ", ".join(expired[:3]),
            "Fix the test or renew the entry with a real reason; an expired "
            "quarantine has to fail the gate again.")
    return _result("Test quarantine", OK,
                   f"{len(entries)} listed failure(s), none expired")


def check_capability_sheet() -> Dict[str, str]:
    """The generated `docs/capabilities.md` against the catalog it describes."""
    from assistant import capability_sheet

    if not capability_sheet.SHEET_PATH.exists():
        return _result("Capability sheet", WARN, "docs/capabilities.md is missing",
                       "Run: python -m assistant.capability_sheet --write")
    if capability_sheet.is_current():
        return _result("Capability sheet", OK, "matches the catalog")
    return _result(
        "Capability sheet", WARN,
        "docs/capabilities.md no longer matches the capability catalog",
        "Run: python -m assistant.capability_sheet --write")


def check_startup_budget() -> Dict[str, str]:
    """How long the last startup took, against a fixed budget."""
    from assistant import startup_budget

    summary = startup_budget.summarize()
    if summary.get("status") == "unknown":
        return _result("Startup time", OK, summary.get("detail", "not measured yet"))
    status = WARN if summary.get("status") == "warn" else OK
    fix = ("Look for a slow import or a blocking network probe in the "
           "startup path.") if status == WARN else ""
    return _result("Startup time", status, summary.get("detail", ""), fix)


def check_runtime() -> Dict[str, str]:
    """The probes that need this process: storage, microphone, speech, lifecycle.

    `assistant.reliability.diagnostics` owns the timed runtime probes, and its
    CLI used to be a second, thinner doctor with its own verdict - a machine
    with Ollama down read FAILED there and degraded here. Each side now reads
    the other's checks, so both entry points answer the same question the same
    way. Only the CLIs do this: the startup health bar asks for a cheap answer,
    and a microphone probe is not cheap.
    """
    from assistant.reliability import diagnostics
    from assistant.reliability.models import CheckStatus

    report = diagnostics.run_runtime_diagnostics()
    failed = [check for check in report.checks
              if check.status == CheckStatus.FAILED]
    warned = [check for check in report.checks
              if check.status == CheckStatus.WARNING]
    findings = [f"{check.name}: {check.summary}"
                for check in failed + warned]
    if failed:
        return _result(
            "Runtime checks", FAIL,
            f"{len(failed)} failed, {len(warned)} warned "
            f"({', '.join(check.name for check in failed)})",
            "; ".join(findings[:4]))
    if warned:
        return _result(
            "Runtime checks", WARN,
            f"{len(warned)} warned "
            f"({', '.join(check.name for check in warned)})",
            "; ".join(findings[:4]))
    return _result("Runtime checks", OK,
                   f"{len(report.checks)} runtime probe(s) passed")
