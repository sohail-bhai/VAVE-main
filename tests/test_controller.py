import unittest
from unittest.mock import patch

from assistant.controller import AssistantController


class ControllerTextCommandTests(unittest.TestCase):
    def setUp(self):
        # A controller starts the wake-word worker when hands-free is on, which
        # is the default. The real worker imports openwakeword on a background
        # thread, and that import can race a later test and leave the module
        # half-built for the rest of the run. These tests are about text
        # commands, so keep the engine out of them.
        patcher = patch("assistant.wakeword.ensure_started", return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_no_speech_overrides_a_saved_speech_enabled_preference(self):
        with patch("assistant.controller.get_setting", return_value=True), \
             patch("assistant.controller.set_speech_enabled") as set_speech:
            AssistantController(configure_speech_hooks=False, speech_enabled=False)
        set_speech.assert_called_once_with(False)

    def test_handle_text_command_dispatches_normalized_command_once(self):
        seen_commands = []

        def fake_execute_command(command):
            seen_commands.append(command)
            return True

        with patch("assistant.controller.execute_command", fake_execute_command):
            controller = AssistantController(
                configure_speech_hooks=False,
                speech_enabled=False,
            )
            result = controller.handle_text_command(
                "open notepad open notepad open notepad"
            )

        self.assertTrue(result)
        self.assertEqual(seen_commands, ["open notepad"])

    def test_a_desktop_command_carries_its_origin_into_the_guard(self):
        # A dashboard command must confirm through the in-app approval card,
        # not by speaking into a microphone nobody is at.
        from assistant import call_context

        seen = {}
        ambient = call_context.get_origin()
        controller = AssistantController(
            configure_speech_hooks=False, speech_enabled=False)

        def fake_process(command):
            seen["origin"] = call_context.get_origin()
            return True

        with patch.object(controller, "process_command",
                          side_effect=fake_process):
            controller.handle_text_command("open notepad",
                                          origin="desktop")

        self.assertEqual("desktop", seen["origin"])
        # The contextvar is put back to whatever it was before the call
        # (harness ambient here; production's unset default is "" since
        # Phase 2D — entry points assign explicitly instead of inheriting).
        self.assertEqual(ambient, call_context.get_origin())

    def test_the_origin_defaults_to_voice(self):
        from assistant import call_context

        seen = {}
        controller = AssistantController(
            configure_speech_hooks=False, speech_enabled=False)

        def fake_process(command):
            seen["origin"] = call_context.get_origin()
            return True

        with patch.object(controller, "process_command",
                          side_effect=fake_process):
            controller.handle_text_command("what time is it")

        self.assertEqual("voice", seen["origin"])


if __name__ == "__main__":
    unittest.main()
