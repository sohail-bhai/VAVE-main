"""Tests for opt-in folder knowledge (`assistant/folder_knowledge.py`).

A fake collection stands in for ChromaDB, so these tests exercise the walk,
the caps and the chunk ids without loading an embedding model.
"""

import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from assistant import folder_knowledge


class FakeCollection:
    def __init__(self):
        self.calls = []
        self.rows = {}
        self.deleted = []

    def upsert(self, documents=None, ids=None, metadatas=None):
        self.calls.append({"documents": documents, "ids": ids,
                           "metadatas": metadatas})
        for chunk_id, metadata in zip(ids or [], metadatas or []):
            self.rows[chunk_id] = metadata

    def get(self, where=None):
        where = where or {}
        return {"ids": [chunk_id for chunk_id, metadata in self.rows.items()
                        if all(metadata.get(key) == value
                               for key, value in where.items())]}

    def delete(self, ids=None):
        for chunk_id in ids or []:
            self.rows.pop(chunk_id, None)
            self.deleted.append(chunk_id)


class FolderKnowledgeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)
        folder_knowledge._indexing.clear()
        self.addCleanup(folder_knowledge._indexing.clear)

    def _write(self, name, text="hello"):
        path = self.folder / name
        path.write_text(text, encoding="utf-8")
        return path

    def test_chunks_are_bounded_and_overlap(self):
        chunks = folder_knowledge._chunks("x" * 2000)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(chunk) <= folder_knowledge.CHUNK_SIZE
                            for chunk in chunks))

    def test_text_files_are_indexed_and_ids_are_stable(self):
        self._write("notes.txt", "buy milk")
        collection = FakeCollection()
        report = folder_knowledge.index_folder(self.folder,
                                               collection=collection)
        self.assertEqual(report["files"], 1)
        self.assertEqual(report["chunks"], 1)
        first_ids = collection.calls[0]["ids"]
        folder_knowledge.index_folder(self.folder, collection=collection)
        self.assertEqual(collection.calls[1]["ids"], first_ids)

    def test_binary_and_dependency_files_are_skipped(self):
        self._write("movie.mp4", "not really a video")
        nested = self.folder / "node_modules"
        nested.mkdir()
        (nested / "index.js").write_text("console.log(1)", encoding="utf-8")
        collection = FakeCollection()
        report = folder_knowledge.index_folder(self.folder,
                                               collection=collection)
        self.assertEqual(report["files"], 0)
        self.assertEqual(collection.calls, [])

    def test_deleted_file_chunks_are_pruned_on_reindex(self):
        first = self._write("first.txt", "kept")
        second = self._write("second.txt", "removed later")
        collection = FakeCollection()
        folder_knowledge.index_folder(self.folder, collection=collection)
        self.assertEqual(len(collection.rows), 2)

        second.unlink()
        report = folder_knowledge.index_folder(self.folder,
                                               collection=collection)

        self.assertEqual(report["pruned"], 1)
        self.assertEqual(len(collection.rows), 1)
        self.assertTrue(any(str(first) == meta["source"]
                            for meta in collection.rows.values()))
        self.assertFalse(any("second.txt" in chunk_id
                             for chunk_id in collection.rows))

    def test_renamed_file_replaces_its_old_chunks(self):
        path = self._write("draft.txt", "same words")
        collection = FakeCollection()
        folder_knowledge.index_folder(self.folder, collection=collection)
        old_ids = set(collection.rows)

        path.rename(self.folder / "final.txt")
        report = folder_knowledge.index_folder(self.folder,
                                               collection=collection)

        self.assertEqual(report["pruned"], 1)
        self.assertFalse(old_ids & set(collection.rows))
        self.assertTrue(any("final.txt" in chunk_id for chunk_id in collection.rows))

    def test_truncated_walk_does_not_prune_unvisited_files(self):
        self._write("a.txt", "one")
        self._write("b.txt", "two")
        collection = FakeCollection()
        folder_knowledge.index_folder(self.folder, collection=collection)
        self.assertEqual(len(collection.rows), 2)

        report = folder_knowledge.index_folder(self.folder, max_files=1,
                                               collection=collection)

        self.assertTrue(report["truncated"])
        self.assertEqual(report["pruned"], 0)
        self.assertEqual(len(collection.rows), 2)

    def test_collection_without_delete_is_left_alone(self):
        self._write("a.txt", "one")

        class NoDelete:
            def upsert(self, **_kwargs):
                pass

        report = folder_knowledge.index_folder(self.folder,
                                               collection=NoDelete())
        self.assertEqual(report["files"], 1)
        self.assertEqual(report["pruned"], 0)

    def test_file_cap_stops_the_walk(self):
        for index in range(5):
            self._write(f"note{index}.txt", f"text {index}")
        collection = FakeCollection()
        report = folder_knowledge.index_folder(self.folder, max_files=2,
                                               collection=collection)
        self.assertEqual(report["files"], 2)
        self.assertTrue(report["truncated"])

    def test_oversized_file_is_skipped(self):
        self._write("big.txt", "x" * 500)
        collection = FakeCollection()
        report = folder_knowledge.index_folder(self.folder,
                                               max_file_bytes=100,
                                               collection=collection)
        self.assertEqual(report["files"], 0)
        self.assertEqual(report["skipped"], 1)

    def test_symlink_out_of_the_folder_is_skipped(self):
        outside = Path(self.temp.name + "_outside.txt")
        outside.write_text("secret", encoding="utf-8")
        self.addCleanup(lambda: outside.unlink(missing_ok=True))
        link = self.folder / "link.txt"
        try:
            os.symlink(outside, link)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks need developer mode on this machine")

        collection = FakeCollection()
        report = folder_knowledge.index_folder(self.folder,
                                               collection=collection)
        self.assertEqual(report["files"], 0)
        self.assertEqual(report["skipped"], 1)
        self.assertEqual(collection.calls, [])

    def test_one_failed_file_does_not_hide_the_folder_result(self):
        self._write("good.txt", "fine")
        self._write("bad.txt", "bad")

        class PickyCollection(FakeCollection):
            def upsert(self, documents=None, ids=None, metadatas=None):
                if documents == ["bad"]:
                    raise RuntimeError("store said no")
                super().upsert(documents=documents, ids=ids,
                               metadatas=metadatas)

        report = folder_knowledge.index_folder(
            self.folder, collection=PickyCollection())
        self.assertEqual(report["files"], 1)
        self.assertEqual(report["failed"], ["bad.txt"])
        self.assertEqual(report["errors"], [])
        summary = folder_knowledge._summarise([report])
        self.assertIn("1 files", summary)
        self.assertIn("1 failed to store", summary)

    def test_missing_folder_reports_instead_of_raising(self):
        report = folder_knowledge.index_folder(self.folder / "nope",
                                               collection=FakeCollection())
        self.assertEqual(report["files"], 0)
        self.assertIn("Not a folder", report["errors"])

    def test_no_memory_reports_instead_of_raising(self):
        with mock.patch.object(folder_knowledge, "_document_collection",
                               return_value=None):
            report = folder_knowledge.index_folder(self.folder)
        self.assertIn("Semantic memory", report["errors"][0])

    def test_configured_folders_expand_and_deduplicate(self):
        with mock.patch.object(folder_knowledge, "get_setting",
                               return_value=["~/Documents", "~/Documents"]):
            folders = folder_knowledge.configured_folders()
        self.assertEqual(len(folders), 1)

    def test_disabled_or_unrelated_commands_fall_through(self):
        self.assertFalse(folder_knowledge.handle_knowledge_request("play music"))

    def test_index_command_speaks_a_summary(self):
        with mock.patch.object(folder_knowledge, "configured_folders",
                               return_value=[]):
            with mock.patch("assistant.speech.speak") as speak:
                self.assertTrue(folder_knowledge.handle_knowledge_request(
                    "index my folders"))
        self.assertTrue(speak.called)
        self.assertIn("No folders", speak.call_args_list[-1].args[0])

    def test_index_command_returns_before_the_work_finishes(self):
        started = threading.Event()
        release = threading.Event()
        done = threading.Event()

        def slow_index():
            started.set()
            release.wait(2)
            done.set()
            return []

        with mock.patch.object(folder_knowledge, "configured_folders",
                               return_value=[self.folder]):
            with mock.patch.object(folder_knowledge,
                                   "index_configured_folders",
                                   side_effect=slow_index):
                with mock.patch("assistant.speech.speak"):
                    self.assertTrue(folder_knowledge.handle_knowledge_request(
                        "index my folders"))
                    self.assertTrue(started.wait(1))
                    self.assertFalse(done.is_set(),
                                     "command thread waited for indexing")
                    release.set()
                    self.assertTrue(done.wait(1))
        for _ in range(50):
            if not folder_knowledge._indexing.is_set():
                break
            threading.Event().wait(0.02)
        self.assertFalse(folder_knowledge._indexing.is_set())

    def test_second_index_request_is_refused_while_one_runs(self):
        folder_knowledge._indexing.set()
        with mock.patch.object(folder_knowledge, "configured_folders",
                               return_value=[self.folder]):
            with mock.patch("assistant.speech.speak") as speak:
                self.assertTrue(folder_knowledge.handle_knowledge_request(
                    "index my folders"))
        self.assertIn("already running", speak.call_args_list[-1].args[0])


if __name__ == "__main__":
    unittest.main()
