"""Learn a repeated multi-step command and offer it as one phrase.

Suggestion-first, as the roadmap asks: nothing is saved or automated until the
person says yes. A chain that succeeds three times is recorded in
`data/learned_routines.json`; the third success returns True so the router can
offer to save it. "save this routine" writes a phrase routine into the config
`routines` table that `command_routines.check_routines` already reads.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

THRESHOLD = 3
_lock = threading.Lock()


def _path() -> Path:
    override = os.environ.get("VAVE_DATA_DIR")
    if override:
        base = Path(override)
    else:
        from assistant import paths
        base = paths.data_root()
    return base / "learned_routines.json"


def _load() -> Dict[str, Any]:
    from assistant import store_recovery
    data = store_recovery.read_json(_path(), {})
    return data if isinstance(data, dict) else {}


def _save(data: Dict[str, Any]) -> None:
    path = _path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        logger.debug("Learned-routine save failed; the suggestion is lost.",
                     exc_info=True)


def _key(text: str) -> str:
    return " ".join(str(text or "").lower().split()).strip(" .!?")


def record(text: str, steps: List[str], outcomes=None) -> bool:
    """Count one successful chain — effect-proven (Phase 2C WP5, F-01).

    ``outcomes`` is the chain's canonical step results. Only a chain
    whose every step is a recordable success (succeeded with evidence;
    never failed/blocked/approval-held/cancelled/dry-run/uncertain/
    evidence-free) counts. Without outcomes there is no evidence, so
    nothing is counted — the pre-2C behaviour of learning from
    "handled" is gone. True only on the first time this chain reaches
    the threshold and has not been offered or saved yet.
    """
    from assistant.execution_result import chain_outcome

    key = _key(text)
    clean_steps = [str(step).strip() for step in steps if str(step).strip()]
    if not key or len(clean_steps) < 2:
        return False
    if outcomes is None or not chain_outcome(list(outcomes)).recordable_success:
        return False
    with _lock:
        data = _load()
        entry = data.get(key)
        if not isinstance(entry, dict):
            entry = {"text": " ".join(str(text or "").split()),
                     "steps": clean_steps, "count": 0, "evidence": "effect"}
        elif entry.get("evidence") != "effect":
            # Legacy entry earned its count under handled-only rules.
            # Keep the user's routine data, but re-earn the suggestion:
            # restart the count under effect evidence (WP5 audit result).
            entry["count"] = 0
            entry["suggested"] = False
            entry["evidence"] = "effect"
        entry["steps"] = clean_steps
        entry["count"] = int(entry.get("count", 0) or 0) + 1
        entry["ts"] = time.time()
        already_offered = bool(entry.get("suggested") or entry.get("saved")
                               or entry.get("dismissed"))
        data[key] = entry
        if entry["count"] >= THRESHOLD and not already_offered:
            entry["suggested"] = True
            _save(data)
            return True
        _save(data)
        return False


def pending_suggestion() -> Optional[Dict[str, Any]]:
    """The newest chain that was offered and not saved or dismissed."""
    with _lock:
        data = _load()
    candidates = []
    for key, entry in data.items():
        if not isinstance(entry, dict):
            continue
        if (entry.get("evidence") == "effect"
                and entry.get("suggested") and not entry.get("saved")
                and not entry.get("dismissed")
                and int(entry.get("count", 0) or 0) >= THRESHOLD):
            candidates.append({"key": key, **entry})
    if not candidates:
        return None
    candidates.sort(key=lambda item: float(item.get("ts", 0) or 0), reverse=True)
    return candidates[0]


def _routine_name(existing: Dict[str, Any]) -> str:
    index = 1
    while True:
        name = f"learned routine {index}"
        if name not in existing:
            return name
        index += 1


def save_pending(name: str = "") -> str:
    """Save the newest offered chain as a phrase routine. Returns its name."""
    suggestion = pending_suggestion()
    if not suggestion:
        return ""
    from assistant.config import get_setting, update_setting
    routines = dict(get_setting("routines", {}) or {})
    chosen = str(name or "").strip().lower() or _routine_name(routines)
    routines[chosen] = list(suggestion.get("steps") or [])
    update_setting("routines", routines)
    with _lock:
        data = _load()
        entry = data.get(suggestion["key"])
        if isinstance(entry, dict):
            entry["saved"] = True
            entry["routine"] = chosen
            data[suggestion["key"]] = entry
            _save(data)
    return chosen


def dismiss_pending() -> bool:
    """Stop offering the newest suggestion."""
    suggestion = pending_suggestion()
    if not suggestion:
        return False
    with _lock:
        data = _load()
        entry = data.get(suggestion["key"])
        if not isinstance(entry, dict):
            return False
        entry["dismissed"] = True
        entry["suggested"] = False
        data[suggestion["key"]] = entry
        _save(data)
    return True


def clear() -> None:
    """Tests only."""
    with _lock:
        _save({})
