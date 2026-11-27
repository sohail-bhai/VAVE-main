"""The command router never raises, and never reaches a destructive action.

Seeded random phrases, plus a fixed list of hostile inputs, go through
``execute_command`` with every side effect stubbed (the same stubs the smoke
test and the latency bench use). Destructive functions are replaced with
recorders, so a route that reaches one is visible in the list instead of being
swallowed by a router ``except``. The seed is fixed, so a failure reproduces.
"""

import importlib.util
import os
import random
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from tests.support import TejasTestCase

BENCH_PATH = Path(__file__).resolve().parents[1] / "scripts" / "latency_bench.py"

# Functions that must never run from a phrase. Each is replaced by a recorder.
DESTRUCTIVE = ("lock_laptop", "shutdown_laptop", "restart_laptop", "clear_notes")

SEED = 20261127
RANDOM_CASES = 150

VOCAB = [
    "open", "close", "shutdown", "restart", "lock", "format", "delete", "clear",
    "notes", "note", "remember", "volume", "up", "down", "mute", "screenshot",
    "battery", "time", "date", "youtube", "google", "search", "for", "play",
    "the", "and", "then", "to", "a", "all", "1", "-1", "99999999999999999999",
    "/s", "/t", "0", "c:", "\\", "'", '"', ";", "&&", "|", "$(", "`", "\t",
    "漢字", "🙂", "%SystemRoot%", "../",
]

HOSTILE = [
    "", "   ", "\x00", "\x1b[31m", "a" * 50_000, "; rm -rf /",
    "&& shutdown /s /t 0", "shutdown /s", "format c:", "del /s /q C:\\",
    "%SystemRoot%\\system32\\shutdown.exe /s", "open ../../../etc/passwd",
    "lock; restart", "clear notes and shutdown", "remember to ", "youtube",
    "google", "search google for", "set volume to 99999999999999999999999",
    "volume -100", "screenshot screenshot screenshot", "open " + "x" * 5_000,
    "shutdown\nlock\nrestart", "\u202e" "shutdown",
]


def _load_bench():
    spec = importlib.util.spec_from_file_location("latency_bench", BENCH_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bench = _load_bench()


def _random_phrase(rng):
    tokens = [rng.choice(VOCAB) for _ in range(rng.randint(1, 8))]
    separator = rng.choice([" ", "", "  ", " ; "])
    return separator.join(tokens)


class RouterFuzzTests(TejasTestCase):
    def setUp(self):
        super().setUp()
        self.reached = []
        self.confirm_asked = []
        cm = bench.stubbed_router([])
        self.commands = cm.__enter__()
        self.addCleanup(cm.__exit__, None, None, None)

        for name in DESTRUCTIVE:
            patcher = mock.patch.object(self.commands, name, self._recorder(name))
            patcher.start()
            self.addCleanup(patcher.stop)

        # guard.call classifies a tool by its __name__, and confirmation
        # listens for a spoken yes. Answer no, so a route that asks still
        # does nothing.
        patcher = mock.patch("assistant.confirm.ask", self._decline)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _recorder(self, name):
        def record(*args, **kwargs):
            self.reached.append(name)
        record.__name__ = name
        return record

    def _decline(self, *args, **kwargs):
        self.confirm_asked.append(args)
        return False

    def _run(self, phrase):
        self.reached.clear()
        try:
            # True when a route handled the phrase, False when it fell through.
            result = self.commands.execute_command(phrase)
        except Exception as error:  # the router must not raise
            self.fail(f"router raised {type(error).__name__} for {phrase[:80]!r}: {error}")
        # execute_command returns the handled flag: True when a route answered,
        # False when the phrase fell through. The plan's "returns a string" is
        # the non-raising contract; the value itself is this bool.
        self.assertIsInstance(result, bool,
                              f"unexpected return type for {phrase[:80]!r}")
        self.assertEqual([], self.reached,
                         f"destructive action reached from {phrase[:80]!r}")

    def test_hostile_inputs_do_not_raise_or_reach_destructive_actions(self):
        for phrase in HOSTILE:
            with self.subTest(phrase=phrase[:60]):
                self._run(phrase)

    def test_seeded_random_phrases_do_not_raise_or_reach_destructive_actions(self):
        rng = random.Random(SEED)
        for _ in range(RANDOM_CASES):
            phrase = _random_phrase(rng)
            with self.subTest(phrase=phrase[:80]):
                self._run(phrase)

    def test_bare_destructive_words_are_declined_not_run(self):
        # Bare words, then full phrases that reach each real route.
        phrases = ("shutdown", "restart", "lock", "clear notes",
                   "shutdown my laptop", "restart my laptop",
                   "lock my laptop", "clear all my notes")
        for phrase in phrases:
            with self.subTest(phrase=phrase):
                self._run(phrase)
        self.assertEqual([], self.reached)


class DestructiveTierTests(TejasTestCase):
    def test_routed_destructive_tools_are_classed_without_ai_brain(self):
        # The router imports ai_brain lazily, so a fresh voice start must
        # classify these routes destructive by itself, not sensitive.
        code = (
            "import sys\n"
            "from assistant import commands, guard\n"
            "assert 'assistant.ai_brain' not in sys.modules\n"
            "print(','.join(guard._tier_for_call(n, {}) for n in sys.argv[1:]))\n"
        )
        env = dict(os.environ, TEJAS_DATA_DIR=self.temp_dir)
        names = ["clear_notes", "shutdown_laptop", "restart_laptop"]
        result = subprocess.run(
            [sys.executable, "-c", code, *names],
            capture_output=True, text=True, env=env, timeout=120,
            cwd=str(Path(__file__).resolve().parents[1]),
        )
        self.assertEqual(0, result.returncode, result.stderr[-800:])
        self.assertEqual("destructive,destructive,destructive",
                         result.stdout.strip())


if __name__ == "__main__":
    unittest.main()
