"""Tests for smaller tool lists and model-free command chains."""

import unittest
from unittest import mock

from assistant.command_chain import split_chain
from assistant import commands


class CommandChainTests(unittest.TestCase):
    def test_then_and_and_then_split_into_steps(self):
        self.assertEqual(["open notepad", "take a screenshot"],
                         split_chain("open notepad then take a screenshot"))
        self.assertEqual(["open notepad", "type hello"],
                         split_chain("open notepad and then type hello"))

    def test_plain_prose_with_then_and_stays_whole(self):
        text = "search google for then and now"
        self.assertEqual([text], split_chain(text))
        self.assertEqual(["what time is it"], split_chain("what time is it"))
        self.assertEqual(["if it is late then close notepad"],
                         split_chain("if it is late then close notepad"))

    def test_chain_runs_each_step_without_the_model(self):
        calls = []

        def fake_step(step, auto_confirm=False, **kwargs):
            calls.append(step)
            return True

        with mock.patch.object(commands, "execute_single_command",
                               side_effect=fake_step), \
             mock.patch("assistant.learned_routines.record", return_value=False):
            ok = commands.execute_command(
                "open notepad then type hello and then take a screenshot")
        self.assertTrue(ok)
        self.assertEqual(["open notepad", "type hello",
                          "take a screenshot"], calls)

    def test_single_command_runs_once(self):
        with mock.patch.object(commands, "execute_single_command",
                               return_value=True) as step:
            commands.execute_command("what time is it")
        step.assert_called_once()
        self.assertEqual("what time is it", step.call_args.args[0])


class ToolListSizeTests(unittest.TestCase):
    # The cap was 10 when this test landed in the cap commit, but that
    # commit did not run the older tool-selection tests it broke: the ten
    # core desktop primitives plus open_app ("open notepad and type
    # hello") already need eleven slots, and find_and_click_text beside
    # the core needs twelve. Phase 0 (2026-12-15) raised the cap to the
    # smallest value that keeps every older invariant instead of dropping
    # a primitive or the app opener; see docs/stabilization-baseline-2026-12-15.md.
    def test_tool_cap_is_between_five_and_twelve(self):
        from assistant import tool_groups
        self.assertGreaterEqual(tool_groups.MAX_TOOLS_PER_CALL, 5)
        self.assertLessEqual(tool_groups.MAX_TOOLS_PER_CALL, 12)

    def test_selected_tools_never_exceed_the_cap(self):
        from assistant.ai_brain import select_tools
        for request in ("open notepad and type hello",
                        "open netflix and open sohail profile",
                        "type hello in notepad and save it",
                        "fill in the form on this page"):
            names = [item["function"]["name"] for item in select_tools(request)]
            self.assertLessEqual(len(names), 12, (request, names))
            self.assertGreater(len(names), 0, request)


if __name__ == "__main__":
    unittest.main()
