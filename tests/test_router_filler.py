"""Voice hears the conversation around a request; the router hears the request.

Typed "what time is it" answered instantly while the same question said as
"hey, wait, what time is it?" sat through an 84-second model turn: the filler
kept it from the start-anchored phrase patterns, and the complexity
classifier read the commas as three steps and escalated to the big model.
Both halves are pinned here.
"""
import unittest
from unittest import mock


class RouterFillerTests(unittest.TestCase):
    """The phrase patterns reach the request under the conversation."""

    def test_the_time_question_strips_to_the_pattern(self):
        from assistant import commands

        with mock.patch.object(commands, "tell_time") as tell, \
             mock.patch.object(commands, "ask_ai") as brain:
            commands.execute_command("hey, wait, what time is it?")
        tell.assert_called_once()
        brain.assert_not_called()

    def test_without_commas_too(self):
        # Transcripts do not always come punctuated.
        from assistant import commands

        with mock.patch.object(commands, "tell_time") as tell, \
             mock.patch.object(commands, "ask_ai") as brain:
            commands.execute_command("hey wait what time is it")
        tell.assert_called_once()
        brain.assert_not_called()

    def test_a_real_request_that_starts_with_a_filler_word_keeps_it(self):
        # "wait 5 minutes" is a request, not conversation. What the pattern
        # chain cannot match still reaches the model exactly as said.
        from assistant import commands

        with mock.patch.object(commands, "ask_ai") as brain:
            commands.execute_command("wait 5 minutes and tell me")
        self.assertIn("wait 5 minutes", str(brain.call_args))

    def test_a_filler_on_its_own_is_still_a_sentence(self):
        from assistant import commands

        with mock.patch.object(commands, "ask_ai") as brain:
            commands.execute_command("thanks")
        self.assertIn("thanks", str(brain.call_args))

    def test_a_plain_request_is_untouched(self):
        from assistant import commands

        with mock.patch.object(commands, "tell_time") as tell:
            commands.execute_command("what time is it")
        tell.assert_called_once()


class StepEstimateTests(unittest.TestCase):
    """The classifier counts work, not conversation."""

    def test_conversation_around_a_request_is_not_steps(self):
        # This used to read as "3 steps" and route to the standard model.
        from assistant import model_router

        decision = model_router.classify("hey, wait, what time is it?")
        self.assertEqual("simple", decision["level"])
        self.assertFalse(any("steps" in reason for reason in
                             decision["reasons"]), decision["reasons"])

    def test_a_real_chain_still_counts(self):
        from assistant import model_router

        self.assertEqual(3, model_router._step_estimate(
            "open notepad, type the list and save it"))

    def test_two_actions_still_count(self):
        from assistant import model_router

        self.assertEqual(2, model_router._step_estimate(
            "open netflix and pick a profile"))

    def test_the_filler_does_not_count_as_an_action(self):
        from assistant import model_router

        self.assertEqual(1, model_router._step_estimate(
            "hey, wait, what time is it?"))