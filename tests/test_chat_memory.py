"""Per-chat memory: recall answers, context blocks, and /forget.

The chat's memory is its own - it must not bleed into the voice session,
and a recall question must never be sent to the model or its tools.
"""

import os
import queue
import tempfile
import threading
import unittest
from unittest import mock

from assistant import call_context
from assistant import chat_memory
from assistant import telegram_sync


class MemoryTests(unittest.TestCase):

    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        os.unlink(self.path)
        patcher = mock.patch.object(chat_memory, "DATA_PATH", self.path)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        if os.path.exists(self.path):
            os.unlink(self.path)

    def test_turns_are_kept_per_chat_and_in_order(self):
        chat_memory.remember("42", "user", "open the notes")
        chat_memory.remember("42", "assistant", "opened notes.txt")
        chat_memory.remember("99", "user", "something else")
        turns = chat_memory.history("42")
        self.assertEqual(["open the notes", "opened notes.txt"],
                         [t["text"] for t in turns])
        self.assertEqual(1, len(chat_memory.history("99")))

    def test_recall_answers_from_the_log(self):
        chat_memory.remember("42", "user", "open the notes")
        answer = chat_memory.recall("42", "what did I ask earlier?")
        self.assertIn("open the notes", answer)

    def test_recall_says_when_there_is_nothing(self):
        self.assertIn("haven't talked", chat_memory.recall("42", "what did I ask?"))

    def test_only_recall_questions_are_answered_here(self):
        chat_memory.remember("42", "user", "open the notes")
        self.assertIsNone(chat_memory.recall("42", "open notepad"))
        self.assertIsNone(chat_memory.recall("42", "and then close it"))

    def test_forget_clears_one_chat_only(self):
        chat_memory.remember("42", "user", "a")
        chat_memory.remember("99", "user", "b")
        self.assertEqual(1, chat_memory.forget("42"))
        self.assertEqual([], chat_memory.history("42"))
        self.assertEqual(1, len(chat_memory.history("99")))

    def test_context_block_is_compact(self):
        chat_memory.remember("42", "user", "open the notes")
        block = chat_memory.context("42")
        self.assertIn("Earlier in this chat", block)
        self.assertIn("open the notes", block)


class WorkerCarriesChatContextTests(unittest.TestCase):
    """A queued (chat, text) command runs with the chat's memory and records
    the reply; bare strings from older callers keep working."""

    def setUp(self):
        telegram_sync._command_queue = queue.Queue()
        fd, self.path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        os.unlink(self.path)
        patcher = mock.patch.object(chat_memory, "DATA_PATH", self.path)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        telegram_sync._command_queue = queue.Queue()
        if os.path.exists(self.path):
            os.unlink(self.path)

    def test_reply_is_remembered_and_context_is_set(self):
        seen = {}

        def fake_execute(command, auto_confirm=False):
            seen["context"] = call_context.get_chat_context()
            return "opened notes.txt"

        chat_memory.remember("42", "user", "open the notes")
        telegram_sync._enqueue_command("open them again", "42")

        with mock.patch.object(telegram_sync, "execute_command", fake_execute), \
                mock.patch.object(telegram_sync, "_telegram_active", True), \
                mock.patch.object(telegram_sync, "speak", lambda *a: None):
            thread = threading.Thread(target=telegram_sync._command_worker,
                                      daemon=True)
            thread.start()
            telegram_sync._command_queue.join()
            telegram_sync._telegram_active = False
            thread.join(timeout=3)

        self.assertIn("open the notes", seen["context"])
        self.assertIn("opened notes.txt",
                      [t["text"] for t in chat_memory.history("42")])

    def test_bare_string_commands_still_run(self):
        ran = []

        telegram_sync._enqueue_command("plain old command")

        with mock.patch.object(telegram_sync, "execute_command",
                               lambda c, auto_confirm=False: ran.append(c)), \
                mock.patch.object(telegram_sync, "_telegram_active", True), \
                mock.patch.object(telegram_sync, "speak", lambda *a: None):
            thread = threading.Thread(target=telegram_sync._command_worker,
                                      daemon=True)
            thread.start()
            telegram_sync._command_queue.join()
            telegram_sync._telegram_active = False
            thread.join(timeout=3)

        self.assertEqual(["plain old command"], ran)


if __name__ == "__main__":
    unittest.main()
