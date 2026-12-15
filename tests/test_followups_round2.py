"""Tests for the round-2 refinements."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from assistant import command_shortcuts, folder_knowledge, workspace_start


class ShortcutReservesWorkspacePhraseTests(unittest.TestCase):
    def test_a_shortcut_cannot_take_a_workspace_phrase(self):
        def setting(key, default=None):
            if key == "workspaces":
                return {"work": {"app": "code"}}
            if key == "routines":
                return {}
            return default

        with mock.patch("assistant.commands.get_setting", side_effect=setting):
            reserved = command_shortcuts._shortcut_trigger_reserved("start work")
        self.assertEqual("the 'work' workspace", reserved)

    def test_a_workspace_does_not_reserve_its_own_phrase(self):
        with mock.patch.object(workspace_start, "get_setting",
                               side_effect=lambda key, default=None: (
                                   {"work": {"app": "code"}}
                                   if key == "workspaces" else default)):
            with mock.patch("assistant.commands.get_setting",
                            side_effect=lambda key, default=None: (
                                {"work": {"app": "code"}}
                                if key == "workspaces" else default)):
                self.assertEqual("work",
                                 workspace_start.validate_workspace_name("work"))


class OldChunkLineFallbackTests(unittest.TestCase):
    def test_old_chunk_without_line_finds_the_source_line(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name)
        path = folder / "old.md"
        path.write_text("Heading\n\nThe launch code is blue-heron.\n", encoding="utf-8")

        class OldCollection:
            def query(self, query_texts=None, n_results=5):
                return {
                    "documents": [["Heading\n\nThe launch code is blue-heron."]],
                    "metadatas": [[{
                        "source": str(path), "folder": str(folder),
                        "file": "old.md",
                    }]],
                }

        with mock.patch.object(folder_knowledge, "get_setting",
                               side_effect=lambda key, default=None: (
                                   [str(folder)]
                                   if key == "knowledge_folders" else default)):
            result = folder_knowledge.answer_question(
                "what is the launch code", collection=OldCollection())
        self.assertTrue(result["found"])
        self.assertEqual(3, result["passages"][0]["line"])


if __name__ == "__main__":
    unittest.main()
