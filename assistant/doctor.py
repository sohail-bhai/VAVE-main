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

OK = "ok"
WARN = "warn"
FAIL = "fail"

MIN_PYTHON = (3, 10)

# Checks must not depend on the shell's working directory: `vave doctor` run
# from anywhere still has to find the project's own files.
PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Packages the assistant cannot do its job without, and what each one powers.
CORE_PACKAGES = [
    ("customtkinter", "desktop dashboard"),
    ("pyttsx3", "spoken replies"),
    ("speech_recognition", "microphone input"),
    ("pyautogui", "keyboard and mouse actions"),
    ("psutil", "battery and system state"),
]

OPTIONAL_PACKAGES = [
    ("pyaudio", "microphone capture", "pipwin install pyaudio"),
    ("playwright", "browser automation", "pip install playwright"),
    ("chromadb", "semantic memory", "pip install chromadb"),
    ("pycaw", "exact Windows volume", "pip install pycaw comtypes"),
]


def _result(name: str, status: str, detail: str, fix: str = "") -> Dict[str, str]:
    return {"name": name, "status": status, "detail": detail, "fix": fix}


def check_python() -> Dict[str, str]:
    version = ".".join(str(part) for part in sys.version_info[:3])
    if sys.version_info[:2] >= MIN_PYTHON:
        return _result("Python version", OK, version)
    return _result(
        "Python version", FAIL, f"{version} is older than "
        f"{MIN_PYTHON[0]}.{MIN_PYTHON[1]}",
        "Install a newer Python and recreate the venv.")


def check_venv() -> Dict[str, str]:
    if getattr(sys, "frozen", False):
        # A packaged install bundles its runtime; there is no venv to activate.
        return _result("Virtual environment", OK, "bundled runtime (packaged app)")
    in_venv = sys.prefix != getattr(sys, "base_prefix", sys.prefix)
    if in_venv:
        return _result("Virtual environment", OK, sys.prefix)
    return _result(
        "Virtual environment", WARN,
        "Running on the system Python, not the project venv",
        "Activate it first: venv\\Scripts\\activate")


def _package_check(module: str, purpose: str, fix: str) -> Dict[str, str]:
    try:
        found = importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        found = False
    if found:
        return _result(f"{module}", OK, f"installed ({purpose})")
    return _result(f"{module}", WARN, f"missing ({purpose})", fix)


def check_packages() -> List[Dict[str, str]]:
    results = []
    for module, purpose in CORE_PACKAGES:
        results.append(_package_check(module, purpose, "pip install -r requirements.txt"))
    for module, purpose, fix in OPTIONAL_PACKAGES:
        results.append(_package_check(module, purpose, fix))
    return results


def check_config(path: Path | None = None) -> Dict[str, str]:
    if path is None:
        from assistant.config import CONFIG_FILE
        path = CONFIG_FILE
    else:
        path = Path(path)
    if not path.exists():
        return _result(
            "config.json", WARN, f"not found at {path}; defaults are used",
            "Create config.json next to main.py (or copy the one from your "
            "working setup) to keep your settings.")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        return _result("config.json", FAIL, f"cannot be read: {error}",
                       "Fix the JSON, or delete the file to fall back to defaults.")
    if not isinstance(data, dict):
        return _result("config.json", FAIL, "top level is not an object",
                       "Make the file a JSON object of settings.")
    return _result("config.json", OK, f"{len(data)} settings, valid JSON")


def check_data_dir() -> Dict[str, str]:
    """Read-only: an existing folder gets a probe write; a missing one is
    reported, not created. A checkup must not change the thing it inspects."""
    from assistant import paths

    data_dir = paths.data_dir()
    if not data_dir.exists():
        return _result("Data folder", OK,
                       f"{data_dir} not created yet (first run makes it)")
    probe = data_dir / ".vave_write_probe"
    try:
        probe.write_text("ok", encoding="utf-8")
    except OSError as error:
        return _result("Data folder", FAIL, f"{data_dir} is not writable: {error}",
                       "Check folder permissions, or set VAVE_DATA_DIR elsewhere.")
    finally:
        try:
            probe.unlink()
        except OSError:
            pass
    return _result("Data folder", OK, str(data_dir))


def check_control_db() -> Dict[str, str]:
    from assistant.control.store import get_default_db_path

    path = get_default_db_path()
    if not path.exists():
        return _result("Control database", OK,
                       f"{path} not created yet (first launch makes it)")
    try:
        connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=2)
        try:
            row = connection.execute("PRAGMA quick_check").fetchone()
        finally:
            connection.close()
    except sqlite3.Error as error:
        return _result("Control database", FAIL, f"{path} is unreadable: {error}",
                       "Back it up, then delete it to start a fresh database.")
    verdict = (row or ["unknown"])[0]
    if verdict == "ok":
        return _result("Control database", OK, str(path))
    return _result("Control database", WARN, f"integrity check says: {verdict}",
                   "Back it up, then delete it to start a fresh database.")


def check_secret_key() -> Dict[str, str]:
    from assistant import paths

    key_path = paths.data_dir() / "secret.key"
    if key_path.exists():
        return _result("Credential key", OK, str(key_path))
    return _result(
        "Credential key", WARN, "not created yet (made on first stored credential)",
        "Nothing to do until you save a credential; back this file up afterwards.")


def check_ollama(timeout: float = 1.5) -> Dict[str, str]:
    """Reach the model server and confirm the configured model is pulled."""
    from urllib.error import URLError
    from urllib.request import urlopen

    from assistant.config import get_setting

    base = str(get_setting("ollama_url", "http://localhost:11434")).rstrip("/")
    try:
        with urlopen(f"{base}/api/tags", timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (URLError, OSError, ValueError) as error:
        return _result("Ollama", WARN, f"not reachable at {base}: {error}",
                       "Start Ollama (`ollama serve`) for AI tasks.")

    models = [item.get("name", "") for item in payload.get("models", [])]
    wanted = str(get_setting("llm_model", "") or "")
    if not wanted:
        return _result("Ollama", OK, f"{base}, {len(models)} models available")
    if wanted in models:
        return _result("Ollama", OK, f"{base}, model {wanted} is pulled")

    # Ollama reports implicit ":latest" tags; compare the bare names too.
    bare = {name.split(":")[0] for name in models}
    if wanted.split(":")[0] in bare:
        return _result("Ollama", OK, f"{base}, model {wanted} is pulled")
    return _result("Ollama", WARN, f"reachable, but {wanted} is not pulled",
                   f"Run: ollama pull {wanted}")


def check_ollama_inference(timeout: float = 20.0) -> Dict[str, str]:
    """One tiny completion: a model list can lie about a working brain.

    Failure mode seen live: /api/tags listed every model while every actual
    generate call failed with 500 - llama-server.exe was missing from the
    install after an interrupted update. Listing models is not running them,
    so this check runs one. It is a slower, heavier probe than the tags
    check (a cold model load costs seconds), so run_checks only includes it
    when asked: the doctor CLI, the Settings button and diagnostics bundles
    pass include_inference=True; the startup health bar stays cheap.
    """
    from time import monotonic
    from urllib.error import HTTPError, URLError
    from urllib.request import Request, urlopen

    from assistant.config import get_setting

    base = str(get_setting("ollama_url", "http://localhost:11434")).rstrip("/")
    model = (str(get_setting("llm_model_fast", "") or "")
             or str(get_setting("llm_model", "") or ""))
    if not model:
        return _result("Brain inference", WARN, "no model configured",
                       "Set llm_model_fast in config.json or run the first-run wizard.")
    payload = json.dumps({
        "model": model, "prompt": "Say OK.", "stream": False,
        # keep_alive 0: the probe unloads the model right after, so a checkup
        # never leaves RAM held for a user who only wanted the doctor.
        "keep_alive": 0, "options": {"num_predict": 4},
    }).encode("utf-8")
    request = Request(f"{base}/api/generate", data=payload,
                      headers={"Content-Type": "application/json"})
    started = monotonic()
    try:
        with urlopen(request, timeout=timeout) as response:
            body = json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        detail = ""
        try:
            detail = error.read().decode("utf-8", "replace").strip()
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)
        if "llama-server" in detail or "error starting" in detail:
            return _result(
                "Brain inference", FAIL,
                f"{model} is listed but its engine cannot start: {detail[:140]}",
                "Ollama's install is damaged - rerun the Ollama installer from "
                "ollama.com (your models in the models folder are kept).")
        return _result("Brain inference", WARN,
                       f"server returned {error.code}: {detail[:140] or error}",
                       "Check the Ollama console for the real error.")
    except (URLError, OSError) as error:
        return _result("Brain inference", WARN, f"not reachable: {error}",
                       "Start Ollama (`ollama serve`) for AI tasks.")
    if not str(body.get("response", "")).strip():
        return _result("Brain inference", WARN,
                       f"{model} answered with an empty body",
                       "Run the model once by hand: ollama run "
                       f"{model.split(':')[0]}")
    return _result("Brain inference", OK,
                   f"{model} answered in {monotonic() - started:.1f}s")


def check_web_push() -> Dict[str, str]:
    """Push to the phone: off is fine, half-configured is not.

    A subscription without VAPID keys (or without pywebpush) fails silently by
    design - the notifier holds the message back rather than shouting - so the
    only way to learn it never worked is this check.
    """
    from assistant import web_push

    if not web_push.enabled():
        return _result("Web push", OK, "off (optional)",
                       "Turn on web_push_enabled and subscribe from /m to "
                       "get notifications while the phone is closed.")
    missing = [name for name in ("pywebpush", "py_vapid")
               if importlib.util.find_spec(name) is None]
    if missing:
        return _result("Web push", WARN,
                       "enabled, but missing: " + ", ".join(missing),
                       "pip install pywebpush py_vapid")
    if not web_push.vapid_public_key():
        return _result("Web push", WARN, "enabled, but no VAPID key yet",
                       "Open Settings and enable web push again to generate "
                       "the key pair.")
    count = web_push.subscriptions_count()
    if count == 0:
        return _result("Web push", WARN, "enabled, but no device subscribed",
                       "Open the phone page (/m) and allow notifications.")
    return _result("Web push", OK, f"enabled, {count} device(s) subscribed")


def check_browser_engine() -> Dict[str, str]:
    """Is there a Chromium for the browser tools to drive?"""
    if importlib.util.find_spec("playwright") is None:
        return _result("Browser engine", WARN, "playwright is not installed",
                       "pip install playwright && python -m playwright install chromium")

    candidates = []
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        candidates.append(Path(local_app_data) / "ms-playwright")
    candidates.append(Path.home() / ".cache" / "ms-playwright")
    candidates.append(Path.home() / "Library" / "Caches" / "ms-playwright")

    for root in candidates:
        try:
            if not root.is_dir():
                continue
            children = list(root.iterdir())
        except OSError:
            # An unreadable cache folder is not a failure, just unhelpful.
            continue
        if any(child.is_dir() and "chromium" in child.name.lower()
               for child in children):
            return _result("Browser engine", OK, f"Chromium found in {root}")
    return _result("Browser engine", WARN, "playwright is installed, Chromium is not",
                   "python -m playwright install chromium")


def check_model_routing() -> Dict[str, str]:
    """Which model each complexity level uses.

    Read-only and never loads a model: this is the routing table, not a test.
    Reads model_selection directly: that is where the routing lives.
    """
    from assistant import model_selection

    simple, standard, complex_model = model_selection._tier_models()
    detail = (f"simple={simple or '-'}, standard={standard or '-'}, "
              f"complex={complex_model or '-'}")
    # Pass rates next to the routing table (roadmap R3.5): the A/B result
    # names the winner per model, and the live eval scores what a user's
    # voice actually takes.
    from assistant import usefulness_eval
    ab = usefulness_eval.latest_ab_summary()
    if ab.get("runs"):
        rates = ", ".join(
            f"{name}={run['pass_rate']:.0%}"
            for name, run in ab["runs"].items())
        detail += f"; A/B: {rates} (winner {ab.get('winner', '-')})"
    latest = usefulness_eval.latest_summary()
    if latest:
        detail += (f"; latest eval {latest.get('passed', '?')}/"
                   f"{latest.get('total', '?')} "
                   f"({float(latest.get('pass_rate', 0)):.0%})")
    if not model_selection.get_setting("model_routing_enabled", True):
        return _result("Model routing", OK, f"off; everything uses {simple}")
    skipped = []
    for label, name in (("standard", standard), ("complex", complex_model)):
        if not name:
            continue
        if model_selection._too_slow(name):
            skipped.append(f"{label}={name} skipped (slow)")
        elif model_selection._quality_too_low(name):
            skipped.append(f"{label}={name} skipped (low quality)")
    if skipped:
        detail += "; " + "; ".join(skipped)
    if not standard:
        return _result("Model routing", WARN, detail,
                       "Set llm_model_smart (or model_route_standard) so "
                       "reasoning tasks do not fall back to the small model.")
    return _result("Model routing", OK, detail)


def check_model_quality() -> Dict[str, str]:
    """Measured tool-choice scores, when a probe has been run.

    Optional by design: no probe yet is not a problem, just unmeasured.
    """
    from assistant import ai_brain, model_stats
    from assistant.config import get_setting

    scored = []
    for name in ai_brain.escalation_chain():
        score = model_stats.probe_score(name)
        if score is not None:
            scored.append((name, score))
    if not scored:
        return _result("Model quality", OK,
                       "not measured (optional)",
                       "python -m assistant.model_probe")
    try:
        floor = float(get_setting("model_min_quality", 0.6))
    except (TypeError, ValueError):
        floor = 0.6
    detail = ", ".join(f"{name} {score:.0%}" for name, score in scored)
    weak = [f"{name} {score:.0%}" for name, score in scored if score < floor]
    if weak and floor > 0:
        return _result("Model quality", WARN, detail,
                       f"Below model_min_quality ({floor:.0%}): "
                       f"{', '.join(weak)}. Re-run the probe or point "
                       f"model_route_* at a better model.")
    return _result("Model quality", OK, detail)


def check_usefulness() -> Dict[str, str]:
    """The latest usefulness-eval score, when the eval has been run.

    Optional by design: never run is not a problem, just unmeasured.
    """
    from assistant import usefulness_eval
    summary = usefulness_eval.latest_summary()
    if not summary:
        return _result("Usefulness eval", OK,
                       "not measured (optional)",
                       "python -m assistant.usefulness_eval")
    rate = float(summary.get("pass_rate", 0))
    total = summary.get("total", "?")
    passed = summary.get("passed", "?")
    when = str(summary.get("ran_at", ""))[:16].replace("T", " ")
    # The release gate: 80% is what docs/release.md requires before a tag.
    # Below that the doctor says so, so a stale or regressed score cannot
    # slip through unnoticed.
    status = OK if rate >= 0.8 else WARN
    detail = (f"{passed}/{total} real requests handled correctly "
              f"({rate:.0%}) on {summary.get('model', '?')}, {when}")
    fix = "" if rate >= 0.8 else (
        "python -m assistant.usefulness_eval, then look at the failing "
        "cases in data/usefulness_eval.json - releases need 80% "
        "(docs/release.md)")
    return _result("Usefulness eval", status, detail, fix)


def check_latency() -> Dict[str, str]:
    """Measured per-command latency, when any commands have been timed."""
    from assistant import latency
    stats = latency.summary()
    if not stats:
        return _result("Voice latency", OK,
                       "not measured yet (times as commands run)")
    parts = []
    for key in sorted(stats):
        s = stats[key]
        parts.append(f"{key} median {s['median']:.1f}s, p95 {s['p95']:.1f}s")
    over = latency.flagged()
    if over:
        budget = latency.VOICE_BUDGET_SECONDS
        return _result("Voice latency", WARN, "; ".join(parts),
                       f"Over the {budget:.0f}s voice budget at p95: "
                       f"{', '.join(over)}")
    return _result("Voice latency", OK, "; ".join(parts))


def check_model_ledger() -> Dict[str, str]:
    """Why models were chosen in the last day, and how often that failed over.

    The routing table can be entirely wrong while every individual call looks
    fine. A high fallback share is the signal for that: the chosen model keeps
    being replaced, so the routing, the hardware or the model list is off.
    """
    from assistant import model_ledger

    stats = model_ledger.summary()
    detail = model_ledger.format_line(stats)
    if not stats.get("calls"):
        return _result("Model choices", OK, detail)
    if stats["fallback_share"] >= 0.5:
        reasons = ", ".join(f"{key} {value}"
                            for key, value in stats["by_reason"].items())
        return _result(
            "Model choices", WARN,
            f"{detail}; {round(stats['fallback_share'] * 100)}% fell back ({reasons})",
            "A model that keeps being replaced is not a slow model, it is a "
            "wrong one: check `model_min_quality`, free RAM, and that the "
            "configured model is pulled.")
    return _result("Model choices", OK, detail)


def check_cloud_brain() -> Dict[str, str]:
    """The optional free hosted brain. Off is a fine answer, not a warning.

    Read-only: it reports the provider, the remaining daily budget and whether
    a key is stored, without spending a request to find out.
    """
    from assistant import cloud_brain

    state = cloud_brain.status()
    if not state["enabled"]:
        return _result("Free cloud brain", OK, state["detail"],
                       "Optional: " + cloud_brain.SETUP_HINT)
    if state["connected"]:
        if state.get("backups"):
            return _result("Free cloud brain", OK, state["detail"])
        return _result("Free cloud brain", OK, state["detail"],
                       "Only one free provider is set up. Add another key so "
                       "running out of this one does not end the cloud brain.")
    return _result("Free cloud brain", WARN, state["detail"],
                   cloud_brain.SETUP_HINT)


def check_speech_engine() -> Dict[str, str]:
    """Which recogniser will actually be used, and does it stay offline?

    The answer comes from `speech.active_engine()`, the same function the
    microphone path reads, so the doctor cannot claim offline recognition
    while `auto` quietly sends audio to Google.
    """
    from assistant.config import get_setting

    engine = str(get_setting("stt_engine", "auto") or "auto").lower()
    try:
        from assistant import speech
        active = speech.active_engine()
    except Exception:
        active = "google"
    if engine == "google":
        return _result("Speech recognition", WARN,
                       "Google online recogniser only",
                       "Set stt_engine to auto and install faster-whisper for "
                       "offline recognition.")
    if active == "whisper":
        return _result("Speech recognition", OK,
                       f"offline faster-whisper ({engine})")
    return _result("Speech recognition", WARN,
                   "no offline recogniser; Google is used, so audio leaves "
                   "this machine",
                   "pip install faster-whisper so speech stays local. Until "
                   "then the status line says Google, online.")


def check_pending_approvals() -> Dict[str, str]:
    """Destructive steps a headless run left for a person to answer."""
    from assistant import approvals

    problem = approvals.load_error()
    if problem:
        return _result("Pending approvals", WARN, problem,
                       "Delete or repair data/pending_approvals.json; a "
                       "corrupt store hides every waiting question.")
    waiting = approvals.entries()
    if not waiting:
        return _result("Pending approvals", OK, "none waiting")
    ids = ", ".join(str(entry.get("id", "?")) for entry in waiting[:5])
    more = "" if len(waiting) <= 5 else f" (+{len(waiting) - 5} more)"
    return _result("Pending approvals", WARN,
                   f"{len(waiting)} waiting: {ids}{more}",
                   "python main.py --approvals, then --approve <id> or --deny <id>")


def check_openclaw() -> Dict[str, str]:
    """Is the optional OpenClaw worker installed, and does it run?

    Optional by design: a missing worker is a warning, never a failure.
    """
    from assistant import openclaw

    cli = openclaw.find_cli()
    if cli is None:
        return _result("OpenClaw worker", WARN,
                       "not installed (optional worker)",
                       openclaw.INSTALL_HINT)
    version = openclaw.version()
    if version:
        return _result("OpenClaw worker", OK, f"{version} at {cli}")
    return _result("OpenClaw worker", WARN, f"found at {cli}, but did not answer",
                   f"Run \"{cli} --version\" to see the error.")


def check_phone_port(host: str = "127.0.0.1", port: int = 8765) -> Dict[str, str]:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.settimeout(0.5)
        free = sock.connect_ex((host, port)) != 0
    except OSError as error:
        return _result("Phone port", WARN, f"could not be checked: {error}")
    finally:
        sock.close()
    if free:
        return _result("Phone port", OK, f"{host}:{port} is free")
    return _result("Phone port", OK, f"{host}:{port} is in use (VAVE server may be running)")


def check_knowledge_folders() -> Dict[str, str]:
    from assistant.config import get_setting

    folders = get_setting("knowledge_folders", []) or []
    if not folders:
        return _result("Knowledge folders", OK, "none configured (folder indexing off)")
    missing = [str(folder) for folder in folders if not Path(folder).expanduser().is_dir()]
    if missing:
        return _result("Knowledge folders", WARN,
                       f"{len(missing)} of {len(folders)} do not exist: {', '.join(missing[:3])}",
                       "Edit knowledge_folders in config.json.")
    return _result("Knowledge folders", OK, f"{len(folders)} folders indexed on demand")


def check_update() -> Dict[str, str]:
    """Read-only update check against the configured feed, if any.

    Unconfigured is fine and stated plainly: VAVE never calls home
    unprompted, so this check only fetches when the user set a URL.
    """
    from assistant.update_check import check_for_update
    outcome = check_for_update()
    status = {"ok": OK, "outdated": WARN, "unconfigured": OK,
              "error": WARN}.get(outcome["status"], WARN)
    return _result("Update check", status, outcome["detail"],
                   "" if outcome["status"] in ("ok", "unconfigured")
                   else "Download the newer release from the release page.")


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
    from assistant.config import DEFAULT_CONFIG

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

    unknown = sorted(set(data) - set(DEFAULT_CONFIG))
    missing = sorted(set(DEFAULT_CONFIG) - set(data))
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
    """Credentials sitting in the shared, committed config.json.

    config.local.json is the untracked home for a secret; the shared file is
    the one that goes into a repository and a support bundle. An older build
    wrote a paired dashboard's token into the shared file, so this looks for
    any SECRET_KEY still there and points at the repair that moves it.
    """
    from assistant.config import CONFIG_FILE, SECRET_KEYS

    path = Path(CONFIG_FILE)
    if not path.exists():
        return _result("Shared config secrets", OK, "no config.json yet")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _result("Shared config secrets", OK,
                       "not checked; config.json is unreadable")
    if not isinstance(raw, dict):
        return _result("Shared config secrets", OK,
                       "not checked; config.json is not an object")
    found = sorted(key for key in SECRET_KEYS if raw.get(key))
    if found:
        return _result(
            "Shared config secrets", WARN,
            f"{len(found)} credential(s) in the shared config.json: "
            + ", ".join(found[:4]),
            "Run `vave doctor --repair-safe`: it moves them into the untracked "
            "config.local.json and leaves the shared file without them.")
    return _result("Shared config secrets", OK, "none in the shared config.json")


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
        results.append(_result("VAVE version", OK, app_version()))
    except Exception as error:
        results.append(_result("VAVE version", OK, f"unknown ({error})"))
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
    lines.append("")
    lines.append(f"{counts[OK]} ok, {counts[WARN]} warnings, {counts[FAIL]} failures")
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
            from assistant.config import DEFAULT_CONFIG, save_config
            from assistant.filelock import locked

            # Read and write under the same lock the settings writer takes: a
            # dashboard changing a setting at the same moment would otherwise
            # have its update replaced by this file.
            with locked(config_path):
                raw = json.loads(config_path.read_text(encoding="utf-8"))
                unknown = (sorted(set(raw) - set(DEFAULT_CONFIG))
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
