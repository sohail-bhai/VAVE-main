"""A5: one affirmative word list for every spoken confirmer."""
import unittest
from unittest import mock


class AffirmativeListTests(unittest.TestCase):
    def test_the_word_lists_are_one_list(self):
        from assistant import confirm, commands
        import inspect
        # commands.confirm_action must call the shared matcher, not carry
        # its own word list that can drift.
        source = inspect.getsource(commands.confirm_action)
        self.assertIn("is_affirmative", source)
        self.assertIn("from assistant.confirm", source)
        # The broker uses it too.
        broker_source = inspect.getsource(
            confirm.ConfirmationBroker._ask_voice)
        self.assertIn("is_affirmative", broker_source)
        self.assertNotIn('for w in', broker_source)

    def test_common_affirmatives_pass(self):
        from assistant.confirm import is_affirmative
        for answer in ("yes", "yeah do it", "confirm", "sure go ahead",
                       "proceed", "okay", "Yes please"):
            with self.subTest(answer=answer):
                self.assertTrue(is_affirmative(answer))

    def test_no_and_silence_and_off_topic_deny(self):
        from assistant.confirm import is_affirmative
        for answer in ("no", "nope", "", None, "cancel that",
                       "not yesterday", "definitely not"):
            with self.subTest(answer=answer):
                self.assertFalse(is_affirmative(answer))

    def test_substring_trap_is_closed(self):
        # 'yes' inside 'yesterday' and 'sure' inside 'ensure' are denials.
        from assistant.confirm import is_affirmative
        self.assertFalse(is_affirmative("yesterday"))
        self.assertFalse(is_affirmative("ensure it is off"))
        self.assertTrue(is_affirmative("please ensure... wait, yes do it"))


class BrokerVoiceTests(unittest.TestCase):
    def _ask(self, answer):
        from assistant import confirm
        broker = confirm.ConfirmationBroker()
        with mock.patch.object(confirm.speech, "speak"), \
                mock.patch.object(confirm.speech, "listen",
                                  return_value=answer):
            return broker._ask_voice("May I format the drive?", "t", "s")

    def test_affirmative_answer_is_true(self):
        self.assertTrue(self._ask("yes"))

    def test_silent_answer_is_false(self):
        self.assertFalse(self._ask(None))


if __name__ == "__main__":
    unittest.main()
