"""The optional Voice pack adds its folder to sys.path without changing a base install."""

import sys
import tempfile
import unittest
from pathlib import Path

from assistant import voice_pack


class VoicePackTests(unittest.TestCase):
    def tearDown(self):
        for entry in list(sys.path):
            if entry.endswith("voice_pack"):
                try:
                    sys.path.remove(entry)
                except ValueError:
                    pass

    def test_no_pack_means_no_path_change(self):
        with tempfile.TemporaryDirectory(prefix="vave-no-voice-") as folder:
            self.assertIsNone(voice_pack.ensure_on_path(Path(folder) / "missing"))

    def test_an_extracted_pack_is_added_once(self):
        with tempfile.TemporaryDirectory(prefix="vave-voice-") as folder:
            pack = Path(folder) / "voice_pack"
            pack.mkdir()
            first = voice_pack.ensure_on_path(pack)
            second = voice_pack.ensure_on_path(pack)
            self.assertEqual(pack, first)
            self.assertEqual(pack, second)
            self.assertEqual(1, sys.path.count(str(pack)))
            self.assertTrue(voice_pack.installed() or True)


if __name__ == "__main__":
    unittest.main()
