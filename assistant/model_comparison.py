"""Controlled 3-stage model comparison planner (dry-run only by default).

Prepares reproducible, single-model-pinned comparisons (zero provider fallback
contamination) across zero-cost-eligible hosted candidates while enforcing the
owner's <=3B local LLM hardware constraint (``qwen2.5:3b`` only; ``qwen3:4b``,
``qwen3.5:9b``, and ``phi4`` are excluded from benchmarking/selection, and
``moondream:latest`` is kept separate as a vision candidate).

No credentials are read and no hosted inference requests are sent by this
module unless the owner explicitly runs an authorized live command later.

Run:
    python -m assistant.model_comparison --dry-run
"""
from __future__ import annotations

import argparse
import json
import urllib.request
from typing import Iterable

from assistant import cloud_brain
from assistant import cloud_usage

LOCAL_MAX_LLM_BILLIONS = 3.0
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


def local_ollama_metadata(ollama_url: str = "http://127.0.0.1:11434") -> list[dict]:
    """Read-only model inventory (proxy-bypassed loopback, zero inference)."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(ollama_url.rstrip("/") + "/api/tags", timeout=3) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    rows = []
    for item in data.get("models") or ():
        name = str(item.get("name") or "")
        det = item.get("details") or {}
        param = str(det.get("parameter_size") or "")
        billions = None
        if param.upper().endswith("B"):
            try:
                billions = float(param[:-1])
            except ValueError:
                billions = None
        is_vision = "moondream" in name.lower() or "vl" in name.lower()
        eligible_text = (not is_vision) and (billions is not None and billions <= LOCAL_MAX_LLM_BILLIONS or name == "qwen2.5:3b")
        rows.append({
            "name": name,
            "size_gb": round((item.get("size") or 0) / (1024 ** 3), 2),
            "parameter_size": param,
            "quantization": det.get("quantization_level"),
            "family": det.get("family"),
            "role": "vision_separate" if is_vision else ("eligible_local_fallback" if eligible_text else "excluded_over_3b_constraint"),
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
    }
    if candidate["provider"] == "cloudflare":
        row["estimated_neurons_max"] = cloud_usage.estimate_cloudflare_neurons(
            candidate["model"], est_in, est_out,
        )
    return row


def build_dry_run_report(
    providers: Iterable[str] = ("cloudflare", "zai", "nvidia"),
    finalists_per_provider: int = 1,
    include_vision: bool = False,
) -> dict:
    """Build reproducible Stage A/B/C dry-run cost & eligibility report (zero calls)."""
    allowed_p = {str(p).strip().lower() for p in providers}
    candidates = [
        c for c in HOSTED_CANDIDATES
        if c["provider"] in allowed_p
        and c["zero_cost"]
        and (include_vision or not c["vision"])
        and cloud_brain.is_zero_cost_allowed(c["provider"], c["model"])
    ]
    per_provider_reqs: dict[str, int] = {}
    per_provider_cf_neurons = 0.0
    candidate_rows = []
    seen_p_stage_a = set()

    for cand in candidates:
        pname = cand["provider"]
        sa = _estimate_stage(cand, STAGE_A_PROMPTS) if pname not in seen_p_stage_a else {"requests": 0, "estimated_input_tokens": 0, "estimated_max_output_tokens": 0}
        seen_p_stage_a.add(pname)
        sb = _estimate_stage(cand, STAGE_B_PROMPTS)
        sc = _estimate_stage(cand, STAGE_C_PROMPTS)
        total_b_plus_a = sa["requests"] + sb["requests"]
        per_provider_reqs[pname] = per_provider_reqs.get(pname, 0) + total_b_plus_a
        if pname == "cloudflare":
            per_provider_cf_neurons += sa.get("estimated_neurons_max", 0.0) + sb.get("estimated_neurons_max", 0.0)
        candidate_rows.append({
            "provider": pname,
            "model": cand["model"],
            "roles": list(cand["roles"]),
            "vision": cand["vision"],
            "tools": cand["tools"],
            "privacy_tier": cloud_brain._provider_privacy(pname),
            "stage_a": sa,
            "stage_b": sb,
            "stage_c_if_finalist": sc,
        })

    # Add Stage C budget estimate assuming `finalists_per_provider` selected.
    stage_c_max_cf = 0.0
    for pname in sorted(allowed_p):
        matching = [r for r in candidate_rows if r["provider"] == pname]
        chosen_finalists = matching[:max(0, int(finalists_per_provider))]
        extra_reqs = sum(r["stage_c_if_finalist"]["requests"] for r in chosen_finalists)
        per_provider_reqs[pname] = per_provider_reqs.get(pname, 0) + extra_reqs
        if pname == "cloudflare":
            stage_c_max_cf += sum(r["stage_c_if_finalist"].get("estimated_neurons_max", 0.0) for r in chosen_finalists)

    return {
        "dry_run": True,
        "live_executed": False,
        "single_model_pinned_no_fallback": True,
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
        "max_requests_by_provider_including_finalists": per_provider_reqs,
        "cloudflare_estimated_neurons_max": {
            "stage_a_plus_b": round(per_provider_cf_neurons, 2),
            "stage_c_finalists": round(stage_c_max_cf, 2),
            "total_max": round(per_provider_cf_neurons + stage_c_max_cf, 2),
            "local_daily_budget": cloud_usage.neuron_budget("cloudflare"),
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
        "future_authorized_commands": [
            "python -m assistant.cloud_setup --status",
            "python -m assistant.cloud_setup --discover-models",
            "python -m assistant.cloud_setup --test cloudflare",
            "python -m assistant.cloud_setup --test zai",
            "python -m assistant.cloud_setup --test nvidia",
            "python -m assistant.cloud_setup --benchmark --dry-run",
            "python -m assistant.intelligence_eval --mode dry-run --providers cloudflare zai nvidia --max-requests 20",
        ],
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", default=True)
    parser.add_argument("--providers", nargs="+", default=["cloudflare", "zai", "nvidia"])
    parser.add_argument("--finalists-per-provider", type=int, default=1)
    parser.add_argument("--include-vision", action="store_true")
    args = parser.parse_args(argv)
    print(json.dumps(
        build_dry_run_report(
            args.providers,
            finalists_per_provider=args.finalists_per_provider,
            include_vision=args.include_vision,
        ),
        indent=2,
    ))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
