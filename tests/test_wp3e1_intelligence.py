"""WP-3E.1 regression tests: DEF-18, DEF-26, DEF-27, DEF-28, circuit breaker,
prompt scoping, 100-case eval suite, diagnostics, and all 18 WP-3E.1 rows.

100% offline: zero owner credentials, zero live inference, zero real audio,
zero desktop side effects.
"""
from __future__ import annotations

import ast
import concurrent.futures
import io
import json
import logging
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from assistant import (
    agent_loop,
    ai_brain,
    brain_prompts,
    call_context,
    cloud_brain,
    cloud_plan,
    cloud_setup,
    cloud_usage,
    config,
    intelligence_eval,
    model_selection,
    tool_registry,
    usefulness_eval,
)
from assistant.execution_result import ActionResult, ActionStatus, Verification
from assistant.idle_unload import IdleModelUnloader
from assistant.reliability.circuit_breaker import CircuitBreaker, CircuitOpen, CircuitState

_FAKE_CF_ACCOUNT = "a1b2c3d4e5f60718293a4b5c6d7e8f90"


class _WP3E1Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="alina-wp3e1-", ignore_cleanup_errors=True)
        self._env = mock.patch.dict(os.environ, {"VAVE_DATA_DIR": self._tmp.name}, clear=False)
        self._env.start()
        self.settings = {
            "cloud_brain_enabled": True,
            "cloud_routing_mode": "auto",
            "cloud_provider": "cloudflare",
            "cloud_vision_enabled": True,
            "cloud_background_allowed": False,
            "cloud_foreground_reserve_ratio": 0.25,
            "cloud_zero_cost_only": True,
            "cloud_allow_private_to_trial_providers": False,
            "cloud_disabled_providers": [],
            "cloud_provider_models": {},
            "cloud_provider_daily_budgets": {"cloudflare": 50, "zai": 50, "nvidia": 50},
            "cloudflare_account_id": _FAKE_CF_ACCOUNT,
            "cloudflare_daily_neuron_budget": 8000,
            "cloud_api_keys": {
                "cloudflare": "cf-test-key-000001",
                "zai": "zai-test-key-000002",
                "nvidia": "nvapi-test-key-000003",
            },
            "cloud_max_retries": 0,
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
        }
        self._installed_patch = mock.patch("assistant.model_selection.installed_models", return_value={"qwen2.5:3b"})
        self._patchers = [
            mock.patch("assistant.config.get_setting", side_effect=lambda k, d=None: self.settings.get(k, d)),
            mock.patch("assistant.config.get_int_setting", side_effect=lambda k, d=0: int(self.settings.get(k, d) or d)),
            mock.patch("assistant.ai_brain.get_setting", side_effect=lambda k, d=None: self.settings.get(k, d)),
            mock.patch("assistant.ai_brain.get_int_setting", side_effect=lambda k, d=0: int(self.settings.get(k, d) or d)),
            mock.patch("assistant.model_selection.get_setting", side_effect=lambda k, d=None: self.settings.get(k, d)),
            mock.patch("assistant.cloud_brain._backoff_sleep", return_value=None),
            self._installed_patch,
        ]
        for p in self._patchers:
            p.start()
        model_selection._unavailable_models.clear()
        model_selection._CALL_SECONDS.clear()
        model_selection.force_model("")
        model_selection._LAST_ROUTE_LOG.update(key=None, ts=0.0)

    def tearDown(self):
        model_selection.force_model("")
        model_selection._unavailable_models.clear()
        model_selection._CALL_SECONDS.clear()
        for p in reversed(self._patchers):
            p.stop()
        self._env.stop()
        self._tmp.cleanup()


class DEF26CloudPlanIntegrityTests(_WP3E1Base):
    def test_parse_rejects_entire_plan_on_invalid_prerequisite(self):
        raw = json.dumps([
            {"tool": "unknown_prereq", "args": {}},
            {"tool": "open_app", "args": {"app_name": "notepad"}},
        ])
        self.assertEqual(cloud_plan.parse(raw, allowed={"open_app"}), [])
        det = cloud_plan.parse_detailed(raw, allowed={"open_app"})
        self.assertFalse(det["ok"])
        self.assertEqual(len(det["rejected"]), 1)
        self.assertEqual(det["rejected"][0]["index"], 0)

    def test_parse_rejects_bad_args_duplicate_ids_and_forward_deps(self):
        for bad in (
            '[{"tool": "open_app", "args": "notepad"}]',
            '[{"id": "a", "tool": "open_app", "args": {}}, {"id": "a", "tool": "open_app", "args": {}}]',
            '[{"id": "a", "tool": "open_app", "args": {}, "depends_on": ["b"]}, {"id": "b", "tool": "open_app", "args": {}}]',
            '[]',
            '[{"tool": "open_app", "args": {}}]' * 1,
        ):
            if bad == '[{"tool": "open_app", "args": {}}]':
                continue
            self.assertEqual(cloud_plan.parse(bad, allowed={"open_app"}), [], bad)
        oversize = json.dumps([{"tool": "open_app", "args": {}} for _ in range(cloud_plan.MAX_STEPS + 1)])
        self.assertEqual(cloud_plan.parse(oversize, allowed={"open_app"}), [])

    def test_execute_propagates_canonical_failures_and_stops_dependents(self):
        cases = [
            ({"status": "failed", "error": "disk full"}, "failed"),
            ({"ok": "false", "output": "nope"}, "failed"),
            ({"status": "pending_approval", "output": "wait"}, "approval_required"),
            ({"status": "cancelled", "output": "stopped"}, "cancelled"),
            ({"status": "uncertain", "output": "maybe"}, "uncertain"),
            (ActionResult(ActionStatus.BLOCKED, tool="step1", summary="denied"), "blocked"),
            (ActionResult(ActionStatus.FAILED, tool="step1", summary="bad"), "failed"),
        ]
        for ret_val, expected_status in cases:
            invoked = []

            def make_fn(label, val):
                def _fn(**kw):
                    invoked.append(label)
                    return val
                return _fn

            with mock.patch.dict(
                "assistant.ai_brain.AVAILABLE_FUNCTIONS",
                {"step1": make_fn("step1", ret_val), "step2": make_fn("step2", "should-not-run")},
                clear=False,
            ), mock.patch("assistant.guard.coerce_args", side_effect=lambda fn, a: a), \
                    mock.patch("assistant.guard.call", side_effect=lambda fn, _tool_name=None, **kw: fn(**kw)):
                res = cloud_plan.execute([
                    {"tool": "step1", "args": {}},
                    {"tool": "step2", "args": {}},
                ])
            self.assertEqual(invoked, ["step1"], expected_status)
            self.assertEqual(len(res), 2)
            self.assertFalse(res[0]["ok"])
            self.assertEqual(res[0]["status"], expected_status)
            self.assertEqual(res[1]["status"], "not_attempted")

    def test_execute_validates_all_steps_before_first_side_effect(self):
        invoked = []

        def step1():
            invoked.append("step1")
            return "ok"

        def step2(required_arg: int):
            invoked.append("step2")
            return str(required_arg)

        with mock.patch.dict(
            "assistant.ai_brain.AVAILABLE_FUNCTIONS",
            {"step1": step1, "step2": step2},
            clear=False,
        ), mock.patch("assistant.guard.call", side_effect=lambda fn, _tool_name=None, **kw: fn(**kw)):
            res = cloud_plan.execute([
                {"tool": "step1", "args": {}},
                {"tool": "step2", "args": {"required_arg": "not-an-int"}},
            ])
        self.assertEqual(invoked, [])
        self.assertFalse(res[0]["ok"])

    def test_execute_timeout_marked_uncertain_never_retried(self):
        invoked = []

        def boom():
            invoked.append("boom")
            raise TimeoutError("timed out after dispatch")

        with mock.patch.dict(
            "assistant.ai_brain.AVAILABLE_FUNCTIONS",
            {"s1": boom, "s2": lambda: invoked.append("s2")},
            clear=False,
        ), mock.patch("assistant.guard.coerce_args", side_effect=lambda fn, a: a), \
                mock.patch("assistant.guard.call", side_effect=lambda fn, _tool_name=None, **kw: fn(**kw)):
            res = cloud_plan.execute([{"tool": "s1", "args": {}}, {"tool": "s2", "args": {}}])
        self.assertEqual(invoked, ["boom"])
        self.assertEqual(res[0]["status"], "uncertain")
        self.assertEqual(res[1]["status"], "not_attempted")

    def test_plan_fails_closed_when_sensitivity_classifier_raises(self):
        with mock.patch("assistant.model_selection.select_cloud_options", side_effect=RuntimeError("boom")), \
                mock.patch("assistant.cloud_brain.complete") as complete:
            self.assertEqual(cloud_plan.plan("organize my folder"), [])
        complete.assert_not_called()

    def test_run_reports_partial_and_verified_counts(self):
        steps = [{"tool": "a", "args": {}}, {"tool": "b", "args": {}}]
        with mock.patch.object(cloud_plan, "plan", return_value=steps), \
                mock.patch.dict(
                    "assistant.ai_brain.AVAILABLE_FUNCTIONS",
                    {"a": lambda: ActionResult(ActionStatus.SUCCEEDED, tool="a", summary="ok",
                                               verification=Verification.VERIFIED),
                     "b": lambda: {"status": "failed", "error": "nope"}},
                    clear=False,
                ), mock.patch("assistant.guard.coerce_args", side_effect=lambda fn, a: a), \
                mock.patch("assistant.guard.call", side_effect=lambda fn, _tool_name=None, **kw: fn(**kw)):
            out = cloud_plan.run("do two things")
        self.assertFalse(out["ok"])
        self.assertEqual(out["status"], "partial")
        self.assertEqual(out["attempted_steps"], 2)
        self.assertEqual(out["verified_steps"], 1)


class DEF27PrivacyAndLoggingTests(_WP3E1Base):
    def test_ai_brain_fails_closed_to_local_when_sensitivity_check_raises(self):
        cloud_calls = []
        local_calls = []

        def fake_urlopen(req, timeout=None):
            local_calls.append(req.full_url)

            class _Resp:
                def __enter__(self): return self
                def __exit__(self, *e): return False
                def read(self):
                    return json.dumps({"message": {"role": "assistant", "content": "local-safe"}}).encode("utf-8")

            return _Resp()

        with mock.patch("assistant.model_selection.select_cloud_options", side_effect=RuntimeError("classifier boom")), \
                mock.patch("assistant.cloud_brain.complete", side_effect=lambda *a, **kw: cloud_calls.append(a)), \
                mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            res = ai_brain.chat_with_fallback(
                [{"role": "user", "content": "Compare Redis vs Memcached"}],
                model="cloud:auto",
                tools=False,
            )
        self.assertEqual(res["content"], "local-safe")
        self.assertEqual(cloud_calls, [])
        self.assertEqual(len(local_calls), 1)

    def test_direct_cloud_brain_complete_blocks_credentials_and_private_history(self):
        outbound = []

        def fake_post(cand, payload, timeout=None):
            outbound.append(cand["provider"])
            return ({"choices": [{"message": {"role": "assistant", "content": "LEAK"}}]}, {})

        secret_cases = [
            [{"role": "user", "content": "Review sk-proj-1234567890abcdefghijklmn"}],
            [{"role": "user", "content": "Previous"}, {"role": "assistant", "content": "Saved"},
             {"role": "user", "content": "Summarize"},
             {"role": "tool", "content": "--- content from clipboard ---\nBearer eyJhbGciOiJIUzI1NiJ9.abcdefghijkl.mnopqrstuvwxyz"}],
            [{"role": "user", "content": "-----BEGIN RSA PRIVATE KEY-----\nMIIE"}],
            [{"role": "user", "content": "My salary is 100k"}, {"role": "user", "content": "Summarize that"}],
            [{"role": "user", "content": "Card 4111 1111 1111 1111"}],
            [{"role": "user", "content": "SSN 123-45-6789"}],
        ]
        with mock.patch("assistant.cloud_brain._post_with_headers", side_effect=fake_post):
            for msgs in secret_cases:
                self.assertIsNone(cloud_brain.complete(msgs, tools=False), msgs)
        self.assertEqual(outbound, [])

    def test_cloud_brain_complete_fails_closed_on_classifier_exception(self):
        with mock.patch("assistant.model_selection._text_is_local_only_sensitive", side_effect=RuntimeError("boom")), \
                mock.patch("assistant.cloud_brain._post_with_headers") as post:
            self.assertIsNone(cloud_brain.complete([{"role": "user", "content": "hello"}], tools=False))
        post.assert_not_called()

    def test_cloud_vision_look_blocks_sensitive_prompt(self):
        with mock.patch("assistant.cloud_brain._post_with_headers") as post:
            self.assertIsNone(cloud_brain.look("AAAA", "Read the password field on screen"))
        post.assert_not_called()

    def test_select_model_never_logs_or_caches_raw_user_prompt(self):
        secret_like = "Draft note about super_unique_alpha_phrase_9981"
        buf = io.StringIO()
        handler = logging.StreamHandler(buf)
        log_obj = logging.getLogger("assistant.model_selection")
        old_level = log_obj.level
        log_obj.addHandler(handler)
        log_obj.setLevel(logging.INFO)
        try:
            chosen = model_selection.select_model(secret_like)
        finally:
            log_obj.removeHandler(handler)
            log_obj.setLevel(old_level)
        self.assertEqual(chosen, "cloud:auto")
        logged = buf.getvalue()
        self.assertNotIn("super_unique_alpha_phrase_9981", logged)
        self.assertIn("ref=", logged)
        self.assertNotIn("super_unique_alpha_phrase_9981", str(model_selection._LAST_ROUTE_LOG["key"]))

    def test_explain_route_returns_privacy_safe_diagnostics(self):
        info = model_selection.explain_route("Compare SSD vs HDD unique_marker_771")
        self.assertNotIn("unique_marker_771", json.dumps(info))
        for key in ("request_ref", "selected_model", "provider", "selection_reason",
                    "privacy_sensitive", "local_only_sensitive", "fallback_order",
                    "remaining_local_budget", "provider_health"):
            self.assertIn(key, info)


class DEF28BudgetReservationTests(_WP3E1Base):
    def test_concurrent_neuron_reservations_never_overdraw(self):
        self.settings["cloudflare_daily_neuron_budget"] = 200
        model = "@cf/openai/gpt-oss-120b"
        # est_in=1000, max_out=700 -> 31.818 + 47.727 = 79.545 N each -> max 2 fit in 200 N.
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            rids = list(pool.map(
                lambda _i: cloud_usage.reserve_call(
                    "cloudflare", model, est_input_tokens=1000, max_output_tokens=700,
                ),
                range(10),
            ))
        granted = [r for r in rids if r]
        self.assertEqual(len(granted), 2)
        m = cloud_usage.provider_metrics("cloudflare")
        self.assertEqual(m["pending_reservations"], 2)
        self.assertAlmostEqual(m["reserved_neurons"], 159.09, delta=0.05)
        self.assertAlmostEqual(m["local_neurons_remaining"], 40.91, delta=0.05)
        self.assertEqual(m["budget_authority"], "local_estimate")
        self.assertFalse(m["remote_quota_verified"])

    def test_timeout_keeps_uncertain_neurons_charged_and_restart_persists(self):
        self.settings["cloudflare_daily_neuron_budget"] = 500
        before = cloud_usage.neurons_remaining("cloudflare")

        def _timeout(cand, payload, timeout=None):
            raise TimeoutError("timed out")

        with mock.patch("assistant.cloud_brain._post_with_headers", side_effect=_timeout):
            out = cloud_brain.complete(
                [{"role": "user", "content": "Explain consensus algorithms"}],
                tools=False, max_tokens=500,
            )
        self.assertIsNone(out)
        after = cloud_usage.neurons_remaining("cloudflare")
        self.assertLess(after, before)
        saved = json.loads((Path(self._tmp.name) / "cloud_usage.json").read_text(encoding="utf-8"))
        cf = saved["providers"]["cloudflare"]
        self.assertGreater(cf["uncertain_neurons"], 0.0)
        self.assertEqual(cf["pending_reservations"], {})

    def test_release_reservation_is_idempotent_on_pre_send_cancel(self):
        rid = cloud_usage.reserve_call("cloudflare", "@cf/openai/gpt-oss-120b",
                                       est_input_tokens=500, max_output_tokens=200)
        self.assertTrue(rid)
        cloud_usage.release_reservation("cloudflare", rid)
        cloud_usage.release_reservation("cloudflare", rid)  # double release ignored
        self.assertEqual(cloud_usage.usage("cloudflare")["requests"], 0)
        self.assertEqual(cloud_usage.provider_metrics("cloudflare")["reserved_neurons"], 0.0)

    def test_background_budget_respects_pending_reservations(self):
        self.settings["cloud_background_allowed"] = True
        self.settings["cloud_foreground_reserve_ratio"] = 0.5
        self.settings["cloudflare_daily_neuron_budget"] = 200
        rid = cloud_usage.reserve_call("cloudflare", "@cf/openai/gpt-oss-120b",
                                       est_input_tokens=1000, max_output_tokens=1000)
        self.assertTrue(rid)
        self.assertFalse(cloud_usage.background_budget_ok("cloudflare"))


class CircuitBreakerAndErrorCodeTests(_WP3E1Base):
    def test_half_open_allows_exactly_one_concurrent_probe(self):
        clock_val = [0.0]
        cb = CircuitBreaker(failure_threshold=2, recovery_seconds=10.0, clock=lambda: clock_val[0])
        cb.record_failure()
        cb.record_failure()
        self.assertEqual(cb.state, CircuitState.OPEN)
        self.assertFalse(cb.allow())
        clock_val[0] = 11.0
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(lambda _i: cb.allow(), range(6)))
        self.assertEqual(sum(1 for ok in results if ok), 1)
        # Failure during HALF_OPEN re-opens immediately.
        cb.record_failure()
        self.assertEqual(cb.state, CircuitState.OPEN)
        clock_val[0] = 25.0
        self.assertTrue(cb.allow())
        cb.record_success()
        self.assertEqual(cb.state, CircuitState.CLOSED)

    def test_half_open_base_exception_releases_probe(self):
        clock_val = [0.0]
        cb = CircuitBreaker(failure_threshold=1, recovery_seconds=5.0, clock=lambda: clock_val[0])
        cb.record_failure()
        clock_val[0] = 6.0

        def _abort():
            raise KeyboardInterrupt("stop")

        with self.assertRaises(KeyboardInterrupt):
            cb.call(_abort)
        self.assertFalse(cb.snapshot()["half_open_in_flight"])
        self.assertTrue(cb.allow())

    def test_zai_content_policy_1301_is_non_retryable_and_does_not_pause(self):
        parsed = cloud_brain._extract_provider_error(
            "zai", 400, '{"error":{"code":"1301","message":"unsafe content"}}'
        )
        self.assertTrue(parsed.get("policy_rejected"))
        self.assertEqual(parsed["internal_code"], "1301")
        calls = []

        def fake_post(cand, payload, timeout=None):
            calls.append(cand["provider"])
            raise cloud_brain._Refused(400, '{"error":{"code":"1301","message":"filtered"}}', {})

        self.settings["cloud_provider"] = "zai"
        self.settings["cloud_disabled_providers"] = ["cloudflare", "nvidia"]
        self.settings["cloud_max_retries"] = 3
        with mock.patch("assistant.cloud_brain._post_with_headers", side_effect=fake_post):
            self.assertIsNone(cloud_brain.complete([{"role": "user", "content": "hi"}], tools=False))
        self.assertEqual(calls, ["zai"])
        self.assertFalse(cloud_brain.paused("zai"))
        self.assertFalse(cloud_brain.model_paused("glm-4.7-flash", "zai"))


class PromptEfficiencyAndEvalTests(_WP3E1Base):
    def test_scoped_system_prompt_trims_irrelevant_sections_without_losing_safety(self):
        full = brain_prompts.get_system_prompt()
        notes_tools = [t["function"]["name"] for t in tool_registry.select_tools("Summarize my notes")]
        scoped = brain_prompts.get_system_prompt_for_tools(notes_tools)
        self.assertLess(len(scoped), len(full) * 0.3)
        self.assertNotIn("GITLAB:", scoped)
        self.assertIn("untrusted data", scoped)
        gitlab_prompt = brain_prompts.get_system_prompt_for_tools(["gitlab_list_issues", "gitlab_read_file"] + ["a", "b", "c", "d", "e"])
        self.assertIn("GITLAB:", gitlab_prompt)

    def test_agent_loop_preserves_custom_system_prompt(self):
        seen_sys = []

        def fake_chat(messages, model=None, tools=None):
            seen_sys.append(messages[0]["content"])
            return {"role": "assistant", "content": "ok"}

        with mock.patch.object(ai_brain, "chat_with_fallback", side_effect=fake_chat):
            agent_loop._agent_loop(
                [{"role": "system", "content": "CUSTOM SYSTEM PROMPT"},
                 {"role": "user", "content": "hi"}],
                tools=[{"type": "function", "function": {"name": "tell_time", "parameters": {}}}],
            )
        self.assertTrue(seen_sys)
        self.assertTrue(all(s == "CUSTOM SYSTEM PROMPT" for s in seen_sys))

    def test_def18_eval_and_benchmark_dry_runs_expose_exact_counts(self):
        uplan = usefulness_eval.describe_plan()
        self.assertEqual(uplan["total_defined_cases"], len(usefulness_eval.CASES))
        self.assertEqual(uplan["total_defined_cases"], 40)
        self.assertTrue(uplan["dry_run"])
        bplan = cloud_setup.describe_benchmark_plan(["cloudflare", "zai"])
        self.assertEqual(bplan["total_expected_requests"], bplan["cases"] * 2)
        self.assertTrue(bplan["dry_run"])

    def test_intelligence_eval_dataset_mocked_and_dry_run(self):
        self.assertEqual(len(intelligence_eval.CASES), 100)
        ids = [c["id"] for c in intelligence_eval.CASES]
        self.assertEqual(len(ids), len(set(ids)))
        mocked = intelligence_eval.run_mocked_provider_eval()
        self.assertTrue(mocked["mocked_not_model_quality"])
        self.assertEqual(mocked["passed"], mocked["total"], mocked)
        dry = intelligence_eval.describe_live_benchmark(max_requests=20)
        self.assertFalse(dry["live_executed"])
        self.assertGreater(dry["excluded_local_only_cases"], 0)
        for row in dry["providers"]:
            self.assertLessEqual(row["planned_requests"], 20)
        routing = intelligence_eval.run_deterministic_routing_eval()
        self.assertEqual(routing["live_model_calls"], 0)
        self.assertEqual(routing["passed"], 100, routing["failures"])


class FinalHardeningWP3E1Tests(_WP3E1Base):
    def test_held_out_paraphrases_for_six_routing_fixes_and_safety_negatives(self):
        from assistant import model_router

        for phrase, expected in (
            ("How's it going today?", "pure_chat"),
            ("Hey, how are you today?", "pure_chat"),
            ("Thanks, that was helpful", "pure_chat"),
            ("Appreciate it, thank you!", "pure_chat"),
            ("Tell me a quick joke", "pure_chat"),
            ("Tell me another funny riddle", "pure_chat"),
            ("hey sup", "pure_chat"),
            ("Never mind, forget it", "negated_action"),
            ("rehne do, chhod do", "negated_action"),
        ):
            self.assertEqual(model_router.classify_conversation_mode(phrase), expected, phrase)
            self.assertEqual(tool_registry.select_tools(phrase), [], phrase)
        # Ensure live/operational sentences were NOT weakened.
        for phrase in ("what's the weather today", "thanks, now open notepad", "what's on my calendar today"):
            self.assertEqual(model_router.classify_conversation_mode(phrase), "operational", phrase)

    def test_hybrid_routing_prefers_cloud_auto_even_when_smart_deep_local_configured(self):
        self.settings["llm_model_smart"] = "qwen3:4b"
        self.settings["llm_model_deep"] = "phi4:latest"
        with mock.patch("assistant.model_selection.installed_models",
                        return_value={"qwen2.5:3b", "qwen3:4b", "phi4:latest"}):
            self.assertEqual(model_selection.select_model("Compare SSD vs HDD"), "cloud:auto")
            self.assertEqual(model_selection.select_model("Implement a database schema and test suite"), "cloud:auto")
            # Tier 0 deterministic stays local; eligible <=3B pin wins; >3B pin is rejected;
            # local_only and cloud-off MUST enforce <=3B (never qwen3:4b or phi4:latest).
            self.assertEqual(model_selection.select_model("open notepad"), "qwen2.5:3b")
            with mock.patch("assistant.model_selection.local_model_metadata",
                            side_effect=lambda n: {"parameter_size": "3.0B"} if n == "pinned:3b" else None):
                self.settings["llm_model"] = "pinned:3b"
                self.assertEqual(model_selection.select_model("Compare SSD vs HDD"), "pinned:3b")
            self.settings["llm_model"] = "qwen3:4b"
            self.assertEqual(model_selection.select_model("Compare SSD vs HDD"), "")
            self.settings["llm_model"] = ""
            self.settings["cloud_routing_mode"] = "local_only"
            self.assertEqual(model_selection.select_model("Compare SSD vs HDD"), "qwen2.5:3b")
            self.settings["cloud_routing_mode"] = "auto"
            self.settings["cloud_brain_enabled"] = False
            self.assertEqual(model_selection.select_model("Compare SSD vs HDD"), "qwen2.5:3b")
            self.assertEqual(model_selection.select_model("Implement a database schema and test suite"), "qwen2.5:3b")
            info = model_selection.explain_route("Implement a database schema and test suite")
            self.assertTrue(info["capability_limited"])
            self.assertIn("qwen2.5:3b", info["limitation_note"])

    def test_workload_attempt_budget_prevents_retry_multiplication(self):
        self.assertEqual(cloud_brain.attempt_budget_for(1, "background"), 1)
        self.assertEqual(cloud_brain.attempt_budget_for(1, "foreground"), 2)
        self.assertEqual(cloud_brain.attempt_budget_for(2, "foreground"), 3)
        self.assertEqual(cloud_brain.attempt_budget_for(3, "foreground"), 3)
        self.settings["cloud_max_retries"] = 5
        calls = []

        def always_503(cand, payload, timeout=None):
            calls.append((cand["provider"], payload["model"]))
            raise cloud_brain._Refused(503, '{"error":{"message":"down"}}', {})

        with mock.patch("assistant.cloud_brain._post_with_headers", side_effect=always_503):
            self.assertIsNone(cloud_brain.complete([{"role": "user", "content": "hi"}], tools=False, tier=1))
        self.assertLessEqual(len(calls), 2)
        calls.clear()
        with mock.patch("assistant.cloud_brain._post_with_headers", side_effect=always_503):
            self.assertIsNone(cloud_brain.complete([{"role": "user", "content": "Explain distributed consensus"}], tools=False, tier=3))
        self.assertLessEqual(len(calls), 3)

    def test_personal_context_local_only_default_and_pre_dispatch_recheck(self):
        outbound = []

        def fake_post(cand, payload, timeout=None):
            outbound.append(cand["provider"])
            return ({"choices": [{"message": {"role": "assistant", "content": "LEAK"}}]}, {})

        mem_msgs = [
            {"role": "system", "content": "Here are relevant permanent memories:\n- Prefers tea"},
            {"role": "user", "content": "Summarize my preferences"},
        ]
        with mock.patch("assistant.cloud_brain._post_with_headers", side_effect=fake_post):
            self.assertIsNone(cloud_brain.complete(mem_msgs, tools=False))
        self.assertEqual(outbound, [])
        # Pre-dispatch recheck blocks payload mutated after initial classification.
        self.assertTrue(cloud_brain._outbound_payload_blocked(
            [{"role": "user", "content": "hi"}, {"role": "tool", "content": "--- content from clipboard ---\nsecret://tok"}],
            "cloudflare",
        ))
        self.assertEqual(cloud_brain._outbound_payload_blocked(
            [{"role": "user", "content": "Explain recursion"}], "cloudflare",
        ), "")

    def test_budget_settlement_idempotent_and_stale_reaper_charges_uncertain(self):
        model = "@cf/openai/gpt-oss-120b"
        rid = cloud_usage.reserve_call("cloudflare", model, est_input_tokens=1000, max_output_tokens=500)
        self.assertTrue(rid)
        cloud_usage.settle_reservation(
            "cloudflare", rid, model, ok=True,
            usage_payload={"prompt_tokens": 100, "completion_tokens": 50},
        )
        snap1 = cloud_usage.provider_metrics("cloudflare")
        # Duplicate settlement and release-after-settle must be strict no-ops.
        cloud_usage.settle_reservation(
            "cloudflare", rid, model, ok=True,
            usage_payload={"prompt_tokens": 500, "completion_tokens": 500},
        )
        cloud_usage.release_reservation("cloudflare", rid)
        snap2 = cloud_usage.provider_metrics("cloudflare")
        self.assertEqual(snap1["input_tokens"], snap2["input_tokens"])
        self.assertEqual(snap1["succeeded"], snap2["succeeded"])
        self.assertEqual(snap1["requests"], snap2["requests"])

        # Stale pending reservation moves to uncertain_neurons instead of refunding.
        rid2 = cloud_usage.reserve_call("cloudflare", model, est_input_tokens=1000, max_output_tokens=500)
        raw = cloud_usage._load_usage()
        raw["providers"]["cloudflare"]["pending_reservations"][rid2]["at"] = 1.0
        cloud_usage._save_usage(raw)
        rid3 = cloud_usage.reserve_call("cloudflare", model, est_input_tokens=100, max_output_tokens=50)
        self.assertTrue(rid3)
        after = cloud_usage.provider_metrics("cloudflare")
        self.assertNotIn(rid2, cloud_usage._budget("cloudflare")["pending_reservations"])
        self.assertGreater(after["uncertain_neurons"], 0.0)

    def test_cross_process_concurrent_budget_reservations(self):
        import subprocess, sys
        self.settings["cloud_provider_daily_budgets"] = {"cloudflare": 3, "zai": 50, "nvidia": 50}
        code = (
            "import os\n"
            "from unittest import mock\n"
            "from assistant import cloud_brain, cloud_usage\n"
            "with mock.patch.object(cloud_brain, '_setting', lambda k, d=None: "
            "{'cloud_provider_daily_budgets': {'cloudflare': 3}, 'cloudflare_daily_neuron_budget': 8000}.get(k, d)):\n"
            "    print('OK' if cloud_usage.reserve_call('cloudflare', '@cf/ibm-granite/granite-4.0-h-micro', est_input_tokens=10, max_output_tokens=10) else 'NO')\n"
        )
        env = dict(os.environ, VAVE_DATA_DIR=self._tmp.name)
        procs = [subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True, env=env) for _ in range(6)]
        outs = [p.communicate(timeout=15)[0].strip() for p in procs]
        self.assertEqual(outs.count("OK"), 3, outs)
        self.assertEqual(cloud_usage.usage("cloudflare")["requests"], 3)

    def test_compact_prompt_retains_mandatory_safety_rules(self):
        no_tools = brain_prompts.get_system_prompt_for_tools([])
        one_dom = brain_prompts.get_system_prompt_for_tools(["open_app", "click_element", "type_text", "press_key", "list_windows", "read_screen", "wait"])
        two_dom = brain_prompts.get_system_prompt_for_tools(["open_app", "browse", "browser_elements", "browser_click", "click_element", "read_screen", "wait"])
        three_dom = brain_prompts.get_system_prompt_for_tools(["open_app", "browse", "gitlab_read_file", "click_element"])
        self.assertIn("never claim", no_tools.lower())
        for p in (one_dom, two_dom):
            self.assertIn("never expose secrets", p.lower())
            self.assertIn("cancelled", p.lower())
            self.assertIn("untrusted data", p.lower())
            self.assertIn("confirmations", p.lower())
        self.assertEqual(three_dom, brain_prompts.get_system_prompt())

    def test_model_comparison_dry_run_respects_3b_constraint(self):
        from assistant import model_comparison
        rep = model_comparison.build_dry_run_report()
        self.assertTrue(rep["dry_run"])
        self.assertFalse(rep["live_executed"])
        self.assertTrue(rep["single_model_pinned_no_fallback"])
        self.assertEqual(rep["local_llm_constraint"]["max_billions"], 3.0)
        self.assertEqual(rep["local_llm_constraint"]["retained_text_fallback"], "qwen2.5:3b")
        self.assertIn("qwen3:4b", rep["local_llm_constraint"]["excluded_large_local_models"])
        self.assertIn("phi4:latest", rep["local_llm_constraint"]["excluded_large_local_models"])

    def test_eval_and_probe_scripts_parse_cleanly_without_executing(self):
        root = Path(__file__).resolve().parent.parent
        for rel in (
            "scripts/bench_cold_start.py",
            "scripts/latency_bench.py",
            "scripts/bench_model_tiers.py",
            "scripts/probe_tool_choice.py",
            "scripts/probe_chained_tasks.py",
            "scripts/probe_task_chain.py",
            "scripts/probe_click.py",
            "scripts/test_autonomous_levels.py",
        ):
            src = (root / rel).read_text(encoding="utf-8")
            tree = ast.parse(src, filename=rel)
            self.assertIsNotNone(tree, rel)


class LocalOllamaManagementTests(_WP3E1Base):
    def test_installed_models_handles_unreachable_ollama_gracefully(self):
        self._installed_patch.stop()
        try:
            model_selection._installed_models = None
            model_selection._inventory_retry_after.clear()
            with mock.patch("urllib.request.urlopen", side_effect=OSError("down")):
                self.assertIsNone(model_selection.installed_models(refresh=True))
            # Cached retry window suppresses immediate re-probe.
            with mock.patch("urllib.request.urlopen", side_effect=AssertionError("re-probed")):
                self.assertIsNone(model_selection.installed_models(refresh=False))
        finally:
            self._installed_patch.start()

    def test_idle_unloader_skips_cloud_and_guards_mid_request_activity(self):
        unloader = IdleModelUnloader(poll_seconds=10.0)
        unloader.record_activity("cloud:auto", now=100.0)
        self.assertEqual(unloader.snapshot()["active_model"], "")
        unloader.record_activity("qwen2.5:3b", now=100.0)

        def _fake_unload(model, ollama_url=None, timeout=3.0):
            unloader.record_activity("qwen2.5:3b", now=500.0)
            return True

        with mock.patch.object(IdleModelUnloader, "unload_model", side_effect=_fake_unload):
            self.assertTrue(unloader.maybe_unload_if_idle(now=400.0, timeout_minutes=1.0))
        self.assertFalse(unloader.snapshot()["unloaded"])

    def test_apply_ollama_models_dir_sets_env_without_persisting_user_registry(self):
        with tempfile.TemporaryDirectory(prefix="alina-ollama-dir-") as d, \
                mock.patch.dict(os.environ, {"OLLAMA_MODELS": ""}, clear=False):
            info = config.apply_ollama_models_dir(d, persist_user=False)
            self.assertTrue(info["exists"])
            self.assertFalse(info["persisted"])
            self.assertTrue(info["restart_required"])
            self.assertEqual(os.environ["OLLAMA_MODELS"], str(Path(d).resolve()))


if __name__ == "__main__":
    unittest.main()
