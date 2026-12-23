"""The pilot findings: failed work must not read as done, and a turn may
only run the tools it offered.

A task against a model stub that returned an invalid tool call was recorded
completed while the user was told "nothing happened"; a greeting that
offered zero tools still dispatched a tool-shaped reply; malformed
structured calls raised TypeError mid-dispatch; the wizard passed raw tool
syntax as a model answer; restarting listening left two workers; and
--gui --no-speech dropped the quiet flag. Each is pinned here.
"""
import threading
import time
import unittest
from unittest import mock


class _LoopStub(unittest.TestCase):
    """The model seam tests use, with captured tool calls."""

    def setUp(self):
        from assistant import ai_brain, call_context

        # Phase 2D: ambient origin is missing (deny-safe); the loop
        # scenarios model the local voice principal.
        self._origin_token = call_context.set_origin("voice")
        self.ai_brain = ai_brain
        self.executed = []

        def rec(name):
            def run_tool(**kwargs):
                self.executed.append((name, kwargs))
                return f"{name} ok"
            return run_tool

        self.fakes = {"open_app": rec("open_app"),
                      "tell_time": rec("tell_time")}

    def tearDown(self):
        from assistant import call_context
        call_context.reset_origin(self._origin_token)

    def _run(self, replies, tools=None, max_steps=8, request="do the thing"):
        queue = list(replies)

        def model(messages, **kwargs):
            item = queue.pop(0) if len(queue) > 1 else queue[0]
            if isinstance(item, dict):
                return item
            return {"role": "assistant", "content": item}

        conversation = [{"role": "system", "content": "system"},
                        {"role": "user", "content": request}]
        with mock.patch.object(self.ai_brain, "query_local_llm_chat", model), \
             mock.patch.dict(self.ai_brain.AVAILABLE_FUNCTIONS,
                             self.fakes, clear=False):
            return self.ai_brain._agent_loop(conversation, max_steps=max_steps,
                                             tools=tools, return_details=True)


class FailedWorkTests(_LoopStub):
    """A turn where nothing ran is failed, not completed."""

    def test_an_unrunnable_tool_call_marks_the_task_failed(self):
        # The pilot case: a stub returned an invalid tool call, the user was
        # told "nothing happened", and the task was still recorded complete.
        reply = self._run(
            ['{"name": "open_application", "arguments": {"app_name": "x"}}'])
        self.assertEqual("failed", reply["outcome"])
        self.assertIn("nothing happened", reply["output"])
        self.assertTrue(reply["reason"])
        self.assertEqual([], self.executed)

    def test_a_step_result_follows_the_outcome(self):
        # The step store read `ok` and defaulted to True, so every dict from
        # the runner was a finished step whatever it said about itself.
        from assistant.control.models import StepResult

        self.assertFalse(StepResult.of(
            {"outcome": "failed", "output": "nothing happened",
             "reason": "a tool call could not be run"}).ok)
        self.assertFalse(StepResult.of({"outcome": "out_of_steps"}).ok)
        self.assertTrue(StepResult.of({"outcome": "completed",
                                       "output": "done"}).ok)
        self.assertTrue(StepResult.of({"output": "plain answer"}).ok)
        self.assertTrue(StepResult.of("plain text").ok)
        self.assertFalse(StepResult.of({"ok": False, "error": "nope"}).ok)
        failed = StepResult.of({"outcome": "failed", "output": "nothing happened"})
        self.assertIn("nothing happened", failed.error)


class OfferedToolsTests(_LoopStub):
    """A turn may only run the tools it offered."""

    def test_a_greeting_offering_no_tools_dispatches_none(self):
        # The probe: a greeting offered zero tools, yet a tool-shaped reply
        # reached a stub handler once.
        reply = self._run(
            ['{"name": "open_app", "arguments": {"app_name": "notepad"}}'],
            tools=[])
        self.assertEqual([], self.executed)
        self.assertEqual("failed", reply["outcome"])

    def test_chat_mode_never_dispatches(self):
        # An explicit tools=False is a conversation, whatever the model
        # writes back.
        reply = self._run(
            ['{"name": "open_app", "arguments": {"app_name": "notepad"}}'],
            tools=False)
        self.assertEqual([], self.executed)

    def test_an_offered_tool_written_as_text_still_runs(self):
        # The contract holds both ways: what is offered may run.
        reply = self._run(
            ['{"name": "open_app", "arguments": {"app_name": "notepad"}}',
             "Notepad is open."],
            tools=None, request="open notepad")
        self.assertEqual("completed", reply["outcome"])
        self.assertEqual([("open_app", {"app_name": "notepad"})],
                         [(name, kwargs) for name, kwargs in self.executed])


class MalformedCallTests(_LoopStub):
    """A call that cannot be read is dropped, not fatal."""

    def test_a_malformed_structured_call_does_not_crash_the_turn(self):
        # tool_call["function"]["name"] on `{"function": "tell_time"}` raised
        # TypeError in the middle of dispatch.
        reply = self._run(
            [{"role": "assistant", "content": "",
              "tool_calls": [{"function": "tell_time"}, "junk",
                             {"no": "shape"}]}],
            tools=None)
        self.assertEqual("failed", reply["outcome"])
        self.assertEqual([], self.executed)
        self.assertIn("nothing happened", reply["output"])


class ReplyCleanupTests(unittest.TestCase):
    """Words survive; machinery does not."""

    def test_thinking_tags_are_not_read_out(self):
        # The pilot replay displayed a bare closing tag as the answer.
        from assistant import agent_tools

        open_tag, close_tag = "<" + "think" + "ing>", "</" + "thinking>"
        reply = agent_tools.reply_text(
            f"{open_tag}hmm, Paris I think{close_tag}\nThe capital is Paris.")
        self.assertEqual("The capital is Paris.", reply)
        self.assertNotIn("think", reply)
        self.assertEqual("", agent_tools.reply_text(close_tag).strip())

    def test_a_json_answer_with_a_name_field_survives(self):
        from assistant import agent_tools

        said = '{"name": "Paris", "population": 2100000}'
        self.assertEqual(said, agent_tools.reply_text(said))

    def test_the_wizard_refuses_tool_syntax_as_an_answer(self):
        # run_live_test accepted any nonempty model text, so raw tool syntax
        # passed the setup check.
        from gui import wizard

        with mock.patch("assistant.ai_brain.query_local_llm_chat",
                        return_value={"role": "assistant", "content":
                                      '{"name": "open_app", "arguments": {"app_name": "x"}}'}):
            result = wizard.run_live_test("hello")
        self.assertFalse(result["ok"])
        self.assertIn("tool syntax", result["detail"])

        with mock.patch("assistant.ai_brain.query_local_llm_chat",
                        return_value={"role": "assistant",
                                      "content": "Hello! Ready when you are."}):
            self.assertTrue(wizard.run_live_test("hello")["ok"])


class ListenerLifecycleTests(unittest.TestCase):
    """Start -> Stop -> Start leaves exactly one listener."""

    def test_restarting_listening_leaves_one_worker(self):
        from gui.app import VaveDashboardApp

        class Stub:
            def __init__(self):
                self.listening_active = False
                self.sidebar = mock.MagicMock()
                self.controller = mock.MagicMock()
                self.controller.run_once = self._run_once
                self.gate = threading.Event()
                self.cycles = 0

            def _run_once(self):
                self.cycles += 1
                self.gate.wait(2.0)

            def after(self, _ms, fn=None):
                if fn:
                    fn()

        stub = Stub()
        with mock.patch("gui.app.store"):
            VaveDashboardApp._start_listening(stub)        # Start (worker A)
            time.sleep(0.1)
            first = stub.listener_thread
            VaveDashboardApp._stop_listening(stub)         # Stop
            VaveDashboardApp._start_listening(stub)        # Start (worker B)
            time.sleep(0.1)
            # The state the report names: two listeners alive while the
            # first waits to exit. Let its run_once return and watch what
            # happens to each.
            stub.gate.set()
            time.sleep(0.4)

        # The first worker is done for good, the second keeps going, and
        # the first's cleanup did not switch the second off.
        self.assertFalse(first.is_alive())
        self.assertTrue(stub.listener_thread.is_alive())
        self.assertTrue(stub.listening_active)

        # Let the second worker end too - an open gate makes it spin and the
        # thread is a daemon that outlives the test.
        stub.gate.clear()
        VaveDashboardApp._stop_listening(stub)
        first.join(2.0)
        stub.listener_thread.join(2.0)


class GuiFlagTests(unittest.TestCase):
    """--no-speech means the same thing in the dashboard."""

    def test_no_speech_reaches_the_dashboard(self):
        import main as main_module

        with mock.patch("assistant.crash_report.install"), \
             mock.patch("assistant.reliability.instance.InstanceLock") as lock, \
             mock.patch("assistant.bootstrap.bootstrap_safety",
                        return_value=mock.MagicMock()), \
             mock.patch("vave_gui.main") as gui_main:
            lock.return_value.acquire.return_value = True
            main_module.main(["--gui", "--no-speech"])
        self.assertIs(False, gui_main.call_args.kwargs.get("speech_enabled"))

    def test_the_dashboard_passes_it_to_the_controller(self):
        import sys
        import vave_gui

        with mock.patch.object(sys, "argv", ["vave_gui.py"]), \
             mock.patch("assistant.crash_report.install"), \
             mock.patch("assistant.reliability.instance.InstanceLock") as lock, \
             mock.patch("assistant.instance_guard.startup_lease") as lease, \
             mock.patch("gui.app.VaveDashboardApp") as app, \
             mock.patch("assistant.bootstrap.warm_start"), \
             mock.patch("assistant.latency.record_cold_start"):
            lock.return_value.acquire.return_value = True
            lease.return_value.__enter__.return_value = mock.MagicMock(acquired=True)
            vave_gui.main(speech_enabled=False)
        self.assertIs(False, app.call_args.kwargs.get("speech_enabled"))