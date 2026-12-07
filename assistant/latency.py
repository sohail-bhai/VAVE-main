"""Per-command latency: how long each stage actually took, per command class.

The dashboard already shows model latency; this measures the whole voice
round trip so "VAVE feels slow" becomes a number you can point at:

- act: recognized text -> reply ready (the controller's execute path)
- stt: microphone opened -> text recognized (or gave up), per attempt
- brain: model loop entered -> reply ready (skips fast-path answers)
- cold: process start -> dashboard ready, one sample per launch
- speak: TTS start -> TTS finished (from the speech event hooks)

Samples are classified by how the request was served, judged by whether
any tool ran (journal knowledge is not needed here; the caller says so).
Kept in data/latency.json with percentiles per class; the doctor and the
Settings latency card read `summary()`.
"""
from __future__ import annotations

import json
import os
import statistics
import threading
import time
from pathlib import Path

from assistant import store_recovery
import logging

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_MAX_SAMPLES = 400
_Classes = ("act", "speak")


def _store_path() -> Path:
    from assistant.config import get_setting
    # The environment variable is what the test suite and a relocated install
    # set; the setting is the older, optional override. Both are honoured, and
    # the env wins so tests never write the user's real telemetry.
    data_dir = os.environ.get("VAVE_DATA_DIR") or get_setting("vave_data_dir", "")
    if data_dir:
        base = Path(data_dir)
    else:
        from assistant import paths
        base = paths.data_root()
    base.mkdir(parents=True, exist_ok=True)
    return base / "latency.json"


def _load() -> dict:
    document = store_recovery.read_json(_store_path(), {})
    return document if isinstance(document, dict) else {}


def record_act(seconds: float, used_tools: bool | None = None) -> None:
    """One act-stage sample. The command router has no tool-use result."""
    command_class = {None: "command", True: "tools", False: "conversation"}
    _record("act", seconds, command_class[used_tools])


def record_stt(seconds: float, got_text: bool) -> None:
    """One listen-stage sample: how long until text (or silence)."""
    _record("stt", seconds, "heard" if got_text else "empty")


def record_brain(seconds: float, used_tools: bool) -> None:
    """One brain-stage sample (model loop only, not fast-path answers)."""
    _record("brain", seconds, "tools" if used_tools else "conversation")


def record_cold_start(seconds: float) -> None:
    """One cold-start sample: process start -> dashboard ready."""
    _record("cold", seconds, "start")


def record_speak(seconds: float) -> None:
    """One speak-stage sample (TTS duration)."""
    _record("speak", seconds, "speech")


def _record(stage: str, seconds: float, command_class: str) -> None:
    if not isinstance(seconds, (int, float)) or seconds < 0:
        return
    with _lock:
        document = _load()
        key = f"{stage}:{command_class}"
        samples = document.get(key, [])
        samples.append({"t": time.time(), "s": round(float(seconds), 3)})
        document[key] = samples[-_MAX_SAMPLES:]
        document["updated"] = time.time()
        try:
            _store_path().write_text(json.dumps(document), encoding="utf-8")
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)


def _percentiles(samples: list) -> dict:
    values = sorted(s["s"] for s in samples)
    if not values:
        return {}
    def pct(fraction):
        index = min(len(values) - 1, max(0, int(round(fraction * (len(values) - 1)))))
        return round(values[index], 2)
    return {
        "count": len(values),
        "median": statistics.median(values),
        "p95": pct(0.95),
        "max": values[-1],
    }


def summary() -> dict:
    """{key: {count, median, p95, max}} for the doctor and the dashboard."""
    with _lock:
        document = _load()
    out = {}
    for key, samples in document.items():
        if key in ("updated",):
            continue
        if isinstance(samples, list) and samples:
            out[key] = _percentiles(samples)
    return out


# R5.1 sets the target: the common commands answer in under 8 s at p95.
# Keeping the number here (rather than only in a doc) is what lets the doctor
# fail the claim instead of quietly hoping for it.
VOICE_BUDGET_SECONDS = 8.0

# Speech-to-text is never judged: its number includes however long the user
# spent thinking before speaking, which is not VAVE's latency.
STAGE_BUDGETS = {"act": VOICE_BUDGET_SECONDS, "brain": VOICE_BUDGET_SECONDS,
                 "speak": 10.0, "cold": 10.0}


def flagged(budget_seconds: float = VOICE_BUDGET_SECONDS) -> list:
    """Stage keys whose p95 is over budget - the ones users feel.

    Per-stage budgets instead of one flat number: a listen that took 9 s
    often means the user thought for 9 s, not that VAVE is slow, so the
    stt stages are never flagged. `stt:empty` and `stt:heard` both include
    that wait-for-speech wall time; they inform, they do not judge.
    """
    budgets = dict(STAGE_BUDGETS, act=budget_seconds, brain=budget_seconds)
    return [key for key, stats in summary().items()
            if key.split(":")[0] in budgets
            and stats.get("p95", 0) > budgets[key.split(":")[0]]]
