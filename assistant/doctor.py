"""Read-only self-checks: what works on this machine, and how to fix the rest.

`vave doctor` answers the questions that normally take a support conversation:
is the microphone stack installed, can Ollama be reached, is the model that
config.json names actually pulled, is Chromium there for browser work, is the
phone port free, is the safety data readable.

Nothing here starts the assistant, opens the microphone, launches a browser or
writes to any file. A check that cannot run says so instead of guessing.
"""

from __future__ import annotations

import importlib.util
import json
import os
import socket
import sqlite3
import sys
import time
from pathlib import Path
from typing import Dict, List
import logging

logger = logging.getLogger(__name__)

# The vocabulary and the checks live in their own modules (the same machine,
# the brain, this repo's own health). Every name is re-exported here, so
# callers and tests that reach for assistant.doctor.<name> see exactly what
# they always did - and the CHECKS list below binds them the way it always
# has.
from assistant.doctor_common import (  # noqa: E402,F401
    CORE_PACKAGES,
    MIN_PYTHON,
    OK,
    OPTIONAL_PACKAGES,
    PROJECT_ROOT,
    WARN,
    FAIL,
    _result,
)
from assistant.doctor_system import (  # noqa: E402,F401
    _package_check,
    check_config,
    check_control_db,
    check_data_dir,
    check_knowledge_folders,
    check_openclaw,
    check_packages,
    check_pending_approvals,
    check_phone_port,
    check_python,
    check_secret_key,
    check_speech_engine,
    check_tailscale,
    check_update,
    check_venv,
)
from assistant.doctor_brain import (  # noqa: E402,F401
    check_browser_engine,
    check_cloud_brain,
    check_latency,
    check_model_ledger,
    check_model_quality,
    check_model_routing,
    check_ollama,
    check_ollama_inference,
    check_usefulness,
    check_web_push,
)
from assistant.doctor_selftest import (  # noqa: E402,F401
    check_capability_sheet,
    check_config_drift,
    check_coverage,
    check_journal_health,
    check_runtime,
    check_shared_config_secrets,
    check_startup_budget,
    check_store_residue,
    check_test_history,
    check_test_quarantine,
)




CHECKS = [
    check_python,
    check_venv,
    check_config,
    check_config_drift,
    check_shared_config_secrets,
    check_store_residue,
    check_startup_budget,
    check_data_dir,
    check_control_db,
    check_secret_key,
    check_ollama,
    check_model_routing,
    check_model_quality,
    check_usefulness,
    check_latency,
    check_model_ledger,
    check_cloud_brain,
    check_speech_engine,
    check_pending_approvals,
    check_journal_health,
    check_test_history,
    check_test_quarantine,
    check_coverage,
    check_capability_sheet,
    check_browser_engine,
    check_web_push,
    check_openclaw,
    check_phone_port,
    check_tailscale,
    check_knowledge_folders,
    check_update,
]


def run_checks(include_packages: bool = True,
               include_inference: bool = False,
               include_runtime: bool = False) -> List[Dict[str, str]]:
    """Run every check. A check that explodes becomes a failed result.

    include_inference adds a live one-token completion probe - slower and
    network-touching, so it is opt-in (CLI doctor, Settings button,
    diagnostics), never the startup health path. include_runtime adds the
    timed probes from `reliability.diagnostics` (microphone, disk, storage,
    lifecycle) and is the CLI's job too, for the same reason.
    """
    results: List[Dict[str, str]] = []
    for check in CHECKS:
        try:
            results.append(check())
        except Exception as error:  # a broken check must not stop the report
            results.append(_result(check.__name__, FAIL, f"check crashed: {error}"))
    if include_inference:
        try:
            results.append(check_ollama_inference())
        except Exception as error:
            results.append(_result("Brain inference", FAIL,
                                   f"check crashed: {error}"))
    if include_runtime:
        try:
            results.append(check_runtime())
        except Exception as error:
            results.append(_result("Runtime checks", FAIL,
                                   f"check crashed: {error}"))
    if include_packages:
        try:
            results.extend(check_packages())
        except Exception as error:
            results.append(_result("packages", FAIL, f"check crashed: {error}"))
    # Cosmetic context, last so index-based expectations about real checks
    # keep holding.
    try:
        from assistant.crash_report import app_version
        results.append(_result("Assistant version", OK, app_version()))
    except Exception as error:
        results.append(_result("Assistant version", OK, f"unknown ({error})"))
    return results


def summarize(results: List[Dict[str, str]]) -> Dict[str, int]:
    counts = {OK: 0, WARN: 0, FAIL: 0}
    for item in results:
        counts[item["status"]] = counts.get(item["status"], 0) + 1
    return counts


_MARKS = {OK: "[ok]", WARN: "[warn]", FAIL: "[fail]"}


def format_report(results: List[Dict[str, str]]) -> str:
    lines = []
    for item in results:
        lines.append(f"{_MARKS.get(item['status'], '[?]'):<7} "
                     f"{item['name']}: {item['detail']}")
        if item.get("fix") and item["status"] != OK:
            lines.append(f"        fix: {item['fix']}")
    counts = summarize(results)
    verdict = "FAILED" if counts[FAIL] else "DEGRADED" if counts[WARN] else "HEALTHY"
    lines.append("")
    lines.append(f"{counts[OK]} ok, {counts[WARN]} warnings, {counts[FAIL]} failures ({verdict})")
    return "\n".join(lines)


def repair() -> List[str]:
    """Fix the safe, mechanical things a checkup found. Returns what it did.

    Deliberately narrow: it creates missing folders and a default config,
    prunes expired approvals, and moves a corrupt usage file aside. It never
    edits a setting, never touches notes or walkthroughs, and never deletes
    anything it cannot name. A checkup must stay safe on someone else's
    machine.
    """
    actions: List[str] = []
    from assistant import paths

    data_dir = paths.data_dir()
    if not data_dir.exists():
        try:
            data_dir.mkdir(parents=True, exist_ok=True)
            actions.append(f"created {data_dir}")
        except OSError as error:
            actions.append(f"could not create {data_dir}: {error}")

    from assistant.config import CONFIG_FILE
    config_path = CONFIG_FILE
    if not config_path.exists():
        try:
            from assistant.config import create_default_config
            create_default_config()
            actions.append("wrote a default config.json")
        except Exception as error:
            actions.append(f"could not write config.json: {error}")

    # Settings this version never reads: a typo'd key is accepted, saved, and
    # then silently ignored, so the feature it was meant to turn on stays off
    # with nothing to explain why. Removing it is mechanical, and save_config
    # keeps the previous file as config.json.bak first.
    if config_path.exists():
        try:
            from assistant.config import DEFAULT_CONFIG, SECRET_KEYS, save_config
            from assistant.config import _write_lock

            # Read and write under the same lock the settings writer takes: a
            # dashboard changing a setting at the same moment would otherwise
            # have its update replaced by this file. _write_lock (not the raw
            # file lock) because save_config nesting inside it is tracked.
            with _write_lock():
                raw = json.loads(config_path.read_text(encoding="utf-8"))
                unknown = (sorted(set(raw) - set(DEFAULT_CONFIG) - SECRET_KEYS)
                           if isinstance(raw, dict) else [])
                if unknown:
                    for key in unknown:
                        raw.pop(key, None)
                    save_config(raw)
                    shown = ", ".join(unknown[:5])
                    shown += "..." if len(unknown) > 5 else ""
                    actions.append(
                        f"dropped {len(unknown)} setting(s) this version never "
                        f"reads: {shown}")
        except (OSError, ValueError):
            pass  # check_config already reports an unreadable file
        except Exception as error:
            actions.append(f"could not clean config.json: {error}")

    from assistant import paths as _paths
    screenshots = _paths.state_root() / "assets" / "screenshots"
    if not screenshots.exists():
        try:
            screenshots.mkdir(parents=True, exist_ok=True)
            actions.append(f"created {screenshots}")
        except OSError as error:
            actions.append(f"could not create {screenshots}: {error}")

    try:
        from assistant import approvals
        before = len(approvals.entries())
        data = approvals._prune(approvals._load())
        after = len(data["entries"])
        if before != after:
            approvals._save(data)
            actions.append(f"pruned {before - after} expired approval(s)")
    except Exception as error:
        actions.append(f"could not prune approvals: {error}")

    try:
        from assistant import cloud_brain
        usage_path = cloud_brain._path()
        if usage_path.exists():
            try:
                json.loads(usage_path.read_text(encoding="utf-8"))
            except ValueError:
                broken = usage_path.with_suffix(".corrupt")
                os.replace(usage_path, broken)
                actions.append(f"moved a corrupt {usage_path.name} to {broken.name}")
    except Exception as error:
        actions.append(f"could not check the cloud usage file: {error}")

    for tmp_file in data_dir.glob("*.tmp"):
        try:
            tmp_file.unlink()
            actions.append(f"removed a stray {tmp_file.name}")
        except OSError:
            pass

    if not actions:
        actions.append("nothing needed fixing")
    return actions


def main(argv=None) -> int:
    """`vave doctor` output. ``--json`` is the machine-readable form, so a
    script or a support ticket can carry the same results without parsing
    coloured prose. ``--repair`` fixes what can be fixed safely first."""
    import argparse

    parser = argparse.ArgumentParser(prog="vave doctor",
                                     description="Read-only checkup")
    parser.add_argument("--json", action="store_true",
                        help="Print the same results as JSON.")
    parser.add_argument("--repair", action="store_true",
                        help="Fix missing folders and expired state, then check.")
    args = parser.parse_args(argv)

    repairs = repair() if args.repair else []
    # The CLI doctor is the full checkup: a person asked for it, so a few
    # seconds of live inference probe is the right price for catching a
    # brain that lists models but cannot run them.
    results = run_checks(include_inference=True, include_runtime=True)
    if args.json:
        print(json.dumps({"repairs": repairs, "results": results,
                          "summary": summarize(results)}, indent=2))
    else:
        if repairs:
            print("Repairs:")
            for action in repairs:
                print(f"  {action}")
            print("")
        print(format_report(results))
    return 1 if summarize(results)[FAIL] else 0


if __name__ == "__main__":
    raise SystemExit(main())
