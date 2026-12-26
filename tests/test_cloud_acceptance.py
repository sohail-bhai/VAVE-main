"""Acceptance tests for multi-provider cloud routing, privacy, budgets, and entry points."""
from __future__ import annotations

import concurrent.futures
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from assistant import (
    ai_brain,
    call_context,
    cloud_brain,
    cloud_plan,
    cloud_usage,
    model_selection,
    tool_registry,
    vision,
)

_FAKE_CF_ACCOUNT = "a1b2c3d4e5f60718293a4b5c6d7e8f90"
_WEATHER_TOOL = [{
    "type": "function",
    "function": {
        "name": "lookup_weather",
        "description": "Get weather for a city.",
        "parameters": {"type": "object", "properties": {"city": {"type": "string"}}},
    },
}]


class _AcceptanceBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self._env = mock.patch.dict(os.environ, {"VAVE_DATA_DIR": self._tmp.name}, clear=False)
        self._env.start()
        self.settings = {
            "cloud_brain_enabled": True,
            "cloud_routing_mode": "auto",
            "cloud_provider": "cloudflare",
            "cloud_vision_enabled": True,
            "cloud_background_allowed": False,
            "cloud_zero_cost_only": True,
            "cloud_allow_private_to_trial_providers": False,
            "cloud_disabled_providers": [],
            "cloud_provider_models": {},
            "cloud_provider_daily_budgets": {"cloudflare": 100, "zai": 100, "nvidia": 100},
            "cloudflare_account_id": _FAKE_CF_ACCOUNT,
            "cloud_api_keys": {
                "cloudflare": "cf-test-key-000001",
                "zai": "zai-test-key-000002",
                "nvidia": "nvapi-test-key-000003",
            },
            "cloud_max_retries": 2,
            "cloud_pause_seconds": 10,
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
            "ollama_timeout_seconds": 5,
            "ollama_connect_timeout_seconds": 2,
        }
        self._patchers = [
            mock.patch("assistant.config.get_setting", side_effect=self._get_setting),
            mock.patch("assistant.config.get_int_setting", side_effect=lambda k, d=0: int(self._get_setting(k, d) or d)),
            mock.patch("assistant.ai_brain.get_setting", side_effect=self._get_setting),
            mock.patch("assistant.ai_brain.get_int_setting", side_effect=lambda k, d=0: int(self._get_setting(k, d) or d)),
            mock.patch("assistant.model_selection.get_setting", side_effect=self._get_setting),
            mock.patch("assistant.cloud_brain._backoff_sleep", return_value=None),
            mock.patch("assistant.model_selection.installed_models", return_value={"qwen2.5:3b"}),
        ]
        for p in self._patchers:
            p.start()
        model_selection._unavailable_models.clear()
        model_selection._CALL_SECONDS.clear()
        model_selection.force_model("")
        ai_brain.clear_server_fault() if hasattr(ai_brain, "clear_server_fault") else None

    def tearDown(self):
        model_selection.force_model("")
        model_selection._unavailable_models.clear()
        model_selection._CALL_SECONDS.clear()
        for p in reversed(self._patchers):
            p.stop()
        self._env.stop()
        self._tmp.cleanup()

    def _get_setting(self, key, default=None):
        return self.settings.get(key, default)


class PortfolioRoutingAcceptanceTests(_AcceptanceBase):
    def test_preferred_portfolio_routing_with_real_select_tools(self):
        # Deterministic Tier 0 stays local fast model.
        self.assertEqual(model_selection.select_model("open notepad"), "qwen2.5:3b")

        # Lightweight chat (even when select_tools returns 12 default fallback tools) -> Granite Micro.
        hi_tools = tool_registry.select_tools("Say hi briefly")
        hi_opts = model_selection.select_cloud_options("Say hi briefly", tools=hi_tools)
        self.assertEqual(hi_opts["task_type"], "chat")
        self.assertFalse(hi_opts["prefer_tools_model"])
        hi_cands = cloud_brain.select_candidates(
            tier=hi_opts["tier"],
            task_type=hi_opts["task_type"],
            requires_tools=bool(hi_tools),
            prefer_tools_model=hi_opts["prefer_tools_model"],
        )
        self.assertEqual(hi_cands[0]["provider"], "cloudflare")
        self.assertEqual(hi_cands[0]["model"], "@cf/ibm-granite/granite-4.0-h-micro")

        # General reasoning (even with 12 default fallback tools) -> GPT-OSS 20B.
        cmp_tools = tool_registry.select_tools("Compare SSD vs HDD in two short points")
        cmp_opts = model_selection.select_cloud_options(
            "Compare SSD vs HDD in two short points", tools=cmp_tools
        )
        self.assertEqual(cmp_opts["task_type"], "reasoning")
        self.assertFalse(cmp_opts["prefer_tools_model"])
        cmp_cands = cloud_brain.select_candidates(
            tier=cmp_opts["tier"],
            task_type=cmp_opts["task_type"],
            requires_tools=bool(cmp_tools),
            prefer_tools_model=cmp_opts["prefer_tools_model"],
        )
        self.assertEqual(cmp_cands[0]["provider"], "cloudflare")
        self.assertEqual(cmp_cands[0]["model"], "@cf/openai/gpt-oss-20b")

        # Explicit tool-calling request -> GPT-OSS 120B.
        tool_opts = model_selection.select_cloud_options(
            "Check the weather in Tokyo using lookup_weather", tools=_WEATHER_TOOL
        )
        self.assertEqual(tool_opts["task_type"], "planning")
        self.assertTrue(tool_opts["prefer_tools_model"])
        tool_cands = cloud_brain.select_candidates(
            tier=tool_opts["tier"],
            task_type=tool_opts["task_type"],
            requires_tools=True,
            prefer_tools_model=tool_opts["prefer_tools_model"],
        )
        self.assertEqual(tool_cands[0]["provider"], "cloudflare")
        self.assertEqual(tool_cands[0]["model"], "@cf/openai/gpt-oss-120b")

        # Complex coding -> GPT-OSS 120B primary, Z.AI GLM-4.7-Flash next.
        code_opts = model_selection.select_cloud_options(
            "Write a Python function fib(n) returning the nth Fibonacci number", tools=False
        )
        code_cands = cloud_brain.select_candidates(
            tier=code_opts["tier"],
            task_type=code_opts["task_type"],
            requires_tools=False,
        )
        self.assertEqual((code_cands[0]["provider"], code_cands[0]["model"]),
                         ("cloudflare", "@cf/openai/gpt-oss-120b"))
        self.assertEqual((code_cands[1]["provider"], code_cands[1]["model"]),
                         ("zai", "glm-4.7-flash"))

        # Vision -> Llama 4 Scout (never NVIDIA trial).
        vis_cands = cloud_brain.select_candidates(
            tier=4, task_type="vision", requires_vision=True, privacy_sensitive=True
        )
        self.assertEqual((vis_cands[0]["provider"], vis_cands[0]["model"]),
                         ("cloudflare", "@cf/meta/llama-4-scout-17b-16e-instruct"))
        self.assertNotIn("nvidia", [c["provider"] for c in vis_cands])

    def test_select_model_auto_injects_cloud_auto_when_enabled(self):
        self.assertEqual(model_selection.select_model("Say hi briefly"), "cloud:auto")
        self.assertEqual(
            model_selection.select_model("Compare SSD vs HDD in two short points"),
            "cloud:auto",
        )
        self.assertEqual(
            model_selection.select_model("Write a Python function fib(n)"),
            "cloud:auto",
        )
        # Sensitive text stays strictly local.
        self.assertEqual(
            model_selection.select_model("Summarize my password manager secret://demo_tok"),
            "qwen2.5:3b",
        )
        # Disabled cloud_brain_enabled keeps default local.
        self.settings["cloud_brain_enabled"] = False
        self.assertEqual(
            model_selection.select_model("Compare SSD vs HDD in two short points"),
            "qwen2.5:3b",
        )

    def test_chat_with_fallback_end_to_end_model_selection(self):
        seen = []

        def fake_post(candidate, payload, timeout=None):
            seen.append((candidate["provider"], payload["model"]))
            return (
                {
                    "choices": [{"message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 2},
                },
                {},
            )

        with mock.patch("assistant.cloud_brain._post_with_headers", side_effect=fake_post):
            for text, tools in (
                ("Say hi briefly", tool_registry.select_tools("Say hi briefly")),
                ("Compare SSD vs HDD in two short points", tool_registry.select_tools("Compare SSD vs HDD in two short points")),
                ("Write a Python function fib(n) returning the nth Fibonacci number", False),
            ):
                ai_brain.chat_with_fallback(
                    [{"role": "user", "content": text}],
                    model=model_selection.select_model(text),
                    tools=tools,
                )

        self.assertEqual(seen, [
            ("cloudflare", "@cf/ibm-granite/granite-4.0-h-micro"),
            ("cloudflare", "@cf/openai/gpt-oss-20b"),
            ("cloudflare", "@cf/openai/gpt-oss-120b"),
        ])


class PrivacyEnforcementAcceptanceTests(_AcceptanceBase):
    def test_sensitive_text_and_memory_never_hit_any_cloud_provider(self):
        cloud_calls = []
        local_calls = []

        def fake_complete(*args, **kwargs):
            cloud_calls.append((args, kwargs))
            return {"role": "assistant", "content": "should-not-happen"}

        def fake_urlopen(req, timeout=None):
            local_calls.append(req.full_url)

            class _Resp:
                def __enter__(self):
                    return self

                def __exit__(self, *exc):
                    return False

                def read(self):
                    return json.dumps({"message": {"role": "assistant", "content": "local-ok"}}).encode("utf-8")

            return _Resp()

        with mock.patch("assistant.cloud_brain.complete", side_effect=fake_complete), \
                mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            res1 = ai_brain.chat_with_fallback(
                [{"role": "user", "content": "Summarize my password manager secret://demo_tok"}],
                tools=False,
            )
            res2 = ai_brain.chat_with_fallback(
                [
                    {"role": "system", "content": "Here are relevant permanent memories:\n- bank account passcode 1234"},
                    {"role": "user", "content": "Compare two options briefly"},
                ],
                tools=False,
            )

        self.assertEqual(res1["content"], "local-ok")
        self.assertEqual(res2["content"], "local-ok")
        self.assertEqual(cloud_calls, [])
        self.assertEqual(len(local_calls), 2)
        self.assertTrue(all("127.0.0.1:11434" in u for u in local_calls))

    def test_non_secret_permanent_memory_local_by_default_and_blocks_trial_when_opted_in(self):
        msgs = [
            {"role": "system", "content": "Here are relevant permanent memories related to the user's current request:\n- Likes coffee"},
            {"role": "user", "content": "Summarize my week"},
        ]
        # Owner policy (WP-3E.1 Part 4): stored personal memories default to
        # local-only; provider ZDR policy alone is not owner consent.
        opts_default = model_selection.select_cloud_options(
            "Summarize my week", messages=msgs, tools=False,
        )
        self.assertTrue(opts_default["privacy_sensitive"])
        self.assertTrue(opts_default["local_only_sensitive"])

        # Explicit opt-in permits ZDR providers only (NVIDIA trial stays blocked).
        self.settings["cloud_allow_personal_context"] = True
        opts_optin = model_selection.select_cloud_options(
            "Summarize my week", messages=msgs, tools=False,
        )
        self.assertTrue(opts_optin["privacy_sensitive"])
        self.assertFalse(opts_optin["local_only_sensitive"])
        cands = cloud_brain.select_candidates(
            tier=opts_optin["tier"],
            task_type=opts_optin["task_type"],
            privacy_sensitive=opts_optin["privacy_sensitive"],
        )
        self.assertNotIn("nvidia", [c["provider"] for c in cands])
        self.assertIn("cloudflare", [c["provider"] for c in cands])

    def test_cloud_plan_blocks_sensitive_prompts(self):
        with mock.patch("assistant.cloud_brain.complete") as mock_complete:
            steps = cloud_plan.plan("find my bank account password and zip it")
        self.assertEqual(steps, [])
        mock_complete.assert_not_called()

    def test_background_origin_blocked_for_complete_and_vision_look(self):
        seen = []

        def fake_post(candidate, payload, timeout=None):
            seen.append(candidate["provider"])
            return ({"choices": [{"message": {"role": "assistant", "content": "bg"}, "finish_reason": "stop"}]}, {})

        tok = call_context.set_origin("routine")
        try:
            with mock.patch("assistant.cloud_brain._post_with_headers", side_effect=fake_post):
                self.assertIsNone(cloud_brain.complete(
                    [{"role": "user", "content": "status"}], tools=False, workload="background"
                ))
                self.assertIsNone(cloud_brain.look("AAAA", "What is on screen?"))
        finally:
            call_context.reset_origin(tok)
        self.assertEqual(seen, [])

        # Foreground look uses Cloudflare Llama 4 Scout (never NVIDIA).
        with mock.patch("assistant.cloud_brain._post_with_headers", side_effect=fake_post):
            reply = cloud_brain.look("AAAA", "Describe")
        self.assertEqual(reply, "bg")
        self.assertEqual(seen, ["cloudflare"])


class BudgetAndIsolationAcceptanceTests(_AcceptanceBase):
    def test_retry_attempts_reserve_budget_and_stop_when_exhausted(self):
        self.settings["cloud_provider_daily_budgets"] = {"cloudflare": 2, "zai": 100, "nvidia": 100}
        self.settings["cloud_disabled_providers"] = ["zai", "nvidia"]
        self.settings["cloud_max_retries"] = 3
        calls = []

        def always_503(candidate, payload, timeout=None):
            calls.append(candidate["provider"])
            raise cloud_brain._Refused(503, '{"error":{"message":"busy"}}', {})

        with mock.patch("assistant.cloud_brain._post_with_headers", side_effect=always_503):
            res = cloud_brain.complete([{"role": "user", "content": "hi"}], tools=False, tier=1)
        self.assertIsNone(res)
        # Daily limit=2 caps total HTTP attempts (initial + 1 retry), not 1+3=4.
        self.assertEqual(len(calls), 2)
        self.assertEqual(cloud_usage.provider_metrics("cloudflare")["requests"], 2)

    def test_reasoning_tokens_tool_schema_estimate_and_restart_persistence(self):
        no_tools = cloud_brain.estimate_tokens([{"role": "user", "content": "hi"}])
        with_tools = cloud_brain.estimate_tokens([{"role": "user", "content": "hi"}], _WEATHER_TOOL)
        self.assertGreater(with_tools, no_tools)

        def fake_post(candidate, payload, timeout=None):
            return (
                {
                    "choices": [{"message": {"role": "assistant", "content": "done"}, "finish_reason": "stop"}],
                    "usage": {
                        "prompt_tokens": 25,
                        "completion_tokens": 12,
                        "completion_tokens_details": {"reasoning_tokens": 7},
                    },
                },
                {},
            )

        with mock.patch("assistant.cloud_brain._post_with_headers", side_effect=fake_post):
            reply = cloud_brain.complete([{"role": "user", "content": "reason"}], tools=False, tier=2, task_type="reasoning")
        self.assertEqual(reply["content"], "done")
        # Reload straight from disk to simulate restart persistence.
        saved = json.loads((Path(self._tmp.name) / "cloud_usage.json").read_text(encoding="utf-8"))
        cf_row = saved["providers"]["cloudflare"]
        self.assertEqual(cf_row["reasoning_tokens"], 7)
        self.assertEqual(cf_row["input_tokens"], 25)
        self.assertEqual(cf_row["output_tokens"], 12)

    def test_concurrent_reservations_respect_daily_cap(self):
        self.settings["cloud_provider_daily_budgets"] = {"cloudflare": 5, "zai": 100, "nvidia": 100}
        cand = {"provider": "cloudflare", "model": "@cf/ibm-granite/granite-4.0-h-micro"}
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _i: cloud_brain._reserve_one(cand), range(20)))
        self.assertEqual(sum(1 for ok in results if ok), 5)

    def test_all_cloud_budgets_exhausted_returns_to_local_ollama(self):
        self.settings["cloud_provider_daily_budgets"] = {"cloudflare": 1, "zai": 1, "nvidia": 1}
        for pname in ("cloudflare", "zai", "nvidia"):
            self.assertTrue(cloud_brain._reserve_one({"provider": pname, "model": "m"}))
            self.assertFalse(cloud_brain._reserve_one({"provider": pname, "model": "m"}))
        self.assertEqual(model_selection.select_model("Compare SSD vs HDD"), "qwen2.5:3b")

        def fake_urlopen(req, timeout=None):
            class _Resp:
                def __enter__(self):
                    return self

                def __exit__(self, *exc):
                    return False

                def read(self):
                    return json.dumps({"message": {"role": "assistant", "content": "ollama-fallback"}}).encode("utf-8")

            return _Resp()

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            out = ai_brain.chat_with_fallback([{"role": "user", "content": "Compare SSD vs HDD"}], tools=False)
        self.assertEqual(out["content"], "ollama-fallback")

    def test_provider_isolation_and_nvidia_non_private_fallback(self):
        # Cloudflare rejected (401) and Z.AI paused (1305) -> NVIDIA Nemotron still serves non-private requests.
        def fake_post(candidate, payload, timeout=None):
            pname = candidate["provider"]
            if pname == "cloudflare":
                raise cloud_brain._Refused(401, '{"errors":[{"code":10000,"message":"Authentication error"}]}', {})
            if pname == "zai":
                raise cloud_brain._Refused(429, '{"error":{"code":"1305","message":"Overloaded"}}', {})
            return (
                {
                    "choices": [{"message": {"role": "assistant", "content": "from-nvidia"}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 9, "completion_tokens": 3},
                },
                {},
            )

        with mock.patch("assistant.cloud_brain._post_with_headers", side_effect=fake_post):
            reply = cloud_brain.complete(
                [{"role": "user", "content": "Write a short haiku about code"}],
                tools=False, tier=1, task_type="chat", privacy_sensitive=False,
            )
        self.assertEqual(reply["content"], "from-nvidia")
        self.assertEqual(cloud_usage.provider_metrics("cloudflare")["last_health_state"], cloud_brain.HEALTH_AUTH_FAILED)
        self.assertEqual(cloud_usage.provider_metrics("nvidia")["last_health_state"], cloud_brain.HEALTH_HEALTHY)

    def test_sensitive_tool_result_stays_local_and_nvidia_short_chat_disables_thinking(self):
        # Tool result containing secret marker forces local-only on next turn.
        opts = model_selection.select_cloud_options(
            "Summarize that result",
            messages=[
                {"role": "user", "content": "Summarize that result"},
                {"role": "tool", "name": "read_file", "content": "api_key = secret://demo_tok"},
            ],
            tools=False,
        )
        self.assertTrue(opts["local_only_sensitive"])

        # Short non-tool NVIDIA Nemotron chat disables thinking; tool calls keep it.
        seen_payloads = []

        def fake_post(candidate, payload, timeout=None):
            seen_payloads.append(dict(payload))
            return (
                {"choices": [{"message": {"role": "assistant", "content": "hi"}, "finish_reason": "stop"}],
                 "usage": {"prompt_tokens": 10, "completion_tokens": 2}},
                {},
            )

        self.settings["cloud_provider"] = "nvidia"
        self.settings["cloud_disabled_providers"] = ["cloudflare", "zai"]
        with mock.patch("assistant.cloud_brain._post_with_headers", side_effect=fake_post):
            cloud_brain.complete([{"role": "user", "content": "hi"}], tools=False, tier=1, max_tokens=256)
            cloud_brain.complete([{"role": "user", "content": "weather"}], tools=_WEATHER_TOOL, tier=2, max_tokens=512)
        self.assertEqual(seen_payloads[0].get("chat_template_kwargs"), {"enable_thinking": False})
        self.assertNotIn("chat_template_kwargs", seen_payloads[1])

    def test_non_http_exception_secret_redacted_before_storage(self):
        self.settings["cloud_disabled_providers"] = ["zai", "nvidia"]

        def boom(candidate, payload, timeout=None):
            raise RuntimeError("boom Authorization: Bearer cf-test-key-000001")

        with mock.patch("assistant.cloud_brain._post_with_headers", side_effect=boom):
            self.assertIsNone(cloud_brain.complete([{"role": "user", "content": "hi"}], tools=False, tier=1))
        err = cloud_usage.provider_metrics("cloudflare")["last_error"]
        self.assertNotIn("cf-test-key-000001", err)
        self.assertIn("[REDACTED]", err)

    def test_utc_vs_local_daily_reset_key_independence(self):
        self.assertEqual(cloud_usage._provider_reset_tz("cloudflare"), "UTC")
        self.assertEqual(cloud_usage._provider_reset_tz("zai"), "UTC")
        self.assertEqual(cloud_usage._provider_reset_tz("nvidia"), "LOCAL")
        with mock.patch("assistant.cloud_usage._today_utc", return_value="2099-01-02"), \
                mock.patch("assistant.cloud_usage._today", return_value="2099-01-01"):
            self.assertEqual(cloud_usage._reset_key("cloudflare"), "2099-01-02")
            self.assertEqual(cloud_usage._reset_key("nvidia"), "2099-01-01")


if __name__ == "__main__":
    unittest.main()
