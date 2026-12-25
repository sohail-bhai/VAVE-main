"""WP-3B.1 regression tests: tool registry invariants, reachability, and selection."""
from __future__ import annotations

import inspect
import unittest
from collections import Counter

from assistant import model_router, tool_groups, tool_registry
from assistant.control import capabilities, policy


class RegistryInvariantTests(unittest.TestCase):
    def test_schema_dispatch_capability_parity(self):
        schema_names = [s["function"]["name"] for s in tool_registry.LLM_TOOLS]
        dups = [k for k, v in Counter(schema_names).items() if v > 1]
        self.assertEqual(dups, [], f"Duplicate tool schemas: {dups}")

        schema_set = set(schema_names)
        dispatch_set = set(tool_registry.AVAILABLE_FUNCTIONS.keys())
        caps_set = set(capabilities.TOOL_CAPABILITIES.keys())

        self.assertEqual(schema_set - dispatch_set, set(), "Schema without dispatch")
        self.assertEqual(dispatch_set - schema_set, set(), "Dispatch without schema")
        self.assertEqual(schema_set - caps_set, set(), "Schema without capability mapping")

    def test_all_schema_tools_registered_in_static_selector(self):
        schema_set = {s["function"]["name"] for s in tool_registry.LLM_TOOLS}
        in_groups = {n for _p, names in tool_groups.TOOL_GROUPS.values() for n in names}
        in_semantic = {n for _p, names in tool_groups.SEMANTIC_TOOL_ALIASES for n in names}
        static_all = (
            in_groups
            | in_semantic
            | set(tool_groups.DEFAULT_TOOL_NAMES)
            | set(tool_groups.CORE_TOOL_NAMES)
        )
        self.assertEqual(sorted(schema_set - static_all), [])

    def test_zero_schema_to_implementation_parameter_mismatches(self):
        mismatches = []
        for schema in tool_registry.LLM_TOOLS:
            name = schema["function"]["name"]
            fn = tool_registry.AVAILABLE_FUNCTIONS[name]
            props = set((schema["function"].get("parameters") or {}).get("properties", {}).keys())
            req = set((schema["function"].get("parameters") or {}).get("required", []))
            try:
                sig = inspect.signature(fn)
            except (TypeError, ValueError):
                continue
            params = sig.parameters
            has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
            fn_params = {
                k for k, p in params.items()
                if p.kind not in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD)
            }
            fn_req = {
                k for k, p in params.items()
                if p.default is inspect.Parameter.empty
                and p.kind not in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD)
            }
            extra_schema = sorted(props - fn_params) if not has_var_kw else []
            missing_req = sorted(fn_req - props)
            bad_req = sorted(req - fn_params) if not has_var_kw else []
            if extra_schema or missing_req or bad_req:
                mismatches.append((name, extra_schema, missing_req, bad_req))
        self.assertEqual(mismatches, [])

    def test_schedule_meeting_schema_matches_calendar_sync(self):
        schema = next(
            s for s in tool_registry.LLM_TOOLS if s["function"]["name"] == "schedule_meeting"
        )
        params = schema["function"]["parameters"]
        self.assertIn("start_time_str", params["properties"])
        self.assertIn("start_time_str", params["required"])
        self.assertNotIn("time_str", params["properties"])


class SelectorGoldenTests(unittest.TestCase):
    def _picked(self, query: str) -> list[str]:
        return [t["function"]["name"] for t in tool_registry.select_tools(query)]

    def test_wp3b1_reachability_goldens(self):
        cases = [
            ("run_terminal_command", "run terminal command dir"),
            ("run_terminal_command", "open a terminal and run python --version"),
            ("start_overwatch", "start overwatch and click continue"),
            ("stop_overwatch", "stop overwatch"),
            ("disable_speech_output", "turn off speech"),
            ("disable_speech_output", "disable voice output"),
            ("enable_speech_output", "turn on speech"),
            ("disable_voice_input", "mute microphone"),
            ("enable_voice_input", "unmute microphone"),
            ("propose_new_feature", "propose a new feature"),
            ("move_mouse", "move mouse to 100 200"),
            ("open_website", "open website https://example.com"),
            ("sync_google_drive", "sync google drive"),
            ("export_to_google_drive", "export notes to google drive"),
            ("semantic_search_google_drive", "semantic search google drive for resume"),
            ("provide_morning_briefing", "give me my morning briefing"),
            ("scrape_project_ideas", "scrape project ideas"),
            ("update_setting", "update setting voice rate to 180"),
            ("write_to_screen_line", "write hello to screen line 3"),
            ("ask_openclaw", "ask openclaw to inspect repo"),
            ("schedule_meeting", "schedule a meeting tomorrow at 10am"),
        ]
        for expected_tool, prompt in cases:
            with self.subTest(tool=expected_tool, prompt=prompt):
                picked = self._picked(prompt)
                self.assertIn(expected_tool, picked)
                self.assertLessEqual(len(picked), tool_groups.MAX_TOOLS_PER_CALL)

    def test_misspelling_mixed_intent_and_exclusion_goldens(self):
        # Typo tolerance preserved.
        screen = self._picked("wht is on my screen right now?")
        self.assertIn("analyze_screen", screen)
        self.assertNotIn("open_app", screen)

        # Mixed intent keeps operational tool.
        self.assertIn("open_app", self._picked("Say hello and open Notepad"))

        # Multi-step keeps both tools.
        overwatch = self._picked("start overwatch and click continue")
        self.assertIn("start_overwatch", overwatch)
        self.assertIn("find_and_click_text", overwatch)

        # Pure chat, negation, hypothetical, and session recall stay tool-free.
        for prompt in (
            "Say hi briefly",
            "Don't open Chrome",
            "Explain how to restart Windows",
            "What happens if I delete a file?",
            "What did I ask you earlier?",
        ):
            with self.subTest(prompt=prompt):
                self.assertEqual(self._picked(prompt), [])

    def test_reachability_is_separate_from_permission(self):
        # Selecting a sensitive/high-risk tool never grants permission under restricted origin.
        import tempfile
        from pathlib import Path
        from assistant.control import store

        picked = self._picked("run terminal command dir")
        self.assertIn("run_terminal_command", picked)
        cap = capabilities.capability_for_tool("run_terminal_command")
        self.assertTrue(cap)
        with tempfile.TemporaryDirectory() as tmpdir:
            cs = store.ControlStore(Path(tmpdir) / "control.db")
            try:
                engine = policy.PolicyEngine(cs)
                decision = engine.evaluate(cap)
                self.assertTrue(decision.needs_approval or decision.denied)
            finally:
                cs.close()

    def test_end_to_end_pipeline_trace_without_side_effects(self):
        query = "run terminal command dir"
        cls = model_router.classify(query)
        self.assertEqual(cls["conversation_mode"], "operational")
        picked = tool_registry.select_tools(query)
        names = [t["function"]["name"] for t in picked]
        self.assertIn("run_terminal_command", names)
        schema = next(t for t in picked if t["function"]["name"] == "run_terminal_command")
        self.assertIn("command", schema["function"]["parameters"]["properties"])


if __name__ == "__main__":
    unittest.main()
