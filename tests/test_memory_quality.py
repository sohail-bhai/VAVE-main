"""A6: memory retrieval keeps what matches, drops word-overlap junk, and
the question 'what do you remember' reads back instead of recording."""
import importlib.util
import unittest
from unittest import mock


class DistanceFilterTests(unittest.TestCase):
    def _query(self, documents, distances, max_distance=0.9):
        from assistant import memory
        memory._memory_enabled = True
        self.addCleanup(setattr, memory, "_memory_enabled", False)
        collection = mock.Mock()
        collection.count.return_value = 3
        collection.query.return_value = {
            "documents": [documents],
            "distances": [distances],
        }
        with mock.patch.object(memory, "memory_collection", collection), \
                mock.patch("assistant.config.get_setting",
                           side_effect=lambda k, d=None:
                               max_distance if k == "memory_max_distance" else d):
            return memory.get_relevant_memories_text("sister birthday")

    def test_close_matches_pass_the_bar(self):
        out = self._query(["Sister's birthday is March 4"], [0.3])
        self.assertIn("March 4", out)

    def test_word_overlap_junk_is_dropped(self):
        # Shares the word 'sister', nothing else in common: cosine says far.
        out = self._query(
            ["Sister ship of the Titanic was refitted in Belfast",
             "Sister's birthday is March 4"],
            [1.4, 0.25])
        self.assertIn("March 4", out)
        self.assertNotIn("Titanic", out)

    def test_all_junk_says_nothing_matched(self):
        out = self._query(["a", "b"], [1.5, 1.4])
        self.assertEqual("No relevant permanent memories found.", out)

    def test_loose_bar_admits_more(self):
        out = self._query(["Sister ship of the Titanic"], [1.2],
                          max_distance=2.0)
        self.assertIn("Titanic", out)


class RecallToolTests(unittest.TestCase):
    def setUp(self):
        from assistant import memory
        self.memory = memory
        memory._memory_enabled = True
        self.addCleanup(setattr, memory, "_memory_enabled", False)

    def test_topic_query_reports_what_matched(self):
        with mock.patch.object(self.memory, "get_relevant_memories_text",
                               return_value="- Sister's birthday is March 4"):
            out = self.memory.recall_memories("sister")
        self.assertIn("what I remember about that", out)
        self.assertIn("March 4", out)

    def test_topic_miss_says_so_and_points_at_remember(self):
        with mock.patch.object(self.memory, "get_relevant_memories_text",
                               return_value="No relevant permanent memories found."):
            out = self.memory.recall_memories("sister")
        self.assertIn("found nothing", out)
        self.assertIn("remember that", out)

    def test_empty_query_lists_the_newest(self):
        with mock.patch.object(self.memory, "list_memories",
                               return_value=[{"id": "1", "fact": "Likes blue"}]):
            out = self.memory.recall_memories("")
        self.assertIn("Likes blue", out)

    def test_disabled_memory_is_said_plainly(self):
        self.memory._memory_enabled = False
        self.assertIn("unavailable", self.memory.recall_memories("x"))


class RoutingTests(unittest.TestCase):
    def test_question_gets_recall_never_record(self):
        from assistant.tool_registry import select_tools
        names = [t["function"]["name"]
                 for t in select_tools("what do you remember about my sister")]
        self.assertEqual("recall_memories", names[0])
        self.assertNotIn("remember_fact", names)

    def test_fact_still_gets_record_never_recall(self):
        from assistant.tool_registry import select_tools
        names = [t["function"]["name"]
                 for t in select_tools("remember that my sister likes cats")]
        self.assertEqual("remember_fact", names[0])
        self.assertNotIn("recall_memories", names)

    def test_save_phrasings_without_remember_get_record(self):
        # Roadmap E4: people say "keep in mind" or "make a mental note"
        # too. Each must offer remember_fact and never recall_memories.
        from assistant.tool_registry import select_tools
        phrases = [
            "keep in mind that my sister lives in Pune",
            "make a mental note that the wifi password changed",
            "commit to memory that I am allergic to peanuts",
            "do not let me forget to call mum",
            "i want you to know that I work nights",
            "burn into your memory that my blood type is O+",
        ]
        for phrase in phrases:
            names = [t["function"]["name"] for t in select_tools(phrase)]
            self.assertIn("remember_fact", names, phrase)
            self.assertNotIn("recall_memories", names, phrase)

    def test_unrelated_request_is_not_a_save(self):
        from assistant.tool_registry import select_tools
        names = [t["function"]["name"]
                 for t in select_tools("turn on the lights")]
        self.assertNotIn("remember_fact", names)

    def test_recall_tool_is_safe_tier(self):
        # Tier registration runs at ai_brain import, which is always the
        # case in production; the test imports it explicitly.
        import assistant.ai_brain  # noqa: F401
        from assistant.guard import tier_of
        self.assertEqual("safe", tier_of("recall_memories"))

    def test_schema_exists_for_recall(self):
        from assistant.tool_registry import LLM_TOOLS
        self.assertTrue(any(
            item["function"]["name"] == "recall_memories"
            for item in LLM_TOOLS))


if __name__ == "__main__":
    unittest.main()


class _FakeMemoryCollection:
    """Just enough of a ChromaDB collection for add, get and delete."""

    def __init__(self):
        self.rows = {}

    def add(self, documents, ids, metadatas=None):
        for doc, fact_id in zip(documents, ids):
            self.rows[fact_id] = doc

    def get(self, limit=200):
        ids = list(self.rows)[:limit]
        return {"ids": ids, "documents": [self.rows[i] for i in ids]}

    def delete(self, ids):
        for fact_id in ids:
            self.rows.pop(fact_id, None)


class ForgetTests(unittest.TestCase):
    """U3: a forgotten fact is gone from what TEJAS recalls."""

    def setUp(self):
        from assistant import memory
        self.memory = memory
        self.collection = _FakeMemoryCollection()
        patches = [
            mock.patch.object(memory, "_memory_enabled", True),
            mock.patch.object(memory, "memory_collection", self.collection),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_a_forgotten_fact_no_longer_appears_in_recall(self):
        m = self.memory
        m.remember_fact("my sister's birthday is March 4", announce=False)
        m.remember_fact("I prefer tea over coffee", announce=False)
        self.assertIn("March 4", m.recall_memories(""))

        target = next(row for row in m.list_memories() if "March 4" in row["fact"])
        self.assertTrue(m.forget_memory(target["id"]))

        recalled = m.recall_memories("")
        self.assertNotIn("March 4", recalled)
        self.assertIn("tea", recalled)

    def test_forgetting_an_unknown_id_changes_nothing(self):
        self.memory.remember_fact("keep this", announce=False)
        self.assertFalse(self.memory.forget_memory(""))
        self.assertIn("keep this", self.memory.recall_memories(""))


@unittest.skipUnless(importlib.util.find_spec("tkinter") is not None,
                     "tkinter is not installed on this machine")
class ForgetButtonTests(unittest.TestCase):
    """U3: the Settings Forget button asks first, then uses the store."""

    def _page(self):
        from gui.pages.settings_page import SettingsPage
        page = SettingsPage.__new__(SettingsPage)
        patches = [
            mock.patch.object(SettingsPage, "winfo_toplevel", return_value=None),
            mock.patch.object(SettingsPage, "_render_content"),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        return page

    def test_declining_the_prompt_keeps_the_fact(self):
        from gui.store import store
        page = self._page()
        with mock.patch("tkinter.messagebox.askyesno", return_value=False), \
                mock.patch.object(store, "forget_memory") as forget:
            page._forget_memory("abc", "my sister's birthday is March 4")
        forget.assert_not_called()

    def test_confirming_the_prompt_forgets_through_the_store(self):
        from gui.store import store
        page = self._page()
        with mock.patch("tkinter.messagebox.askyesno", return_value=True) as ask, \
                mock.patch.object(store, "forget_memory") as forget:
            page._forget_memory("abc", "my sister's birthday is March 4")
        forget.assert_called_once_with("abc")
        self.assertIn("March 4", ask.call_args.args[1])
