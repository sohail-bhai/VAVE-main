"""The desktop release gate: fixtures, live apps, and the model on demand.

Three kinds of results, kept apart in the report because they mean different
things and fail for different reasons:

* fixtures - the deterministic Windows fixtures: mocked screens that change
  under the task, an isolated Win32 fixture window, the OCR click route and
  the dialog-ownership matrix. No model, no user apps, no network. These are
  exactly what CI runs (scripts/run_tests.py runs the same modules), so a
  green fixture section here is the CI result on this machine.

* live apps - tests that drive real Windows applications on the real
  desktop: Notepad, its own Save As dialog, and a look-alike window from
  another process. These need a desktop session that is not busy being
  used - a window that steals focus mid-run fails the step rather than
  typing into it - so --skip-live leaves them out on machines without an
  idle desktop.

* real model - the Ollama tier, on demand: pass --model to run it. Ollama
  must be running and the model installed. When either is missing the gate
  says so plainly and fails, instead of leaving a test error nobody can
  read; nothing here silently skips what was asked for. The tier is warmed
  with one plain round trip first: it measures the model's choice among
  titles, not the disk's speed at loading it.

Usage::

    python scripts/run_desktop_gate.py                  # fixtures + live apps
    python scripts/run_desktop_gate.py --skip-live      # fixtures only
    python scripts/run_desktop_gate.py --model qwen2.5:3b   # + the model tier
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
# Run as a script from anywhere: the assistant package lives at the root, and
# the model tier's warm-up goes through it.
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# One entry per unittest target, with the sentence the report shows about it.
# A target may be a module or a single test class; the model tier runs one
# test so the fixtures and the model never share a result line.
FIXTURE_TARGETS = (
    ("tests.test_desktop_native.NativeDesktopGate",
     "a real Win32 fixture on an isolated desktop"),
    ("tests.test_desktop_execution.DesktopExecutionTests",
     "mocked windows that change under the task"),
    ("tests.test_netflix_playback.NetflixPlaybackTests",
     "Netflix phrases against changing screen fixtures"),
    ("tests.test_ocr_click",
     "the screenshot-OCR click route, fully mocked"),
    ("tests.test_notepad_workflow.DialogOwnershipTests",
     "a task's own dialog versus a look-alike"),
)

LIVE_TARGETS = (
    ("tests.test_notepad_workflow.NotepadWorkflowTests",
     "real Notepad: type a sentence, Save As, verify the file"),
)

MODEL_TARGET = ("tests.test_netflix_playback.NetflixPlaybackTests"
                ".test_real_model_chooses_between_eligible_titles_after_navigation")


# ---------------------------------------------------------------------------
# Running one target
# ---------------------------------------------------------------------------

def run_target(python: Path, target: str, env: dict, cwd: Path,
               timeout: float = 300.0) -> dict:
    """Run one unittest target in isolation and return its result row.

    A hung target is a failure here, not a hung gate: the gate exists to end
    with a report, so every run is bounded and whatever would not finish is
    named in the report as timed out.
    """
    runner = (
        "from assistant import paths; "
        "paths._install_writable_cache = False; "
        "import unittest; unittest.main(module=None)"
    )
    started = time.monotonic()
    try:
        process = subprocess.run(
            [str(python), "-c", runner, target],
            cwd=str(cwd), env=env,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as expired:
        partial = (expired.stdout or "") + (expired.stderr or "")
        if isinstance(partial, bytes):
            partial = partial.decode("utf-8", "replace")
        return {
            "target": target,
            "status": "FAIL",
            "tests": 0,
            "seconds": time.monotonic() - started,
            "output": f"timed out after {timeout:g}s; the target was stopped "
                      f"so the gate could still report\n{partial}",
        }
    elapsed = time.monotonic() - started
    output = (process.stdout or "") + (process.stderr or "")
    count = 0
    match = re.search(r"Ran (\d+) tests? in ", output)
    if match:
        count = int(match.group(1))
    failed = process.returncode != 0 or not re.search(r"^OK", output, re.MULTILINE)
    return {
        "target": target,
        "status": "FAIL" if failed else "PASS",
        "tests": count,
        "seconds": elapsed,
        "output": output,
    }


def run_group(python: Path, targets, env: dict, cwd: Path) -> list:
    return [run_target(python, target, env, cwd) for target, _ in targets]


# ---------------------------------------------------------------------------
# The model tier's preflight, in plain words
# ---------------------------------------------------------------------------

def ollama_preflight(model: str) -> str | None:
    """None when Ollama has the model, else the plain reason it does not.

    The point is the message: "the gate could not run" must say whether
    Ollama is not running or the model is not installed, and what to do
    about it, because both look identical from inside a test.
    """
    try:
        from assistant.config import get_setting
        url = str(get_setting("ollama_url", "http://localhost:11434"))
    except Exception:
        url = "http://localhost:11434"
    url = url.rstrip("/")

    try:
        with urlopen(f"{url}/api/tags", timeout=5) as response:
            document = json.load(response)
    except (URLError, OSError, ValueError) as error:
        return (f"Ollama is not answering at {url} ({error}). "
                f"Start it with 'ollama serve' and rerun.")

    names = [str(entry.get("name") or "")
             for entry in document.get("models", [])]
    wanted = str(model).strip().casefold()
    found = any(
        name == wanted or name == f"{wanted}:latest"
        or (":" not in wanted and name.startswith(f"{wanted}:"))
        for name in (n.casefold() for n in names)
    )
    if not found:
        available = ", ".join(sorted(names)) or "none"
        return (f"Ollama is running but the model '{model}' is not installed "
                f"(available: {available}). Get it with 'ollama pull {model}'.")
    return None


def warm_model(model: str, timeout: float = 120.0) -> str | None:
    """One round trip through the product's own model call, or why none came.

    The warm-up goes through assistant.ai_brain so the model is loaded the way
    the tier will ask for it - the same context size and options. Warming any
    other way loads the model at different settings, and Ollama then reloads
    it for the real request; the chooser's small budget reads that reload as a
    missing answer. The tier measures the model's choice among titles, not
    the disk's speed at loading it. None means the model answered.
    """
    try:
        from assistant import ai_brain, model_selection
        if not str(model or "").startswith("cloud:"):
            verdict = model_selection.check_local_model_eligibility(model, purpose="text")
            if not verdict["eligible"]:
                return (
                    f"the model '{model}' was not warmed: {verdict['reason']}"
                )
        reply = ai_brain.query_local_llm_chat(
            [{"role": "user", "content": "Reply with the word: ready"}],
            model=model, tools=False, timeout=timeout)
    except Exception as error:
        return (f"the model '{model}' did not answer a first round trip "
                f"({error}); check that Ollama can load it on this machine")
    content = str((reply or {}).get("content") or "").strip()
    if not content:
        return (f"the model '{model}' gave no answer on a first round trip "
                f"(a timeout or an empty reply); check that Ollama can load "
                f"it on this machine")
    return None


# ---------------------------------------------------------------------------
# The report
# ---------------------------------------------------------------------------

def _seconds(row: dict) -> str:
    return f"{row['seconds']:5.1f}s"


def build_section(title: str, note: str, rows: list, status: str, detail: str = "") -> str:
    lines = [f"{title}  [{status}]", f"  ({note})"]
    for row in rows:
        lines.append(f"    {row['status']:4}  {row['target']:<62}"
                     f" {row['tests']:>3} tests  {_seconds(row)}")
    if detail:
        for line in detail.splitlines():
            lines.append(f"    {line}")
    lines.append("")
    return "\n".join(lines)


def build_report(sections: list) -> str:
    """The three sections in one report, in a fixed order.

    The separation is the point: a fixture failure is a code defect, a live
    app failure is this machine's desktop, and a model failure is the local
    Ollama. A report that mixes them sends people to the wrong place.
    """
    bar = "=" * 72
    parts = [bar, "desktop release gate", bar]
    for section in sections:
        parts.append(build_section(**section))
    parts.append(bar)
    return "\n".join(parts)


def section_status(rows: list, skipped: str) -> str:
    if not rows:
        return skipped
    return "FAIL" if any(row["status"] == "FAIL" for row in rows) else "PASS"


def exit_code(sections: list) -> int:
    """Zero only when everything that ran passed and nothing asked was missing."""
    for section in sections:
        if section["status"] == "FAIL":
            return 1
    return 0


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(
        description="The desktop release gate: fixtures, live apps, and the "
                    "Ollama model tier on demand.")
    parser.add_argument("--model", default=None,
                        help="run the real-model tier with this Ollama model "
                             "(on demand; omit to leave it out)")
    parser.add_argument("--skip-live", action="store_true",
                        help="leave out the live app tier (machines without a "
                             "desktop session)")
    arguments = parser.parse_args()
    if os.name != "nt":
        parser.error("the desktop release gate requires Windows")
    # Console code pages cannot hold every character a test prints; a
    # replaced character must not take the report down with it.
    try:
        sys.stdout.reconfigure(errors="replace")
    except (AttributeError, ValueError):  # stdout may be a plain wrapper
        pass

    python = ROOT / "venv" / "Scripts" / "python.exe"
    if not python.exists():
        python = Path(sys.executable)

    with tempfile.TemporaryDirectory(prefix="vave-desktop-release-") as folder:
        environment = dict(os.environ, LOCALAPPDATA=folder, APPDATA=folder,
                           VAVE_DATA_DIR=folder)
        environment.pop("VAVE_DESKTOP_LIVE_MODEL", None)

        fixture_rows = run_group(python, FIXTURE_TARGETS, environment, ROOT)

        if arguments.skip_live:
            live_rows, live_detail = [], "skipped: --skip-live"
            live_status = "NOT RUN"
        else:
            live_rows = run_group(python, LIVE_TARGETS, environment, ROOT)
            live_detail = ""
            live_status = section_status(live_rows, "NOT RUN")

        if arguments.model is None:
            model_rows, model_detail = [], "on demand: pass --model to run it"
            model_status = "NOT RUN"
        else:
            problem = ollama_preflight(arguments.model) or warm_model(arguments.model)
            if problem:
                model_rows = []
                model_detail = (problem +
                                "\nNothing was run against a missing model.")
                model_status = "FAIL"
            else:
                model_env = dict(environment,
                                 VAVE_DESKTOP_LIVE_MODEL=arguments.model)
                model_rows = run_target(python, MODEL_TARGET, model_env, ROOT)
                model_rows = [model_rows]
                model_detail = ""
                model_status = section_status(model_rows, "NOT RUN")

    sections = [
        {"title": "fixtures", "status": section_status(fixture_rows, "NOT RUN"),
         "note": "deterministic; this is exactly what CI runs (run_tests.py)",
         "rows": fixture_rows, "detail": ""},
        {"title": "live apps", "status": live_status,
         "note": "real Windows applications on the real desktop",
         "rows": live_rows, "detail": live_detail},
        {"title": f"real model ({arguments.model or 'on demand'})",
         "status": model_status,
         "note": "the local Ollama tier; asked for with --model",
         "rows": model_rows, "detail": model_detail},
    ]
    report = build_report(sections)
    print(report)

    # A failure's own output last: the report says where to look, this is
    # what it says.
    for section in sections:
        for row in section["rows"]:
            if row["status"] == "FAIL":
                print(f"--- {row['target']} ---")
                print(row["output"])
    return exit_code(sections)


if __name__ == "__main__":
    raise SystemExit(main())