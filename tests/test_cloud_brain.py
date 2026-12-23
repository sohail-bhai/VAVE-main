"""The free cloud brain: presets, daily budget, and response reshaping."""

import json
import os
import tempfile
import time
import unittest
from unittest import mock

from assistant import cloud_brain


def settings(**values):
    """Patch the module's config lookup with a plain dict."""
    base = {
        "cloud_provider": "groq",
        "cloud_model": "",
        "cloud_base_url": "",
        "cloud_api_key": "",
        "cloud_brain_enabled": False,
        "cloud_daily_limit": 0,
        "cloud_timeout_seconds": 60,
        "cloud_pause_seconds": 60,
        "llm_tool_temperature": 0.1,
        "llm_chat_temperature": 0.7,
        "featherless_enabled": False,
        "featherless_api_key": "",
        "featherless_model": "",
    }
    base.update(values)
    return mock.patch.object(cloud_brain, "_setting",
                             lambda key, default=None: base.get(key, default))


class FakeResponse:
    def __init__(self, body):
        self._body = json.dumps(body).encode("utf-8")

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class DataDir:
    """A throwaway data directory so the budget file never touches the repo."""

    def __enter__(self):
        self._dir = tempfile.TemporaryDirectory()
        self._old = os.environ.get("VAVE_DATA_DIR")
        os.environ["VAVE_DATA_DIR"] = self._dir.name
        return self

    def __exit__(self, *exc):
        if self._old is None:
            os.environ.pop("VAVE_DATA_DIR", None)
        else:
            os.environ["VAVE_DATA_DIR"] = self._old
        self._dir.cleanup()


class PresetTests(unittest.TestCase):
    def test_every_free_provider_is_openai_compatible(self):
        for name in ("groq", "gemini", "openrouter", "cerebras"):
            entry = cloud_brain.preset(name)
            self.assertTrue(entry["base_url"].startswith("https://"), name)
            self.assertTrue(entry["model"], name)
            self.assertGreater(entry["daily_limit"], 0, name)
            self.assertTrue(entry["key_url"].startswith("https://"), name)

    def test_unknown_provider_is_the_custom_endpoint(self):
        self.assertEqual(cloud_brain.preset("does-not-exist")["label"],
                         "Custom endpoint")

    def test_cloud_model_names_are_recognised_and_unwrapped(self):
        self.assertTrue(cloud_brain.is_cloud_model("cloud:groq"))
        self.assertTrue(cloud_brain.is_cloud_model("CLOUD:x"))
        self.assertFalse(cloud_brain.is_cloud_model("qwen2.5:3b"))
        with settings(cloud_model=""):
            self.assertEqual(cloud_brain.model_name("cloud:openai/gpt-oss-120b"),
                             "openai/gpt-oss-120b")
            self.assertEqual(cloud_brain.model_name(), "openai/gpt-oss-120b")

    def test_a_configured_model_wins_over_the_preset(self):
        with settings(cloud_model="my-model"):
            self.assertEqual(cloud_brain.model_name(), "my-model")

    def test_endpoint_never_doubles_a_slash(self):
        with settings(cloud_base_url="https://example.test/v1/"):
            self.assertEqual(cloud_brain.endpoint(),
                             "https://example.test/v1/chat/completions")


class NormaliseTests(unittest.TestCase):
    def test_json_arguments_become_a_dict(self):
        reply = cloud_brain._normalise({
            "role": "assistant",
            "content": None,
            "tool_calls": [{"function": {"name": "open_app",
                                        "arguments": '{"name": "notepad"}'}}],
        })
        self.assertEqual(reply["content"], "")
        self.assertEqual(reply["tool_calls"][0]["function"]["arguments"],
                         {"name": "notepad"})

    def test_unreadable_arguments_become_an_empty_dict(self):
        reply = cloud_brain._normalise({
            "tool_calls": [{"function": {"name": "open_app",
                                        "arguments": "not json"}}]})
        self.assertEqual(reply["tool_calls"][0]["function"]["arguments"], {})

    def test_a_call_without_a_name_is_dropped(self):
        reply = cloud_brain._normalise({
            "content": "done",
            "tool_calls": [{"function": {"arguments": "{}"}}]})
        self.assertNotIn("tool_calls", reply)
        self.assertEqual(reply["content"], "done")

    def test_a_content_list_is_flattened(self):
        reply = cloud_brain._normalise({
            "content": [{"text": "one "}, {"text": "two"}]})
        self.assertEqual(reply["content"], "one two")


class BudgetTests(unittest.TestCase):
    def test_a_new_day_starts_from_zero(self):
        with DataDir():
            cloud_brain._save_usage({"date": "2000-01-01", "requests": 90,
                                     "paused_until": 0})
            self.assertEqual(cloud_brain.usage()["requests"], 0)

    def test_the_daily_limit_stops_the_brain(self):
        with DataDir():
            with settings(cloud_brain_enabled=True, cloud_api_key="k",
                          cloud_daily_limit=2):
                self.assertTrue(cloud_brain.available())
                cloud_brain.record_request()
                cloud_brain.record_request()
                self.assertEqual(cloud_brain.remaining(), 0)
                self.assertFalse(cloud_brain.available())

    def test_a_local_cap_of_minus_one_is_no_cap(self):
        with settings(cloud_daily_limit=-1):
            self.assertIsNone(cloud_brain.remaining())

    def test_a_429_pauses_the_brain(self):
        with DataDir():
            with settings(cloud_brain_enabled=True, cloud_api_key="k"):
                cloud_brain.pause(60)
                self.assertTrue(cloud_brain.paused())
                self.assertFalse(cloud_brain.available())
                cloud_brain._save_usage({"date": cloud_brain.usage()["date"],
                                         "requests": 1, "paused_until": 0})
                self.assertTrue(cloud_brain.available())

    def test_a_corrupt_usage_file_is_ignored(self):
        with DataDir():
            cloud_brain._path().write_text("{not json", encoding="utf-8")
            self.assertEqual(cloud_brain.usage()["requests"], 0)


class CompleteTests(unittest.TestCase):
    def test_switched_off_means_no_network_call(self):
        with mock.patch.object(cloud_brain.urllib.request, "urlopen",
                               side_effect=AssertionError("called")) as called:
            self.assertIsNone(cloud_brain.complete([{"role": "user", "content": "hi"}],
                                                   tools=False))
            called.assert_not_called()

    def test_a_reply_is_reshaped_and_counted(self):
        body = {"choices": [{"message": {
            "role": "assistant", "content": "",
            "tool_calls": [{"function": {"name": "read_file",
                                        "arguments": '{"path": "data/a.txt"}'}}]}}]}
        with DataDir():
            with settings(cloud_brain_enabled=True, cloud_api_key="k"):
                with mock.patch.object(cloud_brain.urllib.request, "urlopen",
                                       return_value=FakeResponse(body)):
                    reply = cloud_brain.complete([{"role": "user", "content": "read it"}],
                                                 tools=False)
                self.assertEqual(reply["tool_calls"][0]["function"]["name"], "read_file")
                self.assertEqual(reply["tool_calls"][0]["function"]["arguments"],
                                 {"path": "data/a.txt"})
                self.assertEqual(cloud_brain.usage()["requests"], 1)

    def test_a_429_is_a_temporary_pause(self):
        import urllib.error
        error = urllib.error.HTTPError("http://x", 429, "slow down", {}, None)
        with DataDir():
            with settings(cloud_brain_enabled=True, cloud_api_key="k"):
                with mock.patch.object(cloud_brain.urllib.request, "urlopen",
                                       side_effect=error):
                    self.assertIsNone(cloud_brain.complete(
                        [{"role": "user", "content": "hi"}], tools=False))
                self.assertTrue(cloud_brain.paused())

    def test_a_good_reply_is_recorded_in_model_stats(self):
        body = {"choices": [{"message": {"role": "assistant", "content": "ready"}}]}
        with DataDir():
            with settings(cloud_brain_enabled=True, cloud_api_key="k",
                          cloud_model="probe-model"):
                with mock.patch.object(cloud_brain.urllib.request, "urlopen",
                                       return_value=FakeResponse(body)):
                    cloud_brain.complete([{"role": "user", "content": "hi"}], tools=False)
                # A sub-50ms fake call is filtered out of the latency table by
                # design, so check the record itself rather than an average.
                from assistant import model_stats
                self.assertIn("probe-model", model_stats._load())


class StatusTests(unittest.TestCase):
    def test_off_is_not_a_problem(self):
        with DataDir():
            state = cloud_brain.status()
            self.assertFalse(state["enabled"])
            self.assertFalse(state["connected"])

    def test_enabled_without_a_key_asks_for_one(self):
        with DataDir():
            with settings(cloud_brain_enabled=True, cloud_api_key=""):
                self.assertEqual(cloud_brain.status()["label"], "Needs a key")

    def test_ready_reports_the_model_and_budget(self):
        with DataDir():
            with settings(cloud_brain_enabled=True, cloud_api_key="k"):
                state = cloud_brain.status()
                self.assertTrue(state["connected"])
                self.assertIn("900", state["detail"])

    def test_the_exhausted_budget_is_named(self):
        with DataDir():
            with settings(cloud_brain_enabled=True, cloud_api_key="k",
                          cloud_daily_limit=1):
                cloud_brain.record_request()
                self.assertEqual(cloud_brain.status()["label"], "Daily limit reached")


class LegacyFeatherlessTests(unittest.TestCase):
    """The old Featherless switch and key still drive the one hosted path."""

    def test_the_old_config_still_works(self):
        with DataDir():
            with settings(featherless_enabled=True, featherless_api_key="fk",
                          featherless_model="meta-llama/old-model"):
                self.assertTrue(cloud_brain.enabled())
                self.assertEqual(cloud_brain.provider_name(), "featherless")
                self.assertEqual(cloud_brain.api_key(), "fk")
                self.assertEqual(cloud_brain.model_name(), "meta-llama/old-model")
                self.assertTrue(cloud_brain.available())
                state = cloud_brain.status()
                self.assertTrue(state["connected"])
                self.assertIn("Featherless", state["detail"])

    def test_featherless_is_a_provider_in_the_one_card(self):
        entry = cloud_brain.preset("featherless")
        self.assertEqual(entry["base_url"], "https://api.featherless.ai/v1")
        self.assertTrue(entry["model"])

    def test_a_new_key_wins_over_the_old_one(self):
        with DataDir():
            with settings(cloud_brain_enabled=True, cloud_api_key="new",
                          cloud_provider="groq", featherless_api_key="old"):
                self.assertEqual(cloud_brain.provider_name(), "groq")
                self.assertEqual(cloud_brain.api_key(), "new")

    def test_turning_the_new_switch_off_brings_the_old_config_back(self):
        with DataDir():
            with settings(cloud_brain_enabled=False, cloud_api_key="new",
                          featherless_enabled=True, featherless_api_key="old"):
                self.assertEqual(cloud_brain.provider_name(), "featherless")
                self.assertEqual(cloud_brain.api_key(), "old")


class RoutingWiringTests(unittest.TestCase):
    def test_a_cloud_route_target_counts_as_installed_when_it_is_ready(self):
        from assistant import ai_brain
        with mock.patch.object(cloud_brain, "is_cloud_model", return_value=True):
            with mock.patch.object(cloud_brain, "available", return_value=True):
                self.assertTrue(ai_brain._is_installed("cloud:groq"))
            with mock.patch.object(cloud_brain, "available", return_value=False):
                self.assertFalse(ai_brain._is_installed("cloud:groq"))


class FailoverTests(unittest.TestCase):
    """Many free providers, each with its own key and budget, tried in turn."""

    def test_there_are_many_free_providers(self):
        names = [name for name in cloud_brain.PRESETS if name != "custom"]
        self.assertGreaterEqual(len(names), 10)
        for name in names:
            entry = cloud_brain.preset(name)
            self.assertTrue(entry["base_url"].startswith("https://"), name)
            self.assertTrue(entry["model"], name)
            self.assertTrue(entry["key_url"].startswith("https://"), name)
            self.assertTrue(entry["note"], name)
            self.assertGreater(entry["daily_limit"], 0, name)

    def test_the_chain_is_the_picked_provider_then_the_other_keys(self):
        with settings(cloud_brain_enabled=True, cloud_provider="openrouter",
                      cloud_api_keys={"groq": "gk", "gemini": "mk",
                                      "openrouter": "ok"}):
            self.assertEqual([c["provider"] for c in cloud_brain.chain()],
                             ["openrouter", "groq", "gemini"])

    def test_a_provider_without_a_key_is_not_in_the_chain(self):
        with settings(cloud_brain_enabled=True, cloud_provider="groq",
                      cloud_api_keys={"gemini": "mk"}):
            self.assertEqual([c["provider"] for c in cloud_brain.chain()],
                             ["gemini"])
            self.assertTrue(cloud_brain.available())

    def test_a_named_model_pins_the_call_to_the_picked_provider(self):
        with settings(cloud_brain_enabled=True, cloud_api_keys={"groq": "a",
                                                                "gemini": "b"}):
            self.assertEqual([c["provider"] for c in cloud_brain.chain("my-model")],
                             ["groq"])
            self.assertEqual([c["model"] for c in cloud_brain.chain("my-model")],
                             ["my-model"])

    def test_a_spent_provider_hands_the_request_to_the_next(self):
        body = {"choices": [{"message": {"role": "assistant", "content": "ready"}}]}
        called = []

        def fake(request, timeout=None):
            called.append(request.full_url)
            return FakeResponse(body)

        with DataDir():
            with settings(cloud_brain_enabled=True,
                          cloud_api_keys={"groq": "a", "gemini": "b"}):
                # Groq's cap is 900; a full day there must not end the chain.
                cloud_brain._save_budget("groq", {"requests": 900, "paused_until": 0})
                with mock.patch.object(cloud_brain.urllib.request, "urlopen",
                                       side_effect=fake):
                    reply = cloud_brain.complete(
                        [{"role": "user", "content": "hi"}], tools=False)
                self.assertEqual(reply["content"], "ready")
                self.assertEqual(len(called), 1)
                self.assertIn("generativelanguage", called[0])
                self.assertEqual(cloud_brain.usage("groq")["requests"], 900)
                self.assertEqual(cloud_brain.usage("gemini")["requests"], 1)

    def test_a_429_moves_on_to_the_next_provider(self):
        import urllib.error
        error = urllib.error.HTTPError("http://x", 429, "slow down", {}, None)
        body = {"choices": [{"message": {"role": "assistant", "content": "ready"}}]}
        called = []

        def fake(request, timeout=None):
            called.append(request.full_url)
            if "groq" in request.full_url:
                raise error
            return FakeResponse(body)

        with DataDir():
            with settings(cloud_brain_enabled=True,
                          cloud_api_keys={"groq": "a", "gemini": "b"}):
                with mock.patch.object(cloud_brain.urllib.request, "urlopen",
                                       side_effect=fake):
                    reply = cloud_brain.complete(
                        [{"role": "user", "content": "hi"}], tools=False)
                self.assertEqual(reply["content"], "ready")
                self.assertEqual(len(called), 2)
                self.assertTrue(cloud_brain.paused("groq"))
                self.assertFalse(cloud_brain.paused("gemini"))

    def test_counting_is_per_provider(self):
        with DataDir():
            cloud_brain.record_request("groq")
            cloud_brain.record_request("groq")
            cloud_brain.record_request("gemini")
            self.assertEqual(cloud_brain.usage("groq")["requests"], 2)
            self.assertEqual(cloud_brain.usage("gemini")["requests"], 1)

    def test_one_spent_provider_does_not_spend_the_others(self):
        with DataDir():
            with settings(cloud_brain_enabled=True, cloud_daily_limit=1,
                          cloud_api_keys={"groq": "a", "gemini": "b"}):
                self.assertTrue(cloud_brain.reserve())
                self.assertFalse(cloud_brain.available("groq"))
                self.assertTrue(cloud_brain.available("gemini"))
                self.assertTrue(cloud_brain.available())

    def test_status_counts_the_standby_providers(self):
        with DataDir():
            with settings(cloud_brain_enabled=True,
                          cloud_api_keys={"groq": "a", "gemini": "b",
                                          "openrouter": "c"}):
                state = cloud_brain.status()
                self.assertTrue(state["connected"])
                self.assertEqual(state["backups"], 2)
                self.assertEqual(len(state["chain"]), 3)
                self.assertIn("Groq", cloud_brain.chain_summary())

    def test_setting_one_key_keeps_the_others_and_folds_the_old_one_in(self):
        written = {}

        def remember(key, value):
            written[key] = value

        with mock.patch("assistant.config.update_setting", remember):
            with settings(cloud_provider="groq", cloud_api_key="old",
                          cloud_api_keys={"gemini": "g"}):
                self.assertTrue(cloud_brain.set_key("cerebras", "c"))
        self.assertEqual(written["cloud_api_keys"],
                         {"gemini": "g", "groq": "old", "cerebras": "c"})
        self.assertEqual(written["cloud_api_key"], "")

    def test_failed_map_write_keeps_the_single_key(self):
        # Phase 2G L4: the single slot is cleared only after the map write.
        def refuse_map(key, value):
            if key == "cloud_api_keys":
                raise OSError("disk full")
        with mock.patch("assistant.config.update_setting", refuse_map):
            with settings(cloud_provider="groq", cloud_api_key="old",
                          cloud_api_keys={}):
                with self.assertRaises(OSError):
                    cloud_brain.set_key("cerebras", "c")

    def test_vault_reference_values_resolve_scoped(self):
        # Phase 2G L4: after migration the map holds references; keys()
        # resolves them under the cloud scope, never sends the literal ref.
        with settings(cloud_api_keys={"groq": "secret://cloud_api_keys_groq"}):
            with mock.patch("assistant.control.secrets.resolve_setting",
                            lambda value, capability="": "g-real") as resolve:
                found = cloud_brain.keys()
        self.assertEqual("g-real", found["groq"])

    def test_removing_a_key_only_removes_that_provider(self):
        written = {}

        with mock.patch("assistant.config.update_setting",
                        lambda key, value: written.__setitem__(key, value)):
            with settings(cloud_provider="groq",
                          cloud_api_keys={"groq": "a", "gemini": "b"}):
                cloud_brain.set_key("gemini", "")
        self.assertEqual(written["cloud_api_keys"], {"groq": "a"})

    def test_an_unknown_provider_key_is_refused(self):
        with mock.patch("assistant.config.update_setting",
                        side_effect=AssertionError("written")):
            self.assertFalse(cloud_brain.set_key("someone-else", "k"))


class ProviderKeyCheckTests(unittest.TestCase):
    """The Test button and `--test <provider>`: one provider, one real request."""

    def test_an_unknown_provider_is_refused(self):
        result = cloud_brain.test_provider("someone-else")
        self.assertFalse(result["ok"])
        self.assertIn("Unknown provider", result["detail"])

    def test_a_provider_without_a_key_says_so(self):
        with settings(cloud_api_keys={"gemini": "g"}):
            result = cloud_brain.test_provider("groq")
        self.assertFalse(result["ok"])
        self.assertIn("No Groq key", result["detail"])

    def test_a_key_is_checked_against_its_own_provider(self):
        body = {"choices": [{"message": {"role": "assistant", "content": "ready"}}]}
        seen = {}

        def fake(request, timeout=None):
            seen["url"] = request.full_url
            seen["auth"] = request.get_header("Authorization")
            seen["body"] = json.loads(request.data.decode("utf-8"))
            return FakeResponse(body)

        with DataDir():
            # The switch is off: a key has to be checkable before it is used.
            with settings(cloud_brain_enabled=False, cloud_provider="groq",
                          cloud_api_keys={"groq": "gk", "gemini": "mk"}):
                with mock.patch.object(cloud_brain.urllib.request, "urlopen",
                                       side_effect=fake):
                    result = cloud_brain.test_provider("gemini")
                self.assertTrue(result["ok"])
                self.assertIn("ready", result["detail"])
                # A check is not a call: it never spends the local budget.
                self.assertEqual(cloud_brain.usage("gemini")["requests"], 0)
        self.assertIn("generativelanguage", seen["url"])
        self.assertEqual(seen["auth"], "Bearer mk")
        self.assertEqual(seen["body"]["model"], "gemini-2.5-flash")

    def test_a_custom_endpoint_sends_its_saved_key(self):
        body = {"choices": [{"message": {"role": "assistant", "content": "ready"}}]}
        seen = {}

        def fake(request, timeout=None):
            seen["url"] = request.full_url
            seen["auth"] = request.get_header("Authorization")
            return FakeResponse(body)

        with DataDir():
            with settings(cloud_provider="custom", cloud_model="my-model",
                          cloud_base_url="https://llm.example/v1",
                          cloud_api_keys={"custom": "ck"}):
                with mock.patch.object(cloud_brain.urllib.request, "urlopen",
                                       side_effect=fake):
                    result = cloud_brain.test_provider("custom")
        self.assertTrue(result["ok"])
        self.assertEqual(seen["url"], "https://llm.example/v1/chat/completions")
        self.assertEqual(seen["auth"], "Bearer ck")

    def test_a_rejected_key_names_the_reason(self):
        import urllib.error
        error = urllib.error.HTTPError("http://x", 401, "unauthorized", {}, None)

        def fake(request, timeout=None):
            raise error

        with DataDir():
            with settings(cloud_api_keys={"groq": "bad"}):
                with mock.patch.object(cloud_brain.urllib.request, "urlopen",
                                       side_effect=fake):
                    result = cloud_brain.test_provider("groq")
        self.assertFalse(result["ok"])
        self.assertIn("rejected", result["detail"])

    def test_a_refused_key_is_remembered_and_skipped(self):
        import urllib.error
        body = {"choices": [{"message": {"role": "assistant", "content": "ready"}}]}
        called = []

        def fake(request, timeout=None):
            called.append(request.full_url)
            if "groq" in request.full_url:
                raise urllib.error.HTTPError("http://x", 401, "unauthorized", {}, None)
            return FakeResponse(body)

        with DataDir():
            with settings(cloud_brain_enabled=True, cloud_provider="groq",
                          cloud_api_keys={"groq": "dead", "gemini": "g"}):
                with mock.patch.object(cloud_brain.urllib.request, "urlopen",
                                       side_effect=fake):
                    cloud_brain.test_provider("groq")
                self.assertTrue(cloud_brain.rejection("groq"))
                # The chain now goes straight to the working provider.
                called.clear()
                with mock.patch.object(cloud_brain.urllib.request, "urlopen",
                                       side_effect=fake):
                    reply = cloud_brain.complete(
                        [{"role": "user", "content": "hi"}], tools=False)
                self.assertEqual(reply["content"], "ready")
                self.assertEqual(len(called), 1)
                self.assertIn("generativelanguage", called[0])
                self.assertEqual(cloud_brain.status()["chain"][0]["state"],
                                 "rejected")
                # A stored key is a fresh start.
                with mock.patch("assistant.config.update_setting"):
                    cloud_brain.set_key("groq", "new-key-value")
                self.assertIsNone(cloud_brain.rejection("groq"))

    def test_the_last_check_is_remembered_across_restarts(self):
        body = {"choices": [{"message": {"role": "assistant", "content": "ready"}}]}
        with DataDir():
            with settings(cloud_api_keys={"groq": "gk"}):
                with mock.patch.object(
                        cloud_brain.urllib.request, "urlopen",
                        side_effect=lambda request, timeout=None: FakeResponse(body)):
                    cloud_brain.test_provider("groq")
                # Read the file again with no cached state at all.
                row = cloud_brain.last_check("groq")
        self.assertTrue(row["ok"])
        self.assertIn("ready", row["detail"])
        self.assertGreater(row["at"], 0)

    def test_a_vision_check_sends_a_picture_and_refuses_a_text_only_provider(self):
        body = {"choices": [{"message": {"role": "assistant", "content": "a square"}}]}
        seen = {}

        def fake(request, timeout=None):
            seen["body"] = json.loads(request.data.decode("utf-8"))
            return FakeResponse(body)

        with DataDir():
            with settings(cloud_api_keys={"groq": "gk", "cerebras": "ck"}):
                with mock.patch.object(cloud_brain.urllib.request, "urlopen",
                                       side_effect=fake):
                    result = cloud_brain.test_vision("groq")
                self.assertTrue(result["ok"])
                self.assertTrue(result["vision"])
                self.assertIn("image_url", str(seen["body"]["messages"]))
                refused = cloud_brain.test_vision("cerebras")
        self.assertFalse(refused["ok"])
        self.assertIn("no vision model", refused["detail"])

    def test_the_same_key_in_two_rows_is_flagged(self):
        with settings(cloud_api_keys={"groq": "shared-key", "gemini": "g"}):
            self.assertEqual(cloud_brain.duplicate_of("gemini", "shared-key"),
                             "groq")
            self.assertEqual(cloud_brain.duplicate_of("gemini", "another"), "")
            self.assertEqual(cloud_brain.duplicate_of("groq", "shared-key"), "")

    def test_a_long_key_shows_only_its_tail(self):
        with settings(cloud_api_keys={"groq": "gsk_abcdefghijklmnop",
                                      "gemini": "short"}):
            self.assertEqual(cloud_brain.key_hint("groq"), "\u2026mnop")
            self.assertEqual(cloud_brain.key_hint("gemini"), "")
            self.assertEqual(cloud_brain.key_hint("nobody"), "")

    def test_a_spent_budget_does_not_stop_a_check(self):
        body = {"choices": [{"message": {"role": "assistant", "content": "ready"}}]}
        with DataDir():
            with settings(cloud_api_keys={"groq": "gk"}, cloud_daily_limit=1):
                cloud_brain.record_request("groq")
                self.assertFalse(cloud_brain.available())
                with mock.patch.object(
                        cloud_brain.urllib.request, "urlopen",
                        side_effect=lambda request, timeout=None: FakeResponse(body)):
                    self.assertTrue(cloud_brain.test_provider("groq")["ok"])


class CloudKeyCliTests(unittest.TestCase):
    def _run(self, argv):
        import contextlib
        import io
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cloud_brain.main(argv)
        return code, out.getvalue()

    def test_set_key_stores_it_in_the_per_provider_map(self):
        written = {}
        with mock.patch("assistant.config.update_setting",
                        lambda key, value: written.__setitem__(key, value)):
            with settings(cloud_api_keys={"gemini": "g"}):
                code, out = self._run(["--set-key", "groq", "gk"])
        self.assertEqual(code, 0)
        self.assertEqual(written["cloud_api_keys"], {"gemini": "g", "groq": "gk"})
        self.assertIn("--test groq", out)
        self.assertNotIn("gk", out)

    def test_set_key_can_verify_straight_away(self):
        with mock.patch.object(cloud_brain, "set_key", return_value=True):
            with mock.patch.object(
                    cloud_brain, "test_provider",
                    return_value={"ok": True, "provider": "groq", "model": "m",
                                  "seconds": 0.4,
                                  "detail": "Groq answered: ready"}) as probe:
                code, out = self._run(["--set-key", "groq", "gk", "--verify"])
        self.assertEqual(code, 0)
        probe.assert_called_once_with("groq")
        self.assertIn("OK", out)

    def test_set_key_can_remove_one(self):
        with mock.patch.object(cloud_brain, "set_key", return_value=True) as setter:
            code, _ = self._run(["--set-key", "gemini", "--remove"])
        self.assertEqual(code, 0)
        setter.assert_called_once_with("gemini", "")

    def test_set_key_refuses_a_key_another_row_already_holds(self):
        with settings(cloud_api_keys={"groq": "same-key"}):
            code, out = self._run(["--set-key", "gemini", "same-key"])
        self.assertEqual(code, 1)
        self.assertIn("already saved", out)

    def test_an_unknown_provider_is_a_usage_error(self):
        code, out = self._run(["--set-key", "nope", "k"])
        self.assertEqual(code, 2)
        self.assertIn("unknown provider", out)

    def test_test_with_a_name_checks_only_that_provider(self):
        with mock.patch.object(
                cloud_brain, "test_provider",
                return_value={"ok": False, "provider": "gemini",
                              "detail": "No Google AI Studio key is saved yet."}) as probe:
            code, out = self._run(["--test", "gemini"])
        self.assertEqual(code, 1)
        probe.assert_called_once_with("gemini")
        self.assertIn("FAILED", out)

    def test_test_alone_walks_the_chain(self):
        with mock.patch.object(cloud_brain, "complete",
                               return_value={"content": "ready"}) as walk, \
             mock.patch.object(cloud_brain, "model_name", return_value="m"):
            code, out = self._run(["--test"])
        self.assertEqual(code, 0)
        self.assertTrue(walk.called)
        self.assertIn("ready", out)


class CloudHardeningPhase2HTests(unittest.TestCase):
    """2H-05 regressions for legacy_active, redirect safety, set_key cleanup, and _number."""

    def test_legacy_active_is_false_when_secret_ref_cannot_resolve(self):
        from cryptography.fernet import Fernet
        from assistant.control import secrets as secrets_mod
        from assistant.control.store import ControlStore

        with tempfile.TemporaryDirectory(prefix="vave-2h05-legacy-") as tmp:
            store = ControlStore(os.path.join(tmp, "control.db"))
            vault = secrets_mod.SecretStore(store, key=Fernet.generate_key())
            vault.put("featherless_api_key", "fk-secret", allowed_capabilities="shell.run")
            try:
                with mock.patch("assistant.control.secrets._shared_secret_store", return_value=vault):
                    with settings(cloud_brain_enabled=False, featherless_enabled=True,
                                  featherless_api_key="secret://missing_row"):
                        self.assertFalse(cloud_brain.legacy_active())
                        self.assertFalse(cloud_brain.enabled())
                    # Wrong capability scope on stored key must also report inactive.
                    with settings(cloud_brain_enabled=False, featherless_enabled=True,
                                  featherless_api_key="secret://featherless_api_key"):
                        self.assertFalse(cloud_brain.legacy_active())
                    # Matching capability resolves cleanly.
                    vault.put("featherless_api_key", "fk-secret", allowed_capabilities="model.cloud.*")
                    with settings(cloud_brain_enabled=False, featherless_enabled=True,
                                  featherless_api_key="secret://featherless_api_key"):
                        self.assertTrue(cloud_brain.legacy_active())
            finally:
                store.close()

    def test_redirect_handler_blocks_metadata_downgrade_and_strips_auth_cross_origin(self):
        from assistant import web_api

        handler = cloud_brain._CloudRedirectHandler()
        handler.allow_private = True
        req = cloud_brain.urllib.request.Request(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": "Bearer gsk-secret"},
        )
        # Blocks metadata IPs even with allow_private=True
        with self.assertRaises(web_api.BlockedAddress):
            handler.redirect_request(req, None, 302, "Found", {}, "http://169.254.169.254/latest")
        # Wait: HTTPS -> HTTP downgrade raises BlockedAddress before address check
        with self.assertRaises(web_api.BlockedAddress):
            handler.redirect_request(req, None, 302, "Found", {}, "http://api.groq.com/other")
        # Cross-origin HTTPS redirect strips Authorization
        with mock.patch("assistant.web_api.check_address"):
            redirected = handler.redirect_request(
                req, None, 302, "Found", {}, "https://cdn.other.example/chat"
            )
        self.assertIsNotNone(redirected)
        self.assertNotIn("Authorization", redirected.headers)

        # End-to-end _post against a real local 302 -> metadata server must refuse redirect
        import http.server
        import threading

        class RedirectToMetadata(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0") or "0")
                if length > 0:
                    self.rfile.read(length)
                self.send_response(302)
                self.send_header("Location", "http://169.254.169.254/latest/meta-data")
                self.send_header("Content-Length", "0")
                self.send_header("Connection", "close")
                self.end_headers()

            def log_message(self, *args):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), RedirectToMetadata)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            cand = {
                "provider": "custom",
                "base": f"http://127.0.0.1:{srv.server_port}",
                "key": "secret-token",
                "model": "m",
                "entry": {"label": "Custom"},
            }
            with self.assertRaises(web_api.BlockedAddress):
                cloud_brain._post(cand, {"messages": []}, timeout=2)
        finally:
            srv.shutdown()
            srv.server_close()
            t.join(timeout=2)

    def test_set_key_remove_deletes_orphaned_ciphertext_row(self):
        from cryptography.fernet import Fernet
        from assistant import config
        from assistant.control import secrets as secrets_mod
        from assistant.control.store import ControlStore
        from pathlib import Path

        with tempfile.TemporaryDirectory(prefix="vave-2h05-cleanup-") as tmp:
            tmp_path = Path(tmp)
            shared = tmp_path / "config.json"
            local = tmp_path / "config.local.json"
            shared.write_text("{}", encoding="utf-8")
            store = ControlStore(tmp_path / "control.db")
            vault = secrets_mod.SecretStore(store, key=Fernet.generate_key())
            orig_shared = secrets_mod._shared_store
            secrets_mod._shared_store = vault
            try:
                with mock.patch.object(config, "CONFIG_FILE", shared), \
                     mock.patch.object(config, "LOCAL_CONFIG_FILE", local), \
                     mock.patch("assistant.control.secrets._shared_secret_store", return_value=vault):
                    config.reset_config_cache()
                    self.addCleanup(config.reset_config_cache)
                    self.assertTrue(cloud_brain.set_key("groq", "gsk-secret-1"))
                    self.assertTrue(cloud_brain.set_key("gemini", "gm-secret-2"))
                    self.assertIn("cloud_api_keys_groq", vault.names())
                    self.assertIn("cloud_api_keys_gemini", vault.names())

                    self.assertTrue(cloud_brain.set_key("groq", ""))
                    self.assertNotIn("cloud_api_keys_groq", vault.names())
                    self.assertIn("cloud_api_keys_gemini", vault.names())
            finally:
                secrets_mod._shared_store = orig_shared
                store.close()

    def test_number_rejects_booleans_and_preserves_zero(self):
        with settings(cloud_timeout_seconds=True, llm_tool_temperature=0.0):
            self.assertEqual(60.0, cloud_brain._number("cloud_timeout_seconds", 60))
            self.assertEqual(0.0, cloud_brain._number("llm_tool_temperature", 0.1))


if __name__ == "__main__":
    unittest.main()
