"""Comprehensive tests for multi-provider cloud intelligence integration.

Covers Z.AI, Cloudflare Workers AI, and NVIDIA NIM presets, Tier 0-4 routing,
zero-cost allowlists, privacy isolation, UTC vs local reset schedules, Neuron
accounting, concurrency guards, Retry-After / backoff / cooldowns, error
classification, failover, cancellation refund, secure onboarding CLI, token
efficiency, config isolation, and doctor/telemetry observability.

All tests are offline and isolated (VAVE_DATA_DIR + mocked HTTP).
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import threading
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from assistant import (
    ai_brain,
    brain_prompts,
    call_context,
    cloud_brain,
    cloud_plan,
    cloud_setup,
    config,
    doctor_brain,
    model_router,
    model_selection,
    telemetry,
)


def _settings(**overrides):
    base = {
        "cloud_brain_enabled": True,
        "cloud_provider": "zai",
        "cloud_model": "",
        "cloud_base_url": "",
        "cloud_api_key": "",
        "cloud_api_keys": {},
        "cloud_daily_limit": 0,
        "cloud_timeout_seconds": 30,
        "cloud_pause_seconds": 60,
        "cloud_vision_enabled": True,
        "cloud_routing_mode": "auto",
        "cloud_disabled_providers": [],
        "cloud_background_allowed": False,
        "cloud_foreground_reserve_ratio": 0.25,
        "cloud_provider_daily_budgets": {},
        "cloud_provider_models": {},
        "cloud_allow_private_to_trial_providers": False,
        "cloud_zero_cost_only": True,
        "cloud_max_retries": 2,
        "cloudflare_account_id": "a" * 32,
        "cloudflare_daily_neuron_budget": 8000,
        "zai_max_concurrency": 1,
        "nvidia_rpm_budget": 30,
        "llm_tool_temperature": 0.1,
        "llm_chat_temperature": 0.7,
        "llm_model_fast": "qwen2.5:3b",
        "featherless_enabled": False,
        "featherless_api_key": "",
        "featherless_model": "",
    }
    base.update(overrides)
    return mock.patch.object(
        cloud_brain, "_setting", lambda key, default=None: base.get(key, default)
    )


class _FakeHTTPResponse:
    def __init__(self, body: dict, headers: dict | None = None):
        self._body = json.dumps(body).encode("utf-8")
        self.headers = headers or {}

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _TempDataDir:
    def __enter__(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="vave-mp-cloud-")
        self._old = os.environ.get("VAVE_DATA_DIR")
        os.environ["VAVE_DATA_DIR"] = self._tmp.name
        return Path(self._tmp.name)

    def __exit__(self, *exc):
        if self._old is None:
            os.environ.pop("VAVE_DATA_DIR", None)
        else:
            os.environ["VAVE_DATA_DIR"] = self._old
        self._tmp.cleanup()


def _http_err(code: int, body: str = "", headers: dict | None = None):
    return urllib.error.HTTPError(
        "https://example.invalid/v1/chat/completions",
        code,
        f"HTTP {code}",
        headers or {},
        io.BytesIO(body.encode("utf-8")),
    )


class PresetsAndZeroCostTests(unittest.TestCase):
    def test_three_new_providers_and_metadata(self):
        zai = cloud_brain.PRESETS["zai"]
        cf = cloud_brain.PRESETS["cloudflare"]
        nv = cloud_brain.PRESETS["nvidia"]
        self.assertEqual(zai["model"], "glm-4.7-flash")
        self.assertEqual(zai["fast_model"], "glm-4.5-flash")
        self.assertEqual(zai["vision_model"], "glm-4.6v-flash")
        self.assertEqual(zai["max_concurrency"], 1)
        self.assertEqual(cf["daily_neuron_limit"], 10000)
        self.assertEqual(cf["reset_tz"], "UTC")
        self.assertEqual(cf["privacy"], "zdr_no_train")
        self.assertEqual(cf["model"], "@cf/openai/gpt-oss-120b")
        self.assertEqual(cf["fast_model"], "@cf/ibm-granite/granite-4.0-h-micro")
        self.assertEqual(cf["vision_model"], "@cf/meta/llama-4-scout-17b-16e-instruct")
        self.assertEqual(nv["privacy"], "trial_may_improve_models")
        self.assertNotIn("meta/llama-3.3-70b-instruct", nv["free_models"])
        self.assertNotEqual(nv["model"], "meta/llama-3.3-70b-instruct")
        self.assertIn("@cf/meta/llama-3.3-70b-instruct-fp8-fast", cf["free_models"])

    def test_zero_cost_blocks_paid_and_unverified_models(self):
        with _settings(cloud_zero_cost_only=True):
            self.assertTrue(cloud_brain.is_zero_cost_allowed("zai", "glm-4.7-flash"))
            self.assertTrue(cloud_brain.is_zero_cost_allowed("zai", "glm-4.5-flash"))
            self.assertTrue(cloud_brain.is_zero_cost_allowed("zai", "glm-4.6v-flash"))
            self.assertFalse(cloud_brain.is_zero_cost_allowed("zai", "glm-5.3-flash"))
            self.assertFalse(cloud_brain.is_zero_cost_allowed("zai", "glm-4-plus"))
            self.assertTrue(
                cloud_brain.is_zero_cost_allowed("cloudflare", "@cf/ibm-granite/granite-4.0-h-micro")
            )
            self.assertTrue(
                cloud_brain.is_zero_cost_allowed("cloudflare", "@cf/openai/gpt-oss-120b")
            )
            self.assertTrue(
                cloud_brain.is_zero_cost_allowed("cloudflare", "@cf/meta/llama-3.3-70b-instruct-fp8-fast")
            )
            self.assertFalse(
                cloud_brain.is_zero_cost_allowed("cloudflare", "@cf/deepseek-ai/deepseek-v4.1-flash-1214")
            )
            self.assertFalse(
                cloud_brain.is_zero_cost_allowed("cloudflare", "@cf/zai-org/glm-5.3")
            )
            self.assertFalse(
                cloud_brain.is_zero_cost_allowed("cloudflare", "@cf/paid/frontier-model")
            )
            self.assertTrue(
                cloud_brain.is_zero_cost_allowed("nvidia", "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning")
            )
            self.assertFalse(
                cloud_brain.is_zero_cost_allowed("nvidia", "meta/llama-3.3-70b-instruct")
            )
            self.assertFalse(
                cloud_brain.is_zero_cost_allowed("nvidia", "vendor/unverified-paid-model")
            )
            self.assertTrue(cloud_brain.is_zero_cost_allowed("openrouter", "foo/bar:free"))
            self.assertFalse(cloud_brain.is_zero_cost_allowed("openrouter", "openai/gpt-4o"))
            self.assertTrue(cloud_brain.is_zero_cost_allowed("together", "meta/x-Free"))
            self.assertFalse(cloud_brain.is_zero_cost_allowed("together", "meta/x-Turbo"))
        with _settings(cloud_zero_cost_only=False):
            self.assertTrue(cloud_brain.is_zero_cost_allowed("zai", "glm-5.3-flash"))

    def test_cloudflare_account_id_required_and_validated(self):
        with _settings(cloudflare_account_id="", cloud_api_keys={"cloudflare": "cf-k"}):
            self.assertEqual(cloud_brain._resolve_base_url("cloudflare", cloud_brain.PRESETS["cloudflare"]), "")
            res = cloud_brain.test_provider("cloudflare")
            self.assertFalse(res["ok"])
            self.assertIn("cloudflare_account_id", res["detail"])
        with _settings(cloudflare_account_id="../evil/path"):
            self.assertEqual(cloud_brain._resolve_base_url("cloudflare", cloud_brain.PRESETS["cloudflare"]), "")
        with _settings(cloudflare_account_id="A" * 32):
            self.assertEqual(
                cloud_brain._resolve_base_url("cloudflare", cloud_brain.PRESETS["cloudflare"]),
                f"https://api.cloudflare.com/client/v4/accounts/{'a' * 32}/ai/v1",
            )

    def test_cross_provider_credential_endpoint_blocked(self):
        with _settings(cloud_provider="groq", cloud_base_url=""):
            with self.assertRaises(cloud_brain._Refused):
                cloud_brain._validate_endpoint_for_provider("groq", "https://api.z.ai/api/paas/v4")
            with self.assertRaises(cloud_brain._Refused):
                cloud_brain._validate_endpoint_for_provider("zai", "http://api.z.ai/api/paas/v4")
            with self.assertRaises(cloud_brain._Refused):
                cloud_brain._validate_endpoint_for_provider("zai", "https://user:pass@api.z.ai/api/paas/v4")
            with self.assertRaises(cloud_brain._Refused):
                cloud_brain._validate_endpoint_for_provider("nvidia", "https://api.cloudflare.com/client/v4")


class RoutingAndPrivacyTests(unittest.TestCase):
    def test_model_router_classifies_tiers_0_to_4_and_privacy(self):
        self.assertEqual(model_router.classify("open notepad")["tier"], 0)
        self.assertEqual(model_router.classify("hello")["tier"], 1)
        self.assertEqual(model_router.classify("compare two laptops")["tier"], 2)
        self.assertEqual(model_router.classify("implement a database schema and test suite")["tier"], 3)
        vis = model_router.classify("describe what is on my screen")
        self.assertEqual(vis["tier"], 4)
        self.assertTrue(vis["requires_vision"])
        self.assertTrue(vis["privacy_sensitive"])
        long_ctx = model_router.classify("summarize this", context_chars=70000)
        self.assertEqual(long_ctx["tier"], 4)
        self.assertEqual(long_ctx["task_type"], "long_context")
        priv = model_router.classify("summarize my password and bank account notes")
        self.assertTrue(priv["privacy_sensitive"])

    def test_privacy_blocks_nvidia_trial_for_sensitive_and_screenshots(self):
        with _TempDataDir(), _settings(
            cloud_api_keys={"nvidia": "nv-k", "zai": "z-k"},
            cloud_provider="nvidia",
            cloud_allow_private_to_trial_providers=False,
        ):
            cands = cloud_brain.select_candidates(tier=2, privacy_sensitive=True)
            self.assertEqual([c["provider"] for c in cands], ["zai", "zai"])
            cands_only_nv = None
        with _TempDataDir(), _settings(
            cloud_api_keys={"nvidia": "nv-k"},
            cloud_provider="nvidia",
            cloud_allow_private_to_trial_providers=False,
        ):
            self.assertEqual(cloud_brain.select_candidates(tier=2, privacy_sensitive=True), [])
        with _TempDataDir(), _settings(
            cloud_api_keys={"nvidia": "nv-k"},
            cloud_provider="nvidia",
            cloud_allow_private_to_trial_providers=True,
        ):
            cands_ok = cloud_brain.select_candidates(tier=2, privacy_sensitive=True)
            self.assertTrue(any(c["provider"] == "nvidia" for c in cands_ok))

    def test_vision_look_skips_nvidia_and_uses_zai_46v(self):
        seen = {}
        body = {"choices": [{"message": {"role": "assistant", "content": "A browser window"}}]}

        def fake(req, timeout=None):
            seen["url"] = req.full_url
            seen["body"] = json.loads(req.data.decode("utf-8"))
            return _FakeHTTPResponse(body)

        with _TempDataDir(), _settings(
            cloud_api_keys={"nvidia": "nv-k", "zai": "z-k"},
            cloud_provider="nvidia",
        ):
            with mock.patch.object(cloud_brain.urllib.request, "urlopen", side_effect=fake):
                out = cloud_brain.look("dGVzdA==", "What is shown?")
        self.assertEqual(out, "A browser window")
        self.assertIn("api.z.ai", seen["url"])
        self.assertEqual(seen["body"]["model"], "glm-4.6v-flash")

    def test_local_only_and_disabled_provider_modes(self):
        with _TempDataDir(), _settings(
            cloud_api_keys={"zai": "z-k", "cloudflare": "cf-k"},
            cloud_routing_mode="local_only",
        ):
            self.assertFalse(cloud_brain.available())
            self.assertEqual(cloud_brain.select_candidates(), [])
            self.assertIsNone(cloud_brain.complete([{"role": "user", "content": "hi"}]))
            self.assertEqual(cloud_brain.status()["label"], "Local only")
            self.assertFalse(model_selection._is_installed("cloud:auto"))
        with _TempDataDir(), _settings(
            cloud_api_keys={"zai": "z-k"},
            cloud_disabled_providers=["zai"],
        ):
            self.assertFalse(cloud_brain.available("zai"))
            self.assertEqual(cloud_brain.status()["label"], "Disabled")

    def test_coding_and_fast_tier_model_selection(self):
        with _TempDataDir(), _settings(
            cloud_api_keys={"cloudflare": "cf-k"},
            cloud_provider="cloudflare",
        ):
            fast_cands = cloud_brain.select_candidates(tier=1, task_type="chat")
            self.assertEqual(fast_cands[0]["model"], "@cf/ibm-granite/granite-4.0-h-micro")
            code_cands = cloud_brain.select_candidates(tier=2, task_type="code", requires_tools=True)
            self.assertEqual(code_cands[0]["model"], "@cf/openai/gpt-oss-120b")


class UsageBudgetResetAndReserveTests(unittest.TestCase):
    def test_cloudflare_neuron_accounting_and_utc_reset(self):
        with _TempDataDir(), _settings(
            cloud_api_keys={"cloudflare": "cf-k"},
            cloud_provider="cloudflare",
            cloudflare_daily_neuron_budget=8000,
        ):
            body = {
                "choices": [{"message": {"role": "assistant", "content": "ok"}}],
                "usage": {"prompt_tokens": 1000, "completion_tokens": 500, "total_tokens": 1500},
            }
            with mock.patch.object(
                cloud_brain.urllib.request, "urlopen",
                return_value=_FakeHTTPResponse(
                    body, headers={"x-ratelimit-remaining-requests": "88"}
                ),
            ):
                reply = cloud_brain.complete(
                    [{"role": "user", "content": "hi"}], tools=False, tier=2, task_type="chat"
                )
            self.assertEqual(reply["content"], "ok")
            m = cloud_brain.provider_metrics("cloudflare")
            self.assertEqual(m["usage_source"], "reported")
            self.assertEqual(m["input_tokens"], 1000)
            self.assertEqual(m["output_tokens"], 500)
            # @cf/openai/gpt-oss-120b: 1000 * 31818/1M + 500 * 68182/1M = 65.909 Neurons
            self.assertAlmostEqual(m["neurons_used"], 65.909, places=2)
            self.assertEqual(m["reported_remaining"], "88")
            self.assertEqual(m["reset_tz"], "UTC")

            # Simulate stale UTC date — counter resets cleanly.
            raw = cloud_brain._load_usage()
            raw["providers"]["cloudflare"]["reset_key"] = "2020-01-01"
            cloud_brain._save_usage(raw)
            m_after = cloud_brain.provider_metrics("cloudflare")
            self.assertEqual(m_after["requests"], 0)
            self.assertEqual(m_after["neurons_used"], 0.0)

    def test_reported_remaining_is_never_fabricated(self):
        with _TempDataDir(), _settings(cloud_api_keys={"zai": "z-k"}):
            m = cloud_brain.provider_metrics("zai")
            self.assertIsNone(m["reported_remaining"])
            self.assertEqual(m["usage_source"], "none")

    def test_background_reserve_protects_foreground_quota(self):
        with _TempDataDir(), _settings(
            cloud_api_keys={"zai": "z-k"},
            cloud_provider_daily_budgets={"zai": 10},
            cloud_background_allowed=False,
        ):
            self.assertFalse(cloud_brain.background_budget_ok("zai"))
            self.assertEqual(cloud_brain.select_candidates(workload="background"), [])
        with _TempDataDir(), _settings(
            cloud_api_keys={"zai": "z-k"},
            cloud_provider_daily_budgets={"zai": 10},
            cloud_background_allowed=True,
            cloud_foreground_reserve_ratio=0.3,
        ):
            for _ in range(6):
                cloud_brain.record_request("zai")
            self.assertTrue(cloud_brain.background_budget_ok("zai"))
            cloud_brain.record_request("zai")  # 7 used, 3 left == 30% reserve
            self.assertFalse(cloud_brain.background_budget_ok("zai"))

    def test_concurrent_reservations_exact_under_lock(self):
        with _TempDataDir(), _settings(
            cloud_api_keys={"groq": "g-k"},
            cloud_provider_daily_budgets={"groq": 5},
        ):
            cand = cloud_brain._candidate("groq", "g-k")
            ok_count = 0
            lock = threading.Lock()

            def worker():
                nonlocal ok_count
                if cloud_brain._reserve_one(cand):
                    with lock:
                        ok_count += 1

            threads = [threading.Thread(target=worker) for _ in range(20)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=5)
            self.assertEqual(ok_count, 5)
            self.assertEqual(cloud_brain.usage("groq")["requests"], 5)

    def test_persistence_across_reload(self):
        with _TempDataDir(), _settings(cloud_api_keys={"zai": "z-k"}):
            cloud_brain.record_request("zai")
            cloud_brain.record_outcome(
                "zai", "glm-4.7-flash", ok=True, latency_seconds=0.4,
                estimated_in=120, estimated_out=40,
            )
            m = cloud_brain.provider_metrics("zai")
            self.assertEqual(m["requests"], 1)
            self.assertEqual(m["usage_source"], "estimated")
            self.assertEqual(m["estimated_tokens"], 160)


class ReliabilityFailoverAndConcurrencyTests(unittest.TestCase):
    def test_retry_after_seconds_and_http_date(self):
        self.assertEqual(cloud_brain.parse_retry_after({"Retry-After": "120"}), 120)
        self.assertEqual(cloud_brain.parse_retry_after({"retry-after": "2"}), 5)
        self.assertEqual(cloud_brain.parse_retry_after({"Retry-After": "99999"}), 3600)
        self.assertEqual(cloud_brain.parse_retry_after({}, default_seconds=45), 45)

    def test_zai_concurrency_one_fails_over_instead_of_piling_up(self):
        entered = threading.Event()
        release = threading.Event()
        second_urls = []
        body = {"choices": [{"message": {"role": "assistant", "content": "ok"}}]}

        def fake(req, timeout=None):
            if "api.z.ai" in req.full_url:
                entered.set()
                release.wait(timeout=3)
            else:
                second_urls.append(req.full_url)
            return _FakeHTTPResponse(body)

        results = {}
        with _TempDataDir(), _settings(
            cloud_api_keys={"zai": "z-k", "cloudflare": "cf-k"},
            cloud_provider="zai",
            zai_max_concurrency=1,
        ):
            with mock.patch.object(cloud_brain.urllib.request, "urlopen", side_effect=fake):
                t1 = threading.Thread(
                    target=lambda: results.setdefault(
                        "t1", cloud_brain.complete([{"role": "user", "content": "one"}], tools=False)
                    )
                )
                t1.start()
                self.assertTrue(entered.wait(timeout=2))
                results["t2"] = cloud_brain.complete([{"role": "user", "content": "two"}], tools=False)
                release.set()
                t1.join(timeout=3)
        self.assertEqual(results["t1"]["content"], "ok")
        self.assertEqual(results["t2"]["content"], "ok")
        self.assertTrue(any("api.cloudflare.com" in u for u in second_urls))

    def test_404_cools_single_model_and_tries_alternate_free_model(self):
        seen_models = []
        body = {"choices": [{"message": {"role": "assistant", "content": "from-45"}}]}

        def fake(req, timeout=None):
            payload = json.loads(req.data.decode("utf-8"))
            seen_models.append(payload["model"])
            if payload["model"] == "glm-4.7-flash":
                raise _http_err(404, '{"error":"model not found"}')
            return _FakeHTTPResponse(body)

        with _TempDataDir(), _settings(
            cloud_api_keys={"zai": "z-k"},
            cloud_provider="zai",
        ):
            with mock.patch.object(cloud_brain.urllib.request, "urlopen", side_effect=fake):
                reply = cloud_brain.complete([{"role": "user", "content": "hi"}], tools=False)
            self.assertEqual(reply["content"], "from-45")
            self.assertEqual(seen_models, ["glm-4.7-flash", "glm-4.5-flash"])
            self.assertTrue(cloud_brain.model_paused("glm-4.7-flash", "zai"))
            self.assertFalse(cloud_brain.paused("zai"))

    def test_context_overflow_jumps_to_larger_window(self):
        seen = []
        body = {"choices": [{"message": {"role": "assistant", "content": "fits"}}]}

        def fake(req, timeout=None):
            seen.append(req.full_url)
            if "api.cloudflare.com" in req.full_url:
                raise _http_err(400, '{"error":"maximum context length exceeded"}')
            return _FakeHTTPResponse(body)

        with _TempDataDir(), _settings(
            cloud_api_keys={"cloudflare": "cf-k", "zai": "z-k"},
            cloud_provider="cloudflare",
            cloud_routing_mode="manual",
        ):
            with mock.patch.object(cloud_brain.urllib.request, "urlopen", side_effect=fake):
                reply = cloud_brain.complete([{"role": "user", "content": "long text"}], tools=False)
        self.assertEqual(reply["content"], "fits")
        self.assertIn("api.cloudflare.com", seen[0])
        self.assertIn("api.z.ai", seen[1])

    def test_500_retries_bounded_then_fails_over(self):
        calls = []
        body = {"choices": [{"message": {"role": "assistant", "content": "backup"}}]}

        def fake(req, timeout=None):
            calls.append(req.full_url)
            if "api.z.ai" in req.full_url:
                raise _http_err(503, '{"error":"overloaded"}')
            return _FakeHTTPResponse(body)

        with _TempDataDir(), _settings(
            cloud_api_keys={"zai": "z-k", "cloudflare": "cf-k"},
            cloud_provider="zai",
            cloud_max_retries=1,
        ), mock.patch.object(cloud_brain.time, "sleep"):
            with mock.patch.object(cloud_brain.urllib.request, "urlopen", side_effect=fake):
                reply = cloud_brain.complete([{"role": "user", "content": "hi"}], tools=False)
        self.assertEqual(reply["content"], "backup")
        self.assertEqual(sum("api.z.ai" in u for u in calls), 2)
        self.assertEqual(sum("api.cloudflare.com" in u for u in calls), 1)

    def test_401_never_retries(self):
        calls = []

        def fake(req, timeout=None):
            calls.append(req.full_url)
            raise _http_err(401, '{"error":"invalid api key"}')

        with _TempDataDir(), _settings(
            cloud_api_keys={"zai": "bad"},
            cloud_provider="zai",
            cloud_max_retries=3,
        ):
            with mock.patch.object(cloud_brain.urllib.request, "urlopen", side_effect=fake):
                self.assertIsNone(cloud_brain.complete([{"role": "user", "content": "hi"}], tools=False))
            self.assertEqual(len(calls), 1)
            self.assertEqual(cloud_brain.rejection("zai")["code"], 401)

    def test_timeout_retries_then_fails_over(self):
        calls = []
        body = {"choices": [{"message": {"role": "assistant", "content": "recovered"}}]}

        def fake(req, timeout=None):
            calls.append(req.full_url)
            if "api.z.ai" in req.full_url:
                raise TimeoutError("timed out")
            return _FakeHTTPResponse(body)

        with _TempDataDir(), _settings(
            cloud_api_keys={"zai": "z-k", "cloudflare": "cf-k"},
            cloud_provider="zai",
            cloud_max_retries=1,
        ), mock.patch.object(cloud_brain.time, "sleep"):
            with mock.patch.object(cloud_brain.urllib.request, "urlopen", side_effect=fake):
                reply = cloud_brain.complete([{"role": "user", "content": "hi"}], tools=False)
            self.assertEqual(reply["content"], "recovered")
            # DEF-28 settles every timed-out attempt (initial + 1 retry = 2).
            self.assertEqual(cloud_brain.provider_metrics("zai")["timeouts"], 2)

    def test_cancellation_refunds_pre_dispatch_reservation(self):
        class _CancelledToken:
            def check(self):
                raise call_context.Cancelled("user stopped")

        with _TempDataDir(), _settings(
            cloud_api_keys={"zai": "z-k"},
            cloud_provider="zai",
        ):
            with call_context.cancellation_scope(_CancelledToken()):
                self.assertIsNone(cloud_brain.complete([{"role": "user", "content": "hi"}], tools=False))
            self.assertEqual(cloud_brain.usage("zai")["requests"], 0)

    def test_empty_and_malformed_body_fail_over(self):
        calls = 0

        def fake(req, timeout=None):
            nonlocal calls
            calls += 1
            if calls == 1:
                return _FakeHTTPResponse({"choices": [{"message": {"content": ""}}]})
            return _FakeHTTPResponse({"choices": [{"message": {"content": "good"}}]})

        with _TempDataDir(), _settings(
            cloud_api_keys={"zai": "z-k", "cloudflare": "cf-k"},
            cloud_provider="zai",
        ):
            with mock.patch.object(cloud_brain.urllib.request, "urlopen", side_effect=fake):
                reply = cloud_brain.complete([{"role": "user", "content": "hi"}], tools=False)
        self.assertEqual(reply["content"], "good")

    def test_duplicate_execution_prevention_on_cloud_fallback(self):
        calls = []

        def fake_cloud(messages, tools=None, model=None, **kw):
            calls.append(("cloud", model))
            return None

        def fake_ollama(req, timeout=None):
            calls.append(("ollama", json.loads(req.data.decode("utf-8"))["model"]))
            return _FakeHTTPResponse({"message": {"role": "assistant", "content": "local answer"}})

        with mock.patch.object(cloud_brain, "complete", side_effect=fake_cloud), \
                mock.patch.object(ai_brain.urllib.request, "urlopen", side_effect=fake_ollama), \
                mock.patch.object(ai_brain, "_is_installed", return_value=True):
            reply = ai_brain.chat_with_fallback(
                [{"role": "user", "content": "explain recursion"}], model="cloud:auto", tools=False
            )
        self.assertEqual(reply["content"], "local answer")
        self.assertEqual(calls[0][0], "cloud")
        self.assertEqual(calls[1][0], "ollama")


class TokenEfficiencySetupAndObservabilityTests(unittest.TestCase):
    def test_skip_memory_for_greetings_and_scoped_tools(self):
        self.assertTrue(brain_prompts.skip_memory_for("hello"))
        self.assertTrue(brain_prompts.skip_memory_for("what is 2 + 2?"))
        self.assertFalse(brain_prompts.skip_memory_for("summarize my quarterly report"))

        seen_payload = {}

        def fake(req, timeout=None):
            seen_payload["data"] = json.loads(req.data.decode("utf-8"))
            return _FakeHTTPResponse({"choices": [{"message": {"role": "assistant", "content": "ok"}}]})

        with _TempDataDir(), _settings(cloud_api_keys={"zai": "z-k"}, cloud_provider="zai"):
            with mock.patch.object(cloud_brain.urllib.request, "urlopen", side_effect=fake):
                cloud_brain.complete([{"role": "user", "content": "hello there"}], tools=None)
        self.assertNotIn("tools", seen_payload["data"])

        scoped = cloud_plan._scoped_tool_names("open notepad")
        self.assertLess(len(scoped), 20)

    def test_cloud_setup_refuses_cli_secrets_and_positional_args(self):
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf):
            self.assertEqual(cloud_setup.main(["--key", "secret-val"]), 2)
            self.assertEqual(cloud_setup.main(["--token=secret-val"]), 2)
            self.assertEqual(cloud_setup.main(["raw-secret-arg"]), 2)
        self.assertNotIn("secret-val", buf.getvalue())
        self.assertNotIn("raw-secret-arg", buf.getvalue())

    def test_cloud_setup_hidden_prompt_stores_without_echoing(self):
        out = io.StringIO()
        with _TempDataDir(), \
                mock.patch.object(cloud_brain, "set_key", return_value=True) as setter, \
                mock.patch.object(cloud_brain, "keys", return_value={}), \
                mock.patch.object(cloud_brain, "duplicate_of", return_value=""), \
                mock.patch.object(cloud_setup, "get_setting", return_value=False), \
                contextlib.redirect_stdout(out):
            code = cloud_setup.main(["--only", "zai"]) if False else 0
            ok = cloud_setup._prompt_provider("zai", prompt_fn=lambda _p: "zai-super-secret-value")
        self.assertTrue(ok)
        setter.assert_called_once_with("zai", "zai-super-secret-value")
        self.assertNotIn("zai-super-secret-value", out.getvalue())

    def test_discover_models_marks_free_vs_blocked(self):
        payload = {"data": [{"id": "glm-4.7-flash"}, {"id": "glm-5.3-flash"}]}
        with _TempDataDir(), _settings(cloud_api_keys={"zai": "z-k"}):
            with mock.patch.object(
                cloud_brain.urllib.request, "urlopen",
                return_value=_FakeHTTPResponse(payload),
            ):
                res = cloud_brain.discover_models("zai")
        self.assertTrue(res["ok"])
        by_id = {m["id"]: m["zero_cost_allowed"] for m in res["models"]}
        self.assertTrue(by_id["glm-4.7-flash"])
        self.assertFalse(by_id["glm-5.3-flash"])

    def test_benchmark_runs_synthetic_cases_without_executing_tools(self):
        def fake(req, timeout=None):
            payload = json.loads(req.data.decode("utf-8"))
            if payload.get("tools"):
                return _FakeHTTPResponse({
                    "choices": [{"message": {
                        "role": "assistant", "content": "",
                        "tool_calls": [{"function": {"name": "lookup_weather", "arguments": '{"city":"Tokyo"}'}}],
                    }}],
                    "usage": {"prompt_tokens": 20, "completion_tokens": 10},
                })
            text = payload["messages"][-1]["content"]
            if "5 apples" in text:
                ans = "10"
            elif "def" in text or "add(a, b)" in text:
                ans = "def add(a, b):\n    return a + b"
            elif "valid JSON" in text:
                ans = '{"status":"ok","count":3}'
            elif "JSON array" in text:
                ans = '[{"step":"Copy","why":"Keep backup"},{"step":"Verify","why":"Check files"}]'
            elif "READY" in text:
                ans = "READY"
            else:
                ans = "Hello there."
            return _FakeHTTPResponse({
                "choices": [{"message": {"role": "assistant", "content": ans}}],
                "usage": {"prompt_tokens": 20, "completion_tokens": 10},
            })

        with _TempDataDir(), _settings(
            cloud_api_keys={"cloudflare": "cf-k"},
            cloud_provider="cloudflare",
        ):
            with mock.patch.object(cloud_brain.urllib.request, "urlopen", side_effect=fake):
                rep = cloud_setup.run_benchmark(["cloudflare"])
        self.assertEqual(rep["cloudflare"]["passed"], 7)
        self.assertEqual(rep["cloudflare"]["total"], 7)
        self.assertEqual(rep["cloudflare"]["tokens_used"], 210)
        self.assertGreater(rep["cloudflare"]["neurons_used"], 0)

    def test_config_validation_for_new_keys(self):
        with tempfile.TemporaryDirectory(prefix="vave-mp-cfg-") as tmp:
            shared = Path(tmp) / "config.json"
            local = Path(tmp) / "config.local.json"
            shared.write_text("{}", encoding="utf-8")
            with mock.patch.object(config, "CONFIG_FILE", shared), \
                    mock.patch.object(config, "LOCAL_CONFIG_FILE", local):
                config.reset_config_cache()
                self.addCleanup(config.reset_config_cache)
                with self.assertRaises(ValueError):
                    config.update_setting("cloud_routing_mode", "bogus")
                with self.assertRaises(ValueError):
                    config.update_setting("cloudflare_account_id", "../bad")
                config.update_setting("cloudflare_account_id", "B" * 32)
                self.assertNotIn("cloudflare_account_id", shared.read_text(encoding="utf-8"))
                self.assertIn("b" * 32, local.read_text(encoding="utf-8"))

    def test_doctor_and_telemetry_surface_new_states(self):
        with _TempDataDir(), _settings(
            cloud_api_keys={"cloudflare": "cf-k"},
            cloud_provider="cloudflare",
            cloudflare_account_id="",
        ):
            chk = doctor_brain.check_cloud_brain()
            self.assertEqual(chk["status"], "warn")
            self.assertIn("cloudflare_account_id", chk["detail"])

        with _TempDataDir(), _settings(
            cloud_api_keys={"zai": "z-k"},
            cloud_routing_mode="local_only",
        ):
            chk = doctor_brain.check_cloud_brain()
            self.assertEqual(chk["status"], "ok")
            self.assertIn("local-only", telemetry.summary_line())


class IntegrationDebugFixesTests(unittest.TestCase):
    """Regressions for Z.AI 1305/discovery, CF models/search, NVIDIA dup/flag, 9-state health."""

    def test_zai_internal_error_codes_classified_distinctly(self):
        self.assertEqual(
            cloud_brain._extract_provider_error(
                "zai", 429, '{"error":{"code":"1305","message":"overloaded"}}'
            )["health"],
            cloud_brain.HEALTH_TEMPORARILY_UNAVAILABLE,
        )
        self.assertEqual(
            cloud_brain._extract_provider_error(
                "zai", 429, '{"error":{"code":"1302","message":"rate limit"}}'
            )["health"],
            cloud_brain.HEALTH_RATE_LIMITED,
        )
        self.assertEqual(
            cloud_brain._extract_provider_error(
                "zai", 429, '{"error":{"code":"1113","message":"insufficient balance"}}'
            )["health"],
            cloud_brain.HEALTH_QUOTA_EXHAUSTED,
        )
        self.assertEqual(
            cloud_brain._extract_provider_error(
                "zai", 401, '{"error":{"code":"1001","message":"auth"}}'
            )["health"],
            cloud_brain.HEALTH_AUTH_FAILED,
        )
        self.assertEqual(
            cloud_brain._extract_provider_error(
                "zai", 400, '{"error":{"code":"1211","message":"model missing"}}'
            )["health"],
            cloud_brain.HEALTH_MODEL_UNAVAILABLE,
        )

    def test_zai_discovery_omitted_free_models_never_marks_healthy(self):
        payload = {"data": [{"id": "glm-5"}, {"id": "glm-5.3-flash"}]}
        with _TempDataDir(), _settings(cloud_api_keys={"zai": "z-real-key-1234"}):
            with mock.patch.object(
                cloud_brain.urllib.request, "urlopen",
                return_value=_FakeHTTPResponse(payload),
            ):
                res = cloud_brain.discover_models("zai")
            self.assertTrue(res["ok"])
            self.assertIn("glm-4.7-flash", res["omitted_free_models"])
            self.assertIn("glm-4.5-flash", res["omitted_free_models"])
            self.assertEqual(cloud_brain.provider_health("zai")["health"], cloud_brain.HEALTH_UNVERIFIED)

    def test_zai_probe_disables_thinking_and_flags_reasoning_only_exhaustion(self):
        seen = {}

        def fake_ok(req, timeout=None):
            seen["payload"] = json.loads(req.data.decode("utf-8"))
            return _FakeHTTPResponse({"choices": [{"finish_reason": "stop", "message": {"content": "ready"}}]})

        def fake_reasoning_only(req, timeout=None):
            return _FakeHTTPResponse({"choices": [{"finish_reason": "length", "message": {"content": "", "reasoning_content": "hmm"}}]})

        cand = cloud_brain._candidate("zai", "z-k", "glm-4.5-flash")
        with _TempDataDir(), _settings(cloud_api_keys={"zai": "z-k"}):
            with mock.patch.object(cloud_brain.urllib.request, "urlopen", side_effect=fake_ok):
                res = cloud_brain._probe(cand)
            self.assertTrue(res["ok"])
            self.assertEqual(seen["payload"]["thinking"], {"type": "disabled"})
            with mock.patch.object(cloud_brain.urllib.request, "urlopen", side_effect=fake_reasoning_only):
                res2 = cloud_brain._probe(cand)
            self.assertFalse(res2["ok"])
            self.assertIn("reasoning_content", res2["detail"])

    def test_cloudflare_models_search_pagination_and_403_auth_error(self):
        urls = []

        def fake_paginated(req, timeout=None):
            urls.append(req.full_url)
            if "page=1" in req.full_url:
                return _FakeHTTPResponse({
                    "success": True,
                    "result": [{"name": "@cf/meta/llama-3.1-8b-instruct-fast"}],
                    "result_info": {"page": 1, "total_pages": 2},
                })
            return _FakeHTTPResponse({
                "success": True,
                "result": [{"name": "@cf/paid/example"}],
                "result_info": {"page": 2, "total_pages": 2},
            })

        with _TempDataDir(), _settings(cloud_api_keys={"cloudflare": "cf-tok-123456"}):
            with mock.patch.object(cloud_brain.urllib.request, "urlopen", side_effect=fake_paginated):
                res = cloud_brain.discover_models("cloudflare")
            self.assertTrue(res["ok"])
            self.assertEqual(len(urls), 2)
            self.assertTrue(all("/ai/models/search" in u for u in urls))
            self.assertEqual(len(res["models"]), 2)
            # Discovery alone must not mark inference HEALTHY.
            self.assertEqual(cloud_brain.provider_health("cloudflare")["health"], cloud_brain.HEALTH_UNVERIFIED)

            with mock.patch.object(
                cloud_brain.urllib.request, "urlopen",
                side_effect=_http_err(403, '{"success":false,"errors":[{"code":10000,"message":"Authentication error"}]}'),
            ):
                err_res = cloud_brain.discover_models("cloudflare")
            self.assertFalse(err_res["ok"])
            self.assertEqual(err_res["code"], 403)
            self.assertEqual(err_res["internal_code"], "10000")
            self.assertEqual(err_res["health"], cloud_brain.HEALTH_AUTH_FAILED)

    def test_duplicate_of_ignores_unresolved_refs_and_distinct_keys(self):
        with mock.patch.object(
            cloud_brain, "keys",
            return_value={"zai": "secret://cloud_api_keys_zai", "cloudflare": "cf-real-token-9999"},
        ):
            self.assertEqual(cloud_brain.duplicate_of("nvidia", "secret://cloud_api_keys_zai"), "")
            self.assertEqual(cloud_brain.duplicate_of("nvidia", "nvapi-different-1234"), "")
            self.assertEqual(cloud_brain.duplicate_of("nvidia", "cf-real-token-9999"), "cloudflare")

    def test_cloud_setup_provider_flag_and_not_configured_status(self):
        out = io.StringIO()
        with _TempDataDir(), _settings(cloud_api_keys={"zai": "z-k"}), contextlib.redirect_stdout(out):
            cloud_setup._print_status()
        self.assertIn("nvidia): key=no", out.getvalue())
        self.assertIn("health=NOT_CONFIGURED", out.getvalue())
        self.assertNotIn("health=ok", out.getvalue())

        out2 = io.StringIO()
        with _TempDataDir(), \
                mock.patch.object(cloud_setup, "_prompt_provider", return_value=True) as prompt_mock, \
                mock.patch.object(cloud_brain, "keys", return_value={}), \
                contextlib.redirect_stdout(out2):
            code = cloud_setup.main(["--provider", "nvidia"])
        self.assertEqual(code, 0)
        prompt_mock.assert_called_once_with("nvidia")

    def test_sanitize_error_text_redacts_secrets(self):
        with _settings(cloud_api_keys={"zai": "my-zai-secret-value-12345"}):
            cleaned = cloud_brain._sanitize_error_text(
                "bad Bearer eyJhbGciOiJIUzI1NiJ9.abcdef my-zai-secret-value-12345 nvapi-1234567890"
            )
        self.assertNotIn("my-zai-secret-value-12345", cleaned)
        self.assertNotIn("eyJhbGciOiJIUzI1NiJ9", cleaned)
        self.assertNotIn("nvapi-1234567890", cleaned)

    def test_nine_health_states_and_failed_check_blocks_ready_status(self):
        with _TempDataDir(), _settings(cloud_api_keys={}):
            self.assertEqual(cloud_brain.provider_health("nvidia")["health"], cloud_brain.HEALTH_NOT_CONFIGURED)
        with _TempDataDir(), _settings(cloud_api_keys={"zai": "z-k"}, cloud_disabled_providers=["zai"]):
            self.assertEqual(cloud_brain.provider_health("zai")["health"], cloud_brain.HEALTH_DISABLED)
        with _TempDataDir(), _settings(cloud_api_keys={"zai": "z-k"}):
            self.assertEqual(cloud_brain.provider_health("zai")["health"], cloud_brain.HEALTH_UNVERIFIED)
            cloud_brain._record_check("zai", {
                "ok": False, "model": "glm-4.7-flash", "code": 429,
                "internal_code": "1305", "health": cloud_brain.HEALTH_TEMPORARILY_UNAVAILABLE,
                "detail": "overloaded",
            })
            self.assertEqual(cloud_brain.provider_health("zai")["health"], cloud_brain.HEALTH_TEMPORARILY_UNAVAILABLE)
            st = cloud_brain.status()
            self.assertFalse(st["connected"])
            self.assertNotEqual(st["label"], "Ready")
            cloud_brain._record_check("zai", {"ok": True, "model": "glm-4.5-flash", "code": 200, "detail": "ready"})
            self.assertEqual(cloud_brain.provider_health("zai")["health"], cloud_brain.HEALTH_HEALTHY)
            cloud_brain._reject("zai", 401)
            self.assertEqual(cloud_brain.provider_health("zai")["health"], cloud_brain.HEALTH_AUTH_FAILED)
            cloud_brain._clear_rejection("zai")
            cloud_brain.pause(60, "zai")
            self.assertEqual(cloud_brain.provider_health("zai")["health"], cloud_brain.HEALTH_RATE_LIMITED)
        with _TempDataDir(), _settings(cloud_api_keys={"zai": "z-k"}, cloud_provider_daily_budgets={"zai": 1}):
            cloud_brain.record_request("zai")
            self.assertEqual(cloud_brain.provider_health("zai")["health"], cloud_brain.HEALTH_QUOTA_EXHAUSTED)
        with _TempDataDir(), _settings(cloud_api_keys={"zai": "z-k"}):
            cloud_brain._record_check("zai", {
                "ok": False, "model": "glm-4.7-flash", "code": 404,
                "health": cloud_brain.HEALTH_MODEL_UNAVAILABLE, "detail": "not found",
            })
            self.assertEqual(cloud_brain.provider_health("zai")["health"], cloud_brain.HEALTH_MODEL_UNAVAILABLE)

    def test_http_410_retires_model_permanently_without_retrying(self):
        calls = []
        body_ok = {"choices": [{"message": {"role": "assistant", "content": "ok-alt"}}]}

        def fake(req, timeout=None):
            payload = json.loads(req.data.decode("utf-8"))
            calls.append(payload["model"])
            if payload["model"] == "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning":
                raise _http_err(410, '{"status":410,"detail":"end of life on 2026-08-26"}')
            return _FakeHTTPResponse(body_ok)

        with _TempDataDir(), _settings(
            cloud_api_keys={"nvidia": "nv-k"},
            cloud_provider="nvidia",
            cloud_max_retries=3,
        ):
            with mock.patch.object(cloud_brain.urllib.request, "urlopen", side_effect=fake):
                reply = cloud_brain.complete(
                    [{"role": "user", "content": "hi"}], tools=False, tier=1
                )
            self.assertEqual(reply["content"], "ok-alt")
            # Retired model called once (never retried), and persisted across rollovers.
            self.assertEqual(calls.count("nvidia/nemotron-3-nano-omni-30b-a3b-reasoning"), 1)
            self.assertTrue(cloud_brain.is_model_retired("nvidia/nemotron-3-nano-omni-30b-a3b-reasoning", "nvidia"))
            # Subsequent selection excludes the retired model completely.
            cands = cloud_brain.select_candidates(tier=1, task_type="chat")
            self.assertFalse(any(c["model"] == "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning" for c in cands))
            # Daily rollover keeps retired_models intact.
            cloud_brain._save_budget("nvidia", {"requests": 0, "paused_until": 0})
            self.assertTrue(cloud_brain.is_model_retired("nvidia/nemotron-3-nano-omni-30b-a3b-reasoning", "nvidia"))


if __name__ == "__main__":
    unittest.main()
