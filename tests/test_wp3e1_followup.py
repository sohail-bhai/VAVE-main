"""WP-3E.1 independent follow-up regression tests (Parts 1-4).

Covers:
- Part 1: Runtime <=3B local text LLM hardware constraint across selection,
  pinning, forcing, final dispatch, doctor, vision, eval scripts, command
  handlers, dev_tools, and project_manager.
- Part 2: Conservative, candidate-order-independent Stage C benchmark costs.
- Part 3: Aggregate root-request hosted budget reusing OrchestrationBudget.
- Part 4: Owner-operated controlled benchmark executor (zero fallback, zero
  retries, hard caps, strict HTTP 200 validation, synthetic-only, zero creds).

100% offline: zero live hosted calls, zero large model loads, zero credentials.
"""
from __future__ import annotations

import importlib.util
import json
import os
import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from assistant import (
    ai_brain,
    call_context,
    cloud_brain,
    cloud_plan,
    command_handlers,
    doctor_brain,
    model_comparison,
    model_probe,
    model_selection,
    usefulness_eval,
)

ROOT = Path(__file__).resolve().parents[1]
_FAKE_CF_ACCOUNT = "a1b2c3d4e5f60718293a4b5c6d7e8f90"


class _FollowupBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="alina-wp3e1f-", ignore_cleanup_errors=True)
        self._env = mock.patch.dict(os.environ, {"VAVE_DATA_DIR": self._tmp.name}, clear=False)
        self._env.start()
        self.settings = {
            "cloud_brain_enabled": False,
            "cloud_routing_mode": "auto",
            "cloud_provider": "cloudflare",
            "cloud_vision_enabled": False,
            "cloud_background_allowed": False,
            "cloud_foreground_reserve_ratio": 0.25,
            "cloud_zero_cost_only": True,
            "cloud_allow_private_to_trial_providers": False,
            "cloud_allow_personal_context": False,
            "cloud_disabled_providers": [],
            "cloud_provider_models": {},
            "cloud_provider_daily_budgets": {"cloudflare": 50, "zai": 50, "nvidia": 50},
            "cloudflare_account_id": _FAKE_CF_ACCOUNT,
            "cloudflare_daily_neuron_budget": 8000,
            "cloud_api_keys": {
                "cloudflare": "cf-synth-key-0001",
                "zai": "zai-synth-key-0002",
                "nvidia": "nvapi-synth-key-0003",
            },
            "cloud_max_retries": 3,
            "cloud_pause_seconds": 1,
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
            "vlm_model": "moondream:latest",
            "orchestration_max_depth": 4,
            "orchestration_max_child_tasks": 16,
            "orchestration_max_concurrent": 4,
            "orchestration_max_model_calls": 50,
            "orchestration_max_hosted_requests": 4,
            "orchestration_max_hosted_retries": 2,
            "orchestration_max_tool_calls": 50,
            "orchestration_max_retries": 6,
            "orchestration_max_subprocesses": 4,
            "orchestration_max_side_effects": 20,
            "orchestration_deadline_seconds": 120,
        }
        self._old_installed = model_selection._installed_models
        self._old_meta = model_selection._installed_model_meta
        model_selection._store_installed_payload({
            "models": [
                {"name": "qwen2.5:3b", "size": 1930000000, "details": {"parameter_size": "3.1B", "family": "qwen2"}},
                {"name": "qwen3:4b", "size": 2500000000, "details": {"parameter_size": "4.0B", "family": "qwen3"}},
                {"name": "qwen3.5:9b", "size": 6590000000, "details": {"parameter_size": "9.7B", "family": "qwen35"}},
                {"name": "phi4:latest", "size": 9050000000, "details": {"parameter_size": "14.7B", "family": "phi3"}},
                {"name": "moondream:latest", "size": 1740000000, "details": {"parameter_size": "1.8B", "family": "phi2", "families": ["phi2", "clip"]}},
            ]
        })
        self._patchers = [
            mock.patch("assistant.config.get_setting", side_effect=lambda k, d=None: self.settings.get(k, d)),
            mock.patch("assistant.config.get_int_setting", side_effect=lambda k, d=0: int(self.settings.get(k, d) or d)),
            mock.patch("assistant.ai_brain.get_setting", side_effect=lambda k, d=None: self.settings.get(k, d)),
            mock.patch("assistant.ai_brain.get_int_setting", side_effect=lambda k, d=0: int(self.settings.get(k, d) or d)),
            mock.patch("assistant.model_selection.get_setting", side_effect=lambda k, d=None: self.settings.get(k, d)),
            mock.patch("assistant.cloud_brain._backoff_sleep", return_value=None),
        ]
        for p in self._patchers:
            p.start()
        model_selection._unavailable_models.clear()
        model_selection._CALL_SECONDS.clear()
        model_selection.force_model("")

    def tearDown(self):
        model_selection.force_model("")
        model_selection._unavailable_models.clear()
        model_selection._CALL_SECONDS.clear()
        model_selection._installed_models = self._old_installed
        model_selection._installed_model_meta = self._old_meta
        for p in reversed(self._patchers):
            p.stop()
        self._env.stop()
        self._tmp.cleanup()


class Part1LocalModel3BConstraintTests(_FollowupBase):
    def test_exact_owner_repro_blocks_4b_and_9b_in_select_model(self):
        self.settings["llm_model_fast"] = "qwen2.5:3b"
        self.settings["llm_model_smart"] = "qwen3:4b"
        self.settings["llm_model_deep"] = "qwen3.5:9b"
        self.assertEqual(model_selection.select_model("compare these two laptops"), "qwen2.5:3b")
        self.assertEqual(
            model_selection.select_model("implement a database schema and a test suite"),
            "qwen2.5:3b",
        )
        explained = model_selection.explain_route("implement a database schema and a test suite")
        self.assertTrue(explained["capability_limited"])
        self.assertIn("qwen2.5:3b", explained["limitation_note"])
        inv = model_selection.available_model_inventory()
        self.assertIn("standard", inv["ineligible_tiers"])
        self.assertIn("complex", inv["ineligible_tiers"])

    def test_metadata_precedence_rejects_mislabeled_3b_and_accepts_verified_small(self):
        bad = model_selection.check_local_model_eligibility(
            "qwen2.5:3b", metadata={"parameter_size": "4.0B", "family": "qwen2"}
        )
        self.assertFalse(bad["eligible"])
        self.assertEqual(bad["source"], "metadata")

        ok = model_selection.check_local_model_eligibility(
            "custom-tiny:latest", metadata={"parameter_size": "1.5B", "family": "qwen2"}
        )
        self.assertTrue(ok["eligible"])
        self.assertEqual(ok["source"], "metadata")

        unknown = model_selection.check_local_model_eligibility("mystery-model:latest", metadata=None)
        self.assertFalse(unknown["eligible"])
        self.assertEqual(unknown["source"], "unverified")

    def test_325b_metadata_tolerance_scoped_strictly_to_approved_qwen25_3b(self):
        # Owner-approved qwen2.5:3b passes with ~3.1B metadata, still rejected >3.25B.
        qwen_ok = model_selection.check_local_model_eligibility(
            "qwen2.5:3b", metadata={"parameter_size": "3.1B", "family": "qwen2"}
        )
        self.assertTrue(qwen_ok["eligible"])
        self.assertEqual(qwen_ok["reason"], "approved_qwen25_3b_metadata_tolerance")
        qwen_over = model_selection.check_local_model_eligibility(
            "qwen2.5:3b", metadata={"parameter_size": "3.3B", "family": "qwen2"}
        )
        self.assertFalse(qwen_over["eligible"])

        # Unrelated unapproved models stay strictly capped at <=3.0B.
        other_31 = model_selection.check_local_model_eligibility(
            "other-llm:3b", metadata={"parameter_size": "3.1B", "family": "llama"}
        )
        self.assertFalse(other_31["eligible"])
        other_32_tag = model_selection.check_local_model_eligibility("other-llm:3.2b", metadata=None)
        self.assertFalse(other_32_tag["eligible"])
        self.assertEqual(other_32_tag["source"], "name_tag")
        other_30 = model_selection.check_local_model_eligibility(
            "other-llm:3b", metadata={"parameter_size": "3.0B", "family": "llama"}
        )
        self.assertTrue(other_30["eligible"])
        self.assertEqual(other_30["reason"], "metadata_within_3b_cap")
        vision_31 = model_selection.check_local_model_eligibility(
            "llava:3b", purpose="vision", metadata={"parameter_size": "3.1B", "family": "llava"}
        )
        self.assertFalse(vision_31["eligible"])

    def test_vision_model_separated_from_text_routing(self):
        self.assertTrue(model_selection.check_local_model_eligibility("moondream:latest", purpose="vision")["eligible"])
        self.assertFalse(model_selection.check_local_model_eligibility("moondream:latest", purpose="text")["eligible"])
        self.assertFalse(model_selection.check_local_model_eligibility("qwen3.5:9b", purpose="vision")["eligible"])

    def test_incompatible_pin_and_force_model_rejected_with_zero_http_calls(self):
        self.settings["llm_model"] = "qwen3:4b"
        with mock.patch("assistant.ai_brain.urllib.request.urlopen") as urlopen:
            self.assertEqual(model_selection.select_model("compare SSD vs HDD"), "")
            self.assertIsNone(ai_brain.chat_with_fallback([{"role": "user", "content": "hi"}]))
            self.assertIsNone(ai_brain.query_local_llm_chat([{"role": "user", "content": "hi"}], model="qwen3:4b"))
            self.assertIsNone(ai_brain.query_local_llm_chat([{"role": "user", "content": "hi"}], model="qwen3.5:9b"))
            self.assertIsNone(ai_brain.query_local_llm_chat([{"role": "user", "content": "hi"}], model="phi4:latest"))
            self.assertIsNone(ai_brain.query_local_llm_chat([{"role": "user", "content": "hi"}], model="mystery:latest"))
            urlopen.assert_not_called()
        with self.assertRaises(ValueError):
            model_selection.force_model("qwen3:4b")
        with self.assertRaises(ValueError):
            usefulness_eval.run_eval(limit=1, model="qwen3.5:9b", quiet=True)
        # Owner setting was never mutated.
        self.assertEqual(self.settings["llm_model"], "qwen3:4b")

    def test_doctor_probe_ask_document_vision_and_command_switch_enforce_3b_cap(self):
        self.settings["llm_model_fast"] = "qwen3:4b"
        with mock.patch("urllib.request.urlopen") as urlopen:
            res = doctor_brain.check_ollama_inference()
            self.assertEqual(res["status"], doctor_brain.WARN)
            self.assertIn("NOT probed", res["detail"])
            urlopen.assert_not_called()

        self.settings["llm_model_fast"] = "qwen2.5:3b"
        self.settings["llm_model"] = "phi4:latest"
        with mock.patch("assistant.memory.query_document", return_value="some excerpt"), \
                mock.patch("assistant.speech.speak"), \
                mock.patch("assistant.ai_brain.urllib.request.urlopen") as urlopen:
            ans = ai_brain.ask_document("what is this?")
            self.assertIn("phi4:latest", ans)
            urlopen.assert_not_called()

        probe_res = model_probe.run("qwen3:4b")
        self.assertTrue(probe_res.get("rejected"))
        self.assertEqual(probe_res["total"], 0)

        # bench_model_tiers.run_model rejects >3B before calling Ollama.
        spec = importlib.util.spec_from_file_location("bench_tiers_chk", ROOT / "scripts" / "bench_model_tiers.py")
        bench = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bench)
        with mock.patch.object(bench, "_request_json") as req_mock:
            out = bench.run_model("http://127.0.0.1:11434", "qwen3.5:9b")
            self.assertIn("<=3B", out["error"])
            req_mock.assert_not_called()

        # command_handlers rejects switching to >3B without mutating llm_model.
        import types
        spoken = []
        updated = []
        fake_cmds = types.SimpleNamespace(
            get_setting=lambda k, d=None: self.settings.get(k, d),
            update_setting=lambda k, v: updated.append((k, v)),
            speak=lambda msg: spoken.append(msg),
        )
        with mock.patch.object(command_handlers, "commands", fake_cmds):
            self.assertTrue(command_handlers.handle_model_switch_command("switch model qwen3.5:9b"))
        self.assertEqual(updated, [])
        self.assertTrue(any("cannot switch" in s.lower() for s in spoken))

    def test_no_hardcoded_large_models_in_dev_tools_or_project_manager(self):
        dt = (ROOT / "assistant" / "dev_tools.py").read_text(encoding="utf-8")
        pm = (ROOT / "assistant" / "project_manager" / "manager.py").read_text(encoding="utf-8")
        self.assertNotIn("qwen3.5:9b", dt)
        self.assertNotIn("qwen2.5:14b", pm)


class Part2BenchmarkCostEstimationTests(_FollowupBase):
    def test_reproduced_cloudflare_finalist_costs_and_modes(self):
        hi = model_comparison.build_dry_run_report(finalist_mode="highest_cost")
        self.assertEqual(hi["selected_finalists"]["cloudflare"], ["@cf/meta/llama-3.3-70b-instruct-fp8-fast"])
        self.assertAlmostEqual(hi["cloudflare_estimated_neurons_max"]["total_max"], 558.40, places=2)

        lo = model_comparison.build_dry_run_report(finalist_mode="cheapest")
        self.assertEqual(lo["selected_finalists"]["cloudflare"], ["@cf/ibm-granite/granite-4.0-h-micro"])
        self.assertAlmostEqual(lo["cloudflare_estimated_neurons_max"]["total_max"], 208.93, places=2)

        g20 = model_comparison.build_dry_run_report(
            providers=("cloudflare",), finalist_mode="explicit",
            explicit_finalists=("@cf/openai/gpt-oss-20b",),
        )
        self.assertAlmostEqual(g20["cloudflare_estimated_neurons_max"]["total_max"], 254.78, places=2)

        g120 = model_comparison.build_dry_run_report(
            providers=("cloudflare",), finalist_mode="explicit",
            explicit_finalists=("@cf/openai/gpt-oss-120b",),
        )
        self.assertAlmostEqual(g120["cloudflare_estimated_neurons_max"]["total_max"], 337.02, places=2)

        multi = model_comparison.build_dry_run_report(
            providers=("cloudflare",), finalist_mode="highest_cost", finalists_per_provider=2,
        )
        self.assertEqual(
            set(multi["selected_finalists"]["cloudflare"]),
            {"@cf/meta/llama-3.3-70b-instruct-fp8-fast", "@cf/openai/gpt-oss-120b"},
        )
        self.assertIn("NOT confirmed provider billing", hi["estimate_basis"])
        self.assertTrue(hi["estimation_uncertainty"])

    def test_candidate_order_independence_and_exclusions(self):
        base = model_comparison.build_dry_run_report(finalist_mode="highest_cost")
        rng = random.Random(42)
        for _ in range(5):
            shuffled = list(model_comparison.HOSTED_CANDIDATES)
            rng.shuffle(shuffled)
            rep = model_comparison.build_dry_run_report(finalist_mode="highest_cost", candidates=shuffled)
            self.assertEqual(rep["selected_finalists"], base["selected_finalists"])
            self.assertEqual(rep["cloudflare_estimated_neurons_max"], base["cloudflare_estimated_neurons_max"])
            self.assertEqual(
                rep["max_requests_by_provider_including_finalists"],
                base["max_requests_by_provider_including_finalists"],
            )

        excl = model_comparison.build_dry_run_report(
            providers=("cloudflare",),
            finalist_mode="explicit",
            explicit_finalists=("@cf/meta/llama-3.3-70b-instruct-fp8-fast", "@cf/openai/gpt-oss-20b"),
            excluded_models=("@cf/meta/llama-3.3-70b-instruct-fp8-fast",),
        )
        self.assertEqual(excl["selected_finalists"]["cloudflare"], ["@cf/openai/gpt-oss-20b"])
        self.assertIn("@cf/meta/llama-3.3-70b-instruct-fp8-fast", excl["rejected_finalists"])


class Part3RootRequestBudgetTests(_FollowupBase):
    def test_root_budget_caps_hosted_requests_across_steps_and_children(self):
        self.settings["cloud_brain_enabled"] = True
        self.settings["orchestration_max_hosted_requests"] = 3
        self.settings["orchestration_max_hosted_retries"] = 2
        sent = []

        def ok_post(cand, payload, timeout=None):
            sent.append((cand["provider"], payload["model"]))
            return ({"choices": [{"message": {"role": "assistant", "content": "ok"}}]}, {})

        with mock.patch("assistant.cloud_brain._post_with_headers", side_effect=ok_post), \
                call_context.orchestration_scope("agent") as budget:
            for _ in range(5):
                cloud_brain.complete([{"role": "user", "content": "hello"}], tools=False, tier=1)
            snap = budget.snapshot()
        self.assertEqual(len(sent), 3)
        self.assertEqual(snap["used"]["hosted_requests"], 3)
        self.assertEqual(snap["used"]["hosted_retries"], 0)

    def test_root_retry_budget_distinguishes_retries_from_planned_steps(self):
        self.settings["cloud_brain_enabled"] = True
        self.settings["orchestration_max_hosted_requests"] = 10
        self.settings["orchestration_max_hosted_retries"] = 1
        sent = []

        def always_503(cand, payload, timeout=None):
            sent.append((cand["provider"], payload["model"]))
            raise cloud_brain._Refused(503, '{"error":{"message":"down"}}', {})

        with mock.patch("assistant.cloud_brain._post_with_headers", side_effect=always_503), \
                call_context.orchestration_scope("agent") as budget:
            # First call: 1 initial attempt + 1 retry allowed (exhausts hosted_retries=1).
            self.assertIsNone(cloud_brain.complete([{"role": "user", "content": "hi"}], tools=False, tier=2))
            snap = budget.snapshot()
        self.assertEqual(len(sent), 2)
        self.assertEqual(snap["used"]["hosted_requests"], 2)
        self.assertEqual(snap["used"]["hosted_retries"], 1)


class Part4BenchmarkExecutorTests(_FollowupBase):
    def test_default_is_dry_run_and_stage_c_requires_explicit_finalists(self):
        with mock.patch("assistant.cloud_brain._post_with_headers") as post:
            rep = model_comparison.execute_benchmark_stage("A", execute=False)
            self.assertTrue(rep["dry_run"])
            self.assertFalse(rep["live_executed"])
            post.assert_not_called()
        with self.assertRaises(ValueError):
            model_comparison.execute_benchmark_stage("C", providers=("cloudflare",), execute=True)

    def test_strict_pinning_zero_retries_caps_and_http_200_empty_failure(self):
        calls = []

        def fake_post(cand, payload, timeout):
            calls.append((cand["provider"], payload["model"], payload["messages"][0]["content"]))
            if cand["provider"] == "cloudflare":
                # HTTP 200 with empty body MUST fail, never count as succeeded.
                return ({"choices": [{"message": {"role": "assistant", "content": ""}, "finish_reason": "length"}]}, {})
            if cand["provider"] == "zai":
                raise cloud_brain._Refused(429, '{"error":{"code":"1302","message":"rate limit"}}', {})
            return ({"choices": [{"message": {"role": "assistant", "content": "READY"}}],
                     "usage": {"prompt_tokens": 5, "completion_tokens": 1, "total_tokens": 6}}, {})

        out = model_comparison.execute_benchmark_stage(
            "A",
            providers=("cloudflare", "zai", "nvidia"),
            max_requests=10,
            max_cf_neurons=500.0,
            execute=True,
            post_fn=fake_post,
            key_lookup=lambda p: f"fake-{p}-secret-value",
        )
        # Exactly 1 call per provider: zero retries, zero fallback.
        self.assertEqual(len(calls), 3)
        self.assertEqual(out["retries_performed"], 0)
        self.assertEqual(out["tools_executed"], 0)
        self.assertFalse(out["app_cloud_routing_modified"])
        self.assertEqual(out["summary_counts"]["failed_empty_response"], 1)
        self.assertEqual(out["summary_counts"]["rate_limited"], 1)
        self.assertEqual(out["summary_counts"]["succeeded"], 1)
        serialized = json.dumps(out)
        self.assertNotIn("fake-cloudflare-secret-value", serialized)
        self.assertNotIn("fake-zai-secret-value", serialized)
        self.assertNotIn("fake-nvidia-secret-value", serialized)

        # Tool prompts record proposed tool names without executing anything.
        tool_calls = []

        def tool_post(cand, payload, timeout):
            tool_calls.append(cand["model"])
            return ({"choices": [{"message": {"role": "assistant", "content": "", "tool_calls": [
                {"function": {"name": "lookup_weather", "arguments": '{"city":"Tokyo"}'}}
            ]}}]}, {})

        capped = model_comparison.execute_benchmark_stage(
            "B",
            providers=("cloudflare",),
            finalists=("@cf/ibm-granite/granite-4.0-h-micro",),
            max_requests=5,
            max_cf_neurons=500.0,
            execute=True,
            post_fn=tool_post,
            key_lookup=lambda p: "fake-cf",
        )
        self.assertEqual(len(tool_calls), 5)
        self.assertEqual(capped["tools_executed"], 0)
        self.assertIn("lookup_weather", capped["results"][0]["prompts"][4]["tools_proposed_not_executed"])

        # Hard neuron cap blocks execution before exceeding cap.
        tiny = model_comparison.execute_benchmark_stage(
            "C",
            providers=("cloudflare",),
            finalists=("@cf/meta/llama-3.3-70b-instruct-fp8-fast",),
            max_requests=15,
            max_cf_neurons=10.0,
            execute=True,
            post_fn=tool_post,
            key_lookup=lambda p: "fake-cf",
        )
        self.assertEqual(tiny["summary_counts"]["budget_capped"], 1)
        self.assertLessEqual(tiny["requests_sent"], 1)

    def test_preflight_checklist_and_stage_commands_present(self):
        rep = model_comparison.build_dry_run_report()
        self.assertGreaterEqual(len(rep["preflight_checklist"]), 5)
        joined = "\n".join(rep["future_authorized_commands"])
        for stage in ("--stage A", "--stage B", "--stage C"):
            self.assertIn(stage, joined)


if __name__ == "__main__":
    unittest.main()
