"""Tests for point-and-ask (`assistant/point_at.py`).

Everything here is mocked: no screen is grabbed, no OCR engine is loaded and
no model is asked. The cases that matter are the routing ones - text region,
picture region, unreadable region - and that a failed brain never turns into
silence.
"""

import unittest
from unittest import mock

from assistant import point_at


class NormaliseTests(unittest.TestCase):
    def test_two_corners_become_left_top_right_bottom(self):
        self.assertEqual(point_at._normalise((300, 250, 100, 90)),
                         (100, 90, 300, 250))

    def test_floats_are_rounded(self):
        self.assertEqual(point_at._normalise((10.4, 20.6, 30.9, 40.1)),
                         (10, 21, 31, 40))


class CaptureRegionTests(unittest.TestCase):
    @mock.patch("PIL.ImageGrab.grab", return_value="image")
    def test_grabs_the_normalised_box_on_every_screen(self, grab):
        self.assertEqual(point_at.capture_region((300, 200, 100, 100)), "image")
        grab.assert_called_once_with(bbox=(100, 100, 300, 200),
                                     all_screens=True)

    def test_box_too_small_returns_none_without_grabbing(self):
        with mock.patch("PIL.ImageGrab.grab") as grab:
            self.assertIsNone(point_at.capture_region((10, 10, 13, 13)))
        grab.assert_not_called()


class ReadRegionTextTests(unittest.TestCase):
    def test_rapid_result_is_used_when_available(self):
        with mock.patch("assistant.point_at._rapid_text",
                        return_value="Save\nCancel"):
            self.assertEqual(point_at.read_region_text(object()),
                             "Save\nCancel")

    def test_tesseract_is_the_fallback(self):
        with mock.patch("assistant.point_at._rapid_text", return_value=""):
            with mock.patch("assistant.point_at._tesseract_text",
                            return_value="Cancel") as tess:
                self.assertEqual(point_at.read_region_text(object()), "Cancel")
        tess.assert_called_once()



class DescribeImageTests(unittest.TestCase):
    def _image(self):
        from PIL import Image
        return Image.new("RGB", (20, 12), "white")

    def test_short_gibberish_is_rejected(self):
        with mock.patch("assistant.vision.analyze_screen",
                        return_value="urn."):
            self.assertEqual(point_at._describe_image(self._image(), ""), "")

    def test_model_errors_are_rejected(self):
        with mock.patch("assistant.vision.analyze_screen",
                        return_value="Error: Could not connect to local Vision Model."):
            self.assertEqual(point_at._describe_image(self._image(), ""), "")

    def test_a_real_description_is_kept(self):
        with mock.patch("assistant.vision.analyze_screen",
                        return_value="A blue dialog asks whether to save the file."):
            answer = point_at._describe_image(self._image(), "")
        self.assertIn("blue dialog", answer)

    def test_custom_question_is_used_as_the_prompt(self):
        with mock.patch("assistant.vision.analyze_screen",
                        return_value="A chart of monthly sales.") as ask:
            point_at._describe_image(self._image(), "What does this chart show?")
        self.assertIn("What does this chart show?", ask.call_args.kwargs["prompt"])


class AnswerRegionTests(unittest.TestCase):
    def test_text_region_is_answered_from_its_text(self):
        with mock.patch("assistant.point_at.capture_region", return_value="crop"):
            with mock.patch("assistant.point_at.read_region_text",
                            return_value="Disk is almost full"):
                with mock.patch("assistant.point_at._ask_about_text",
                                return_value="Free some space.") as ask:
                    result = point_at.answer_region((0, 0, 200, 80))
        self.assertEqual(result["source"], "text")
        self.assertEqual(result["answer"], "Free some space.")
        self.assertEqual(result["text"], "Disk is almost full")
        ask.assert_called_once_with("Disk is almost full",
                                    point_at.DEFAULT_QUESTION)

    def test_silent_brain_still_returns_the_read_text(self):
        with mock.patch("assistant.point_at.capture_region", return_value="crop"):
            with mock.patch("assistant.point_at.read_region_text",
                            return_value="Error 0x80070005"):
                with mock.patch("assistant.point_at._ask_about_text",
                                return_value=""):
                    result = point_at.answer_region((0, 0, 200, 80))
        self.assertEqual(result["source"], "text")
        self.assertIn("Error 0x80070005", result["answer"])
        self.assertIn("not answering", result["answer"])

    def test_picture_region_is_named_as_a_vision_answer(self):
        with mock.patch("assistant.point_at.capture_region", return_value="crop"):
            with mock.patch("assistant.point_at.read_region_text",
                            return_value=""):
                with mock.patch("assistant.point_at._describe_image",
                                return_value="A photo of a cat."):
                    result = point_at.answer_region((0, 0, 200, 80))
        self.assertEqual(result["source"], "vision")
        self.assertTrue(result["answer"].startswith("Local vision model:"))
        self.assertIn("cat", result["answer"])

    def test_unreadable_region_explains_what_to_do(self):
        with mock.patch("assistant.point_at.capture_region", return_value="crop"):
            with mock.patch("assistant.point_at.read_region_text",
                            return_value=""):
                with mock.patch("assistant.point_at._describe_image",
                                return_value=""):
                    result = point_at.answer_region((0, 0, 200, 80))
        self.assertEqual(result["source"], "vision")
        self.assertIn("No readable text", result["answer"])

    def test_box_too_small_says_so(self):
        with mock.patch("assistant.point_at.capture_region", return_value=None):
            result = point_at.answer_region((0, 0, 2, 2))
        self.assertEqual(result["source"], "none")
        self.assertIn("too small", result["answer"])

    def test_custom_question_is_forwarded(self):
        with mock.patch("assistant.point_at.capture_region", return_value="crop"):
            with mock.patch("assistant.point_at.read_region_text",
                            return_value="Total: 42"):
                with mock.patch("assistant.point_at._ask_about_text",
                                return_value="Forty two.") as ask:
                    point_at.answer_region((0, 0, 100, 100),
                                           question="What is the total?")
        ask.assert_called_once_with("Total: 42", "What is the total?")


if __name__ == "__main__":
    unittest.main()
