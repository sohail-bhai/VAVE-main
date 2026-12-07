"""Pointing helpers in vision: the short OCR cache and nearby-label hints."""
import unittest
from unittest import mock

from assistant import vision


class _FakeEngine:
    def __init__(self, lines):
        self.lines = lines
        self.calls = 0

    def __call__(self, _image):
        self.calls += 1
        return self.lines, 0.01


def _rows(*texts):
    return [[[[0, 0], [10, 0], [10, 10], [0, 10]], text, 0.9]
            for text in texts]


class OcrCacheTests(unittest.TestCase):
    def setUp(self):
        vision._drop_ocr_cache()

    def tearDown(self):
        vision._drop_ocr_cache()

    def test_the_same_region_is_not_read_twice_in_a_row(self):
        engine = _FakeEngine(_rows("Save", "Cancel"))
        with mock.patch.object(vision, "_rapid_engine", return_value=engine), \
             mock.patch.object(vision, "_grab", return_value=None), \
             mock.patch("numpy.asarray", return_value=None):
            first = vision.ocr_screen(within=(0, 0, 10, 10), cache_key=7)
            second = vision.ocr_screen(within=(0, 0, 10, 10), cache_key=7)

        self.assertEqual(first, second)
        self.assertEqual(engine.calls, 1)

    def test_a_fresh_read_skips_the_cache(self):
        engine = _FakeEngine(_rows("Save"))
        with mock.patch.object(vision, "_rapid_engine", return_value=engine), \
             mock.patch.object(vision, "_grab", return_value=None), \
             mock.patch("numpy.asarray", return_value=None):
            vision.ocr_screen(within=(0, 0, 10, 10), cache_key=7)
            vision.ocr_screen(within=(0, 0, 10, 10))

        self.assertEqual(engine.calls, 2)


class NearbyLabelTests(unittest.TestCase):
    def _lookup(self, target, labels):
        lines = [(text, [[0, 0], [10, 0], [10, 10], [0, 10]], 0.9)
                 for text in labels]
        with mock.patch.object(vision, "ocr_screen", return_value=lines):
            return vision.nearby_labels(target, limit=3)

    def test_close_names_come_back_best_first(self):
        names = self._lookup("save", ["Cancel", "Save all", "Save as"])
        self.assertTrue(names)
        self.assertIn("Save as", names)
        self.assertNotIn("Cancel", names)

    def test_a_shared_word_is_restricted_to_the_limit(self):
        names = self._lookup("save", ["Save", "Save as", "Save all", "Save copy"])
        self.assertEqual(len(names), 3)

    def test_nothing_close_means_no_suggestions(self):
        self.assertEqual(self._lookup("Download", ["Save", "Cancel"]), [])

    def test_an_empty_target_is_ignored(self):
        self.assertEqual(self._lookup("", ["Save"]), [])


if __name__ == "__main__":
    unittest.main()
