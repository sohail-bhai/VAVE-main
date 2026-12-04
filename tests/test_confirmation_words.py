"""A5: one affirmative word list for every spoken confirmer."""
import os
import shutil
import tempfile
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


class StoredApprovalToastTests(unittest.TestCase):
    """A question nobody could answer is announced with buttons that answer."""

    def setUp(self):
        from assistant import confirm

        self.dir = tempfile.mkdtemp(prefix="vave-approvals-")
        self.real = os.environ.get("VAVE_DATA_DIR")
        os.environ["VAVE_DATA_DIR"] = self.dir
        self.addCleanup(self._restore)
        confirm.set_interactive(False)
        self.addCleanup(confirm.set_interactive, True)

    def _restore(self):
        shutil.rmtree(self.dir, ignore_errors=True)
        if self.real is None:
            os.environ.pop("VAVE_DATA_DIR", None)
        else:
            os.environ["VAVE_DATA_DIR"] = self.real

    def _ask(self, tier="destructive", actions_answer=True, focus=False):
        from assistant import confirm

        # The harness is quiet by default (VAVE_TEST_QUIET); these
        # tests are exactly about the announcement, so they turn it back on.
        with mock.patch.dict(os.environ, {"VAVE_TEST_QUIET": ""}), \
                mock.patch("assistant.system_tasks.notify_actions",
                        return_value=actions_answer) as notify, \
                mock.patch("assistant.system_tasks.notify_user") as plain, \
                mock.patch("assistant.focus_mode.is_focus_active",
                           return_value=focus), \
                mock.patch("assistant.uri_actions.ensure_registered",
                           return_value=True):
            answered = confirm.ask("Shut the computer down?", "voice",
                                   tool="shutdown", tier=tier)
        return answered, notify, plain

    def test_a_stored_question_is_announced_with_approve_and_deny(self):
        from assistant import approvals

        answered, notify, plain = self._ask()

        self.assertFalse(answered)
        self.assertTrue(notify.called)
        self.assertFalse(plain.called)
        self.assertEqual(["Approve", "Deny"],
                         [action[0] for action in notify.call_args[0][2]])
        for _label, uri in notify.call_args[0][2]:
            self.assertTrue(uri.startswith("vave://approval/"), uri)
        self.assertEqual(1, len(approvals.entries()))

    def test_focus_mode_silences_the_notice_but_not_the_question(self):
        from assistant import approvals

        _answered, notify, _plain = self._ask(tier="safe", focus=True)

        self.assertFalse(notify.called)
        self.assertEqual(1, len(approvals.entries()))

    def test_a_security_alert_breaks_through_focus_mode(self):
        _answered, notify, _plain = self._ask(tier="destructive", focus=True)

        self.assertTrue(notify.called)

    def test_without_an_action_toast_the_notice_says_how_to_answer(self):
        _answered, _notify, plain = self._ask(actions_answer=False)

        self.assertTrue(plain.called)
        message = plain.call_args[0][1]
        self.assertIn("--approve", message)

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
