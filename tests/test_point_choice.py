"""The point-or-do question: asked only where both answers are real."""
import unittest
from unittest import mock


class PointChoiceTests(unittest.TestCase):
    def setUp(self):
        from assistant import desktop_execution, point_choice, screen_target
        self.choice = point_choice
        point_choice.reset()
        self.window = desktop_execution.Window(101, 201, "Test window")
        self.enterContext(mock.patch.object(screen_target, "active_window", return_value=self.window))
        self.enterContext(mock.patch.object(screen_target, "owns_point", return_value=True))

    def tearDown(self):
        self.choice.reset()

    def test_a_how_to_about_an_app_asks_before_doing_anything(self):
        with mock.patch.object(self.choice, "_speak") as speak, \
             mock.patch.object(self.choice, "_eligible",
                               return_value={"task": "open notepad",
                                             "whole": "open notepad",
                                             "label": "notepad",
                                             "pointable": True}):
            self.assertTrue(self.choice.offer_point_choice("how do i open notepad"))
            self.assertIn("point out where notepad is", speak.call_args.args[0])

    def test_do_it_opens_the_app_through_the_fast_path(self):
        with mock.patch.object(self.choice, "_speak"):
            self.assertTrue(self.choice.offer_point_choice(
                "point to how i can open notepad"))
        with mock.patch("assistant.fast_path.run", return_value="Opened notepad.") as run, \
             mock.patch.object(self.choice, "_speak") as speak:
            self.assertTrue(self.choice.answer_point_choice("do it"))

        run.assert_called_once_with("open notepad")
        speak.assert_called_once_with("Opened notepad.")
        self.assertFalse(self.choice.answer_point_choice("do it"))

    def test_point_it_out_points_at_the_app_label(self):
        with mock.patch.object(self.choice, "_speak"):
            self.assertTrue(self.choice.offer_point_choice(
                "show me how i can open netflix"))
        from assistant.events import EVENT_SCREEN_POINT

        with mock.patch("assistant.events.get_global_event_bus") as get_bus:
            self.assertTrue(self.choice.answer_point_choice("point it out"))

        get_bus.return_value.emit.assert_called_once_with(
            EVENT_SCREEN_POINT, target="netflix")

    def test_cancelling_forgets_the_question(self):
        with mock.patch.object(self.choice, "_speak"):
            self.assertTrue(self.choice.offer_point_choice("how do i open notepad"))
            self.assertTrue(self.choice.answer_point_choice("never mind"))
            self.assertFalse(self.choice.answer_point_choice("do it"))

    def test_a_plain_question_and_a_real_label_are_not_offered(self):
        with mock.patch("assistant.fast_path.run") as run:
            self.assertFalse(self.choice.offer_point_choice(
                "how do i write a for loop"))
            self.assertFalse(self.choice.offer_point_choice("point to Send"))
            self.assertFalse(self.choice.offer_point_choice("open notepad"))
        run.assert_not_called()

    def test_the_leading_app_open_of_a_longer_request_is_offered(self):
        with mock.patch.object(self.choice, "_speak") as ask:
            self.assertTrue(self.choice.offer_point_choice(
                "point to how i can open netflix and watch a movie"))

        self.assertIn("point out where netflix is", ask.call_args.args[0])
        self.assertIn("whole request", ask.call_args.args[0])

    def test_do_it_hands_a_longer_request_back_to_the_normal_route(self):
        with mock.patch.object(self.choice, "_speak"):
            self.assertTrue(self.choice.offer_point_choice(
                "show me how i can open chrome, then download a file"))
        with mock.patch("assistant.commands.execute_command", return_value=True) as run:
            self.assertTrue(self.choice.answer_point_choice("do it"))

        run.assert_called_once_with("open chrome, then download a file")

    def test_a_single_app_open_does_not_go_through_the_router(self):
        with mock.patch.object(self.choice, "_speak"):
            self.assertTrue(self.choice.offer_point_choice("how do i open notepad"))
        with mock.patch("assistant.fast_path.run", return_value="Opened notepad.") as fast, \
             mock.patch("assistant.commands.execute_command") as router:
            self.assertTrue(self.choice.answer_point_choice("do it"))

        fast.assert_called_once_with("open notepad")
        router.assert_not_called()

    def test_a_request_that_is_not_an_app_open_is_not_offered(self):
        for phrase in (
            "how do i watch a movie on netflix",
            "how do i send this email",
            "show me how to save as pdf",
        ):
            self.assertFalse(self.choice.offer_point_choice(phrase), phrase)

    def test_click_it_presses_the_spot_the_pointer_found(self):
        self.choice.remember_point("Save", (640, 480))
        with mock.patch.object(self.choice, "_click_at",
                               return_value="Clicked at (640, 480).") as click, \
             mock.patch.object(self.choice, "_speak") as speak:
            self.assertTrue(self.choice.answer_point_choice("click it"))

        spot = click.call_args.args[0]
        self.assertEqual(spot["point"], (640, 480))
        self.assertEqual(spot["window"], self.window)
        speak.assert_called_once_with("Clicked at (640, 480).")
        # One click per point: the same words again have nothing to press.
        with mock.patch.object(self.choice, "_speak") as speak:
            self.assertTrue(self.choice.answer_point_choice("click it"))
        self.assertIn("Point to a control first", speak.call_args.args[0])
        self.assertEqual(click.call_count, 1)

    def test_a_stale_point_is_not_clicked(self):
        self.choice.remember_point("Save", (10, 10))
        with mock.patch.object(self.choice, "FOUND_SECONDS", -1.0), \
             mock.patch.object(self.choice, "_click_at") as click, \
             mock.patch.object(self.choice, "_speak") as speak:
            self.assertTrue(self.choice.answer_point_choice("click it"))
        self.assertIn("Point to a control first", speak.call_args.args[0])
        click.assert_not_called()

    def test_do_it_does_not_answer_while_an_approval_waits(self):
        with mock.patch.object(self.choice, "_speak"):
            self.assertTrue(self.choice.offer_point_choice("how do i open notepad"))
        with mock.patch("assistant.fast_path.run") as run, \
             mock.patch("assistant.confirm.list_pending", return_value=["abc123"]):
            self.assertFalse(self.choice.answer_point_choice("do it"))
        run.assert_not_called()

    def test_no_question_is_asked_while_another_is_waiting(self):
        with mock.patch("assistant.confirm.list_pending", return_value=["abc123"]), \
             mock.patch.object(self.choice, "_speak") as ask:
            self.assertFalse(self.choice.offer_point_choice("how do i open notepad"))
        ask.assert_not_called()

    def test_an_atomic_request_is_offered_without_a_label(self):
        with mock.patch.object(self.choice, "_speak") as ask:
            self.assertTrue(self.choice.offer_point_choice(
                "how do i take a screenshot"))
        self.assertIn("nothing on screen to point at", ask.call_args.args[0])

        with mock.patch("assistant.fast_path.run",
                        return_value="Saved a screenshot.") as run, \
             mock.patch.object(self.choice, "_speak"):
            self.assertTrue(self.choice.answer_point_choice("do it"))
        run.assert_called_once_with("take a screenshot")

    def test_point_it_out_says_when_there_is_nothing_to_point_at(self):
        with mock.patch.object(self.choice, "_speak"):
            self.assertTrue(self.choice.offer_point_choice(
                "how do i take a screenshot"))
        with mock.patch.object(self.choice, "_speak") as speak, \
             mock.patch("assistant.events.get_global_event_bus") as bus:
            self.assertTrue(self.choice.answer_point_choice("point it out"))
        bus.assert_not_called()
        self.assertIn("nothing on screen to point at", speak.call_args.args[0])

    def test_how_to_phrasings_are_all_recognised(self):
        for phrase in (
            "how do i open notepad",
            "how i can open notepad",
            "point to how i can open notepad",
            "point me to how do i open notepad",
            "show me how i can open notepad",
            "show me how to open notepad",
        ):
            match = self.choice._POINTED_HOW_TO.match(phrase)
            self.assertIsNotNone(match, phrase)
            self.assertEqual(match.group("task"), "open notepad", phrase)

    def test_an_expired_question_is_forgotten(self):
        with mock.patch.object(self.choice, "_speak"):
            self.assertTrue(self.choice.offer_point_choice("how do i open notepad"))
        with mock.patch.object(self.choice, "CHOICE_SECONDS", -1.0):
            self.assertFalse(self.choice.answer_point_choice("do it"))


class PointChoiceRoutingTests(unittest.TestCase):
    """The command router asks, and both answers reach their handlers."""

    def setUp(self):
        from assistant import point_choice
        point_choice.reset()

    def tearDown(self):
        from assistant import point_choice
        point_choice.reset()

    def test_the_router_asks_then_does_it(self):
        from assistant import commands, point_choice

        eligible = {"task": "open notepad", "whole": "open notepad",
                    "label": "notepad", "pointable": True}
        with mock.patch.object(point_choice, "_eligible", return_value=eligible), \
             mock.patch("assistant.guidance.handle_guide_request",
                        return_value=False), \
             mock.patch.object(commands, "ask_ai") as brain, \
             mock.patch.object(point_choice, "_speak") as ask:
            self.assertTrue(commands.execute_command("how do i open notepad"))
        brain.assert_not_called()
        self.assertIn("point out where notepad is", ask.call_args.args[0])

        with mock.patch("assistant.fast_path.run", return_value="Opened notepad.") as run, \
             mock.patch.object(point_choice, "_speak") as answer:
            self.assertTrue(commands.execute_command("do it"))
        run.assert_called_once_with("open notepad")
        self.assertEqual(answer.call_args.args[0], "Opened notepad.")

    def test_a_command_with_no_question_pending_is_untouched(self):
        from assistant import commands

        with mock.patch("assistant.fast_path.run") as run, \
             mock.patch.object(commands, "ask_ai") as brain:
            commands.execute_command("do it")
        run.assert_not_called()
        brain.assert_called_once()


if __name__ == "__main__":
    unittest.main()
