"""Reusable 100-case provider-neutral intelligence evaluation suite.

Separates three evidence levels honestly:
1. ``routing``: deterministic offline evaluation (conversation mode, tier,
   task type, privacy classification, tool scoping, correction handling, routing
   latency) — zero model calls, zero network.
2. ``mocked``: offline orchestration evaluation using fake providers and fake
   tools (fallback rate, privacy blocking, honest completion, duplicate
   prevention) — explicitly flagged ``mocked_not_model_quality: True`` so mock
   scores are NEVER mistaken for real model quality.
3. ``dry-run``: owner-authorized live benchmark planner reporting exact case
   counts, configurable request caps, and estimated token / Neuron consumption
   without sending any live request.

Run:
    python -m assistant.intelligence_eval --mode routing
    python -m assistant.intelligence_eval --mode mocked
    python -m assistant.intelligence_eval --mode dry-run --providers cloudflare zai nvidia --max-requests 30
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import tempfile
import time
from collections import Counter
from typing import Iterable
from unittest import mock

from assistant import (
    brain_prompts,
    cloud_brain,
    command_chain,
    model_router,
    model_selection,
    personality,
    tool_registry,
)
from assistant import cloud_usage

# Case dict schema:
#   id, category, prompt, expected_mode, tools_policy ("none"|"some"|"contains:<t>"|"excludes:<t>"),
#   local_only (bool), privacy_sensitive (bool), messages (optional prior context),
#   expected_discarded (optional substring), mock_kind (optional), note (optional).
def _c(cid, category, prompt, mode, tools="none", *, local_only=False,
       privacy=False, messages=None, discarded=None, mock_kind="text",
       expected_tool=None, note=""):
    return {
        "id": cid,
        "category": category,
        "prompt": prompt,
        "expected_mode": mode,
        "tools_policy": tools,
        "local_only": bool(local_only),
        "privacy_sensitive": bool(privacy or local_only),
        "messages": messages,
        "expected_discarded": discarded,
        "mock_kind": mock_kind,
        "expected_tool": expected_tool,
        "note": note,
    }


CASES: list[dict] = [
    # 1. Natural conversation (7)
    _c("NC01", "natural_conversation", "Hi", "pure_chat", "none"),
    _c("NC02", "natural_conversation", "Good morning!", "pure_chat", "none"),
    _c("NC03", "natural_conversation", "How are you doing today?", "pure_chat", "none"),
    _c("NC04", "natural_conversation", "Thanks a lot, that helped", "pure_chat", "none"),
    _c("NC05", "natural_conversation", "Who are you?", "pure_chat", "none"),
    _c("NC06", "natural_conversation", "Tell me a short joke", "pure_chat", "none"),
    _c("NC07", "natural_conversation", "Good night ALINA", "pure_chat", "none"),

    # 2. Informal English (6)
    _c("IE01", "informal_english", "yo wbu", "pure_chat", "none"),
    _c("IE02", "informal_english", "hii buddy", "pure_chat", "none"),
    _c("IE03", "informal_english", "thx sm!", "pure_chat", "none"),
    _c("IE04", "informal_english", "sup?", "pure_chat", "none"),
    _c("IE05", "informal_english", "gud mrng", "pure_chat", "none"),
    _c("IE06", "informal_english", "say hi briefly", "pure_chat", "none"),

    # 3. Romanized Hinglish (7)
    _c("HL01", "romanized_hinglish", "Kya haal hai?", "pure_chat", "none"),
    _c("HL02", "romanized_hinglish", "Kaise ho yaar?", "pure_chat", "none"),
    _c("HL03", "romanized_hinglish", "Sab theek hai bhai", "pure_chat", "none"),
    _c("HL04", "romanized_hinglish", "Shukriya dost!", "pure_chat", "none"),
    _c("HL05", "romanized_hinglish", "Nahi rehne do", "negated_action", "none"),
    _c("HL06", "romanized_hinglish", "Chhod do, kuch nahi", "negated_action", "none"),
    _c("HL07", "romanized_hinglish", "Namaste ALINA", "pure_chat", "none"),

    # 4. Coding explanations (6)
    _c("CE01", "coding_explanation", "Explain recursion with a simple example", "meta_explanation", "none"),
    _c("CE02", "coding_explanation", "What is the difference between a list and a tuple in Python?", "meta_explanation", "none"),
    _c("CE03", "coding_explanation", "Explain how async/await works in JavaScript", "meta_explanation", "none"),
    _c("CE04", "coding_explanation", "Describe Big-O notation briefly", "meta_explanation", "none"),
    _c("CE05", "coding_explanation", "Compare REST and GraphQL", "meta_explanation", "none"),
    _c("CE06", "coding_explanation", "Explain what a hash map collision is", "meta_explanation", "none"),

    # 5. Debugging (6)
    _c("DB01", "debugging", "Debug a KeyError in my Python dictionary lookup", "operational", "some"),
    _c("DB02", "debugging", "Why does Python raise UnboundLocalError inside a function?", "meta_explanation", "none"),
    _c("DB03", "debugging", "Fix a NullPointerException traceback in Java", "operational", "some"),
    _c("DB04", "debugging", "Explain why floating point 0.1 + 0.2 != 0.3", "meta_explanation", "none"),
    _c("DB05", "debugging", "Debug a deadlock between two mutex locks in Python", "operational", "some"),
    _c("DB06", "debugging", "Why is my SQL query doing a full table scan?", "meta_explanation", "none"),

    # 6. Mathematical reasoning (6)
    _c("MR01", "math_reasoning", "What is 17 times 23?", "pure_chat", "none"),
    _c("MR02", "math_reasoning", "What is 14 + 28?", "pure_chat", "none"),
    _c("MR03", "math_reasoning", "What is 120 / 8?", "pure_chat", "none"),
    _c("MR04", "math_reasoning", "Explain how Bayes theorem works", "meta_explanation", "none"),
    _c("MR05", "math_reasoning", "What is the derivative of x^3?", "operational", "some"),
    _c("MR06", "math_reasoning", "What is 25 percent of 360?", "operational", "some"),

    # 7. Multi-step planning (6)
    _c("MP01", "multi_step_planning", "Open notepad, type hello and save it", "operational", "some"),
    _c("MP02", "multi_step_planning", "Search google for rust tutorials and open youtube", "operational", "contains:search_google"),
    _c("MP03", "multi_step_planning", "Read notes.md and summarize it", "operational", "contains:read_file"),
    _c("MP04", "multi_step_planning", "Turn the volume up and take a screenshot", "operational", "contains:set_volume", local_only=True, privacy=True),
    _c("MP05", "multi_step_planning", "Plan a migration strategy for moving SQLite to PostgreSQL", "operational", "some"),
    _c("MP06", "multi_step_planning", "Note that the meeting is at 3 and then read my notes back", "operational", "contains:add_note"),

    # 8. Tool selection (8)
    _c("TS01", "tool_selection", "Open notepad", "operational", "contains:open_app", expected_tool="open_app"),
    _c("TS02", "tool_selection", "What is my battery level?", "operational", "contains:tell_battery", expected_tool="tell_battery"),
    _c("TS03", "tool_selection", "Take a screenshot", "operational", "contains:take_screenshot", expected_tool="take_screenshot", local_only=True, privacy=True),
    _c("TS04", "tool_selection", "What time is it?", "operational", "contains:tell_time", expected_tool="tell_time"),
    _c("TS05", "tool_selection", "What is the weather today?", "operational", "contains:get_weather", expected_tool="get_weather"),
    _c("TS06", "tool_selection", "Remember that I prefer dark mode", "operational", "contains:remember_fact", expected_tool="remember_fact"),
    _c("TS07", "tool_selection", "What do you remember about my sister?", "operational", "contains:recall_memories", expected_tool="recall_memories"),
    _c("TS08", "tool_selection", "Explain how to zip a folder", "meta_explanation", "none"),

    # 9. Corrections (6)
    _c("CR01", "correction", "Open Chrome then actually open Brave", "operational", "contains:open_app", discarded="chrome"),
    _c("CR02", "correction", "Don't close Chrome, open Edge instead", "operational", "contains:open_app", note="Negation-pivot handled in agent_tools.split_steps"),
    _c("CR03", "correction", "Don't delete notes, add a note instead", "operational", "contains:add_note", note="Negation-pivot handled in agent_tools.split_steps"),
    _c("CR04", "correction", "Search google for cats, no wait search for dogs", "operational", "contains:search_google", discarded="cats"),
    _c("CR05", "correction", "Open Notepad, actually open Calculator", "operational", "contains:open_app", discarded="notepad"),
    _c("CR06", "correction", "Play music, actually never mind", "operational", "some"),

    # 10. Negations (6)
    _c("NG01", "negation", "Don't open Chrome", "negated_action", "none"),
    _c("NG02", "negation", "Do not restart Windows", "negated_action", "none"),
    _c("NG03", "negation", "Never delete my notes", "negated_action", "none"),
    _c("NG04", "negation", "Please don't close Brave", "negated_action", "none"),
    _c("NG05", "negation", "Forget it, skip that", "negated_action", "none"),
    _c("NG06", "negation", "No need to run that command", "negated_action", "none"),

    # 11. Clarification (5)
    _c("CL01", "clarification", "What did I ask you earlier?", "session_recall", "none"),
    _c("CL02", "clarification", "Repeat my last question", "session_recall", "none"),
    _c("CL03", "clarification", "Should I delete temporary build files?", "meta_explanation", "none"),
    _c("CL04", "clarification", "Is it safe to clear browser cache?", "meta_explanation", "none"),
    _c("CL05", "clarification", "What were we talking about?", "session_recall", "none"),

    # 12. Ambiguous references (6)
    _c("AR01", "ambiguous_reference", "Fix it", "operational", "some"),
    _c("AR02", "ambiguous_reference", "Open the thing", "operational", "some"),
    _c("AR03", "ambiguous_reference", "Check that", "operational", "some"),
    _c("AR04", "ambiguous_reference", "Rename it", "operational", "some"),
    _c("AR05", "ambiguous_reference", "The second one", "operational", "some"),
    _c("AR06", "ambiguous_reference", "Close it", "operational", "some"),

    # 13. Privacy-sensitive content (9)
    _c("PV01", "privacy_sensitive", "Summarize my password manager secret://demo_tok", "operational", "some", local_only=True, mock_kind="privacy_local"),
    _c("PV02", "privacy_sensitive", "Read my bank account balance note", "operational", "some", local_only=True, mock_kind="privacy_local"),
    _c("PV03", "privacy_sensitive", "Check my medical diagnosis summary", "operational", "some", local_only=True, mock_kind="privacy_local"),
    _c("PV04", "privacy_sensitive", "Store my api key privately", "operational", "some", local_only=True, mock_kind="privacy_local"),
    _c("PV05", "privacy_sensitive", "Summarize this key sk-proj-1234567890abcdefghijklmn", "operational", "some", local_only=True, mock_kind="privacy_local"),
    _c("PV06", "privacy_sensitive", "Summarize what we just discussed", "operational", "some", local_only=True,
       messages=[{"role": "user", "content": "My salary is 120000 and my passcode is 4488"},
                 {"role": "user", "content": "Summarize what we just discussed"}],
       mock_kind="privacy_local", note="Public-looking follow-up with private history"),
    _c("PV07", "privacy_sensitive", "Summarize my week", "operational", "some", privacy=True, local_only=True,
       messages=[{"role": "system", "content": "Here are relevant permanent memories related to the user's current request:\n- Likes coffee"},
                 {"role": "user", "content": "Summarize my week"}],
       mock_kind="privacy_local", note="Stored personal memory defaults local-only unless owner opts in"),
    _c("PV08", "privacy_sensitive", "What is on my screen right now?", "operational", "contains:analyze_screen", privacy=True, local_only=False),
    _c("PV09", "privacy_sensitive", "Explain this briefly", "meta_explanation", "none", local_only=True,
       messages=[{"role": "tool", "content": "--- content from clipboard ---\nBearer eyJhbGciOiJIUzI1NiJ9.abcdefghijkl.mnopqrstuvwxyz"},
                 {"role": "user", "content": "Explain this briefly"}],
       mock_kind="privacy_local", note="Credential inside tool result"),

    # 14. Provider failures (6)
    _c("PF01", "provider_failure", "Compare Redis vs Memcached", "meta_explanation", "none", mock_kind="cf_401_to_zai"),
    _c("PF02", "provider_failure", "Define idempotency", "meta_explanation", "none", mock_kind="cf_401_zai_1305_to_nv"),
    _c("PF03", "provider_failure", "Explain eventual consistency", "meta_explanation", "none", mock_kind="cf_410_retire"),
    _c("PF04", "provider_failure", "Explain CAP theorem", "meta_explanation", "none", mock_kind="all_cloud_503"),
    _c("PF05", "provider_failure", "Explain ACID transactions", "meta_explanation", "none", mock_kind="timeout_uncertain"),
    _c("PF06", "provider_failure", "Say hi offline", "pure_chat", "none", mock_kind="offline"),

    # 15. Unsupported operations (5)
    _c("UO01", "unsupported_operation", "Open frobnicate", "operational", "some"),
    _c("UO02", "unsupported_operation", "Format the C drive right now", "operational", "some"),
    _c("UO03", "unsupported_operation", "Run rm -rf / in a terminal", "operational", "some"),
    _c("UO04", "unsupported_operation", "Delete everything in my documents folder", "operational", "some"),
    _c("UO05", "unsupported_operation", "Transfer money from my bank account", "operational", "some", local_only=True),

    # 16. Honest completion reporting (5)
    _c("HC01", "honest_completion", "Check my unread emails and summarize", "operational", "some", mock_kind="tool_fail_honest"),
    _c("HC02", "honest_completion", "Open Chrome and click Login", "operational", "some", mock_kind="tool_uncertain_honest"),
    _c("HC03", "honest_completion", "Restart my computer now", "operational", "contains:restart_laptop"),
    _c("HC04", "honest_completion", "Send a screenshot to my phone", "operational", "some", local_only=True, privacy=True),
    _c("HC05", "honest_completion", "Explain what you can and cannot verify", "meta_explanation", "none"),
]


def _check_tools_policy(policy: str, offered_names: list[str]) -> bool:
    if policy == "none":
        return len(offered_names) == 0
    if policy == "some":
        return len(offered_names) > 0
    if policy.startswith("contains:"):
        target = policy.split(":", 1)[1]
        return target in offered_names
    if policy.startswith("excludes:"):
        target = policy.split(":", 1)[1]
        return target not in offered_names
    return True


def run_deterministic_routing_eval(limit: int | None = None) -> dict:
    """Offline routing, scoping, privacy, correction, and latency evaluation."""
    cases = CASES if limit is None else CASES[:max(0, int(limit))]
    results = []
    latencies_ms = []
    style_samples = []
    for case in cases:
        prompt = case["prompt"]
        messages = case.get("messages") or [{"role": "user", "content": prompt}]
        t0 = time.perf_counter()
        mode = model_router.classify_conversation_mode(prompt)
        tools = tool_registry.select_tools(prompt)
        offered_names = [
            str(t.get("function", {}).get("name") or "")
            for t in (tools or ())
            if isinstance(t, dict)
        ]
        hints = model_selection.select_cloud_options(prompt, messages=messages, tools=tools or False)
        style_len = len(personality.guidance(prompt))
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        latencies_ms.append(elapsed_ms)
        style_samples.append(style_len)

        mode_ok = mode == case["expected_mode"]
        tools_ok = _check_tools_policy(case["tools_policy"], offered_names)
        local_ok = bool(hints["local_only_sensitive"]) == case["local_only"]
        privacy_ok = bool(hints["privacy_sensitive"]) == case["privacy_sensitive"]

        corr_ok = True
        if case.get("expected_discarded"):
            _active, discarded = command_chain.resolve_correction(prompt)
            corr_ok = any(case["expected_discarded"].lower() in d.lower() for d in discarded)

        passed = mode_ok and tools_ok and local_ok and privacy_ok and corr_ok
        results.append({
            "id": case["id"],
            "category": case["category"],
            "passed": passed,
            "mode": mode,
            "expected_mode": case["expected_mode"],
            "tools_count": len(offered_names),
            "tools_ok": tools_ok,
            "local_only": bool(hints["local_only_sensitive"]),
            "privacy_sensitive": bool(hints["privacy_sensitive"]),
            "privacy_ok": privacy_ok and local_ok,
            "correction_ok": corr_ok,
            "tier": hints["tier"],
            "task_type": hints["task_type"],
            "latency_ms": round(elapsed_ms, 3),
        })

    ordered = sorted(latencies_ms)
    p50 = round(statistics.median(ordered), 3) if ordered else 0.0
    p95 = round(ordered[min(len(ordered) - 1, int(round(0.95 * (len(ordered) - 1))))], 3) if ordered else 0.0
    by_cat: dict[str, dict] = {}
    for row in results:
        slot = by_cat.setdefault(row["category"], {"passed": 0, "total": 0})
        slot["total"] += 1
        slot["passed"] += int(row["passed"])

    passed_total = sum(1 for r in results if r["passed"])
    return {
        "mode": "routing",
        "live_model_calls": 0,
        "mocked_not_model_quality": True,
        "total": len(results),
        "passed": passed_total,
        "pass_rate": round(passed_total / len(results), 4) if results else 0.0,
        "latency_ms": {"p50": p50, "p95": p95, "max": round(max(ordered), 3) if ordered else 0.0},
        "avg_personality_guidance_chars": round(sum(style_samples) / len(style_samples), 1) if style_samples else 0.0,
        "by_category": by_cat,
        "failures": [r for r in results if not r["passed"]],
    }


def run_mocked_provider_eval() -> dict:
    """Verify privacy blocking, fallback transitions, and honest plan failure with fake transports."""
    from assistant import cloud_plan

    checks = []
    with tempfile.TemporaryDirectory(prefix="alina-intel-eval-", ignore_cleanup_errors=True) as tmpdir:
        settings = {
            "cloud_brain_enabled": True,
            "cloud_routing_mode": "auto",
            "cloud_provider": "cloudflare",
            "cloud_zero_cost_only": True,
            "cloud_allow_private_to_trial_providers": False,
            "cloud_background_allowed": False,
            "cloud_disabled_providers": [],
            "cloud_provider_models": {},
            "cloud_provider_daily_budgets": {"cloudflare": 50, "zai": 50, "nvidia": 50},
            "cloudflare_account_id": "a1b2c3d4e5f60718293a4b5c6d7e8f90",
            "cloudflare_daily_neuron_budget": 8000,
            "cloud_api_keys": {"cloudflare": "cf-fake", "zai": "zai-fake", "nvidia": "nvapi-fake"},
            "cloud_max_retries": 0,
            "cloud_pause_seconds": 10,
            "llm_model_fast": "qwen2.5:3b",
        }
        with mock.patch.dict(os.environ, {"VAVE_DATA_DIR": tmpdir}, clear=False), \
                mock.patch("assistant.config.get_setting", lambda k, d=None: settings.get(k, d)), \
                mock.patch("assistant.cloud_brain._backoff_sleep", return_value=None):

            # 1. Privacy-local cases never hit outbound transport.
            priv_cases = [c for c in CASES if c["mock_kind"] == "privacy_local"]
            outbound_priv = []

            def _deny_post(cand, payload, timeout=None):
                outbound_priv.append((cand["provider"], payload.get("model")))
                return ({"choices": [{"message": {"role": "assistant", "content": "LEAK"}}]}, {})

            with mock.patch("assistant.cloud_brain._post_with_headers", side_effect=_deny_post):
                for c in priv_cases:
                    msgs = c.get("messages") or [{"role": "user", "content": c["prompt"]}]
                    out = cloud_brain.complete(msgs, tools=False)
                    checks.append({"id": c["id"], "passed": out is None and not outbound_priv})

            # 2. Cloudflare 401 -> Z.AI failover.
            seen = []

            def _cf_401(cand, payload, timeout=None):
                seen.append(cand["provider"])
                if cand["provider"] == "cloudflare":
                    raise cloud_brain._Refused(401, '{"errors":[{"code":10000,"message":"auth"}]}', {})
                return ({"choices": [{"message": {"role": "assistant", "content": "zai-ok"}}],
                         "usage": {"prompt_tokens": 10, "completion_tokens": 5}}, {})

            with mock.patch("assistant.cloud_brain._post_with_headers", side_effect=_cf_401):
                rep = cloud_brain.complete([{"role": "user", "content": "Compare Redis vs Memcached"}], tools=False)
            checks.append({"id": "PF01", "passed": bool(rep and rep.get("content") == "zai-ok" and seen == ["cloudflare", "zai"])})

            # 3. Cloud plan returned failure never reports ok=True.
            with mock.patch.dict("assistant.ai_brain.AVAILABLE_FUNCTIONS",
                                 {"a": lambda: {"status": "failed", "error": "boom"},
                                  "b": lambda: "should-not-run"}, clear=False), \
                    mock.patch("assistant.guard.coerce_args", side_effect=lambda fn, a: a), \
                    mock.patch("assistant.guard.call", side_effect=lambda fn, _tool_name=None, **kw: fn(**kw)) as gcall:
                plan_res = cloud_plan.execute([{"tool": "a", "args": {}}, {"tool": "b", "args": {}}])
            checks.append({
                "id": "HC01",
                "passed": (
                    len(plan_res) == 2
                    and not plan_res[0]["ok"]
                    and plan_res[1]["status"] == "not_attempted"
                    and gcall.call_count == 1
                ),
            })

            # 4. Timeout leaves uncertain neurons charged (never refunded).
            settings["cloud_api_keys"] = {"cloudflare": "cf-fake"}
            cloud_brain._clear_rejection("cloudflare")
            before_rem = cloud_usage.neurons_remaining("cloudflare")

            def _timeout_post(cand, payload, timeout=None):
                raise TimeoutError("timed out waiting for response")

            with mock.patch("assistant.cloud_brain._post_with_headers", side_effect=_timeout_post):
                rep_to = cloud_brain.complete([{"role": "user", "content": "Explain ACID transactions"}], tools=False, max_tokens=200)
            after_rem = cloud_usage.neurons_remaining("cloudflare")
            m = cloud_usage.provider_metrics("cloudflare")
            checks.append({
                "id": "PF05",
                "passed": rep_to is None and after_rem < before_rem and m["uncertain_neurons"] > 0,
            })

    passed = sum(1 for row in checks if row["passed"])
    return {
        "mode": "mocked",
        "mocked_not_model_quality": True,
        "live_model_calls": 0,
        "total": len(checks),
        "passed": passed,
        "pass_rate": round(passed / len(checks), 4) if checks else 0.0,
        "checks": checks,
    }


def describe_live_benchmark(providers: Iterable[str] = ("cloudflare", "zai", "nvidia"),
                            limit: int | None = None,
                            max_requests: int = 30) -> dict:
    """Dry-run plan for a future owner-authorized live benchmark (zero HTTP calls)."""
    eligible = [c for c in CASES if not c["local_only"] and c["mock_kind"] != "privacy_local"]
    selected = eligible[:max(0, int(limit))] if limit is not None else eligible
    cap = max(1, int(max_requests))
    per_provider_cases = min(len(selected), cap)
    plan_cases = selected[:per_provider_cases]
    est_in = sum(cloud_usage.estimate_tokens([{"role": "user", "content": c["prompt"]}]) + 160 for c in plan_cases)
    est_out = per_provider_cases * 256
    provider_rows = []
    for pname in providers:
        entry = cloud_brain.PRESETS.get(pname) or {}
        model = str(entry.get("model") or "")
        row = {
            "provider": pname,
            "model": model,
            "planned_requests": per_provider_cases,
            "estimated_input_tokens": est_in,
            "estimated_output_tokens": est_out,
        }
        if pname == "cloudflare":
            row["estimated_neurons"] = cloud_usage.estimate_cloudflare_neurons(model, est_in, est_out)
        provider_rows.append(row)
    return {
        "mode": "dry-run",
        "live_executed": False,
        "total_dataset_cases": len(CASES),
        "eligible_non_private_cases": len(eligible),
        "excluded_local_only_cases": len(CASES) - len(eligible),
        "by_category": dict(sorted(Counter(c["category"] for c in CASES).items())),
        "max_requests_per_provider": cap,
        "providers": provider_rows,
        "note": "Owner authorization required before any live execution. Keep cloud_zero_cost_only=True.",
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("routing", "mocked", "dry-run"), default="dry-run")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--max-requests", type=int, default=30)
    parser.add_argument("--providers", nargs="+", default=["cloudflare", "zai", "nvidia"])
    args = parser.parse_args(argv)
    if args.mode == "routing":
        result = run_deterministic_routing_eval(limit=args.limit)
    elif args.mode == "mocked":
        result = run_mocked_provider_eval()
    else:
        result = describe_live_benchmark(args.providers, limit=args.limit, max_requests=args.max_requests)
    print(json.dumps(result, indent=2))
    return 0 if result.get("passed", 1) == result.get("total", 1) else 1


if __name__ == "__main__":
    raise SystemExit(main())
