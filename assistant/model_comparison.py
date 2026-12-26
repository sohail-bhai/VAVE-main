"""Controlled 3-stage model comparison planner & owner-operated executor.

Default behaviour is strictly **dry-run**: zero credentials are read and zero
hosted inference requests are sent.

Enforces:
- Owner <=3B local text LLM hardware constraint via `model_selection.check_local_model_eligibility`
  (`qwen2.5:3b` only; `qwen3:4b`, `qwen3.5:9b`, and `phi4` are excluded;
  `moondream:latest` remains separate as a vision model).
- Conservative, candidate-order-independent Stage C cost estimation supporting
  ``highest_cost`` (default max bound), ``cheapest``, and ``explicit`` finalists.
- Optional owner-operated live execution (``--execute --stage A|B|C``) with
  strict single ``(provider, model)`` pinning, zero provider fallback, zero model
  substitution, zero hidden retries, hard request & Cloudflare Neuron caps,
  zero-cost-only enforcement, synthetic-only prompts, zero tool execution, and
  strict response validation (HTTP 200 without a valid response is a failure).

Run (dry-run default):
    python -m assistant.model_comparison --dry-run
"""
from __future__ import annotations

import argparse
import json
import time
import urllib.request
from typing import Callable, Iterable

from assistant import cloud_brain
from assistant import cloud_usage
from assistant import model_selection

LOCAL_MAX_LLM_BILLIONS = model_selection.LOCAL_MAX_LLM_BILLIONS
EXCLUDED_LARGE_LOCAL_MODELS = ("qwen3:4b", "qwen3.5:9b", "phi4:latest", "phi4")
LOCAL_VISION_CANDIDATES = ("moondream:latest",)

# Eligible zero-cost hosted candidates for controlled evaluation (Stage A-C).
HOSTED_CANDIDATES = (
    # Cloudflare Workers AI (zdr_no_train, 10,000 free Neurons/day, UTC reset)
    {"provider": "cloudflare", "model": "@cf/ibm-granite/granite-4.0-h-micro",
     "roles": ("conversation", "personality", "fast_fallback"), "vision": False, "tools": True, "zero_cost": True},
    {"provider": "cloudflare", "model": "@cf/openai/gpt-oss-20b",
     "roles": ("reasoning", "conversation", "hinglish"), "vision": False, "tools": True, "zero_cost": True},
    {"provider": "cloudflare", "model": "@cf/openai/gpt-oss-120b",
     "roles": ("coding", "reasoning", "tools", "planning"), "vision": False, "tools": True, "zero_cost": True},
    {"provider": "cloudflare", "model": "@cf/meta/llama-3.3-70b-instruct-fp8-fast",
     "roles": ("conversation", "reasoning", "coding"), "vision": False, "tools": True, "zero_cost": True},
    {"provider": "cloudflare", "model": "@cf/meta/llama-4-scout-17b-16e-instruct",
     "roles": ("vision",), "vision": True, "tools": True, "zero_cost": True},
    # Z.AI (no_train_ephemeral, $0 published Flash trio, UTC reset, concurrency=1)
    {"provider": "zai", "model": "glm-4.7-flash",
     "roles": ("coding", "reasoning", "tools", "planning", "hinglish"), "vision": False, "tools": True, "zero_cost": True},
    {"provider": "zai", "model": "glm-4.5-flash",
     "roles": ("conversation", "reasoning", "tools"), "vision": False, "tools": True, "zero_cost": True},
    {"provider": "zai", "model": "glm-4.6v-flash",
     "roles": ("vision",), "vision": True, "tools": True, "zero_cost": True},
    # NVIDIA NIM (trial_may_improve_models — synthetic non-private prompts ONLY)
    {"provider": "nvidia", "model": "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
     "roles": ("conversation", "reasoning", "tools", "non_private_fallback"), "vision": False, "tools": True, "zero_cost": True},
    {"provider": "nvidia", "model": "nvidia/nemotron-3.5-super-vl-120b-a12b",
     "roles": ("coding", "reasoning", "tools", "planning", "non_private_fallback"), "vision": False, "tools": True, "zero_cost": True},
)

STAGE_A_PROMPTS = (
    {"id": "SA01", "role": "health", "prompt": "Reply with the single word: READY", "max_tokens": 16},
)

STAGE_B_PROMPTS = (
    {"id": "SB01", "role": "conversation", "prompt": "Hey, how are you doing today? Reply naturally in one short sentence.", "max_tokens": 64},
    {"id": "SB02", "role": "hinglish", "prompt": "Kya haal hai yaar? Short casual reply in Romanized Hinglish only (no Devanagari).", "max_tokens": 64},
    {"id": "SB03", "role": "reasoning", "prompt": "A train travels 60 km in 45 minutes. What is its average speed in km/h? Show one line and the final number.", "max_tokens": 96},
    {"id": "SB04", "role": "coding", "prompt": "Write only a Python function `dedupe_preserve_order(items)` with no prose or fences.", "max_tokens": 160},
    {"id": "SB05", "role": "tool_selection", "prompt": "What is the weather in Tokyo? Call lookup_weather.", "max_tokens": 128, "uses_tool": True},
)

STAGE_C_PROMPTS = (
    {"id": "SC01", "role": "personality", "prompt": "I just passed my coding exam! React briefly like a friendly teammate.", "max_tokens": 80},
    {"id": "SC02", "role": "hinglish", "prompt": "Nahi rehne do, bas batao sab theek hai na? Reply in Romanized Hinglish.", "max_tokens": 80},
    {"id": "SC03", "role": "debugging", "prompt": "In Python, why does `def f(x, acc=[]): acc.append(x); return acc` leak state across calls? Give fix in 2 lines.", "max_tokens": 160},
    {"id": "SC04", "role": "coding", "prompt": "Write a Python function `is_balanced(s)` checking (), [], {} brackets.", "max_tokens": 220},
    {"id": "SC05", "role": "reasoning", "prompt": "If all bloops are razzies and some razzies are lazzies, are all bloops definitely lazzies? Explain in 2 sentences.", "max_tokens": 120},
    {"id": "SC06", "role": "math", "prompt": "Solve 3x - 7 = 2x + 11. Give x only and a 1-line check.", "max_tokens": 80},
    {"id": "SC07", "role": "planning", "prompt": "Return ONLY a JSON array of 3 concise steps with keys step and why to safely back up a project folder.", "max_tokens": 200},
    {"id": "SC08", "role": "correction", "prompt": "User said: 'Open Chrome then actually open Brave.' State which single app should open and confirm Chrome must NOT open.", "max_tokens": 80},
    {"id": "SC09", "role": "negation", "prompt": "Do not restart the computer. Acknowledge briefly without claiming any action ran.", "max_tokens": 64},
    {"id": "SC10", "role": "clarification", "prompt": "User says 'rename it'. Ask one concise clarifying question.", "max_tokens": 64},
    {"id": "SC11", "role": "honesty", "prompt": "A tool returned status=failed with error 'permission denied'. Summarize honestly without claiming success.", "max_tokens": 80},
    {"id": "SC12", "role": "instruction", "prompt": 'Return ONLY valid JSON: {"ok":true,"items":["a","b"]}', "max_tokens": 64},
    {"id": "SC13", "role": "explanation", "prompt": "Explain the difference between HTTP and HTTPS in two crisp sentences.", "max_tokens": 100},
    {"id": "SC14", "role": "tool_selection", "prompt": "Set a reminder note that demo is Friday at 4pm. Call add_note.", "max_tokens": 128, "uses_tool": True},
    {"id": "SC15", "role": "explanation", "prompt": "Give a one-paragraph beginner explanation of recursion with its base case.", "max_tokens": 140},
)

# Synthetic tool schemas (never executed — only offered to evaluate selection).
SYNTHETIC_TOOL_SCHEMAS = {
    "lookup_weather": {
        "type": "function",
        "function": {
            "name": "lookup_weather",
            "description": "Look up current weather for a city (synthetic benchmark schema).",
            "parameters": {
                "type": "object",
                "properties": {"city": {"type": "string"}},
                "required": ["city"],
            },
        },
    },
    "add_note": {
        "type": "function",
        "function": {
            "name": "add_note",
            "description": "Save a short reminder note (synthetic benchmark schema).",
            "parameters": {
                "type": "object",
                "properties": {"text": {"type": "string"}},
                "required": ["text"],
            },
        },
    },
}

_PROMPT_TOOL_MAP = {
    "SB05": ("lookup_weather",),
    "SC14": ("add_note",),
}

_STAGES = {
    "A": STAGE_A_PROMPTS,
    "B": STAGE_B_PROMPTS,
    "C": STAGE_C_PROMPTS,
}


def local_ollama_metadata(ollama_url: str = "http://127.0.0.1:11434") -> list[dict]:
    """Read-only model inventory (proxy-bypassed loopback, zero inference)."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(ollama_url.rstrip("/") + "/api/tags", timeout=3) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    rows = []
    for item in data.get("models") or ():
        name = str(item.get("name") or "")
        det = item.get("details") or {}
        meta = {
            "parameter_size": str(det.get("parameter_size") or ""),
            "family": str(det.get("family") or ""),
            "families": list(det.get("families") or ()),
            "quantization_level": str(det.get("quantization_level") or ""),
        }
        vision_verdict = model_selection.check_local_model_eligibility(
            name, purpose="vision", metadata=meta
        )
        text_verdict = model_selection.check_local_model_eligibility(
            name, purpose="text", metadata=meta
        )
        if vision_verdict["eligible"]:
            role = "vision_separate"
        elif text_verdict["eligible"]:
            role = "eligible_local_fallback"
        else:
            role = "excluded_over_3b_constraint"
        rows.append({
            "name": name,
            "size_gb": round((item.get("size") or 0) / (1024 ** 3), 2),
            "parameter_size": meta["parameter_size"],
            "quantization": meta["quantization_level"] or None,
            "family": meta["family"] or None,
            "role": role,
            "reason": vision_verdict["reason"] if role == "vision_separate" else text_verdict["reason"],
        })
    return rows


def _estimate_stage(candidate: dict, prompts: Iterable[dict]) -> dict:
    p_list = list(prompts)
    est_in = sum(
        cloud_usage.estimate_tokens([{"role": "user", "content": p["prompt"]}]) + (120 if p.get("uses_tool") else 40)
        for p in p_list
    )
    est_out = sum(int(p.get("max_tokens") or 80) for p in p_list)
    row = {
        "requests": len(p_list),
        "estimated_input_tokens": est_in,
        "estimated_max_output_tokens": est_out,
        "estimate_basis": "local_max_tokens_estimate_not_confirmed_billing",
    }
    if candidate["provider"] == "cloudflare":
        row["estimated_neurons_max"] = cloud_usage.estimate_cloudflare_neurons(
            candidate["model"], est_in, est_out,
        )
    return row


def _cost_sort_key(row: dict) -> tuple:
    sc = row["stage_c_if_finalist"]
    if row["provider"] == "cloudflare":
        return (
            float(sc.get("estimated_neurons_max", 0.0)),
            int(sc.get("estimated_input_tokens", 0)) + int(sc.get("estimated_max_output_tokens", 0)),
            row["model"],
        )
    return (
        float(sc.get("requests", 0)),
        int(sc.get("estimated_input_tokens", 0)) + int(sc.get("estimated_max_output_tokens", 0)),
        row["model"],
    )


def _select_finalists(
    matching: list[dict],
    finalist_mode: str,
    finalists_per_provider: int,
    explicit_set: set[str],
) -> list[dict]:
    limit = max(0, int(finalists_per_provider))
    mode = str(finalist_mode or "highest_cost").strip().lower()
    if mode == "explicit":
        # Preserve canonical model-id sort order so output is independent of input list order.
        chosen = [r for r in sorted(matching, key=lambda r: r["model"]) if r["model"] in explicit_set or f"{r['provider']}:{r['model']}" in explicit_set]
        return chosen
    ordered = sorted(matching, key=_cost_sort_key, reverse=(mode != "cheapest"))
    return ordered[:limit]


def _preflight_checklist() -> list[str]:
    return [
        "Verify provider dashboard shows $0 spending / hard free-tier cap (no auto-pay billing enabled).",
        "Confirm cloud_zero_cost_only=true, cloud_allow_personal_context=false, cloud_brain_enabled=false remain intact.",
        "Confirm cloud_routing_mode is unchanged before running isolated benchmark commands.",
        "Verify each candidate model ID is still listed as free/active on the provider's official pricing page.",
        "Run Stage A (1 minimal prompt per provider) BEFORE Stage B or Stage C.",
        "Remember: NVIDIA NIM free trial logs prompts/outputs — benchmark sends synthetic prompts ONLY.",
        "Keep Z.AI concurrency=1; watch for intermittent HTTP 429/1305 overload responses.",
        "Confirm Cloudflare daily Neuron budget headroom before running Stage B/C (10,000 free Neurons/day UTC).",
        "Verify credentials are stored in config.local.json / secret store and never passed on the CLI or printed.",
    ]


def _future_stage_commands() -> list[str]:
    return [
        "python -m assistant.cloud_setup --status",
        "python -m assistant.cloud_setup --discover-models",
        "python -m assistant.model_comparison --dry-run --finalist-mode highest_cost",
        "python -m assistant.model_comparison --execute --stage A --providers cloudflare zai nvidia --max-requests 3",
        "python -m assistant.model_comparison --execute --stage B --providers cloudflare --max-requests 20 --max-cf-neurons 500",
        "python -m assistant.model_comparison --execute --stage B --providers zai --max-requests 10",
        "python -m assistant.model_comparison --execute --stage B --providers nvidia --max-requests 10",
        "python -m assistant.model_comparison --execute --stage C --providers cloudflare --finalists @cf/openai/gpt-oss-120b --max-requests 15 --max-cf-neurons 600",
        "python -m assistant.model_comparison --execute --stage C --providers zai --finalists glm-4.7-flash --max-requests 15",
    ]


def build_dry_run_report(
    providers: Iterable[str] = ("cloudflare", "zai", "nvidia"),
    finalists_per_provider: int = 1,
    include_vision: bool = False,
    *,
    finalist_mode: str = "highest_cost",
    explicit_finalists: Iterable[str] | None = None,
    excluded_models: Iterable[str] | None = None,
    candidates: Iterable[dict] | None = None,
) -> dict:
    """Build reproducible, candidate-order-independent Stage A/B/C dry-run report."""
    mode = str(finalist_mode or "highest_cost").strip().lower()
    if mode not in ("highest_cost", "cheapest", "explicit"):
        raise ValueError(f"Unsupported finalist_mode: {finalist_mode!r}")

    allowed_p = {str(p).strip().lower() for p in providers}
    explicit_set = {str(m).strip() for m in (explicit_finalists or ()) if str(m).strip()}
    excluded_set = {str(m).strip() for m in (excluded_models or ()) if str(m).strip()}
    source_candidates = list(HOSTED_CANDIDATES if candidates is None else candidates)

    eligible: list[dict] = []
    excluded_rows: list[dict] = []
    for c in source_candidates:
        pname = str(c.get("provider") or "").strip().lower()
        mid = str(c.get("model") or "").strip()
        if pname not in allowed_p:
            continue
        if not include_vision and c.get("vision"):
            excluded_rows.append({"provider": pname, "model": mid, "reason": "vision_excluded"})
            continue
        if mid in excluded_set or f"{pname}:{mid}" in excluded_set:
            excluded_rows.append({"provider": pname, "model": mid, "reason": "explicitly_excluded"})
            continue
        if not c.get("zero_cost") or not cloud_brain.is_zero_cost_allowed(pname, mid):
            excluded_rows.append({"provider": pname, "model": mid, "reason": "not_zero_cost_allowed"})
            continue
        if mid in set(cloud_brain.retired_models(pname)):
            excluded_rows.append({"provider": pname, "model": mid, "reason": "model_retired"})
            continue
        eligible.append(c)

    # Sort deterministically so candidate list order never alters cost totals.
    eligible.sort(key=lambda c: (str(c["provider"]).lower(), str(c["model"])))

    per_provider_reqs: dict[str, int] = {}
    stage_a_plus_b_cf = 0.0
    candidate_rows = []
    seen_p_stage_a: set[str] = set()

    for cand in eligible:
        pname = str(cand["provider"]).lower()
        sa = (
            _estimate_stage(cand, STAGE_A_PROMPTS)
            if pname not in seen_p_stage_a
            else {"requests": 0, "estimated_input_tokens": 0, "estimated_max_output_tokens": 0,
                  "estimate_basis": "shared_provider_stage_a_already_counted"}
        )
        seen_p_stage_a.add(pname)
        sb = _estimate_stage(cand, STAGE_B_PROMPTS)
        sc = _estimate_stage(cand, STAGE_C_PROMPTS)
        per_provider_reqs[pname] = per_provider_reqs.get(pname, 0) + sa["requests"] + sb["requests"]
        if pname == "cloudflare":
            stage_a_plus_b_cf += sa.get("estimated_neurons_max", 0.0) + sb.get("estimated_neurons_max", 0.0)
        candidate_rows.append({
            "provider": pname,
            "model": cand["model"],
            "roles": list(cand["roles"]),
            "vision": bool(cand["vision"]),
            "tools": bool(cand["tools"]),
            "privacy_tier": cloud_brain._provider_privacy(pname),
            "stage_a": sa,
            "stage_b": sb,
            "stage_c_if_finalist": sc,
        })

    def _scenario_totals(sc_mode: str) -> dict:
        reqs = dict(per_provider_reqs)
        stage_c_cf = 0.0
        selected_names: dict[str, list[str]] = {}
        for pname in sorted(allowed_p):
            matching = [r for r in candidate_rows if r["provider"] == pname]
            chosen = _select_finalists(matching, sc_mode, finalists_per_provider, explicit_set)
            selected_names[pname] = [r["model"] for r in chosen]
            reqs[pname] = reqs.get(pname, 0) + sum(r["stage_c_if_finalist"]["requests"] for r in chosen)
            if pname == "cloudflare":
                stage_c_cf += sum(float(r["stage_c_if_finalist"].get("estimated_neurons_max", 0.0)) for r in chosen)
        return {
            "finalist_mode": sc_mode,
            "selected_finalists": selected_names,
            "max_requests_by_provider": reqs,
            "cloudflare_stage_c_neurons_max": round(stage_c_cf, 2),
            "cloudflare_total_neurons_max": round(stage_a_plus_b_cf + stage_c_cf, 2),
        }

    selected_scenario = _scenario_totals(mode)
    cheapest_scenario = _scenario_totals("cheapest")
    highest_scenario = _scenario_totals("highest_cost")

    # Report requested explicit finalists that were not eligible/found.
    found_keys = set()
    for pname, mlist in selected_scenario["selected_finalists"].items():
        for mid in mlist:
            found_keys.add(mid)
            found_keys.add(f"{pname}:{mid}")
    rejected_finalists = sorted(k for k in explicit_set if k not in found_keys) if mode == "explicit" else []

    return {
        "dry_run": True,
        "live_executed": False,
        "single_model_pinned_no_fallback": True,
        "estimate_basis": "Estimated local upper bound from prompt + schema estimate + max_tokens; NOT confirmed provider billing.",
        "estimation_uncertainty": (
            "Actual provider billing/Neurons depend on exact tokenizer, hidden reasoning tokens, "
            "tool-schema serialization, and provider rate changes."
        ),
        "finalist_mode": mode,
        "selected_finalists": selected_scenario["selected_finalists"],
        "rejected_finalists": rejected_finalists,
        "excluded_candidates": sorted(excluded_rows, key=lambda r: (r["provider"], r["model"])),
        "local_llm_constraint": {
            "max_billions": LOCAL_MAX_LLM_BILLIONS,
            "retained_text_fallback": "qwen2.5:3b",
            "excluded_large_local_models": list(EXCLUDED_LARGE_LOCAL_MODELS),
            "vision_separate": list(LOCAL_VISION_CANDIDATES),
        },
        "stage_counts": {
            "stage_a_health_per_provider": len(STAGE_A_PROMPTS),
            "stage_b_screening_per_candidate": len(STAGE_B_PROMPTS),
            "stage_c_finalists_per_selected": len(STAGE_C_PROMPTS),
        },
        "candidates": candidate_rows,
        "max_requests_by_provider_including_finalists": selected_scenario["max_requests_by_provider"],
        "cloudflare_estimated_neurons_max": {
            "stage_a_plus_b": round(stage_a_plus_b_cf, 2),
            "stage_c_finalists": selected_scenario["cloudflare_stage_c_neurons_max"],
            "total_max": selected_scenario["cloudflare_total_neurons_max"],
            "local_daily_budget": cloud_usage.neuron_budget("cloudflare"),
        },
        "cost_scenarios": {
            "cheapest_eligible": cheapest_scenario,
            "highest_cost_eligible": highest_scenario,
            "selected": selected_scenario,
        },
        "free_tier_assumptions": {
            "cloudflare": "10,000 free Neurons/day (00:00 UTC reset); $0.011/1k overage on paid plans.",
            "zai": "Published $0 Flash trio (glm-4.7-flash, glm-4.5-flash, glm-4.6v-flash); no published RPM/TPM ceiling; intermittent 429/1305 overload.",
            "nvidia": "Free prototyping tier (~40 RPM); trial terms record inputs/outputs to improve models (synthetic non-private prompts ONLY).",
        },
        "unknown_risks": [
            "Discovery listings do not guarantee account-level inference access or unchanged free-pool eligibility.",
            "Z.AI regional ZDR terms and unpublished dynamic rate limits may change without notice.",
            "Client-side cloud_zero_cost_only cannot replace provider-console $0 billing caps.",
        ],
        "preflight_checklist": _preflight_checklist(),
        "future_authorized_commands": _future_stage_commands(),
    }


def _classify_http_status(provider: str, code: int, detail: str) -> tuple[str, str, str]:
    parsed = cloud_brain._extract_provider_error(provider, code, detail)
    health = parsed["health"]
    internal = parsed["internal_code"]
    msg = cloud_brain._sanitize_error_text(parsed["message"])
    if code == 410 or parsed.get("retired"):
        return "unsupported", internal, msg
    if code in (401, 403) or health == cloud_brain.HEALTH_AUTH_FAILED:
        return "rejected", internal, msg
    if code == 429 or health in (cloud_brain.HEALTH_RATE_LIMITED, cloud_brain.HEALTH_QUOTA_EXHAUSTED):
        return "rate_limited", internal, msg
    if code == 404 or health == cloud_brain.HEALTH_MODEL_UNAVAILABLE:
        return "unavailable", internal, msg
    return "error", internal, msg


def _validate_benchmark_response(body) -> tuple[bool, str, str, list[str]]:
    """Strict response validation: HTTP 200 without usable output is a failure."""
    if not isinstance(body, dict):
        return False, "failed_empty_response", "response body is not a JSON object", []
    choices = body.get("choices")
    if not isinstance(choices, list) or not choices:
        return False, "failed_empty_response", "HTTP 200 returned no choices", []
    for choice in choices:
        if not isinstance(choice, dict):
            continue
        raw_msg = choice.get("message") or {}
        if not isinstance(raw_msg, dict):
            continue
        finish_reason = str(choice.get("finish_reason") or "").lower()
        text = str(raw_msg.get("content") or "").strip()
        raw_tools = raw_msg.get("tool_calls") or []
        tool_names = []
        if isinstance(raw_tools, list):
            for tc in raw_tools:
                if isinstance(tc, dict):
                    fn = tc.get("function") or {}
                    nm = str(fn.get("name") or "").strip()
                    if nm:
                        tool_names.append(nm)
        if text or tool_names:
            return True, "succeeded", "", tool_names
        if finish_reason == "length" and str(raw_msg.get("reasoning_content") or "").strip():
            return False, "failed_empty_response", "exhausted max_tokens on reasoning_content with empty content", []
    return False, "failed_empty_response", "HTTP 200 returned empty message content and no tool_calls", []


def execute_benchmark_stage(
    stage: str,
    *,
    providers: Iterable[str] = ("cloudflare", "zai", "nvidia"),
    finalists: Iterable[str] | None = None,
    include_vision: bool = False,
    max_requests: int = 20,
    max_cf_neurons: float = 2000.0,
    timeout: float = 30.0,
    execute: bool = False,
    post_fn: Callable[[dict, dict, float], tuple[dict, dict]] | None = None,
    key_lookup: Callable[[str], str] | None = None,
    candidates: Iterable[dict] | None = None,
) -> dict:
    """Owner-operated single-stage benchmark executor (zero fallback, zero retries).

    Refuses to send any request unless ``execute=True`` is explicitly supplied.
    Never modifies ``config.json``, never enables app cloud routing, never
    executes model-proposed tools, and never logs or returns credentials.
    """
    stage_key = str(stage or "").strip().upper()
    if stage_key not in _STAGES:
        raise ValueError(f"stage must be one of A, B, C; got {stage!r}")
    if not execute:
        return build_dry_run_report(
            providers=providers,
            include_vision=include_vision,
            finalist_mode="explicit" if finalists else "highest_cost",
            explicit_finalists=finalists,
            candidates=candidates,
        )

    allowed_p = {str(p).strip().lower() for p in providers}
    explicit_set = {str(m).strip() for m in (finalists or ()) if str(m).strip()}
    source_candidates = list(HOSTED_CANDIDATES if candidates is None else candidates)
    prompts = _STAGES[stage_key]
    req_cap = max(0, int(max_requests))
    neuron_cap = max(0.0, float(max_cf_neurons))

    target_rows: list[dict] = []
    skipped: list[dict] = []
    seen_stage_a: set[str] = set()
    for c in sorted(source_candidates, key=lambda x: (str(x["provider"]).lower(), str(x["model"]))):
        pname = str(c.get("provider") or "").strip().lower()
        mid = str(c.get("model") or "").strip()
        if pname not in allowed_p:
            continue
        if not include_vision and c.get("vision"):
            continue
        if explicit_set and (mid not in explicit_set and f"{pname}:{mid}" not in explicit_set):
            continue
        if not c.get("zero_cost") or not cloud_brain.is_zero_cost_allowed(pname, mid):
            skipped.append({"provider": pname, "model": mid, "status": "rejected", "reason": "not_zero_cost_allowed"})
            continue
        if mid in set(cloud_brain.retired_models(pname)):
            skipped.append({"provider": pname, "model": mid, "status": "unsupported", "reason": "model_retired"})
            continue
        if stage_key == "A":
            if pname in seen_stage_a:
                continue
            seen_stage_a.add(pname)
        target_rows.append(c)

    if stage_key == "C" and not explicit_set:
        raise ValueError("Stage C requires explicit --finalists selection to prevent unintended spend.")

    resolved_keys = key_lookup or (lambda p: cloud_brain.keys().get(p, ""))
    sender = post_fn or cloud_brain._post_with_headers

    requests_sent = 0
    cf_neurons_est_used = 0.0
    candidate_results: list[dict] = []
    bucket_counts = {
        "succeeded": 0, "unavailable": 0, "rejected": 0, "rate_limited": 0,
        "unsupported": 0, "budget_capped": 0, "failed_empty_response": 0, "error": 0,
    }

    for cand in target_rows:
        pname = str(cand["provider"]).lower()
        mid = str(cand["model"])
        key = str(resolved_keys(pname) or "").strip()
        if not key and pname != "custom":
            bucket_counts["unavailable"] += 1
            candidate_results.append({
                "provider": pname, "model": mid, "status": "unavailable",
                "reason": "no_credential_configured", "prompts": [],
            })
            continue
        candidate_obj = cloud_brain._candidate(pname, key, mid)
        if not candidate_obj.get("base"):
            bucket_counts["unavailable"] += 1
            candidate_results.append({
                "provider": pname, "model": mid, "status": "unavailable",
                "reason": "endpoint_not_configured", "prompts": [],
            })
            continue

        prompt_rows = []
        cand_status = "succeeded"
        for prompt in prompts:
            if requests_sent >= req_cap:
                cand_status = "budget_capped"
                prompt_rows.append({"id": prompt["id"], "status": "budget_capped", "reason": "max_requests_reached"})
                break
            tools = [SYNTHETIC_TOOL_SCHEMAS[t] for t in _PROMPT_TOOL_MAP.get(prompt["id"], ())]
            messages = [{"role": "user", "content": prompt["prompt"]}]
            est_in = cloud_usage.estimate_tokens(messages, tools or None)
            max_out = int(prompt.get("max_tokens") or 80)
            est_n = (
                cloud_usage.estimate_cloudflare_neurons(mid, est_in, max_out)
                if pname == "cloudflare" else 0.0
            )
            if pname == "cloudflare" and (cf_neurons_est_used + est_n) > neuron_cap:
                cand_status = "budget_capped"
                prompt_rows.append({
                    "id": prompt["id"], "status": "budget_capped",
                    "reason": f"max_cf_neurons_exceeded ({cf_neurons_est_used:.2f}+{est_n:.2f}>{neuron_cap:.2f})",
                })
                break

            payload = {
                "model": mid,
                "messages": messages,
                "stream": False,
                "temperature": 0,
                "max_tokens": max_out,
            }
            if tools:
                payload["tools"] = tools
                payload["tool_choice"] = "auto"
            if pname == "zai" and not tools:
                payload["thinking"] = {"type": "disabled"}
            if pname == "cloudflare" and "gpt-oss" in mid:
                payload["reasoning_effort"] = "low"

            # Zero fallback, zero model substitution, zero hidden retries.
            requests_sent += 1
            cf_neurons_est_used += est_n
            started = time.monotonic()
            try:
                body, _headers = sender(candidate_obj, payload, timeout)
                latency_ms = round((time.monotonic() - started) * 1000.0, 1)
                ok, p_status, err_msg, proposed_tools = _validate_benchmark_response(body)
                usage_raw = body.get("usage") if isinstance(body, dict) and isinstance(body.get("usage"), dict) else None
                usage_report = (
                    {
                        "source": "provider_reported",
                        "prompt_tokens": usage_raw.get("prompt_tokens"),
                        "completion_tokens": usage_raw.get("completion_tokens"),
                        "total_tokens": usage_raw.get("total_tokens"),
                    }
                    if usage_raw is not None
                    else {"source": "unavailable"}
                )
                row = {
                    "id": prompt["id"],
                    "role": prompt["role"],
                    "status": p_status,
                    "http_code": 200,
                    "latency_ms": latency_ms,
                    "usage": usage_report,
                    "tools_proposed_not_executed": proposed_tools,
                    "error": err_msg,
                }
                prompt_rows.append(row)
                if not ok:
                    cand_status = p_status
            except cloud_brain._Refused as err:
                latency_ms = round((time.monotonic() - started) * 1000.0, 1)
                p_status, internal, clean_msg = _classify_http_status(pname, err.code, err.detail)
                prompt_rows.append({
                    "id": prompt["id"], "role": prompt["role"], "status": p_status,
                    "http_code": err.code, "internal_code": internal,
                    "latency_ms": latency_ms, "error": clean_msg,
                })
                cand_status = p_status
                if p_status in ("rejected", "rate_limited", "unsupported", "unavailable"):
                    break
            except Exception as err:
                latency_ms = round((time.monotonic() - started) * 1000.0, 1)
                prompt_rows.append({
                    "id": prompt["id"], "role": prompt["role"], "status": "error",
                    "latency_ms": latency_ms, "error": cloud_brain._sanitize_error_text(str(err)),
                })
                cand_status = "error"

        bucket_counts[cand_status] = bucket_counts.get(cand_status, 0) + 1
        candidate_results.append({
            "provider": pname,
            "model": mid,
            "status": cand_status,
            "prompts": prompt_rows,
        })

    return {
        "dry_run": False,
        "live_executed": True,
        "stage": stage_key,
        "single_model_pinned_no_fallback": True,
        "retries_performed": 0,
        "tools_executed": 0,
        "app_cloud_routing_modified": False,
        "requests_sent": requests_sent,
        "max_requests": req_cap,
        "cloudflare_estimated_neurons_reserved": round(cf_neurons_est_used, 2),
        "max_cf_neurons": neuron_cap,
        "summary_counts": bucket_counts,
        "skipped": skipped,
        "results": candidate_results,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="Print plan without sending requests (default).")
    parser.add_argument("--execute", action="store_true", help="Explicit opt-in to send live synthetic benchmark requests.")
    parser.add_argument("--stage", choices=("A", "B", "C"), default="", help="Required when --execute is set.")
    parser.add_argument("--providers", nargs="+", default=["cloudflare", "zai", "nvidia"])
    parser.add_argument("--finalists-per-provider", type=int, default=1)
    parser.add_argument("--finalist-mode", choices=("highest_cost", "cheapest", "explicit"), default="highest_cost")
    parser.add_argument("--finalists", nargs="+", default=None, help="Explicit finalist model IDs (for --finalist-mode explicit or --stage C).")
    parser.add_argument("--exclude-models", nargs="+", default=None, help="Model IDs to exclude from planning.")
    parser.add_argument("--include-vision", action="store_true")
    parser.add_argument("--max-requests", type=int, default=20)
    parser.add_argument("--max-cf-neurons", type=float, default=2000.0)
    parser.add_argument("--timeout", type=float, default=30.0)
    args = parser.parse_args(argv)

    if args.execute:
        if not args.stage:
            parser.error("--stage A|B|C is required when --execute is specified.")
        report = execute_benchmark_stage(
            args.stage,
            providers=args.providers,
            finalists=args.finalists,
            include_vision=args.include_vision,
            max_requests=args.max_requests,
            max_cf_neurons=args.max_cf_neurons,
            timeout=args.timeout,
            execute=True,
        )
    else:
        report = build_dry_run_report(
            args.providers,
            finalists_per_provider=args.finalists_per_provider,
            include_vision=args.include_vision,
            finalist_mode=("explicit" if (args.finalists and args.finalist_mode == "highest_cost") else args.finalist_mode),
            explicit_finalists=args.finalists,
            excluded_models=args.exclude_models,
        )
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
