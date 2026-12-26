"""The doctor's checks for the brain: Ollama, routing, quality, the ledger.

Moved out of doctor.py as-is: is the model config names pulled, does it
answer, where do the routes send each request, what does the ledger say about
latency and the cloud. They reach for the shared verdicts through
doctor_common; doctor re-exports every name here so its callers and tests do
not change at all.
"""
from __future__ import annotations

import importlib.util
import json
import os
import time
from pathlib import Path
from typing import Dict
import logging
logger = logging.getLogger(__name__)

from assistant.doctor_common import OK, WARN, FAIL, _result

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
    from assistant import model_selection
    verdict = model_selection.check_local_model_eligibility(model, purpose="text")
    if not verdict["eligible"]:
        return _result(
            "Brain inference", WARN,
            f"{model} was NOT probed: {verdict['reason']}",
            "Set llm_model_fast to an eligible <=3B local model (e.g. qwen2.5:3b).",
        )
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
    env_browsers_path = os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "").strip()
    if env_browsers_path and env_browsers_path != "0":
        candidates.append(Path(env_browsers_path))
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
    if state.get("mode") == "local_only":
        return _result("Free cloud brain", OK, state["detail"])
    if state.get("label") == "Needs account ID":
        return _result("Free cloud brain", WARN, state["detail"],
                       "Run `python -m assistant.cloud_setup --only cloudflare` to set cloudflare_account_id.")
    if state["connected"]:
        extras = []
        if state.get("tokens_today"):
            extras.append(f"{state['tokens_today']} tok today")
        if state.get("neurons_today"):
            extras.append(f"{state['neurons_today']:.0f} CF neurons")
        detail = state["detail"] + (f" ({', '.join(extras)})" if extras else "")
        if state.get("label") == "Unverified":
            return _result("Free cloud brain", WARN, detail,
                           "Run `python -m assistant.cloud_setup --test` to verify inference.")
        if state.get("backups"):
            return _result("Free cloud brain", OK, detail)
        return _result("Free cloud brain", OK, detail,
                       "Only one free provider is set up. Add another key so "
                       "running out of this one does not end the cloud brain.")
    return _result("Free cloud brain", WARN, state["detail"],
                   cloud_brain.SETUP_HINT)
