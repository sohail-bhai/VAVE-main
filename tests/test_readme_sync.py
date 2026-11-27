"""README-to-command sync (H5).

Every example in a fenced code block of README.md that starts with
`python main.py` or `tejas` must parse with the real CLI parser, and every
quoted voice phrase on a line that says "say" or "ask" must route to a handler
instead of falling through to the model ("I do not know" path).

The voice check runs through the real `execute_command` with the smoke-test
side-effect stubs and a temporary data folder, so nothing speaks, opens an app
or touches the user's data. A phrase counts as routed when the model fallback
is not called.
"""
import os
import re
import shlex
import tempfile
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from unittest import mock

import assistant.commands as commands
from assistant.smoke_test import _patched_command_side_effects
from main import _SUBCOMMANDS, build_parser

README = Path(__file__).resolve().parents[1] / "README.md"

# Phrases that only mean something inside a live walkthrough ("next" with no
# guide running has nothing to advance). They are covered by
# tests/test_guidance.py; listed here so the exemption is visible, not silent.
_NEEDS_WALKTHROUGH = {"next", "back", "repeat", "stop guidance"}
# README templates use X and Y for words the user picks ("when I say X do Y");
# those are not runnable examples.
_PLACEHOLDER = re.compile(r"\b[XY]\b")


def fenced_lines(text):
    """Yield the stripped lines inside ``` code fences."""
    in_fence = False
    for line in text.splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence and line.strip():
            yield line.strip()


def cli_examples(text):
    """Argument lists for every `python main.py ...` and `tejas ...` example."""
    found = []
    for line in fenced_lines(text):
        line = re.split(r"\s+#", line, maxsplit=1)[0].strip()
        if line.startswith("python main.py"):
            found.append(("python", shlex.split(line[len("python main.py"):])))
        elif line.startswith("tejas "):
            found.append(("tejas", shlex.split(line[len("tejas "):])))
    return found


def unparsed_cli_examples(text):
    """Examples the real parser rejects, as readable strings."""
    bad = []
    for kind, args in cli_examples(text):
        try:
            if kind == "python":
                parse_cli(args)
            else:
                word, rest = (args[0] if args else ""), args[1:]
                if word == "pair":
                    # `tejas pair` takes at most an optional --port
                    if not (rest == [] or (len(rest) == 2 and rest[0] == "--port")):
                        raise SystemExit(2)
                elif word in _SUBCOMMANDS:
                    parse_cli(_SUBCOMMANDS[word] + rest)
                else:
                    raise SystemExit(2)
        except SystemExit:
            bad.append(("tejas " if kind == "tejas" else "python main.py ") + " ".join(args))
    return bad


def parse_cli(args):
    """Parse without running anything; argparse errors raise SystemExit."""
    with redirect_stderr(StringIO()):
        build_parser().parse_args(args)


def voice_examples(text):
    """Quoted phrases on lines that tell the user to say or ask something."""
    phrases = []
    for line in text.splitlines():
        if not re.search(r"\b(say|Say|ask|Ask|When I say)\b", line):
            continue
        for quoted in re.findall(r'"([^"]+)"', line):
            phrase = quoted.strip().rstrip(".").strip()
            if (phrase and not phrase.startswith("-") and "..." not in phrase
                    and "<" not in phrase and not _PLACEHOLDER.search(phrase)):
                phrases.append(phrase)
    return phrases


def routes_to_handler(phrase):
    """True when execute_command answers without the model fallback."""
    fell_back = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, \
            mock.patch.dict(os.environ, {"TEJAS_DATA_DIR": tmp}), \
            _patched_command_side_effects([]), \
            mock.patch.object(commands, "ask_ai", lambda *a, **k: fell_back.append(a)):
        commands.execute_command(phrase.lower())
    return not fell_back


def unrouted_voice_examples(text, route=routes_to_handler):
    return [p for p in voice_examples(text)
            if p.lower() not in _NEEDS_WALKTHROUGH and not route(p)]


class ReadmeSyncTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = README.read_text(encoding="utf-8")

    def test_readme_has_examples_to_check(self):
        # Guards against the scan silently finding nothing and passing.
        self.assertGreaterEqual(len(cli_examples(self.text)), 5)
        self.assertGreaterEqual(len(voice_examples(self.text)), 5)

    def test_every_documented_cli_example_parses(self):
        self.assertEqual(unparsed_cli_examples(self.text), [])

    def test_every_documented_voice_example_routes(self):
        self.assertEqual(unrouted_voice_examples(self.text), [])

    def test_drift_is_reported(self):
        # The checks must fail on a made-up example, not pass everything.
        fake = ('Say "xyzzy frobnicate the widget" to do it.\n'
                "```\npython main.py --no-such-flag\n```\n")
        self.assertEqual(unparsed_cli_examples(fake), ["python main.py --no-such-flag"])
        self.assertEqual(unrouted_voice_examples(fake, route=lambda p: False),
                         ["xyzzy frobnicate the widget"])


if __name__ == "__main__":
    unittest.main()
