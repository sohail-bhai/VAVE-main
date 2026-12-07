"""A how-to sentence is never a screen label to point at.

"point to how i can open netflix and watch a movie" reached the pointer and
answered "I could not find 'how i can open netflix and watch a movie' in the
active window". No control is called that; the request is a question, so the
pointer must decline and the guidance/brain route gets it.
"""
import unittest
from unittest import mock


class PointQuestionRoutingTests(unittest.TestCase):
    def test_a_how_to_request_is_left_for_guidance(self):
        from assistant import guidance

        with mock.patch.object(guidance, "get_global_event_bus") as get_bus, \
             mock.patch.object(guidance, "find_walkthrough", return_value=None):
            self.assertFalse(guidance.handle_point_request(
                "point to how i can open netflix and watch a movie"))
            self.assertFalse(guidance.handle_guide_request(
                "point to how i can open netflix and watch a movie"))

        get_bus.return_value.emit.assert_not_called()

    def test_a_real_label_still_points(self):
        from assistant import guidance
        from assistant.events import EVENT_SCREEN_POINT

        with mock.patch.object(guidance, "get_global_event_bus") as get_bus:
            self.assertTrue(guidance.handle_point_request("point to Send"))
            self.assertTrue(guidance.handle_point_request(
                "point on the screen where it says Save"))

        self.assertEqual(get_bus.return_value.emit.call_args_list, [
            mock.call(EVENT_SCREEN_POINT, target="Send"),
            mock.call(EVENT_SCREEN_POINT, target="Save"),
        ])


if __name__ == "__main__":
    unittest.main()
