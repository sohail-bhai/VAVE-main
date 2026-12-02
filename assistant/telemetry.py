"""One place that answers "how is the AI doing today?".

Routing decisions, measured latency, the free-provider chain and the approval
queue are recorded in four files by four modules. The dashboard and the doctor
should not each re-derive them, so this module reads them once and returns a
small dict plus one readable line.
"""

from __future__ import annotations


def snapshot():
    """Current numbers. Never calls the network and never raises."""
    from assistant import approvals, cloud_brain, model_stats

    models = []
    try:
        raw = model_stats._load()
    except Exception:
        raw = {}
    for name, entry in sorted(raw.items()):
        samples = [float(value) for value in (entry.get("samples") or [])
                   if isinstance(value, (int, float))]
        failures = int(entry.get("failures", 0) or 0)
        models.append({
            "model": name,
            "calls": len(samples) + failures,
            "average": round(sum(samples) / len(samples), 1) if samples else 0.0,
            "failures": failures,
            "probe": model_stats.probe_score(name),
        })

    try:
        cloud = cloud_brain.status()
    except Exception:
        cloud = {"enabled": False, "connected": False, "label": "Off",
                 "detail": "", "chain": [], "backups": 0}

    try:
        waiting = len(approvals.entries())
    except Exception:
        waiting = 0

    try:
        from assistant import model_ledger
        ledger = model_ledger.summary()
    except Exception:
        ledger = {"calls": 0, "fallbacks": 0, "failures": 0,
                  "fallback_share": 0.0, "slowest": 0.0,
                  "by_model": {}, "by_reason": {}, "cloud": 0}

    return {"cloud": cloud, "providers": cloud.get("chain") or [],
            "models": models, "approvals": waiting, "ledger": ledger}


def summary_line():
    """One line for the dashboard. Says the real state, not a hopeful one."""
    data = snapshot()
    providers = data["providers"]
    if not data["cloud"].get("enabled"):
        cloud = "cloud off"
    elif not providers:
        cloud = "cloud on, no key"
    else:
        ready = len([row for row in providers if row.get("ready")])
        used = sum(int(row.get("requests", 0) or 0) for row in providers)
        cloud = f"cloud {ready}/{len(providers)} ready, {used} calls today"
    calls = sum(row["calls"] for row in data["models"])
    waiting = data["approvals"]
    parts = [cloud, f"{calls} local call(s) measured"]
    ledger = data.get("ledger") or {}
    if ledger.get("calls") and ledger.get("fallbacks"):
        parts.append(f"{ledger['fallbacks']} fallback(s) in 24h")
    if waiting:
        parts.append(f"{waiting} approval(s) waiting")
    return " | ".join(parts)
