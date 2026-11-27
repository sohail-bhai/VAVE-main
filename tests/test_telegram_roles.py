"""Chat roles: the owner runs the machine, family may look, guest may talk.

Every chat line passes one gate before anything happens; these tests pin
the gate itself - what each role may reach, and that an unknown chat gets
nothing at all.
"""

import unittest
from unittest import mock

from assistant import telegram_sync


def _settings(**overrides):
    base = {"telegram_chat_id": "1000", "telegram_peers": [
        {"chat_id": "2000", "role": "family"},
        {"chat_id": "3000", "role": "guest"},
    ]}
    base.update(overrides)
    return lambda key, default=None: base.get(key, default)


class RoleLookupTests(unittest.TestCase):

    def test_the_paired_chat_is_the_owner(self):
        with mock.patch.object(telegram_sync, "get_setting", _settings()):
            self.assertEqual("owner", telegram_sync._role_for("1000"))

    def test_peers_get_their_listed_role(self):
        with mock.patch.object(telegram_sync, "get_setting", _settings()):
            self.assertEqual("family", telegram_sync._role_for("2000"))
            self.assertEqual("guest", telegram_sync._role_for("3000"))

    def test_an_unknown_chat_has_no_role(self):
        with mock.patch.object(telegram_sync, "get_setting", _settings()):
            self.assertIsNone(telegram_sync._role_for("9999"))
            self.assertIsNone(telegram_sync._role_for(""))
            self.assertIsNone(telegram_sync._role_for(None))

    def test_an_unknown_role_falls_back_to_guest_not_owner(self):
        with mock.patch.object(telegram_sync, "get_setting",
                               _settings(telegram_peers=[
                                   {"chat_id": "2000", "role": "admin"}])):
            self.assertEqual("guest", telegram_sync._role_for("2000"))


class ActionClassificationTests(unittest.TestCase):

    def test_risky_commands_are_named(self):
        for text, action in [
                ("/kill", "kill"),
                ("/approve abc", "approvals"),
                ("/no abc", "approvals"),
                ("/policy all", "settings"),
                ("/quiet 08:00-17:00", "settings"),
                ("/allow 55 family", "peers"),
                ("/tap 10 20", "screen.act"),
                ("/scroll down", "screen.act"),
                ("/screen", "screen.view"),
                ("send screenshot", "screen.view"),
                ("/file notes/a.txt", "files"),
                ("/remind in 5 minutes tea", "remind"),
                ("remind me at 18:30 tea", "remind"),
                ("/digest", "digest"),
                ("/forget", "forget"),
                ("/whoami", "whoami"),
                ("what is the capital of france", "question")]:
            self.assertEqual(action, telegram_sync._command_action(text), text)


class RoleGateTests(unittest.TestCase):

    def test_the_owner_may_do_everything(self):
        for action in ("kill", "approvals", "settings", "peers", "screen.act",
                       "command", "question"):
            self.assertTrue(telegram_sync._role_allows("owner", action))

    def test_family_may_look_but_not_act_or_approve(self):
        self.assertTrue(telegram_sync._role_allows("family", "screen.view"))
        self.assertTrue(telegram_sync._role_allows("family", "files"))
        self.assertTrue(telegram_sync._role_allows("family", "question"))
        self.assertFalse(telegram_sync._role_allows("family", "screen.act"))
        self.assertFalse(telegram_sync._role_allows("family", "kill"))
        self.assertFalse(telegram_sync._role_allows("family", "approvals"))
        self.assertFalse(telegram_sync._role_allows("family", "command"))
        self.assertFalse(telegram_sync._role_allows("family", "settings"))

    def test_guest_may_only_talk(self):
        self.assertTrue(telegram_sync._role_allows("guest", "question"))
        self.assertTrue(telegram_sync._role_allows("guest", "forget"))
        self.assertFalse(telegram_sync._role_allows("guest", "files"))
        self.assertFalse(telegram_sync._role_allows("guest", "screen.view"))
        self.assertFalse(telegram_sync._role_allows("guest", "remind"))

    def test_no_role_allows_nothing(self):
        self.assertFalse(telegram_sync._role_allows(None, "question"))
        self.assertFalse(telegram_sync._role_allows("", "question"))


class GuestAnswerTests(unittest.TestCase):

    def test_a_guest_answer_runs_no_tools(self):
        with mock.patch("assistant.ai_brain.query_local_llm_chat",
                        return_value={"content": "42"}) as brain:
            reply = telegram_sync._question_answer("what is 6 times 7")
        self.assertEqual("42", reply)
        brain.assert_called_once()
        # Words only: a plain user message, no tool schema in sight.
        args, kwargs = brain.call_args
        self.assertEqual([{"role": "user", "content": "what is 6 times 7"}],
                         args[0])
        self.assertNotIn("tools", kwargs)

    def test_a_dead_brain_answers_honestly(self):
        with mock.patch("assistant.ai_brain.query_local_llm_chat",
                        side_effect=RuntimeError("no ollama")):
            self.assertIn("could not reach",
                          telegram_sync._question_answer("hello"))


if __name__ == "__main__":
    unittest.main()
