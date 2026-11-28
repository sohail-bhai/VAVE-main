"""How long startup took, measured rather than guessed.

A dashboard that takes four seconds to appear feels broken, and the cost grows
quietly as features are added. The last measured startup is written to
``data/startup.json`` and the doctor reports it against a budget, so a slow
start is a visible number instead of a vague feeling.

Only the safety bootstrap is timed. It is the part every long-lived entry point
pays for, and it is cheap enough to record synchronously.
"""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

logger = logging.getLogger(__name__)

# What "starts promptly" means for the local dashboard.
BUDGET_SECONDS = 3.0

# A recorded number older than this says nothing about this build.
STALE_SECONDS = 7 * 24 * 3600


def _path() -> Path:
    override = os.environ.get("TEJAS_DATA_DIR")
    if override:
        base = Path(override)
    else:
        from assistant import paths
        base = paths.data_root()
    return base / "startup.json"


def record(seconds: float, path=None) -> dict:
    """Store the last startup duration. Never raises."""
    entry = {"seconds": round(float(seconds), 3), "ts": time.time(),
             "budget": BUDGET_SECONDS}
    target = Path(path) if path is not None else _path()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".tmp")
        tmp.write_text(json.dumps(entry, indent=2), encoding="utf-8")
        os.replace(tmp, target)
    except OSError as error:
        logger.debug("Could not record startup time: %s", error)
    return entry


def last(path=None) -> dict:
    target = Path(path) if path is not None else _path()
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def summarize(path=None, now=None) -> dict:
    """The last measurement with a verdict: ok, warn, unknown."""
    data = last(path)
    try:
        seconds = float(data.get("seconds") or 0)
        stamp = float(data.get("ts") or 0)
    except (TypeError, ValueError):
        return {"status": "unknown", "seconds": 0.0, "detail": "not measured yet"}
    if not seconds or not stamp:
        return {"status": "unknown", "seconds": 0.0, "detail": "not measured yet"}
    now = time.time() if now is None else now
    if now - stamp > STALE_SECONDS:
        return {"status": "unknown", "seconds": seconds,
                "detail": f"last measured {seconds:.2f}s, over a week ago"}
    if seconds > BUDGET_SECONDS:
        return {"status": "warn", "seconds": seconds,
                "detail": f"{seconds:.2f}s, over the {BUDGET_SECONDS:.0f}s budget"}
    return {"status": "ok", "seconds": seconds,
            "detail": f"{seconds:.2f}s, within the {BUDGET_SECONDS:.0f}s budget"}


class Stopwatch:
    """Tiny context manager so the caller reads as one line."""

    def __init__(self):
        self.seconds = 0.0
        self._start = 0.0

    def __enter__(self):
        self._start = time.monotonic()
        return self

    def __exit__(self, *exc):
        self.seconds = time.monotonic() - self._start
        return False
