"""The local budget: how much cloud calling is left today, and why it stopped.

Daily usage, budgets, pauses and rejections - the bookkeeping that keeps a
free-tier key usable and says "enough for today" instead of failing at the
provider. Moved out of `cloud_brain` as-is; the two shared pieces it needs
(the settings helper and the module lock) are reached through that
namespace at call time, so they are exactly the ones the rest of the
module uses.
"""

import json
import os
import time
from pathlib import Path

from assistant import cloud_brain as _brain
from assistant import store_recovery


def _path():
    override = os.environ.get("VAVE_DATA_DIR")
    if override:
        base = Path(override)
    else:
        from assistant import paths
        base = paths.data_root()
    return base / "cloud_usage.json"


def _today():
    return time.strftime("%Y-%m-%d")


def _load_usage():
    data = store_recovery.read_json(_path(), {})
    return data if isinstance(data, dict) else {}


def _save_usage(data):
    path = _path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        # A budget that cannot be written is a log line, never a broken reply.
        pass


def _count(value):
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _seconds(value):
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _empty_budget():
    return {"date": _today(), "requests": 0, "paused_until": 0.0}


def _budget(provider=None):
    """One provider's count and pause for today.

    Usage is per provider, so a spent Groq day only removes Groq from the
    chain. An older single-provider file counts as the picked provider's usage
    and is rewritten in the new shape on the next request.
    """
    name = str(provider or _brain.provider_name()).strip().lower()
    raw = _load_usage()
    if raw.get("date") != _today():
        return _empty_budget()

    entry = None
    if isinstance(raw.get("providers"), dict):
        entry = raw["providers"].get(name)
    elif raw.get("requests") is not None and name == _brain._primary_name():
        entry = raw
    if not isinstance(entry, dict):
        return _empty_budget()
    return {"date": _today(), "requests": _count(entry.get("requests")),
            "paused_until": _seconds(entry.get("paused_until"))}


def _save_budget(provider, state):
    """Write one provider's row, keeping the rest of today's rows."""
    name = str(provider or _brain.provider_name()).strip().lower()
    raw = _load_usage()
    rows = raw.get("providers") if isinstance(raw.get("providers"), dict) else {}
    if raw.get("date") != _today():
        rows = {}
    rows = dict(rows)
    rows[name] = {"requests": int(state["requests"]),
                  "paused_until": float(state["paused_until"])}
    data = {"date": _today(), "providers": rows}
    # Rejections and check results are not daily, so they survive the rollover
    # that empties the counters.
    for key in ("rejected", "checks"):
        if isinstance(raw.get(key), dict) and raw[key]:
            data[key] = raw[key]
    _save_usage(data)


def usage(provider=None):
    return _budget(provider)


def daily_limit(provider=None):
    """0 means the _brain.preset's published free cap; -1 means no local cap."""
    try:
        configured = int(_brain._setting("cloud_daily_limit", 0) or 0)
    except (TypeError, ValueError):
        configured = 0
    if configured < 0:
        return 0
    entry = _brain.preset(provider)
    return configured or int(entry.get("daily_limit") or 0)


def remaining(provider=None):
    """Requests left today for one provider, None when uncapped."""
    limit = daily_limit(provider)
    if limit <= 0:
        return None
    return max(0, limit - _budget(provider)["requests"])


def record_request(provider=None):
    name = provider or _brain.provider_name()
    with _brain._lock:
        state = _budget(name)
        state["requests"] += 1
        _save_budget(name, state)


def pause(seconds=60, provider=None):
    """Back off after a 429: the provider, not the local budget, said stop."""
    name = provider or _brain.provider_name()
    with _brain._lock:
        state = _budget(name)
        state["paused_until"] = time.time() + max(5, int(seconds))
        _save_budget(name, state)


def paused(provider=None):
    return _budget(provider)["paused_until"] > time.time()


def _next_midnight():
    """When the local day, and with it every counter, rolls over."""
    now = time.localtime()
    return time.mktime((now.tm_year, now.tm_mon, now.tm_mday + 1,
                        0, 0, 0, 0, 0, -1))


def rejections():
    """Providers whose key the provider itself refused (401/403)."""
    rows = _load_usage().get("rejected")
    return dict(rows) if isinstance(rows, dict) else {}


def rejection(provider=None):
    """That provider's refusal, or None. A refused key is skipped by the chain."""
    row = rejections().get(str(provider or _brain.provider_name()).strip().lower())
    return dict(row) if isinstance(row, dict) else None


def _reject(provider, code):
    """Remember that this key is dead, so no turn pays for the same refusal."""
    name = str(provider or _brain.provider_name()).strip().lower()
    rows = rejections()
    rows[name] = {"at": time.time(), "code": int(code)}
    raw = _load_usage()
    raw["rejected"] = rows
    _save_usage(raw)


def _clear_rejection(provider):
    name = str(provider or _brain.provider_name()).strip().lower()
    rows = rejections()
    if name not in rows:
        return
    rows.pop(name, None)
    raw = _load_usage()
    if rows:
        raw["rejected"] = rows
    else:
        raw.pop("rejected", None)
    _save_usage(raw)


