"""The screen remote: /screen sends a shot, /tap clicks what it showed.

A tap is only mapped against the screenshot actually sent to that chat, the
tap is clamped to the screen, and every click is audited.
"""

import unittest
from unittest import mock

from assistant import telegram_sync


class ScaleTapTests(unittest.TestCase):

    def test_same_size_image_maps_directly(self):
        self.assertEqual((100, 50),
                         telegram_sync._scale_tap(100, 50, 1920, 1080, 1920, 1080))

    def test_half_size_image_doubles_the_tap(self):
        self.assertEqual((200, 100),
                         telegram_sync._scale_tap(100, 50, 960, 540, 1920, 1080))

    def test_taps_are_clamped_to_the_screen(self):
        self.assertEqual((1919, 1079),
                         telegram_sync._scale_tap(9999, 9999, 1920, 1080, 1920, 1080))
        self.assertEqual((0, 0),
                         telegram_sync._scale_tap(-50, -50, 1920, 1080, 1920, 1080))

    def test_missing_sizes_refuse_rather_than_guess(self):
        self.assertIsNone(telegram_sync._scale_tap(1, 1, 0, 0, 1920, 1080))
        self.assertIsNone(telegram_sync._scale_tap(1, 1, 1920, 1080, 0, 0))


class RemoteTapTests(unittest.TestCase):

    def setUp(self):
        telegram_sync._last_screenshots.clear()
        self.addCleanup(telegram_sync._last_screenshots.clear)
        self.clicks = []
        fake = mock.MagicMock()
        fake.size.return_value = (1920, 1080)
        fake.click.side_effect = lambda x, y: self.clicks.append((x, y))
        patcher = mock.patch("assistant.system_tasks._get_pyautogui",
                             return_value=fake)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_tap_without_a_screenshot_clicks_nothing(self):
        reply = telegram_sync._remote_tap("42", 10, 10)
        self.assertIn("/screen", reply)
        self.assertEqual([], self.clicks)

    def test_a_tap_clicks_the_scaled_point_and_is_audited(self):
        telegram_sync._last_screenshots["42"] = {"path": "x.png",
                                                 "w": 960, "h": 540}
        with mock.patch("assistant.audit.append") as audit:
            reply = telegram_sync._remote_tap("42", 100, 50)
        self.assertEqual([(200, 100)], self.clicks)
        self.assertIn("Tapped", reply)
        audit.assert_called_once()

    def test_one_chats_screenshot_does_not_authorise_anothers_tap(self):
        telegram_sync._last_screenshots["42"] = {"path": "x.png",
                                                 "w": 960, "h": 540}
        reply = telegram_sync._remote_tap("99", 100, 50)
        self.assertIn("/screen", reply)
        self.assertEqual([], self.clicks)


class RemoteScrollTests(unittest.TestCase):

    def test_scroll_direction_is_sent_the_right_way_round(self):
        fake = mock.MagicMock()
        with mock.patch("assistant.system_tasks._get_pyautogui",
                        return_value=fake), \
                mock.patch("assistant.audit.append"):
            self.assertIn("down", telegram_sync._remote_scroll("down"))
            fake.scroll.assert_called_with(-5)
            self.assertIn("up", telegram_sync._remote_scroll("up"))
            fake.scroll.assert_called_with(5)


class RemoteReadScreenTests(unittest.TestCase):

    def test_screen_text_is_truncated_for_a_chat_message(self):
        with mock.patch("assistant.tasks_windows.read_screen",
                        return_value="x" * 5000):
            reply = telegram_sync._remote_read_screen()
        self.assertLessEqual(len(reply), 3000)

    def test_an_unreadable_screen_says_so(self):
        with mock.patch("assistant.tasks_windows.read_screen",
                        return_value="   "):
            self.assertIn("No readable text", telegram_sync._remote_read_screen())


if __name__ == "__main__":
    unittest.main()
