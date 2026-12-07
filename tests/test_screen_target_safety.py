"""Exercise pointed and taught clicks across a guarded action."""

import unittest
from unittest.mock import Mock, patch

from assistant import desktop_execution as desktop, guard, guidance, netflix_task, point_choice
from assistant import screen_target, system_tasks, vision
from gui.screen_pointing import ScreenPointer


class ScreenTargetSafetyTests(unittest.TestCase):
    def setUp(self):
        self.window = desktop.Window(101, 201, "Invoice")
        self.other = desktop.Window(102, 202, "Other app")
        self.foreground = self.window
        self.enterContext(patch.object(desktop, "foreground_handle", side_effect=lambda: self.foreground.handle))
        self.enterContext(patch.object(desktop, "window_identity",
                                      side_effect={101: self.window, 102: self.other}.get))
        self.enterContext(patch.object(desktop, "window_at", side_effect=lambda *_: self.foreground.handle))
        self.enterContext(patch.object(system_tasks, "_foreground_window_bounds", return_value=(0, 0, 800, 600)))
        self.locate = self.enterContext(patch.object(vision, "find_control_on_screen", return_value=(50, 60)))
        self.enterContext(patch.object(vision, "find_text_on_screen", return_value=None))
        self.click = self.enterContext(patch.object(system_tasks, "click_at", return_value="Clicked."))
        self.enterContext(patch.object(guard, "call", side_effect=self.approve))
        self.say = self.enterContext(patch.object(point_choice, "_speak"))
        point_choice.reset()
        self.addCleanup(point_choice.reset)

    def approve(self, action, _tool_name, **args):
        return action(**args)

    def test_dismissing_the_arrow_invalidates_the_command(self):
        pointer = ScreenPointer(Mock(), Mock(), Mock())
        pointer.arrow = Mock()
        point_choice.remember_point("Send", (50, 60))
        pointer.cancel()
        self.assertTrue(point_choice.answer_point_choice("click it"))
        self.click.assert_not_called()

    def test_point_cannot_click_another_window_even_after_approval(self):
        def approve(action, _tool_name, **args):
            self.foreground = self.other
            return action(**args)

        guard.call.side_effect = approve
        point_choice.remember_point("Send", (50, 60))
        self.assertTrue(point_choice.answer_point_choice("click it"))
        self.click.assert_not_called()
        self.assertIn("changed", self.say.call_args.args[0])

    def test_dismissing_while_approval_waits_cancels_the_click(self):
        def approve(action, _tool_name, **args):
            point_choice.clear_point()
            return action(**args)

        guard.call.side_effect = approve
        point_choice.remember_point("Send", (50, 60))
        self.assertTrue(point_choice.answer_point_choice("click it"))
        self.click.assert_not_called()

    def test_point_cannot_click_a_control_that_has_moved(self):
        point_choice.remember_point("Send", (50, 60))
        self.locate.return_value = (70, 80)
        self.assertTrue(point_choice.answer_point_choice("click it"))
        self.click.assert_not_called()

    def test_taught_click_relocates_in_its_app_and_refuses_legacy_coordinates(self):
        locator = {"label": "Send", "window_title": "Invoice", "app": "invoice.exe"}
        self.locate.return_value = (70, 80)
        with patch.object(screen_target, "locator_for", return_value=locator):
            self.assertEqual("Clicked.", guidance._default_call_tool("click_at", locator))
        self.click.assert_called_once_with(70, 80)
        self.assertIn("manual click", guidance._default_call_tool("click_at", {"x": 50, "y": 60}))
        self.assertEqual(self.click.call_count, 1)

    def test_taught_click_refuses_the_wrong_app(self):
        locator = {"label": "Send", "window_title": "Invoice", "app": "invoice.exe"}
        with patch.object(screen_target, "locator_for", return_value={**locator, "app": "other.exe"}):
            self.assertIn("Bring 'Invoice' forward", guidance._default_call_tool("click_at", locator))
        self.click.assert_not_called()


class ResumeGuardTests(unittest.TestCase):
    def test_emergency_stop_blocks_activation(self):
        saved = desktop.Window(101, 201, "Netflix")
        other = desktop.Window(102, 202, "Other")
        task = netflix_task.NetflixTask("Fixture")
        task.execution.window = saved
        with patch.object(desktop, "window_identity", side_effect={101: saved, 102: other}.get), \
             patch.object(desktop, "foreground_handle", return_value=102), \
             patch.object(guard, "_kill_switch", True), \
             patch.object(guard.audit, "append"), \
             patch.object(system_tasks, "activate_window") as activate:
            with self.assertRaises(guard.ToolDenied):
                task._restore_window()
        activate.assert_not_called()
