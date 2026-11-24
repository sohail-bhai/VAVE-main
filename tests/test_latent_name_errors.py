"""Pyflakes findings turned into permanent tests: three silent crashes.

A controller speak-hook, an email fallback and the drawer's export
button each referenced a name that did not exist in their module - the
controller one fired on every spoken reply, swallowed somewhere
upstream, so speech still worked while the SPEAKING state machine did
not. Each test asserts the name the code actually uses exists.
"""
import unittest


class DefinedNamesTests(unittest.TestCase):
    def test_controller_speak_hooks_use_a_real_time_module(self):
        # _on_speech_started/_on_speech_finished call time.time(); without
        # the module import every spoken reply raised a swallowed
        # NameError and the SPEAKING state never showed.
        import assistant.controller as controller
        import time
        self.assertIs(time, controller.time)

    def test_email_fallback_can_log_its_skip(self):
        import assistant.email_tasks as email_tasks
        self.assertTrue(hasattr(email_tasks, "logger"))

    def test_drawer_export_diagnostics_can_spawn_a_thread(self):
        import gui.widgets.drawer as drawer
        import threading
        self.assertIs(threading, drawer.threading)

    def test_agent_loop_repair_has_no_ghost_instruction_name(self):
        # _repair_named_path received "latest_request or instruction"
        # where no instruction existed in scope - a latent NameError that
        # only a empty-latest-request turn would have tripped.
        import ast, pathlib
        source = pathlib.Path("assistant/agent_loop.py").read_text(
            encoding="utf-8")
        self.assertNotIn("latest_request or instruction", source)


if __name__ == "__main__":
    unittest.main()
