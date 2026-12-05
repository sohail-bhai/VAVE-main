"""Exercise the Windows execution boundary with a changing desktop fixture."""
from contextlib import ExitStack
import unittest
from unittest.mock import Mock, patch

from assistant import ai_brain, desktop_execution as desktop, guard, system_tasks


def listing(*labels):
    return "\n".join(
        f"- '{label}' (Button): click_element(name='{label}') or click_at(x=100, y={100 + 40 * i})"
        for i, label in enumerate(labels)
    )


class DesktopFixture:
    """Fake the OS and services, leaving the execution and guard dispatch in path."""

    def __init__(self):
        self.focus = 101
        self.windows = {
            101: desktop.Window(101, 8001, "Audit Target"),
            102: desktop.Window(102, 8002, "Unrelated Fixture"),
        }
        self.actions = []
        self.labels = ("Continue", "Page One")

    def __enter__(self):
        self.stack = ExitStack()
        self.stack.enter_context(patch.object(desktop, "supported", return_value=True))
        self.stack.enter_context(patch.object(desktop, "foreground_handle", side_effect=lambda: self.focus))
        self.stack.enter_context(patch.object(desktop, "window_identity", side_effect=self.windows.get))
        self.stack.enter_context(patch.object(guard, "call", side_effect=self.call))
        self.stack.enter_context(patch.object(system_tasks, "get_clickable_elements", side_effect=self.scan))
        return self

    def __exit__(self, *args):
        self.stack.close()

    def call(self, function, _tool_name=None, **arguments):
        return function(**arguments)

    def scan(self, **kwargs):
        return listing(*self.labels)

    def launch(self, app_name):
        self.focus = 101
        desktop.record_activation(self.focus)
        return f"Opened {app_name}."

    def click(self, name, **kwargs):
        self.actions.append(name)
        self.labels = (("Continue", "Page Two") if len(self.actions) == 1 else ("Finished",))
        return f"Clicked '{name}'."


def tool(tool_name, **arguments):
    return {"role": "assistant", "content": "",
            "tool_calls": [{"function": {"name": tool_name, "arguments": arguments}}]}


class DesktopExecutionTests(unittest.TestCase):
    def test_focus_is_checked_after_the_guard_prompt(self):
        with DesktopFixture() as host:
            execution = desktop.DesktopExecution()
            execution.bind(host.focus)
            click = Mock()

            def approval(function, _tool_name=None, **arguments):
                host.focus = 102
                return function(**arguments)

            with patch.object(guard, "call", side_effect=approval), self.assertRaisesRegex(
                desktop.DesktopBlocked, "lost focus"
            ):
                execution.dispatch("click_at", click, {"x": 100, "y": 100})
        click.assert_not_called()

    def test_same_window_navigation_during_approval_blocks_the_stale_action(self):
        with DesktopFixture() as host:
            execution = desktop.DesktopExecution()
            execution.bind(host.focus)
            execution.observe()
            click = Mock()

            def approval(function, _tool_name=None, **arguments):
                host.labels = ("Continue", "Unrelated page")
                return function(**arguments)

            with patch.object(guard, "call", side_effect=approval), self.assertRaisesRegex(
                desktop.DesktopBlocked, "changed during approval"
            ):
                execution.dispatch("click_element", click, {"name": "Continue"})
        click.assert_not_called()
    def test_point_covered_by_another_window_never_receives_mouse_input(self):
        with DesktopFixture() as host:
            execution = desktop.DesktopExecution()
            execution.bind(host.focus)
            mouse = Mock()
            with patch.object(system_tasks, "_get_pyautogui", return_value=mouse), \
                 patch.object(desktop, "window_at", return_value=102), self.assertRaisesRegex(
                     desktop.DesktopBlocked, "covers"
                 ):
                execution.dispatch("click_at", system_tasks.click_at, {"x": 100, "y": 100})
        mouse.click.assert_not_called()

    def test_pid_change_or_explicit_wrong_window_invalidates_scope(self):
        with DesktopFixture() as host:
            execution = desktop.DesktopExecution()
            execution.bind(host.focus)
            click = Mock()
            with self.assertRaisesRegex(desktop.DesktopBlocked, "outside"):
                execution.dispatch("click_element", click, {"name": "Continue", "window_title": "Unrelated Fixture"})
            host.windows[101] = desktop.Window(101, 9001, "Audit Target")
            with self.assertRaisesRegex(desktop.DesktopBlocked, "lost focus"):
                execution.dispatch("click_at", click, {"x": 100, "y": 100})
        click.assert_not_called()

    def run_turn(self, request, replies, host):
        with patch.object(ai_brain, "chat_with_fallback", side_effect=replies), \
             patch("assistant.agent_loop.select_model", return_value="fixture"), \
             patch.dict(ai_brain.AVAILABLE_FUNCTIONS, open_app=host.launch, click_element=host.click):
            return ai_brain._agent_loop(
                [{"role": "user", "content": request}], tools=None, return_details=True,
            )

    def test_same_button_name_on_two_pages_is_two_verified_actions(self):
        with DesktopFixture() as host:
            outcome = self.run_turn("open Audit Target and click Continue and click Continue on the next page", [
                tool("open_app", app_name="Audit Target"),
                tool("click_element", name="Continue"),
                tool("click_element", name="Continue"),
                {"role": "assistant", "content": "Finished the two pages."},
            ], host)
        self.assertEqual(host.actions, ["Continue", "Continue"])
        self.assertEqual(outcome["outcome"], "completed")
        self.assertEqual(len(outcome["verified_steps"]), 3)

    def test_off_goal_click_does_not_count_as_play(self):
        with DesktopFixture() as host:
            host.labels = ("Help", "Play")
            outcome = self.run_turn("open Audit Target and click Play", [
                tool("open_app", app_name="Audit Target"), tool("click_element", name="Help"),
            ], host)
        self.assertEqual(host.actions, [])
        self.assertEqual(outcome["outcome"], "failed")
        self.assertEqual(outcome["verified_steps"], ["open Audit Target"])

    def test_unchanged_screen_does_not_verify_a_click(self):
        with DesktopFixture() as host:
            host.click = Mock(return_value="Clicked 'Continue'.")
            outcome = self.run_turn("open Audit Target and click Continue", [
                tool("open_app", app_name="Audit Target"), tool("click_element", name="Continue"),
                *([{"role": "assistant", "content": "Finished."}] * 4),
            ], host)
        self.assertEqual(outcome["outcome"], "failed")
        self.assertEqual(outcome["verified_steps"], ["open Audit Target"])

    def test_visibility_with_duplicate_labels_is_ambiguous(self):
        controls = desktop.controls_from_listing(listing("Play", "Play"))
        with self.assertRaisesRegex(desktop.DesktopBlocked, "More than one"):
            desktop.find_control(controls, "Play")
