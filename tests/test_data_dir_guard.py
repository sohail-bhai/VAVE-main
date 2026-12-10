"""Tests verifying that test suites do not leak writes into real production data."""

import os
import re
import unittest
from pathlib import Path

from assistant import memory
from assistant.control.store import get_default_db_path, DEFAULT_DB_PATH
from assistant.workspace.drive_indexer import DriveSemanticIndexer, _get_drive_collection
from tests.support import VaveTestCase


ASSISTANT_DIR = Path(__file__).resolve().parent.parent / "assistant"

# "os.path.join(os.path.dirname(__file__), '..', 'data', ...)" - a path that
# ignores VAVE_DATA_DIR and `vave_data_dir` because it is fixed at import time.
_FIXED_DATA_PATH = re.compile(
    r"os\.path\.join\(\s*os\.path\.dirname\(__file__\)[^)]*['\"]\.\.['\"]\s*,"
    r"\s*['\"]data['\"]",
    re.DOTALL,
)


def modules_with_fixed_data_paths(folder=None):
    """Modules that build a data path from __file__ and never consult it.

    The legacy constants stay for the pinned-attribute tests, so the pattern
    itself is not the fault: the fault is having no resolver beside it that
    asks ``assistant.paths`` where the data folder is. That is how the chat
    log and the reminder store wrote the user's real folder during a run.
    """
    folder = Path(folder) if folder else ASSISTANT_DIR
    offenders = []
    for path in sorted(folder.rglob("*.py")):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if not _FIXED_DATA_PATH.search(text):
            continue
        if "paths.data_dir()" in text:
            continue
        # POSIX form, so a Windows run and a Linux run name the same module.
        offenders.append(
            str(path.relative_to(folder.parent)).replace(os.sep, "/"))
    return offenders


class FixedDataPathGuardTests(unittest.TestCase):
    """A module that writes under data/ must ask paths where data/ is."""

    def test_every_data_path_resolves_through_paths(self):
        self.assertEqual([], modules_with_fixed_data_paths())

    def test_the_guard_sees_a_module_that_ignores_the_profile(self):
        import tempfile

        folder = Path(tempfile.mkdtemp(prefix="vave-data-guard-"))
        self.addCleanup(__import__("shutil").rmtree, folder, True)
        (folder / "assistant").mkdir()
        (folder / "assistant" / "fixed.py").write_text(
            "import os\n"
            "PATH = os.path.join(os.path.dirname(__file__), '..', 'data',\n"
            "                    'thing.json')\n",
            encoding="utf-8")
        (folder / "assistant" / "follows.py").write_text(
            "import os\n"
            "PATH = os.path.join(os.path.dirname(__file__), '..', 'data',\n"
            "                    'thing.json')\n"
            "def _path():\n"
            "    from assistant import paths\n"
            "    return paths.data_dir() / 'thing.json'\n",
            encoding="utf-8")

        found = modules_with_fixed_data_paths(folder / "assistant")

        self.assertEqual(["assistant/fixed.py"], found)


class DataDirGuardTests(VaveTestCase):
    """Guard tests verifying the test isolation boundary."""

    def test_vave_data_dir_redirects_memory_and_chroma(self):
        self.assertTrue(os.environ.get("VAVE_DATA_DIR"))
        self.assertEqual(str(memory.DATA_DIR), self.temp_dir)

        # Vector memory add writes to temp directory
        success = memory.remember_fact("test isolation fact")
        self.assertTrue(success)

        # Verify chroma_db was created in temp_dir
        temp_chroma = Path(self.temp_dir) / "chroma_db"
        self.assertTrue(temp_chroma.exists())

    def test_default_db_path_redirects_to_temp_dir(self):
        default_path = get_default_db_path()
        self.assertEqual(default_path, Path(self.temp_dir) / "control.db")
        self.assertNotEqual(default_path, DEFAULT_DB_PATH)

    def test_drive_indexer_uses_isolated_temp_chroma(self):
        indexer = DriveSemanticIndexer()
        # Ensure store is inside temp dir
        self.assertEqual(indexer.store.db_path, Path(self.temp_dir) / "control.db")

        collection = _get_drive_collection()
        self.assertIsNotNone(collection)

        indexer.close()
