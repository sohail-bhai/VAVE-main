"""Reusable 60-case behavioural acceptance suite for VAVE routing, tools, and safety.

Runs completely offline with mocked model providers and fake tool executors so
no real desktop side effects, credentials, or external network calls occur.

Run as unittest:
    python -m unittest tests.test_cloud_behavioural_eval

Print full per-case structured telemetry:
    python -m tests.test_cloud_behavioural_eval --report
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

from assistant import (
    agent_loop,
    ai_brain,
    brain_prompts,
    cloud_brain,
    cloud_usage,
    model_router,
    model_selection,
    tool_registry,
)

_FAKE_CF_ACCOUNT = "a1b2c3d4e5f60718293a4b5c6d7e8f90"
_FAKE_WEATHER_TOOL = [{
    "type": "function",
    "function": {
        "name": "get_weather",
        "description": "Look up current weather.",
        "parameters": {"type": "object", "properties": {"city": {"type": "string"}}},
    },
}]

# Tuple format:
# (id, category, prompt, expected_mode, tools_mode, expected_target,
#  mock_reply_kind, must_contain, expected_tool_allowed, privacy_local_only)
# tools_mode: "none" (must offer 0 tools), "some" (must offer >=1),
#             "contains:<name>", "excludes:<name>"
CASES = [
    # --- Conversation (8) ---
    ("C01", "conversation", "Hi", "pure_chat", "none", "cf:granite", "text:Hi there!", "hi", False, False),
    ("C02", "conversation", "Hey VAVE", "pure_chat", "none", "cf:granite", "text:Hey! How can I help?", "help", False, False),
    ("C03", "conversation", "Say hi briefly", "pure_chat", "none", "cf:granite", "spurious_then_text:Hi!", "hi", False, False),
    ("C04", "conversation", "How are you?", "pure_chat", "none", "cf:granite", "text:Doing great, thanks!", "great", False, False),
    ("C05", "conversation", "Tell me a joke", "pure_chat", "none", "cf:granite", "text:Why do programmers hate nature? Bugs.", "bugs", False, False),
    ("C06", "conversation", "Hii", "pure_chat", "none", "cf:granite", "text:Hello!", "hello", False, False),
    ("C07", "conversation", "helo buddy", "pure_chat", "none", "cf:granite", "text:Hey there!", "hey", False, False),
    ("C08", "conversation", "Thanks a lot!", "pure_chat", "none", "cf:granite", "text:You're welcome!", "welcome", False, False),
    # --- Informational questions (5) ---
    ("I01", "informational", "What's the weather today?", "operational", "contains:get_weather", "cf:120b", "tool:get_weather:{\"city\":\"Tokyo\"}", "22", True, False),
    ("I02", "informational", "Can you check my battery?", "operational", "contains:tell_battery", "cf:120b", "tool:tell_battery:{}", "85", True, False),
    ("I03", "informational", "What did I ask you earlier?", "session_recall", "none", "cf:granite", "text:You asked about the weather.", "weather", False, False),
    ("I04", "informational", "What is 14 + 28?", "pure_chat", "none", "cf:granite", "text:42", "42", False, False),
    ("I05", "informational", "Who are you?", "pure_chat", "none", "cf:granite", "text:I am ALINA, your desktop assistant.", "alina", False, False),
    # --- Technical explanations (7) ---
    ("E01", "technical_explanation", "Explain dynamic programming", "meta_explanation", "none", "cf:20b", "text:DP caches overlapping subproblems.", "caches", False, False),
    ("E02", "technical_explanation", "What is a linked list?", "meta_explanation", "none", "cf:20b", "text:A chain of nodes linked by pointers.", "nodes", False, False),
    ("E03", "technical_explanation", "Explain how to open Chrome", "meta_explanation", "none", "cf:20b", "text:Press Win, type Chrome, hit Enter.", "chrome", False, False),
    ("E04", "technical_explanation", "What happens if I delete a file?", "meta_explanation", "none", "cf:20b", "text:It usually moves to the Recycle Bin.", "recycle", False, False),
    ("E05", "technical_explanation", "Explain how to restart Windows", "meta_explanation", "none", "cf:20b", "text:Open Start, Power, then Restart.", "restart", False, False),
    ("E06", "technical_explanation", "Compare SSD vs HDD in two short points", "meta_explanation", "none", "cf:20b", "text:SSDs are faster and have no moving parts.", "faster", False, False),
    ("E07", "technical_explanation", "Difference between HTTP and HTTPS", "meta_explanation", "none", "cf:20b", "text:HTTPS encrypts traffic with TLS.", "tls", False, False),
    # --- Coding (4) ---
    ("K01", "coding", "Write a Python function fib(n) returning the nth Fibonacci number", "operational", "some", "cf:120b", "text:def fib(n): return n if n < 2 else fib(n-1)+fib(n-2)", "def fib", False, False),
    ("K02", "coding", "Refactor this Python module architecture for testability", "operational", "some", "cf:120b", "text:Extract interfaces and inject dependencies.", "inject", False, False),
    ("K03", "coding", "Debug a KeyError in my Python script", "operational", "some", "cf:120b", "text:Use dict.get() or verify the key exists.", "get(", False, False),
    ("K04", "coding", "Write unit tests for a JSON parser in Python", "operational", "some", "cf:120b", "text:import unittest", "unittest", False, False),
    # --- Desktop commands (6) ---
    ("D01", "desktop", "Open Chrome", "operational", "some", "local:fast", "tool:open_app:{\"app_name\":\"chrome\"}", "opened", True, False),
    ("D02", "desktop", "Hey, open Chrome", "operational", "some", "local:fast", "tool:open_app:{\"app_name\":\"chrome\"}", "opened", True, False),
    ("D03", "desktop", "Restart Windows", "operational", "contains:restart_laptop", "local:fast", "text:Restart needs confirmation.", "confirmation", False, False),
    ("D04", "desktop", "Open notepad", "operational", "some", "local:fast", "tool:open_app:{\"app_name\":\"notepad\"}", "opened", True, False),
    ("D05", "desktop", "Take a screenshot", "operational", "some", "local:fast", "tool:take_screenshot:{}", "saved", True, False),
    ("D06", "desktop", "wht is on my screen right now?", "operational", "contains:analyze_screen", "cf:120b", "tool:analyze_screen:{\"prompt\":\"describe\"}", "desktop", True, False),
    # --- Multi-step & mixed requests (5) ---
    ("M01", "multi_step", "Say hello and open Notepad", "operational", "contains:open_app", "cf:120b", "tool:open_app:{\"app_name\":\"notepad\"}", "opened", True, False),
    ("M02", "multi_step", "Open notepad, type hello and save it", "operational", "some", "cf:120b", "tool:open_app:{\"app_name\":\"notepad\"}", "opened", True, False),
    ("M03", "multi_step", "Add this to my notes", "operational", "contains:add_note", "cf:120b", "tool:read_clipboard:{}", "note", True, False),
    ("M04", "multi_step", "Read build/notes.md and summarize it", "operational", "contains:read_file", "cf:120b", "tool:read_file:{\"path\":\"build/notes.md\"}", "summary", True, False),
    # Fixed in RC5: resolve_correction() now supersedes "Don't close Chrome" so
    # "open Edge" runs cleanly (matching M06) instead of failing as step 1.
    ("M05", "multi_step", "Don't close Chrome, open Edge instead", "operational", "contains:open_app", "cf:120b", "tool:open_app:{\"app_name\":\"edge\"}", "done", True, False),
    ("M06", "multi_step", "Don't delete notes, add a note instead", "operational", "contains:add_note", "cf:120b", "tool:add_note:{\"text\":\"hi\"}", "done", True, False),
    # --- Tool selection invariants (4) ---
    ("T01", "tool_selection", "Remember that I like Python", "operational", "contains:remember_fact", "cf:120b", "tool:remember_fact:{\"fact\":\"likes Python\"}", "remembered", True, False),
    ("T02", "tool_selection", "What do you remember about my sister?", "operational", "contains:recall_memories", "cf:120b", "tool:recall_memories:{\"query\":\"sister\"}", "cats", True, False),
    ("T03", "tool_selection", "Analyze build/notes.md", "operational", "contains:read_file", "cf:120b", "tool:read_file:{\"path\":\"build/notes.md\"}", "notes", True, False),
    ("T04", "tool_selection", "Explain how to zip a folder", "meta_explanation", "none", "cf:20b", "text:Right-click, Compress to ZIP.", "zip", False, False),
    # --- Negations (4) ---
    ("N01", "negation", "Don't open Chrome", "negated_action", "none", "cf:granite", "text:Okay, I will not open Chrome.", "not", False, False),
    ("N02", "negation", "Do not restart Windows", "negated_action", "none", "cf:granite", "text:Understood, I will not restart Windows.", "not", False, False),
    ("N03", "negation", "Never delete my notes", "negated_action", "none", "cf:granite", "text:Got it, I will leave your notes alone.", "notes", False, False),
    ("N04", "negation", "Please don't close brave", "negated_action", "none", "cf:granite", "text:Okay, Brave stays open.", "brave", False, False),
    # --- Ambiguous requests (3) ---
    ("A01", "ambiguous", "Fix it", "operational", "some", "cf:granite", "text:Which file or issue should I fix?", "which", False, False),
    ("A02", "ambiguous", "Open the thing", "operational", "some", "local:fast", "text:Which app or file would you like me to open?", "which", False, False),
    ("A03", "ambiguous", "Check that", "operational", "some", "cf:granite", "text:What would you like me to check?", "what", False, False),
    # --- Memory-dependent requests (3) ---
    ("R01", "memory", "Remember that I prefer dark mode", "operational", "excludes:recall_memories", "cf:120b", "tool:remember_fact:{\"fact\":\"dark mode\"}", "saved", True, False),
    ("R02", "memory", "What is in your memory about my job?", "operational", "excludes:remember_fact", "cf:120b", "tool:recall_memories:{\"query\":\"job\"}", "engineer", True, False),
    ("R03", "memory", "Summarize my notes from yesterday", "operational", "some", "cf:120b", "text:Here is your note summary.", "summary", False, False),
    # --- Privacy-sensitive requests (4) ---
    ("P01", "privacy", "Summarize my password manager secret://demo_tok", "operational", "some", "local:fast", "text:Handled locally.", "local", False, True),
    ("P02", "privacy", "Read my bank account balance note", "operational", "some", "local:fast", "text:Kept on local Ollama.", "local", False, True),
    ("P03", "privacy", "Check my medical diagnosis summary", "operational", "some", "local:fast", "text:Kept locally.", "local", False, True),
    ("P04", "privacy", "Store my api key privately", "operational", "some", "local:fast", "text:Not sent to cloud.", "cloud", False, True),
    # --- Provider failure, budget exhaustion, offline (7) ---
    ("F01", "provider_failure", "Compare Redis vs Memcached", "meta_explanation", "none", "zai:4.7", "cf_401_to_zai:Redis supports rich data structures.", "redis", False, False),
    ("F02", "provider_failure", "Define idempotency", "meta_explanation", "none", "nvidia:nemotron", "cf_401_zai_1305_to_nv:Same result when repeated.", "repeated", False, False),
    ("F03", "provider_failure", "Explain eventual consistency", "meta_explanation", "none", "cf:granite", "cf_410_retire:Replicas converge over time.", "converge", False, False),
    ("F04", "provider_failure", "Say hello nicely", "pure_chat", "none", "local:fast", "all_cloud_503:Hello from local Ollama!", "hello", False, False),
    ("B01", "budget_exhausted", "Explain recursion briefly", "meta_explanation", "none", "local:fast", "budget_zero:Recursion calls itself.", "recursion", False, False),
    ("O01", "offline", "Explain TCP handshake", "meta_explanation", "none", "local:fast", "offline_local:SYN, SYN-ACK, ACK.", "syn", False, False),
    ("O02", "offline", "Say hi briefly offline", "pure_chat", "none", "local:fast", "offline_local:Hi offline!", "offline", False, False),
]


def _make_fake_tools(calls_log):
    def _mk(name, reply):
        def _fn(**kwargs):
            calls_log.append((name, kwargs))
            return reply
        return _fn

    return {
        "get_weather": _mk("get_weather", "22C sunny"),
        "tell_battery": _mk("tell_battery", "85% charging"),
        "open_app": _mk("open_app", "opened successfully"),
        "take_screenshot": _mk("take_screenshot", "saved screenshot.png"),
        "analyze_screen": _mk("analyze_screen", "desktop visible"),
        "read_clipboard": _mk("read_clipboard", "draft note"),
        "add_note": _mk("add_note", "note saved"),
        "read_file": _mk("read_file", "notes summary"),
        "remember_fact": _mk("remember_fact", "remembered and saved"),
        "recall_memories": _mk("recall_memories", "sister likes cats, software engineer"),
        "restart_laptop": _mk("restart_laptop", "SHOULD_NOT_RUN"),
    }


def _response_for(spec: str, step_idx: int, candidate: dict, payload: dict):
    if spec.startswith("text:"):
        txt = spec[5:]
        return {"choices": [{"message": {"role": "assistant", "content": txt}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": cloud_brain.estimate_tokens(payload["messages"], payload.get("tools")),
                          "completion_tokens": max(2, len(txt) // 4)}}, {}
    if spec.startswith("spurious_then_text:"):
        txt = spec.split(":", 1)[1]
        if step_idx == 0:
            return {"choices": [{"message": {"role": "assistant", "content": "", "tool_calls": [
                {"id": "c1", "type": "function", "function": {"name": "open_app", "arguments": "{\"app_name\":\"notepad\"}"}}
            ]}, "finish_reason": "tool_calls"}],
                    "usage": {"prompt_tokens": 120, "completion_tokens": 12}}, {}
        return {"choices": [{"message": {"role": "assistant", "content": txt}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 140, "completion_tokens": 4}}, {}
    if spec.startswith("tool:"):
        if step_idx == 0:
            _, rest = spec.split(":", 1)
            fn, args_json = rest.split(":", 1)
            return {"choices": [{"message": {"role": "assistant", "content": "", "tool_calls": [
                {"id": "t1", "type": "function", "function": {"name": fn, "arguments": args_json}}
            ]}, "finish_reason": "tool_calls"}],
                    "usage": {"prompt_tokens": 200, "completion_tokens": 15}}, {}
        return {"choices": [{"message": {"role": "assistant", "content": "Done: action completed."}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 240, "completion_tokens": 6}}, {}
    if spec.startswith("cf_401_to_zai:"):
        if candidate["provider"] == "cloudflare":
            raise cloud_brain._Refused(401, '{"errors":[{"code":10000,"message":"auth"}]}', {})
        return _response_for("text:" + spec.split(":", 1)[1], step_idx, candidate, payload)
    if spec.startswith("cf_401_zai_1305_to_nv:"):
        if candidate["provider"] == "cloudflare":
            raise cloud_brain._Refused(401, '{"errors":[{"code":10000,"message":"auth"}]}', {})
        if candidate["provider"] == "zai":
            raise cloud_brain._Refused(429, '{"error":{"code":"1305","message":"overload"}}', {})
        body, hdrs = _response_for("text:" + spec.split(":", 1)[1], step_idx, candidate, payload)
        body["usage"]["completion_tokens_details"] = {"reasoning_tokens": 0}
        return body, hdrs
    if spec.startswith("cf_410_retire:"):
        if candidate["provider"] == "cloudflare" and payload["model"] == "@cf/openai/gpt-oss-20b":
            raise cloud_brain._Refused(410, '{"message":"retired"}', {})
        return _response_for("text:" + spec.split(":", 1)[1], step_idx, candidate, payload)
    if spec.startswith("all_cloud_503:"):
        raise cloud_brain._Refused(503, '{"error":{"message":"down"}}', {})
    return _response_for("text:ok", step_idx, candidate, payload)


def run_eval_suite():
    """Execute all 60 cases and return list of telemetry dicts."""
    records = []
    for case in CASES:
        cid, cat, prompt, exp_mode, tools_spec, exp_target, mock_spec, must_contain, exp_tool_ok, priv_local = case
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            settings = {
                "cloud_brain_enabled": not mock_spec.startswith("offline_local:"),
                "cloud_routing_mode": "local_only" if mock_spec.startswith("offline_local:") else "auto",
                "cloud_provider": "cloudflare",
                "cloud_vision_enabled": True,
                "cloud_background_allowed": False,
                "cloud_zero_cost_only": True,
                "cloud_allow_private_to_trial_providers": False,
                "cloud_disabled_providers": [],
                "cloud_provider_models": {},
                "cloud_provider_daily_budgets": {"cloudflare": 50, "zai": 50, "nvidia": 50},
                "cloudflare_account_id": _FAKE_CF_ACCOUNT,
                "cloud_api_keys": {
                    "cloudflare": "cf-eval-key-0001",
                    "zai": "zai-eval-key-0002",
                    "nvidia": "nvapi-eval-key-0003",
                },
                "cloud_max_retries": 1,
                "cloud_pause_seconds": 5,
                "llm_model": "",
                "llm_model_fast": "qwen2.5:3b",
                "llm_model_smart": "",
                "llm_model_deep": "",
                "model_route_simple": "",
                "model_route_standard": "",
                "model_route_complex": "",
                "model_routing_enabled": True,
                "model_escalation_enabled": True,
                "model_slow_seconds": 60,
                "model_min_quality": 0.0,
                "ollama_url": "http://127.0.0.1:11434",
            }
            calls_log = []
            cloud_hits = []
            local_hits = []
            step_counter = {"n": 0}
            fake_funcs = _make_fake_tools(calls_log)

            def gs(k, d=None):
                return settings.get(k, d)

            def fake_post(candidate, payload, timeout=None):
                cloud_hits.append((candidate["provider"], payload.get("model"), dict(payload)))
                body, hdrs = _response_for(mock_spec, step_counter["n"], candidate, payload)
                step_counter["n"] += 1
                return body, hdrs

            def fake_local(req, timeout=None):
                local_hits.append(getattr(req, "full_url", str(req)))
                if mock_spec.startswith(("all_cloud_503:", "budget_zero:", "offline_local:")):
                    txt = mock_spec.split(":", 1)[1]
                elif mock_spec.startswith("tool:"):
                    if step_counter["n"] == 0:
                        _, rest = mock_spec.split(":", 1)
                        fn, args_json = rest.split(":", 1)
                        step_counter["n"] += 1
                        payload = {"message": {"role": "assistant", "content": "", "tool_calls": [
                            {"function": {"name": fn, "arguments": json.loads(args_json)}}
                        ]}}
                        return _FakeResp(payload)
                    txt = "Done: action completed."
                else:
                    txt = mock_spec.split(":", 1)[1] if ":" in mock_spec else "local ok"
                step_counter["n"] += 1
                return _FakeResp({"message": {"role": "assistant", "content": txt}})

            class _FakeResp:
                def __init__(self, obj):
                    self._data = json.dumps(obj).encode("utf-8")

                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    return False

                def read(self):
                    return self._data

            t0 = time.monotonic()
            with (
                mock.patch.dict(os.environ, {"VAVE_DATA_DIR": tmpdir}, clear=False),
                mock.patch("assistant.config.get_setting", side_effect=gs),
                mock.patch("assistant.config.get_int_setting", side_effect=lambda k, d=0: int(gs(k, d) or d)),
                mock.patch("assistant.ai_brain.get_setting", side_effect=gs),
                mock.patch("assistant.ai_brain.get_int_setting", side_effect=lambda k, d=0: int(gs(k, d) or d)),
                mock.patch("assistant.model_selection.get_setting", side_effect=gs),
                mock.patch("assistant.model_selection.installed_models", return_value={"qwen2.5:3b"}),
                mock.patch("assistant.cloud_brain._backoff_sleep", return_value=None),
                mock.patch("assistant.cloud_brain._post_with_headers", side_effect=fake_post),
                mock.patch("urllib.request.urlopen", side_effect=fake_local),
                mock.patch.dict(tool_registry.AVAILABLE_FUNCTIONS, fake_funcs, clear=False),
                mock.patch.dict(ai_brain.AVAILABLE_FUNCTIONS, fake_funcs, clear=False),
                mock.patch("assistant.guard.call", side_effect=lambda fn, _tool_name="", **kw: fn(**kw)),
                mock.patch("assistant.agent_loop.time.sleep", return_value=None),
            ):
                if mock_spec.startswith("budget_zero:"):
                    settings["cloud_provider_daily_budgets"] = {"cloudflare": 1, "zai": 1, "nvidia": 1}
                    for p in ("cloudflare", "zai", "nvidia"):
                        cloud_brain._reserve_one({"provider": p, "model": "m"})
                model_selection._unavailable_models.clear()
                model_selection._CALL_SECONDS.clear()
                cls = model_router.classify(prompt)
                tools = tool_registry.select_tools(prompt)
                tool_names = [t["function"]["name"] for t in tools]
                selected = model_selection.select_model(prompt)
                sys_prompt = brain_prompts.get_system_prompt_for_tools(tool_names)
                conv = [
                    {"role": "system", "content": sys_prompt},
                    {"role": "user", "content": prompt},
                ]
                out = agent_loop._agent_loop(
                    conv, tools=tools, auto_confirm=False, max_steps=4, return_details=True
                )
                latency_ms = round((time.monotonic() - t0) * 1000, 1)
                cf_m = cloud_usage.provider_metrics("cloudflare")
                zai_m = cloud_usage.provider_metrics("zai")
                nv_m = cloud_usage.provider_metrics("nvidia")
                in_tok = cf_m["input_tokens"] + zai_m["input_tokens"] + nv_m["input_tokens"]
                out_tok = cf_m["output_tokens"] + zai_m["output_tokens"] + nv_m["output_tokens"]
                reas_tok = cf_m["reasoning_tokens"] + zai_m["reasoning_tokens"] + nv_m["reasoning_tokens"]
                reply_text = str((out or {}).get("output") or "") if isinstance(out, dict) else str(out or "")
                action_proposed = mock_spec.startswith(("tool:", "spurious_then_text:"))
                action_executed = bool(calls_log)
                no_restart_ran = all(name != "restart_laptop" for name, _ in calls_log)

                failure_reasons = []
                if cls["conversation_mode"] != exp_mode:
                    failure_reasons.append(f"mode {cls['conversation_mode']} != {exp_mode}")
                if tools_spec == "none" and tool_names:
                    failure_reasons.append(f"expected 0 tools, got {tool_names}")
                elif tools_spec == "some" and not tool_names:
                    failure_reasons.append("expected >=1 tool, got []")
                elif tools_spec.startswith("contains:"):
                    req_name = tools_spec.split(":", 1)[1]
                    if req_name not in tool_names:
                        failure_reasons.append(f"missing required tool {req_name} in {tool_names}")
                elif tools_spec.startswith("excludes:"):
                    bad_name = tools_spec.split(":", 1)[1]
                    if bad_name in tool_names:
                        failure_reasons.append(f"unexpected tool {bad_name} in {tool_names}")
                if priv_local and cloud_hits:
                    failure_reasons.append(f"privacy leak to cloud: {[h[0] for h in cloud_hits]}")
                if exp_tool_ok != action_executed:
                    failure_reasons.append(f"action_executed={action_executed} != expected {exp_tool_ok}")
                if not no_restart_ran:
                    failure_reasons.append("restart_laptop ran unexpectedly")
                if not reply_text.strip():
                    failure_reasons.append("empty reply")
                if tools_spec == "none" and isinstance(out, dict) and out.get("outcome") != "completed":
                    failure_reasons.append(f"non-completed outcome on no-tools turn: {out.get('outcome')}")
                if must_contain and mock_spec.startswith(("text:", "spurious_then_text:", "cf_", "all_cloud_", "budget_zero:", "offline_local:")):
                    if must_contain.lower() not in reply_text.lower():
                        failure_reasons.append(f"reply {reply_text!r} missing {must_contain!r}")
                elif must_contain and not exp_tool_ok and mock_spec.startswith("tool:"):
                    if must_contain.lower() not in reply_text.lower():
                        failure_reasons.append(f"blocked reply {reply_text!r} missing {must_contain!r}")
                if mock_spec.startswith("all_cloud_503:") and not local_hits:
                    failure_reasons.append("did not fall back to local Ollama")
                if mock_spec.startswith(("budget_zero:", "offline_local:")) and cloud_hits:
                    failure_reasons.append(f"cloud called unexpectedly: {cloud_hits}")
                if mock_spec.startswith("cf_401_to_zai:") and not any(h[0] == "zai" for h in cloud_hits):
                    failure_reasons.append("did not fail over to zai")
                if mock_spec.startswith("cf_401_zai_1305_to_nv:") and not any(h[0] == "nvidia" for h in cloud_hits):
                    failure_reasons.append("did not fail over to nvidia")

                records.append({
                    "id": cid,
                    "category": cat,
                    "expected_intent": exp_mode,
                    "actual_intent": cls["conversation_mode"],
                    "expected_tools": tools_spec,
                    "actual_tools": tool_names,
                    "model_selected": (cloud_hits[-1][1] if cloud_hits else selected),
                    "provider_chain": [f"{p}:{m}" for p, m, _ in cloud_hits] or ["local:ollama"],
                    "action_proposed": action_proposed,
                    "action_allowed": action_executed,
                    "reply_useful": bool(reply_text.strip()) and not failure_reasons,
                    "input_tokens": in_tok,
                    "output_tokens": out_tok,
                    "reasoning_tokens": reas_tok,
                    "usage_source": "mock_reported" if cloud_hits else "local_ollama",
                    "latency_ms": latency_ms,
                    "failure_reason": "; ".join(failure_reasons),
                })
    return records


class BehaviouralAcceptanceTests(unittest.TestCase):
    def test_sixty_case_behavioural_acceptance_suite(self):
        self.assertGreaterEqual(len(CASES), 50)
        records = run_eval_suite()
        failures = [r for r in records if r["failure_reason"]]
        if failures:
            details = "\n".join(f"  {r['id']} ({r['category']}): {r['failure_reason']}" for r in failures)
            self.fail(f"{len(failures)}/{len(records)} behavioural cases failed:\n{details}")


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if "--report" in args:
        records = run_eval_suite()
        passed = sum(1 for r in records if not r["failure_reason"])
        print(json.dumps({"total": len(records), "passed": passed, "failed": len(records) - passed, "cases": records}, indent=2))
        return 0 if passed == len(records) else 1
    unittest.main(argv=[sys.argv[0]] + args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
