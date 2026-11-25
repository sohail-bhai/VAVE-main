"""How long each local model actually takes.

A latency table is only useful if it is measured. Every completed Ollama chat
call records its wall-clock time here, and the Settings page reads the same
numbers back. Nothing is estimated and no model is compared unless it ran.

The file lives in the data directory (``data/model_stats.json``), so
TEJAS_DATA_DIR isolates it in tests.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Dict, List

MAX_SAMPLES = 60
_lock = threading.Lock()


def _path() -> Path:
    override = os.environ.get("TEJAS_DATA_DIR")
    base = Path(override) if override else Path(__file__).resolve().parent.parent / "data"
    return base / "model_stats.json"


def _load() -> Dict[str, Dict[str, object]]:
    """Every well-formed entry. A hand-edited or truncated file is skipped
    rather than crashing the Settings table."""
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    clean: Dict[str, Dict[str, object]] = {}
    for name, entry in data.items():
        if not isinstance(entry, dict):
            continue
        samples = entry.get("samples")
        if samples is not None and not isinstance(samples, list):
            continue
        clean[str(name)] = entry
    return clean


def _save(data: Dict[str, Dict[str, object]]) -> None:
    path = _path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        # Statistics are never worth breaking a reply over.
        pass


def record(model: str, seconds: float, ok: bool = True) -> None:
    """Add one call's duration for a model."""
    name = str(model or "unknown")
    try:
        seconds = max(0.0, float(seconds))
    except (TypeError, ValueError):
        return
    from assistant.file_lock import locked
    with _lock, locked(_path()):
        # Re-read inside the lock so a second process's samples are kept.
        data = _load()
        entry = data.setdefault(name, {"samples": [], "failures": 0})
        if not isinstance(entry, dict):
            entry = {"samples": [], "failures": 0}
            data[name] = entry
        samples = list(entry.get("samples") or [])
        # Sub-50ms "calls" never reached the model (an instant connection or
        # load error). Stored as samples they drowned real durations and made a
        # 113s model look fast to routing; the failure count still records them.
        cleaned = []
        for value in samples:
            try:
                if float(value) >= 0.05:
                    cleaned.append(value)
            except (TypeError, ValueError):
                continue
        samples = cleaned
        if seconds >= 0.05:
            samples.append(round(seconds, 2))
        entry["samples"] = samples[-MAX_SAMPLES:]
        if not ok:
            entry["failures"] = int(entry.get("failures", 0)) + 1
        _save(data)


def table() -> List[Dict[str, object]]:
    """One row per model, slowest average first, with real counts."""
    rows: List[Dict[str, object]] = []
    with _lock:
        data = _load()
    for model, entry in data.items():
        samples = []
        for value in entry.get("samples") or []:
            try:
                samples.append(float(value))
            except (TypeError, ValueError):
                continue
        if not samples:
            continue
        rows.append({
            "model": model,
            "calls": len(samples),
            "average": round(sum(samples) / len(samples), 2),
            "fastest": round(min(samples), 2),
            "slowest": round(max(samples), 2),
            "failures": int(entry.get("failures", 0) or 0),
        })
    rows.sort(key=lambda row: row["average"], reverse=True)
    return rows


def recent_average(model: str, count: int = 5):
    """Typical (median) time of this model's recent real calls.

    Routing uses this to stop sending work to a model that measures slower
    than a request can wait: qwen3:4b measured a 107s average on this machine
    while qwen2.5:3b measured 9s, and every standard task sat on the slow one.

    A median, not a mean: the sample list also holds near-instant zero-length
    calls from killed runs, and a mean let four of those turn 100 seconds into
    "19 seconds" and put the slow model straight back in rotation.
    """
    name = str(model or "")
    if not name:
        return None
    with _lock:
        entry = _load().get(name)
    samples = entry.get("samples") if isinstance(entry, dict) else None
    if not samples:
        return None
    values = []
    # Anything under 50ms never reached the model; it is noise, not a reply.
    for value in list(samples)[-max(1, int(count)):]:
        try:
            seconds = float(value)
        except (TypeError, ValueError):
            continue
        if seconds >= 0.05:
            values.append(seconds)
    if not values:
        return None
    values.sort()
    middle = len(values) // 2
    if len(values) % 2:
        return values[middle]
    return (values[middle - 1] + values[middle]) / 2


def record_probe(model: str, passed: int, total: int) -> None:
    """Store the result of a tool-choice probe run for a model."""
    name = str(model or "")
    if not name:
        return
    from assistant.file_lock import locked
    with _lock, locked(_path()):
        data = _load()
        entry = data.setdefault(name, {"samples": [], "failures": 0})
        if not isinstance(entry, dict):
            entry = {"samples": [], "failures": 0}
            data[name] = entry
        entry["probe_passed"] = int(passed)
        entry["probe_total"] = int(total)
        entry["probe_ts"] = time.time()
        _save(data)


def probe_score(model: str):
    """Fraction of a measured tool-choice probe this model passed, or None."""
    name = str(model or "")
    if not name:
        return None
    with _lock:
        entry = _load().get(name)
    if not isinstance(entry, dict):
        return None
    try:
        total = int(entry.get("probe_total") or 0)
        passed = int(entry.get("probe_passed") or 0)
    except (TypeError, ValueError):
        return None
    if total <= 0:
        return None
    return passed / total


def reset() -> None:
    """Tests only: forget every sample."""
    from assistant.file_lock import locked
    with _lock, locked(_path()):
        _save({})


def timed(model: str, started: float, ok: bool = True) -> None:
    """Convenience for a caller holding a time.monotonic() start value."""
    record(model, time.monotonic() - started, ok=ok)
