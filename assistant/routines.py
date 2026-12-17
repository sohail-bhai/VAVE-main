"""Scheduled routines: commands VAVE runs on a timer, only when opted in.

These are different from the phrase routines in config.json (``routines``),
which expand one sentence into several commands. A scheduled routine is a
command plus ``every_minutes``, and nothing runs until the user adds one to
``scheduled_routines``.

State lives in the data directory, so a restart does not run everything again
and VAVE_DATA_DIR isolates it in tests. A routine that was missed while VAVE
was closed runs once on the next tick rather than backfilling every missed
interval.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from assistant import store_recovery

logger = logging.getLogger(__name__)

MIN_INTERVAL_MINUTES = 1.0

_thread: Optional[threading.Thread] = None
_stop = threading.Event()
_lock = threading.Lock()


def _state_path() -> Path:
    override = os.environ.get("VAVE_DATA_DIR")
    if override:
        base = Path(override)
    else:
        from assistant import paths
        base = paths.data_root()
    return base / "routine_state.json"


def _load_state() -> Dict[str, float]:
    data = store_recovery.read_json(_state_path(), {})
    if not isinstance(data, dict):
        return {}
    clean: Dict[str, float] = {}
    for key, value in data.items():
        try:
            clean[str(key)] = float(value)
        except (TypeError, ValueError):
            continue
    return clean


def _save_state(state: Dict[str, float]) -> None:
    path = _state_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        logger.warning("Could not save routine state", exc_info=True)


def load_routines() -> List[Dict[str, Any]]:
    """Validated routines from config. Anything malformed is skipped."""
    from assistant.config import get_setting

    raw = get_setting("scheduled_routines", []) or []
    if not isinstance(raw, list):
        return []
    routines: List[Dict[str, Any]] = []
    seen_names = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        command = str(item.get("command") or "").strip()
        if not name or not command:
            continue
        # State is keyed by name; two routines sharing one would overwrite
        # each other's last-run time.
        if name in seen_names:
            logger.warning("[Routines] Ignoring duplicate routine name %r", name)
            continue
        seen_names.add(name)
        try:
            every = float(item.get("every_minutes") or 0)
        except (TypeError, ValueError):
            continue
        if every < MIN_INTERVAL_MINUTES:
            continue
        if item.get("enabled") is False:
            continue
        routines.append({"name": name, "command": command,
                         "every_minutes": every})
    return routines


def due(routines: List[Dict[str, Any]], state: Dict[str, float],
        now: Optional[float] = None) -> List[Dict[str, Any]]:
    """Routines whose interval has elapsed. A never-run routine is due."""
    now = time.time() if now is None else float(now)
    result = []
    for routine in routines:
        # A routine with no recorded run has never run, so it is due. Comparing
        # against 0 would only work with real wall-clock timestamps.
        if routine["name"] not in state:
            result.append(routine)
            continue
        last = state[routine["name"]]
        if now - last >= routine["every_minutes"] * 60:
            result.append(routine)
    return result


def run_due(dispatch: Callable[[str], Any],
            now: Optional[float] = None) -> List[str]:
    """Run every due routine once and remember when each ran.

    The state is committed after dispatch returns, so a crash mid-command
    retries that routine rather than silently counting it as done.
    """
    routines = load_routines()
    if not routines:
        return []

    # A GUI run and a CLI run can share one data directory. Holding the lock
    # across the due check and the state write stops both from running the
    # same routine in the same interval.
    from assistant.filelock import locked
    ran: List[str] = []
    run_at = time.time() if now is None else float(now)
    with locked(_state_path()):
        state = _load_state()
        for routine in due(routines, state, run_at):
            try:
                dispatch(routine["command"])
            except Exception:
                # A failing routine is logged, not retried in a tight loop: its
                # next turn is one interval away.
                logger.exception("[Routines] %s failed", routine["name"])
            state[routine["name"]] = run_at
            ran.append(routine["name"])
            logger.info("[Routines] Ran %s: %s", routine["name"], routine["command"])
        if ran:
            # Deleted routines leave timestamps behind; pruned here so the
            # state file stays keyed to routines that still exist.
            live = {r["name"] for r in routines}
            state = {name: ts for name, ts in state.items() if name in live}
            _save_state(state)
    return ran


def next_run_text(routines: Optional[List[Dict[str, Any]]] = None) -> str:
    """A short human line for Settings, with no invented schedule."""
    routines = load_routines() if routines is None else routines
    if not routines:
        return "No scheduled routines. Add one in config.json to opt in."
    state = _load_state()
    rows = []
    now = time.time()
    for routine in routines:
        last = state.get(routine["name"], 0.0)
        remaining = max(0.0, routine["every_minutes"] * 60 - (now - last))
        rows.append(f"{routine['name']} every {int(routine['every_minutes'])}m"
                    + (f" (next in {int(remaining // 60)}m)" if last else " (next run now)"))
    return "; ".join(rows)


def _loop(dispatch: Callable[[str], Any], tick_seconds: float = 30.0) -> None:
    while not _stop.wait(tick_seconds):
        try:
            run_due(dispatch)
        except Exception:
            logger.exception("[Routines] Tick failed")


def start(dispatch: Callable[[str], Any]) -> bool:
    """Start the daemon once. True when the scheduler thread is running.

    It starts even with no routines configured, so a routine added later runs
    without restarting VAVE; the idle tick costs one config read every 30s.
    """
    global _thread
    with _lock:
        if _thread is not None and _thread.is_alive():
            return True
        _stop.clear()
        _thread = threading.Thread(target=_loop, args=(dispatch,), daemon=True,
                                   name="vave-routines")
        from assistant.reliability import lifecycle
        lifecycle.start_thread("routines", _thread, _stop.set)
    return True


def stop() -> None:
    """Tests and clean shutdown."""
    global _thread
    with _lock:
        _stop.set()
        thread = _thread
    if thread is not None and thread is not threading.current_thread():
        thread.join(timeout=2)
        if not thread.is_alive():
            from assistant.reliability import lifecycle
            lifecycle.unregister("routines", thread)
            with _lock:
                if _thread is thread:
                    _thread = None
