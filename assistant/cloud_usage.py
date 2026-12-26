"""Centralised cloud usage, budget, cooldown, and telemetry store.

Tracks per-provider and per-model requests, reported vs estimated tokens,
Cloudflare Neuron consumption, rate-limit events, latency percentiles,
provider-specific reset schedules (e.g. 00:00 UTC for Cloudflare), rolling
RPM windows, and separate provider/model cooldowns.

Persisted atomically to ``data/cloud_usage.json`` under both an in-process
thread lock (``cloud_brain._lock``) and a cross-process sidecar file lock
(``assistant.filelock.locked``). Backwards-compatible with the original
``{"date", "providers": {name: {"requests", "paused_until"}}, "rejected",
"checks"}`` shape and single-provider legacy files.
"""

from __future__ import annotations

import email.utils
import json
import logging
import os
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from assistant import cloud_brain as _brain
from assistant import store_recovery
from assistant.filelock import locked

logger = logging.getLogger(__name__)

# Cloudflare published Neuron rates (live /ai/models/search USD prices mapped at $0.011 / 1,000 Neurons).
_CLOUDFLARE_NEURONS_PER_M = {
    "@cf/ibm-granite/granite-4.0-h-micro": (1545.0, 10182.0),           # $0.017 / $0.112
    "@cf/openai/gpt-oss-20b": (18182.0, 27273.0),                       # $0.20 / $0.30
    "@cf/openai/gpt-oss-120b": (31818.0, 68182.0),                      # $0.35 / $0.75
    "@cf/meta/llama-3.3-70b-instruct-fp8-fast": (26668.0, 204805.0),    # $0.293 / $2.253
    "@cf/meta/llama-4-scout-17b-16e-instruct": (24545.0, 77273.0),      # $0.27 / $0.85
    "@cf/mistralai/mistral-small-3.1-24b-instruct": (31909.0, 50455.0), # $0.351 / $0.555
    "@cf/qwen/qwen2.5-coder-32b-instruct": (60000.0, 90909.0),          # $0.66 / $1.00
}
_CLOUDFLARE_DEFAULT_NEURONS_PER_M = (60000.0, 204805.0)
_MAX_LATENCY_SAMPLES = 30
_MAX_MINUTE_HITS = 200
_MIN_PAUSE_SECONDS = 5
_MAX_PAUSE_SECONDS = 3600
STALE_RESERVATION_SECONDS = 900.0
_MAX_SETTLED_IDS = 200

# In-memory guard for re-entrant locking within the same thread isn't needed
# because cloud_brain._lock is held by callers; use RLock? cloud_brain._lock
# is a Lock, so helpers must not re-acquire _brain._lock internally.
_local_guard = threading.RLock()


def _path() -> Path:
    override = os.environ.get("VAVE_DATA_DIR")
    if override:
        base = Path(override)
    else:
        from assistant import paths
        base = paths.data_root()
    return base / "cloud_usage.json"


def _today() -> str:
    return time.strftime("%Y-%m-%d")


def _today_utc() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime())


def _provider_reset_tz(provider=None) -> str:
    name = str(provider or _brain.provider_name()).strip().lower()
    entry = _brain.PRESETS.get(name) or {}
    return str(entry.get("reset_tz") or "local").upper()


def _reset_key(provider=None) -> str:
    return _today_utc() if _provider_reset_tz(provider) == "UTC" else _today()


def _next_reset(provider=None) -> float:
    if _provider_reset_tz(provider) == "UTC":
        now = datetime.now(timezone.utc)
        tomorrow = (now + timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        return tomorrow.timestamp()
    return _next_midnight()


def _next_midnight() -> float:
    """When the local day rolls over."""
    now = time.localtime()
    return time.mktime((now.tm_year, now.tm_mon, now.tm_mday + 1,
                        0, 0, 0, 0, 0, -1))


def _load_usage() -> dict:
    data = store_recovery.read_json(_path(), {})
    return data if isinstance(data, dict) else {}


def _save_usage(data: dict) -> None:
    path = _path()
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(data, indent=2)
        with open(tmp, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except OSError as error:
        # A budget that cannot be written is a log line, never a broken reply.
        logger.debug("Could not persist cloud usage store: %s", error)
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError as cleanup_err:
            logger.debug("Could not remove temp cloud usage file: %s", cleanup_err)


def _count(value) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _seconds(value) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _float_nonneg(value) -> float:
    try:
        return max(0.0, float(value or 0))
    except (TypeError, ValueError):
        return 0.0


def _clean_samples(values, limit=_MAX_LATENCY_SAMPLES) -> list[float]:
    if not isinstance(values, list):
        return []
    out = []
    for item in values:
        try:
            num = float(item)
        except (TypeError, ValueError):
            continue
        if num >= 0.0:
            out.append(round(num, 1))
    return out[-limit:]


def _clean_hits(values, now=None) -> list[float]:
    if not isinstance(values, list):
        return []
    cutoff = (time.time() if now is None else now) - 60.0
    out = []
    for item in values:
        try:
            ts = float(item)
        except (TypeError, ValueError):
            continue
        if ts >= cutoff:
            out.append(round(ts, 3))
    return out[-_MAX_MINUTE_HITS:]


def _clean_cooldowns(raw_map, now=None) -> dict[str, float]:
    if not isinstance(raw_map, dict):
        return {}
    cutoff = time.time() if now is None else now
    cleaned = {}
    for model_id, until in raw_map.items():
        ts = _seconds(until)
        if ts > cutoff:
            cleaned[str(model_id)] = ts
    return cleaned


def _clean_reported_quota(raw_map) -> dict:
    if not isinstance(raw_map, dict):
        return {}
    cleaned = {}
    for k, v in raw_map.items():
        if v is None:
            continue
        if isinstance(v, (int, float, str)):
            cleaned[str(k)] = v
    return cleaned


def _clean_pending_reservations(raw_map) -> dict[str, dict]:
    if not isinstance(raw_map, dict):
        return {}
    cleaned = {}
    for res_id, item in raw_map.items():
        if not isinstance(item, dict):
            continue
        rid = str(res_id or "").strip()
        if not rid:
            continue
        cleaned[rid] = {
            "at": _seconds(item.get("at")),
            "model": str(item.get("model") or "")[:120],
            "neurons": round(_float_nonneg(item.get("neurons")), 3),
            "est_in": _count(item.get("est_in")),
            "max_out": _count(item.get("max_out")),
            "workload": str(item.get("workload") or "foreground")[:24],
        }
    return cleaned


def _reserved_neurons_of(state: dict) -> float:
    pending = _clean_pending_reservations(state.get("pending_reservations"))
    return round(sum(float(item.get("neurons") or 0.0) for item in pending.values()), 3)


def _clean_settled_ids(values) -> list[str]:
    if not isinstance(values, list):
        return []
    out = []
    for item in values:
        sid = str(item or "").strip()
        if sid and sid not in out:
            out.append(sid[:64])
    return out[-_MAX_SETTLED_IDS:]


def _reap_stale_reservations(state: dict, now: float | None = None) -> int:
    """Move abandoned in-flight reservations to ``uncertain_neurons`` (never refund).

    Prevents ``pending_reservations`` from accumulating indefinitely after a
    process crash while preserving conservative budget accounting.
    """
    ts = time.time() if now is None else float(now)
    pending = _clean_pending_reservations(state.get("pending_reservations"))
    if not pending:
        return 0
    reaped = 0
    charged = 0.0
    charged_tokens = 0
    for rid, item in list(pending.items()):
        at = float(item.get("at") or 0.0)
        if at > 0.0 and (ts - at) >= STALE_RESERVATION_SECONDS:
            pending.pop(rid, None)
            charged += float(item.get("neurons") or 0.0)
            charged_tokens += _count(item.get("est_in")) + _count(item.get("max_out"))
            settled = _clean_settled_ids(state.get("settled_ids"))
            if rid not in settled:
                settled.append(rid)
            state["settled_ids"] = settled[-_MAX_SETTLED_IDS:]
            reaped += 1
    if reaped:
        state["pending_reservations"] = pending
        state["reserved_neurons"] = _reserved_neurons_of(state)
        if charged > 0.0:
            state["neurons_used"] = round(_float_nonneg(state.get("neurons_used")) + charged, 3)
            state["uncertain_neurons"] = round(_float_nonneg(state.get("uncertain_neurons")) + charged, 3)
        if charged_tokens > 0:
            state["estimated_tokens"] = _count(state.get("estimated_tokens")) + charged_tokens
            if state.get("usage_source") == "none":
                state["usage_source"] = "estimated"
            elif state.get("usage_source") == "reported":
                state["usage_source"] = "mixed"
    return reaped


def _empty_budget(provider=None) -> dict:
    rkey = _reset_key(provider)
    return {
        "date": rkey,
        "reset_key": rkey,
        "requests": 0,
        "paused_until": 0.0,
        "succeeded": 0,
        "failed": 0,
        "rate_limits": 0,
        "timeouts": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "reasoning_tokens": 0,
        "cached_tokens": 0,
        "estimated_tokens": 0,
        "usage_source": "none",
        "neurons_used": 0.0,
        "reserved_neurons": 0.0,
        "uncertain_neurons": 0.0,
        "pending_reservations": {},
        "settled_ids": [],
        "estimated_cost_usd": 0.0,
        "latency_ms": [],
        "last_success_at": 0.0,
        "last_error": "",
        "last_error_code": None,
        "last_internal_code": "",
        "last_error_at": 0.0,
        "last_health_state": "",
        "last_health_at": 0.0,
        "model_cooldowns": {},
        "minute_hits": [],
        "reported_quota": {},
    }


def _entry_is_current(raw: dict, entry: dict | None, name: str) -> bool:
    if not isinstance(entry, dict):
        return False
    expected = _reset_key(name)
    entry_rkey = entry.get("reset_key")
    if entry_rkey:
        return str(entry_rkey) == expected
    return raw.get("date") == expected or (
        _provider_reset_tz(name) != "UTC" and raw.get("date") == _today()
    )


def _normalise_entry(entry: dict, name: str) -> dict:
    base = _empty_budget(name)
    now = time.time()
    base["requests"] = _count(entry.get("requests"))
    base["paused_until"] = _seconds(entry.get("paused_until"))
    base["succeeded"] = _count(entry.get("succeeded"))
    base["failed"] = _count(entry.get("failed"))
    base["rate_limits"] = _count(entry.get("rate_limits"))
    base["timeouts"] = _count(entry.get("timeouts"))
    base["input_tokens"] = _count(entry.get("input_tokens"))
    base["output_tokens"] = _count(entry.get("output_tokens"))
    base["reasoning_tokens"] = _count(entry.get("reasoning_tokens"))
    base["cached_tokens"] = _count(entry.get("cached_tokens"))
    base["estimated_tokens"] = _count(entry.get("estimated_tokens"))
    source = str(entry.get("usage_source") or "none")
    base["usage_source"] = source if source in ("none", "reported", "estimated", "mixed") else "none"
    base["neurons_used"] = round(_float_nonneg(entry.get("neurons_used")), 3)
    base["uncertain_neurons"] = round(_float_nonneg(entry.get("uncertain_neurons")), 3)
    base["pending_reservations"] = _clean_pending_reservations(entry.get("pending_reservations"))
    base["settled_ids"] = _clean_settled_ids(entry.get("settled_ids"))
    base["reserved_neurons"] = _reserved_neurons_of(base)
    base["estimated_cost_usd"] = round(_float_nonneg(entry.get("estimated_cost_usd")), 6)
    base["latency_ms"] = _clean_samples(entry.get("latency_ms"))
    base["last_success_at"] = _seconds(entry.get("last_success_at"))
    base["last_error"] = str(entry.get("last_error") or "")[:200]
    err_code = entry.get("last_error_code")
    try:
        base["last_error_code"] = int(err_code) if err_code is not None else None
    except (TypeError, ValueError):
        base["last_error_code"] = None
    base["last_error_at"] = _seconds(entry.get("last_error_at"))
    base["last_internal_code"] = str(entry.get("last_internal_code") or "")[:32]
    base["last_health_state"] = str(entry.get("last_health_state") or "")[:32]
    base["last_health_at"] = _seconds(entry.get("last_health_at"))
    base["model_cooldowns"] = _clean_cooldowns(entry.get("model_cooldowns"), now=now)
    base["minute_hits"] = _clean_hits(entry.get("minute_hits"), now=now)
    base["reported_quota"] = _clean_reported_quota(entry.get("reported_quota"))
    return base


def _extract_budget(raw: dict, name: str) -> dict:
    entry = None
    if isinstance(raw.get("providers"), dict):
        entry = raw["providers"].get(name)
    elif raw.get("requests") is not None and name == _brain._primary_name():
        entry = raw
    if not _entry_is_current(raw, entry, name):
        return _empty_budget(name)
    return _normalise_entry(entry, name)


def _budget(provider=None) -> dict:
    """One provider's counters, pause state, and metrics for its current day."""
    name = str(provider or _brain.provider_name()).strip().lower()
    raw = _load_usage()
    return _extract_budget(raw, name)


def _serialise_state(name: str, state: dict) -> dict:
    now = time.time()
    rkey = _reset_key(name)
    return {
        "reset_key": rkey,
        "requests": _count(state.get("requests")),
        "paused_until": float(state.get("paused_until") or 0.0),
        "succeeded": _count(state.get("succeeded")),
        "failed": _count(state.get("failed")),
        "rate_limits": _count(state.get("rate_limits")),
        "timeouts": _count(state.get("timeouts")),
        "input_tokens": _count(state.get("input_tokens")),
        "output_tokens": _count(state.get("output_tokens")),
        "reasoning_tokens": _count(state.get("reasoning_tokens")),
        "cached_tokens": _count(state.get("cached_tokens")),
        "estimated_tokens": _count(state.get("estimated_tokens")),
        "usage_source": str(state.get("usage_source") or "none"),
        "neurons_used": round(_float_nonneg(state.get("neurons_used")), 3),
        "reserved_neurons": _reserved_neurons_of(state),
        "uncertain_neurons": round(_float_nonneg(state.get("uncertain_neurons")), 3),
        "pending_reservations": _clean_pending_reservations(state.get("pending_reservations")),
        "settled_ids": _clean_settled_ids(state.get("settled_ids")),
        "estimated_cost_usd": round(_float_nonneg(state.get("estimated_cost_usd")), 6),
        "latency_ms": _clean_samples(state.get("latency_ms")),
        "last_success_at": _seconds(state.get("last_success_at")),
        "last_error": str(state.get("last_error") or "")[:200],
        "last_error_code": state.get("last_error_code"),
        "last_internal_code": str(state.get("last_internal_code") or "")[:32],
        "last_error_at": _seconds(state.get("last_error_at")),
        "last_health_state": str(state.get("last_health_state") or "")[:32],
        "last_health_at": _seconds(state.get("last_health_at")),
        "model_cooldowns": _clean_cooldowns(state.get("model_cooldowns"), now=now),
        "minute_hits": _clean_hits(state.get("minute_hits"), now=now),
        "reported_quota": _clean_reported_quota(state.get("reported_quota")),
    }


def _save_budget_unlocked(provider: str, state: dict) -> None:
    name = str(provider or _brain.provider_name()).strip().lower()
    raw = _load_usage()
    existing_rows = raw.get("providers") if isinstance(raw.get("providers"), dict) else {}
    rows = {}
    for other_name, other_entry in existing_rows.items():
        if _entry_is_current(raw, other_entry, str(other_name).strip().lower()):
            rows[str(other_name).strip().lower()] = other_entry
    rows[name] = _serialise_state(name, state)
    data = {"date": _today(), "providers": rows}
    # Rejections, check results, and permanently retired models survive daily rollover.
    for key in ("rejected", "checks", "retired_models"):
        if isinstance(raw.get(key), dict) and raw[key]:
            data[key] = raw[key]
    _save_usage(data)


def _save_budget(provider, state) -> None:
    """Write one provider's row, keeping every other provider's current row."""
    with _local_guard, locked(_path()):
        _save_budget_unlocked(provider, state)


def _mutate_budget(provider: str, fn):
    name = str(provider or _brain.provider_name()).strip().lower()
    with _local_guard, locked(_path()):
        raw = _load_usage()
        state = _extract_budget(raw, name)
        result = fn(state)
        _save_budget_unlocked(name, state)
        return result


def usage(provider=None) -> dict:
    return _budget(provider)


def daily_limit(provider=None) -> int:
    """Per-provider local request budget.

    Precedence:
    1. ``cloud_provider_daily_budgets[provider]`` (0 = preset, -1 = uncapped)
    2. ``cloud_daily_limit`` (0 = preset, -1 = uncapped)
    3. ``preset(provider)['daily_limit']``
    """
    name = str(provider or _brain.provider_name()).strip().lower()
    per_provider = _brain._setting("cloud_provider_daily_budgets", {})
    if isinstance(per_provider, dict) and name in per_provider:
        raw_val = per_provider.get(name)
        if not isinstance(raw_val, bool):
            try:
                override = int(raw_val)
            except (TypeError, ValueError):
                override = 0
            if override < 0:
                return 0
            if override > 0:
                return override
    raw_global = _brain._setting("cloud_daily_limit", 0)
    if isinstance(raw_global, bool):
        configured = 0
    else:
        try:
            configured = int(raw_global or 0)
        except (TypeError, ValueError):
            configured = 0
    if configured < 0:
        return 0
    entry = _brain.preset(name)
    return configured or int(entry.get("daily_limit") or 0)


def remaining(provider=None):
    """Local request budget left today for one provider, None when uncapped."""
    limit = daily_limit(provider)
    if limit <= 0:
        return None
    return max(0, limit - _budget(provider)["requests"])


def neuron_budget(provider=None) -> float:
    """Conservative local Neuron budget (Cloudflare Workers AI only; 0 = N/A)."""
    name = str(provider or _brain.provider_name()).strip().lower()
    if name != "cloudflare":
        return 0.0
    raw = _brain._setting("cloudflare_daily_neuron_budget", 8000)
    if isinstance(raw, bool):
        return 8000.0
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return 8000.0
    if value <= 0:
        return 0.0
    # Zero-cost guard: clamp to Cloudflare's published 10,000 free Neurons/day.
    if bool(_brain._setting("cloud_zero_cost_only", True)):
        return min(value, 10000.0)
    return value


def neurons_remaining(provider=None):
    """Conservative local remaining Neurons (subtracts used AND in-flight reservations)."""
    budget = neuron_budget(provider)
    if budget <= 0:
        return None
    b = _budget(provider)
    used = _float_nonneg(b.get("neurons_used"))
    reserved = _reserved_neurons_of(b)
    return max(0.0, round(budget - used - reserved, 2))


def reserve_call(
    provider=None,
    model: str = "",
    *,
    est_input_tokens: int = 0,
    max_output_tokens: int = 0,
    workload: str = "foreground",
    reservation_id: str | None = None,
) -> str | None:
    """Atomically reserve one request + conservative Neuron hold before dispatch.

    Persists ``pending_reservations`` in ``cloud_usage.json`` so concurrent
    threads, parallel processes, and crashes/restarts never double-spend the
    same conservative local budget. Returns reservation ID or ``None`` if refused.
    """
    name = str(provider or _brain.provider_name()).strip().lower()
    rid = str(reservation_id or uuid.uuid4().hex)
    est_in = max(0, int(est_input_tokens or 0))
    max_out = max(0, int(max_output_tokens or 0))
    req_neurons = (
        estimate_cloudflare_neurons(model, est_in, max_out)
        if name == "cloudflare" and (est_in > 0 or max_out > 0)
        else 0.0
    )
    now = time.time()

    def _try_reserve(state):
        _reap_stale_reservations(state, now=now)
        if state["paused_until"] > now:
            return None
        limit = daily_limit(name)
        if limit > 0 and state["requests"] >= limit:
            return None
        rlimit = rpm_limit(name)
        hits = _clean_hits(state.get("minute_hits"), now=now)
        if rlimit > 0 and len(hits) >= rlimit:
            return None
        if workload == "background":
            if not bool(_brain._setting("cloud_background_allowed", False)):
                return None
            ratio = _foreground_reserve_ratio()
            if limit > 0 and (limit - state["requests"]) <= limit * ratio:
                return None
        nb = neuron_budget(name)
        reserved_now = _reserved_neurons_of(state)
        used_now = _float_nonneg(state.get("neurons_used"))
        if nb > 0:
            if (used_now + reserved_now) >= nb:
                return None
            if req_neurons > 0 and (used_now + reserved_now + req_neurons) > nb:
                return None
            if workload == "background":
                ratio = _foreground_reserve_ratio()
                if (nb - used_now - reserved_now - req_neurons) < nb * ratio:
                    return None
        state["requests"] += 1
        hits.append(round(now, 3))
        state["minute_hits"] = hits[-_MAX_MINUTE_HITS:]
        pending = _clean_pending_reservations(state.get("pending_reservations"))
        pending[rid] = {
            "at": round(now, 3),
            "model": str(model or "")[:120],
            "neurons": round(req_neurons, 3),
            "est_in": est_in,
            "max_out": max_out,
            "workload": str(workload or "foreground")[:24],
        }
        state["pending_reservations"] = pending
        state["reserved_neurons"] = _reserved_neurons_of(state)
        return rid

    with _brain._lock:
        return _mutate_budget(name, _try_reserve)


def release_reservation(provider=None, reservation_id: str | None = None) -> None:
    """Release a reservation that NEVER left the process (e.g. pre-send cancel)."""
    name = str(provider or _brain.provider_name()).strip().lower()
    rid = str(reservation_id or "").strip()

    def _release(state):
        _reap_stale_reservations(state)
        settled = _clean_settled_ids(state.get("settled_ids"))
        if rid and rid in settled:
            # Already settled or released; never double-refund.
            return
        pending = _clean_pending_reservations(state.get("pending_reservations"))
        if rid and rid in pending:
            pending.pop(rid, None)
            state["pending_reservations"] = pending
            state["reserved_neurons"] = _reserved_neurons_of(state)
            settled.append(rid)
            state["settled_ids"] = settled[-_MAX_SETTLED_IDS:]
        elif rid:
            # Unknown or already released; do not double-refund.
            return
        if state["requests"] > 0:
            state["requests"] -= 1
        hits = _clean_hits(state.get("minute_hits"))
        if hits:
            hits.pop()
        state["minute_hits"] = hits

    with _brain._lock:
        _mutate_budget(name, _release)


def settle_reservation(
    provider: str,
    reservation_id: str | None,
    model: str,
    *,
    ok: bool,
    uncertain: bool = False,
    latency_seconds: float = 0.0,
    usage_payload: dict | None = None,
    estimated_in: int = 0,
    estimated_out: int = 0,
    error_code: int | None = None,
    internal_code: str = "",
    health_state: str = "",
    error_detail: str = "",
    rate_limited: bool = False,
    timeout: bool = False,
    reported_quota: dict | None = None,
) -> None:
    """Reconcile a pre-dispatch reservation after an HTTP attempt finishes.

    - ``ok`` or provider-reported usage: replaces the hold with actual/estimated usage.
    - ``uncertain`` (timeout, connection drop after send, malformed body): keeps the
      reserved Neurons conservatively charged under ``uncertain_neurons`` +
      ``neurons_used`` instead of auto-refunding.
    - explicit HTTP refusal without usage (400/401/403/404/410/429): releases the
      Neuron hold while keeping the request count.
    """
    name = str(provider or _brain.provider_name()).strip().lower()
    rid = str(reservation_id or "").strip()
    now = time.time()
    ms = round(max(0.0, float(latency_seconds or 0.0)) * 1000.0, 1)

    rep = usage_payload if isinstance(usage_payload, dict) else {}
    has_reported = any(
        isinstance(rep.get(k), (int, float)) and not isinstance(rep.get(k), bool)
        for k in ("prompt_tokens", "completion_tokens", "total_tokens")
    )
    if has_reported:
        in_tok = _count(rep.get("prompt_tokens"))
        out_tok = _count(rep.get("completion_tokens"))
        p_details = rep.get("prompt_tokens_details") if isinstance(rep.get("prompt_tokens_details"), dict) else {}
        c_details = rep.get("completion_tokens_details") if isinstance(rep.get("completion_tokens_details"), dict) else {}
        cached_tok = _count(p_details.get("cached_tokens"))
        reasoning_tok = _count(c_details.get("reasoning_tokens"))
        est_tok = 0
    else:
        in_tok = max(0, int(estimated_in or 0))
        out_tok = max(0, int(estimated_out or 0))
        cached_tok = 0
        reasoning_tok = 0
        est_tok = in_tok + out_tok

    def _apply(state):
        settled = _clean_settled_ids(state.get("settled_ids"))
        if rid and rid in settled:
            # Idempotent: duplicate settlement never double-counts usage.
            return
        pending = _clean_pending_reservations(state.get("pending_reservations"))
        held = pending.pop(rid, None) if rid else None
        state["pending_reservations"] = pending
        state["reserved_neurons"] = _reserved_neurons_of(state)
        if rid:
            settled.append(rid)
            state["settled_ids"] = settled[-_MAX_SETTLED_IDS:]
        held_neurons = float((held or {}).get("neurons") or 0.0)

        if ok:
            state["succeeded"] += 1
            state["last_success_at"] = now
            state["last_health_state"] = health_state or "HEALTHY"
            state["last_health_at"] = now
            if ms >= 1.0:
                samples = list(state.get("latency_ms") or [])
                samples.append(ms)
                state["latency_ms"] = samples[-_MAX_LATENCY_SAMPLES:]
        else:
            state["failed"] += 1
            if rate_limited:
                state["rate_limits"] += 1
            if timeout:
                state["timeouts"] += 1
            state["last_error"] = str(error_detail or "")[:240]
            state["last_error_code"] = int(error_code) if error_code is not None else None
            state["last_internal_code"] = str(internal_code or "")[:32]
            state["last_error_at"] = now
            if health_state:
                state["last_health_state"] = str(health_state)[:32]
                state["last_health_at"] = now

        if ok or has_reported:
            state["input_tokens"] += in_tok
            state["output_tokens"] += out_tok
            state["reasoning_tokens"] += reasoning_tok
            state["cached_tokens"] += cached_tok
            state["estimated_tokens"] += est_tok
            if has_reported and state["usage_source"] in ("none", "reported"):
                state["usage_source"] = "reported"
            elif not has_reported and (in_tok + out_tok) > 0 and state["usage_source"] in ("none", "estimated"):
                state["usage_source"] = "estimated"
            elif (has_reported and state["usage_source"] == "estimated") or (
                not has_reported and (in_tok + out_tok) > 0 and state["usage_source"] == "reported"
            ):
                state["usage_source"] = "mixed"
            if name == "cloudflare" and (in_tok + out_tok) > 0:
                state["neurons_used"] = round(
                    state["neurons_used"] + estimate_cloudflare_neurons(model, in_tok, out_tok),
                    3,
                )
        elif uncertain:
            # Never auto-refund uncertain consumption after bytes may have left.
            charge = held_neurons
            if charge <= 0.0 and name == "cloudflare" and (in_tok + out_tok) > 0:
                charge = estimate_cloudflare_neurons(model, in_tok, out_tok)
            if charge > 0.0:
                state["neurons_used"] = round(state["neurons_used"] + charge, 3)
                state["uncertain_neurons"] = round(
                    _float_nonneg(state.get("uncertain_neurons")) + charge, 3
                )
            if (in_tok + out_tok) > 0:
                state["estimated_tokens"] += (in_tok + out_tok)
                if state["usage_source"] == "none":
                    state["usage_source"] = "estimated"
                elif state["usage_source"] == "reported":
                    state["usage_source"] = "mixed"

        if isinstance(reported_quota, dict) and reported_quota:
            merged = dict(state.get("reported_quota") or {})
            for k, v in reported_quota.items():
                if v is not None:
                    merged[str(k)] = v
            merged["updated_at"] = round(now, 3)
            state["reported_quota"] = merged

    with _brain._lock:
        _mutate_budget(name, _apply)


def _foreground_reserve_ratio() -> float:
    raw_ratio = _brain._setting("cloud_foreground_reserve_ratio", 0.25)
    try:
        ratio = float(raw_ratio) if not isinstance(raw_ratio, bool) else 0.25
    except (TypeError, ValueError):
        ratio = 0.25
    return max(0.0, min(0.9, ratio))


def estimate_tokens(messages, offered=None) -> int:
    """Conservative rough token estimate (~4 chars/token + message framing)."""
    total_chars = 0
    for msg in messages or ():
        if not isinstance(msg, dict):
            total_chars += len(str(msg))
            continue
        content = msg.get("content")
        if isinstance(content, list):
            for part in content:
                if isinstance(part, dict):
                    if part.get("type") == "image_url":
                        # Images are typically charged as ~512-1024 tokens.
                        total_chars += 3000
                    else:
                        total_chars += len(str(part.get("text") or ""))
                else:
                    total_chars += len(str(part))
        else:
            total_chars += len(str(content or ""))
        if msg.get("tool_calls"):
            total_chars += len(str(msg["tool_calls"]))
        total_chars += 16
    if offered:
        try:
            total_chars += len(json.dumps(offered))
        except (TypeError, ValueError):
            total_chars += len(str(offered))
    return max(1, (total_chars + 3) // 4)


def estimate_cloudflare_neurons(model: str, input_tokens: int, output_tokens: int) -> float:
    """Estimated Cloudflare Neurons from published per-1M-token rates."""
    in_rate, out_rate = _CLOUDFLARE_NEURONS_PER_M.get(
        str(model or "").strip(), _CLOUDFLARE_DEFAULT_NEURONS_PER_M
    )
    return round(
        (max(0, int(input_tokens)) / 1_000_000.0) * in_rate
        + (max(0, int(output_tokens)) / 1_000_000.0) * out_rate,
        3,
    )


def parse_retry_after(headers_or_value, default_seconds: float = 60.0) -> int:
    """Parse HTTP Retry-After header (delta-seconds or HTTP-date), bounded."""
    raw = headers_or_value
    if headers_or_value is not None and hasattr(headers_or_value, "get"):
        raw = (
            headers_or_value.get("Retry-After")
            or headers_or_value.get("retry-after")
        )
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return max(_MIN_PAUSE_SECONDS, min(_MAX_PAUSE_SECONDS, int(default_seconds)))
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return max(_MIN_PAUSE_SECONDS, min(_MAX_PAUSE_SECONDS, int(round(raw))))
    text = str(raw).strip()
    try:
        numeric = float(text)
    except ValueError:
        numeric = None
    if numeric is not None:
        return max(_MIN_PAUSE_SECONDS, min(_MAX_PAUSE_SECONDS, int(round(numeric))))
    try:
        dt = email.utils.parsedate_to_datetime(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        delta = (dt - datetime.now(timezone.utc)).total_seconds()
        return max(_MIN_PAUSE_SECONDS, min(_MAX_PAUSE_SECONDS, int(round(delta))))
    except Exception:
        return max(_MIN_PAUSE_SECONDS, min(_MAX_PAUSE_SECONDS, int(default_seconds)))


def record_request(provider=None) -> None:
    name = provider or _brain.provider_name()
    with _brain._lock:
        def _inc(state):
            state["requests"] += 1
            hits = _clean_hits(state.get("minute_hits"))
            hits.append(round(time.time(), 3))
            state["minute_hits"] = hits[-_MAX_MINUTE_HITS:]
        _mutate_budget(name, _inc)


def refund_request(provider=None) -> None:
    """Refund a reservation that never reached the remote provider."""
    name = provider or _brain.provider_name()
    with _brain._lock:
        def _dec(state):
            if state["requests"] > 0:
                state["requests"] -= 1
            hits = _clean_hits(state.get("minute_hits"))
            if hits:
                hits.pop()
            state["minute_hits"] = hits
        _mutate_budget(name, _dec)


def record_outcome(
    provider: str,
    model: str,
    *,
    ok: bool,
    latency_seconds: float = 0.0,
    usage_payload: dict | None = None,
    estimated_in: int = 0,
    estimated_out: int = 0,
    error_code: int | None = None,
    internal_code: str = "",
    health_state: str = "",
    error_detail: str = "",
    rate_limited: bool = False,
    timeout: bool = False,
    reported_quota: dict | None = None,
) -> None:
    """Reconcile actual or estimated tokens, Neurons, latency, and health."""
    name = str(provider or _brain.provider_name()).strip().lower()
    now = time.time()
    ms = round(max(0.0, float(latency_seconds or 0.0)) * 1000.0, 1)

    rep = usage_payload if isinstance(usage_payload, dict) else {}
    has_reported = any(
        isinstance(rep.get(k), (int, float)) and not isinstance(rep.get(k), bool)
        for k in ("prompt_tokens", "completion_tokens", "total_tokens")
    )
    if has_reported:
        in_tok = _count(rep.get("prompt_tokens"))
        out_tok = _count(rep.get("completion_tokens"))
        p_details = rep.get("prompt_tokens_details") if isinstance(rep.get("prompt_tokens_details"), dict) else {}
        c_details = rep.get("completion_tokens_details") if isinstance(rep.get("completion_tokens_details"), dict) else {}
        cached_tok = _count(p_details.get("cached_tokens"))
        reasoning_tok = _count(c_details.get("reasoning_tokens"))
        est_tok = 0
    else:
        in_tok = max(0, int(estimated_in or 0))
        out_tok = max(0, int(estimated_out or 0))
        cached_tok = 0
        reasoning_tok = 0
        est_tok = in_tok + out_tok

    def _apply(state):
        if ok:
            state["succeeded"] += 1
            state["last_success_at"] = now
            state["last_health_state"] = health_state or "HEALTHY"
            state["last_health_at"] = now
            if ms >= 1.0:
                samples = list(state.get("latency_ms") or [])
                samples.append(ms)
                state["latency_ms"] = samples[-_MAX_LATENCY_SAMPLES:]
        else:
            state["failed"] += 1
            if rate_limited:
                state["rate_limits"] += 1
            if timeout:
                state["timeouts"] += 1
            state["last_error"] = str(error_detail or "")[:240]
            state["last_error_code"] = int(error_code) if error_code is not None else None
            state["last_internal_code"] = str(internal_code or "")[:32]
            state["last_error_at"] = now
            if health_state:
                state["last_health_state"] = str(health_state)[:32]
                state["last_health_at"] = now

        if ok or has_reported:
            state["input_tokens"] += in_tok
            state["output_tokens"] += out_tok
            state["reasoning_tokens"] += reasoning_tok
            state["cached_tokens"] += cached_tok
            state["estimated_tokens"] += est_tok
            if has_reported and state["usage_source"] in ("none", "reported"):
                state["usage_source"] = "reported"
            elif not has_reported and (in_tok + out_tok) > 0 and state["usage_source"] in ("none", "estimated"):
                state["usage_source"] = "estimated"
            elif (has_reported and state["usage_source"] == "estimated") or (
                not has_reported and (in_tok + out_tok) > 0 and state["usage_source"] == "reported"
            ):
                state["usage_source"] = "mixed"
            if name == "cloudflare" and (in_tok + out_tok) > 0:
                state["neurons_used"] = round(
                    state["neurons_used"] + estimate_cloudflare_neurons(model, in_tok, out_tok),
                    3,
                )
        if isinstance(reported_quota, dict) and reported_quota:
            merged = dict(state.get("reported_quota") or {})
            for k, v in reported_quota.items():
                if v is not None:
                    merged[str(k)] = v
            merged["updated_at"] = round(now, 3)
            state["reported_quota"] = merged

    with _brain._lock:
        _mutate_budget(name, _apply)


def pause(seconds=60, provider=None) -> None:
    """Back off a provider after a 429 or repeated transient errors."""
    name = provider or _brain.provider_name()
    wait_s = max(_MIN_PAUSE_SECONDS, min(_MAX_PAUSE_SECONDS, int(seconds)))
    with _brain._lock:
        def _pause(state):
            state["paused_until"] = max(state["paused_until"], time.time() + wait_s)
        _mutate_budget(name, _pause)


def paused(provider=None) -> bool:
    return _budget(provider)["paused_until"] > time.time()


def pause_model(model: str, seconds: float = 180, provider=None) -> None:
    """Put a single model on cooldown without disabling the whole provider."""
    name = str(provider or _brain.provider_name()).strip().lower()
    model_id = str(model or "").strip()
    if not model_id:
        return
    wait_s = max(_MIN_PAUSE_SECONDS, min(_MAX_PAUSE_SECONDS, int(seconds)))
    with _brain._lock:
        def _pm(state):
            cooldowns = _clean_cooldowns(state.get("model_cooldowns"))
            cooldowns[model_id] = max(cooldowns.get(model_id, 0.0), time.time() + wait_s)
            state["model_cooldowns"] = cooldowns
        _mutate_budget(name, _pm)


def model_paused(model: str, provider=None) -> bool:
    model_id = str(model or "").strip()
    if not model_id:
        return False
    return _budget(provider).get("model_cooldowns", {}).get(model_id, 0.0) > time.time()


def rpm_limit(provider=None) -> int:
    name = str(provider or _brain.provider_name()).strip().lower()
    if name == "nvidia":
        raw = _brain._setting("nvidia_rpm_budget", 30)
        if not isinstance(raw, bool):
            try:
                return max(1, int(raw))
            except (TypeError, ValueError):
                return 30
    entry = _brain.preset(name)
    return _count(entry.get("rpm_budget") or entry.get("rpm_limit") or 0)


def rpm_used(provider=None) -> int:
    return len(_clean_hits(_budget(provider).get("minute_hits")))


def rpm_ok(provider=None) -> bool:
    limit = rpm_limit(provider)
    if limit <= 0:
        return True
    return rpm_used(provider) < limit


def background_budget_ok(provider=None) -> bool:
    """True if a background job may spend this provider without starving foreground."""
    if not bool(_brain._setting("cloud_background_allowed", False)):
        return False
    ratio = _foreground_reserve_ratio()
    limit = daily_limit(provider)
    if limit > 0:
        rem = remaining(provider)
        if rem is not None and rem <= limit * ratio:
            return False
    nb = neuron_budget(provider)
    if nb > 0:
        nrem = neurons_remaining(provider)
        if nrem is not None and nrem <= nb * ratio:
            return False
    return True


def _percentiles(samples: list[float]) -> tuple[float, float, float]:
    if not samples:
        return 0.0, 0.0, 0.0
    ordered = sorted(samples)
    avg = round(sum(ordered) / len(ordered), 1)
    n = len(ordered)
    p50 = ordered[n // 2] if n % 2 else round((ordered[n // 2 - 1] + ordered[n // 2]) / 2, 1)
    p95_idx = min(n - 1, max(0, int(round(0.95 * (n - 1)))))
    return avg, round(p50, 1), round(ordered[p95_idx], 1)


def failure_rate(provider=None) -> float:
    b = _budget(provider)
    total = b["succeeded"] + b["failed"]
    if total < 3:
        return 0.0
    return round(b["failed"] / total, 3)


def provider_metrics(provider=None) -> dict:
    """Structured telemetry without ever inventing unknown provider quotas."""
    name = str(provider or _brain.provider_name()).strip().lower()
    b = _budget(name)
    avg_ms, p50_ms, p95_ms = _percentiles(b["latency_ms"])
    nb = neuron_budget(name)
    reported_q = b.get("reported_quota") or {}
    return {
        "provider": name,
        "reset_tz": _provider_reset_tz(name),
        "reset_at": _next_reset(name),
        "requests": b["requests"],
        "local_daily_limit": daily_limit(name),
        "local_remaining": remaining(name),
        "reported_remaining": reported_q.get("remaining_requests"),
        "reported_quota": reported_q or None,
        "succeeded": b["succeeded"],
        "failed": b["failed"],
        "failure_rate": failure_rate(name),
        "rate_limits": b["rate_limits"],
        "timeouts": b["timeouts"],
        "input_tokens": b["input_tokens"],
        "output_tokens": b["output_tokens"],
        "reasoning_tokens": b["reasoning_tokens"],
        "cached_tokens": b["cached_tokens"],
        "estimated_tokens": b["estimated_tokens"],
        "usage_source": b["usage_source"],
        "neurons_used": b["neurons_used"],
        "reserved_neurons": _reserved_neurons_of(b),
        "uncertain_neurons": b.get("uncertain_neurons", 0.0),
        "pending_reservations": len(b.get("pending_reservations") or {}),
        "local_neuron_budget": nb or None,
        "local_neurons_remaining": neurons_remaining(name),
        "budget_authority": "local_estimate",
        "remote_quota_verified": bool(reported_q),
        "estimated_cost_usd": b["estimated_cost_usd"],
        "avg_latency_ms": avg_ms,
        "p50_latency_ms": p50_ms,
        "p95_latency_ms": p95_ms,
        "rpm_used": len(b["minute_hits"]),
        "rpm_budget": rpm_limit(name) or None,
        "paused_until": b["paused_until"],
        "model_cooldowns": b["model_cooldowns"],
        "last_success_at": b["last_success_at"],
        "last_error": b["last_error"],
        "last_error_code": b["last_error_code"],
        "last_internal_code": b["last_internal_code"],
        "last_error_at": b["last_error_at"],
        "last_health_state": b["last_health_state"],
        "last_health_at": b["last_health_at"],
    }


def rejections() -> dict:
    """Providers whose key the provider itself refused (401/403)."""
    rows = _load_usage().get("rejected")
    return dict(rows) if isinstance(rows, dict) else {}


def rejection(provider=None):
    """That provider's refusal, or None. A refused key is skipped by the chain."""
    row = rejections().get(str(provider or _brain.provider_name()).strip().lower())
    return dict(row) if isinstance(row, dict) else None


def _reject(provider, code) -> None:
    """Remember that this key is dead, so no turn pays for the same refusal."""
    name = str(provider or _brain.provider_name()).strip().lower()
    with _local_guard, locked(_path()):
        raw = _load_usage()
        rows = raw.get("rejected") if isinstance(raw.get("rejected"), dict) else {}
        rows = dict(rows)
        rows[name] = {"at": time.time(), "code": int(code)}
        raw["rejected"] = rows
        _save_usage(raw)


def _clear_rejection(provider) -> None:
    name = str(provider or _brain.provider_name()).strip().lower()
    with _local_guard, locked(_path()):
        raw = _load_usage()
        rows = raw.get("rejected") if isinstance(raw.get("rejected"), dict) else {}
        if name not in rows:
            return
        rows = dict(rows)
        rows.pop(name, None)
        if rows:
            raw["rejected"] = rows
        else:
            raw.pop("rejected", None)
        _save_usage(raw)


def retired_models(provider=None) -> dict:
    """Permanently retired models (e.g. HTTP 410 Gone) persisted across rollovers."""
    raw = _load_usage().get("retired_models")
    if not isinstance(raw, dict):
        return {}
    if provider is None:
        return dict(raw)
    name = str(provider).strip().lower()
    entry = raw.get(name)
    return dict(entry) if isinstance(entry, dict) else {}


def is_model_retired(model: str, provider=None) -> bool:
    mid = str(model or "").strip()
    if not mid:
        return False
    return mid in retired_models(provider or _brain.provider_name())


def mark_model_retired(model: str, reason: str = "", provider=None, code: int = 410) -> None:
    """Persist permanent retirement (HTTP 410) so VAVE stops retrying it."""
    name = str(provider or _brain.provider_name()).strip().lower()
    mid = str(model or "").strip()
    if not mid:
        return
    with _local_guard, locked(_path()):
        raw = _load_usage()
        all_retired = dict(raw.get("retired_models")) if isinstance(raw.get("retired_models"), dict) else {}
        prov_map = dict(all_retired.get(name)) if isinstance(all_retired.get(name), dict) else {}
        prov_map[mid] = {
            "at": time.time(),
            "code": int(code),
            "reason": str(reason or "model permanently retired")[:240],
        }
        all_retired[name] = prov_map
        raw["retired_models"] = all_retired
        _save_usage(raw)


def clear_retired_models(provider=None, model: str | None = None) -> None:
    """Clear retired markers after explicit config change or catalogue return."""
    with _local_guard, locked(_path()):
        raw = _load_usage()
        all_retired = dict(raw.get("retired_models")) if isinstance(raw.get("retired_models"), dict) else {}
        if not all_retired:
            return
        if provider is None:
            raw.pop("retired_models", None)
            _save_usage(raw)
            return
        name = str(provider).strip().lower()
        if name not in all_retired:
            return
        if model is None:
            all_retired.pop(name, None)
        else:
            prov_map = dict(all_retired.get(name)) if isinstance(all_retired.get(name), dict) else {}
            prov_map.pop(str(model).strip(), None)
            if prov_map:
                all_retired[name] = prov_map
            else:
                all_retired.pop(name, None)
        if all_retired:
            raw["retired_models"] = all_retired
        else:
            raw.pop("retired_models", None)
        _save_usage(raw)
