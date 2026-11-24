"""Per-command latency: how long each stage actually took, per command class.

The dashboard already shows model latency; this measures the whole voice
round trip so "VAVE feels slow" becomes a number you can point at:

- act: recognized text -> reply ready (the controller's execute path)
- speak: TTS start -> TTS finished (from the speech event hooks)

Samples are classified by how the request was served, judged by whether
any tool ran (journal knowledge is not needed here; the caller says so).
Kept in data/latency.json with percentiles per class; the doctor and the
Settings latency card read `summary()`.
"""
from __future__ import annotations

import json
import statistics
import threading
import time
from pathlib import Path

_lock = threading.Lock()
_MAX_SAMPLES = 400
_Classes = ("act", "speak")


def _store_path() -> Path:
    from assistant.config import get_setting
    data_dir = get_setting("vave_data_dir", "")
    base = Path(data_dir) if data_dir else (
        Path(__file__).resolve().parent.parent / "data")
    base.mkdir(parents=True, exist_ok=True)
    return base / "latency.json"


def _load() -> dict:
    try:
        document = json.loads(_store_path().read_text(encoding="utf-8"))
        if isinstance(document, dict):
            return document
    except Exception:
        pass
    return {}


def record_act(seconds: float, used_tools: bool) -> None:
    """One act-stage sample."""
    _record("act", seconds, "tools" if used_tools else "conversation")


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
            pass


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


def flagged(budget_seconds: float = 12.0) -> list:
    """Class keys whose p95 is over budget - the ones users feel."""
    return [key for key, stats in summary().items()
            if stats.get("p95", 0) > budget_seconds]
