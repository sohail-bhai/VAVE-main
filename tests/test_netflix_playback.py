"""Exercise profile, catalog, title and player evidence through the real router."""
from contextlib import ExitStack
import os
import unittest
from unittest.mock import patch

from assistant import ai_brain, call_context, commands, config, desktop_execution as desktop, system_tasks
from tests.test_desktop_execution import DesktopFixture, listing


PROFILE = "Sohail"
MOVIE = "A Bright Morning"
MOVIE_LABEL = f"Recently Added Movie — {MOVIE}"


class NetflixFixture(DesktopFixture):
    def __init__(self):
        super().__init__()
        self.windows[101] = desktop.Window(101, 8001, "Netflix")
        self.state = "closed"
        self.pages = {
            "profiles": (PROFILE, "Guest"),
            "home": ("Movies", "Search", "Play trailer", "Pause", "Manage Profiles"),
            "movies": ("New Releases", MOVIE_LABEL, "Old Comedy"),
            "details": (MOVIE, "Play", "Play trailer"),
            "playing": (f"Now Playing: {MOVIE}", "Pause", "Back to Browse", "Audio & Subtitles"),
        }
        self.edges = {
            ("profiles", PROFILE.casefold()): "home",
            ("home", "movies"): "movies",
            ("movies", MOVIE_LABEL.casefold()): "details",
            ("details", "play"): "playing",
        }

    def __enter__(self):
        super().__enter__()
        self.stack.enter_context(patch.object(system_tasks, "open_app", side_effect=self.launch))
        # A resume brings the saved window forward. Fake the OS hand-off so a
        # test never asks the real desktop to focus a handle that is a number
        # in a dictionary.
        self.stack.enter_context(patch.object(
            system_tasks, "activate_window", side_effect=self.activate))
        self.stack.enter_context(patch.object(system_tasks, "choose_from_list", side_effect=self.click))
        settings = config.get_setting
        self.stack.enter_context(patch.object(
            config, "get_setting",
            side_effect=lambda key, default=None: PROFILE if key == "user_name" else settings(key, default),
        ))
        return self

    def activate(self, hwnd):
        self.focus = int(hwnd)
        return True

    def launch(self, app_name):
        self.state = "profiles"
        return super().launch(app_name)

    def scan(self, **kwargs):
        return listing(*self.pages.get(self.state, ()))

    def click(self, name, **kwargs):
        destination = self.edges.get((self.state, name.casefold()))
        self.actions.append((self.state, name))
        if not destination:
            return "Failed: unexpected action in fixture"
        self.state = destination
        return f"Clicked '{name}'."


class NetflixPlaybackTests(unittest.TestCase):
    def setUp(self):
        # Phase 2D: the netflix handler requires a local origin
        # (desktop/voice); ambient is missing by default, so assign the
        # voice principal these scenarios model.
        self._origin_token = call_context.set_origin("voice")

    def tearDown(self):
        call_context.reset_origin(self._origin_token)

    def run_request(self, host, phrase):
        with host, patch.object(commands, "speak") as speak, \
             patch.object(commands, "ask_ai") as generic:
            self.assertTrue(commands.execute_command(phrase))
        generic.assert_not_called()
        return speak.call_args.args[0]

    def test_six_natural_phrasings_reach_the_requested_player(self):
        for phrase in (
            "open netflix open sohail profile and play some nice new mvoie",
            "open netflix open my profile Sohail and play some new movie",
            "open Netflix and open my profile and then play a new movie",
            "open Netflix, select the Sohail profile, and play any new movie",
            "launch Netflix and select Sohail's profile and start a recently added movie",
            "open Netflix, choose Sohail, and play a recently added movie",
        ):
            with self.subTest(phrase=phrase):
                host = NetflixFixture()
                with patch.object(ai_brain, "query_local_llm_chat") as model:
                    result = self.run_request(host, phrase)
                self.assertEqual(host.state, "playing")
                self.assertEqual([name.casefold() for _, name in host.actions],
                                 ["sohail", "movies", MOVIE_LABEL.casefold(), "play"])
                self.assertIn(f"verified that Netflix is playing '{MOVIE}'", result)
                model.assert_not_called()

    def test_profile_click_without_transition_prevents_playback(self):
        host = NetflixFixture()
        host.edges[("profiles", "sohail")] = "profiles"
        result = self.run_request(host, "open Netflix and open my profile and play a new movie")
        self.assertEqual(host.actions, [("profiles", PROFILE)])
        self.assertIn("could not verify", result)
        self.assertIn("profile opened", result)

    def test_pause_on_a_trailer_does_not_verify_the_movie(self):
        host = NetflixFixture()
        host.pages["playing"] = ("Now Playing: A Bright Morning Trailer", "Pause", "Back to Browse")
        result = self.run_request(host, "open Netflix and open my profile and play a new movie")
        self.assertIn(f"could not verify that Netflix started '{MOVIE}'", result)

    def test_playing_status_for_another_movie_is_not_confirmation(self):
        host = NetflixFixture()
        host.pages["playing"] = ("Now Playing: Other Movie", "Pause", "Back to Browse")
        result = self.run_request(host, "open Netflix and open my profile and play a new movie")
        self.assertIn(f"could not verify that Netflix started '{MOVIE}'", result)

    @unittest.skipUnless(os.environ.get("VAVE_DESKTOP_LIVE_MODEL"), "run via the live desktop gate")
    def test_real_model_chooses_between_eligible_titles_after_navigation(self):
        alternate = "A Quiet River"
        alternate_label = f"Recently Added Film — {alternate}"
        names = [MOVIE_LABEL, alternate_label]
        for _ in range(3):
            host = NetflixFixture()
            host.pages["movies"] = ("New Releases", *names, "Play trailer", "Account")
            host.edges[("movies", alternate_label.casefold())] = "alternate_details"
            host.edges[("alternate_details", "play")] = "alternate_player"
            host.pages["alternate_details"] = (alternate, "Play")
            host.pages["alternate_player"] = (f"Now Playing: {alternate}", "Pause", "Back to Browse")
            with ExitStack() as stack:
                from assistant import model_selection
                from urllib.parse import urlsplit

                server = urlsplit(ai_brain.get_setting("ollama_url", "http://localhost:11434"))
                self.assertIn(server.hostname, {"localhost", "127.0.0.1", "::1"})
                stack.enter_context(patch.object(
                    model_selection, "select_model", return_value=os.environ["VAVE_DESKTOP_LIVE_MODEL"]))
                actual = ai_brain.query_local_llm_chat
                model_replies = []

                def record(*args, **kwargs):
                    reply = actual(*args, **kwargs)
                    model_replies.append(str((reply or {}).get("content", "")).strip())
                    return reply

                stack.enter_context(patch.object(ai_brain, "query_local_llm_chat", side_effect=record))
                result = self.run_request(host, "open netflix open sohail profile and play some nice new mvoie")
            self.assertEqual(len(model_replies), 1)
            self.assertIn(model_replies[0], names)
            self.assertEqual(host.actions[2][1], model_replies[0])
            self.assertIn(host.state, {"playing", "alternate_player"})
            self.assertIn("verified that Netflix is playing", result)
