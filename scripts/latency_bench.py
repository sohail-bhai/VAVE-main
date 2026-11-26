"""Offline routing latency benchmark (R5.1 prep).

Times how long the command router takes to decide and dispatch, with every
side effect stubbed: speech output, the browser, apps, volume, notes and the
AI brain. No microphone, no speaker, no model call, no window opens. What is
measured is the router's own overhead, which is the part this code controls.

    python scripts/latency_bench.py            # 25 rounds, prints a table
    python scripts/latency_bench.py --reps 5

Exit code 1 when the overall p95 is at or above the routing budget.

Speech is stubbed rather than avoided: the command router imports the speech
module at load time, but speech.py only loads the standard library at import.
The audio engines (pyttsx3, speech_recognition, pyaudio) are never loaded, and
the test checks that.
"""

import argparse
import math
import os
import statistics
import sys
import tempfile
import time
from contextlib import contextmanager

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# The router's p95 budget. Routing is pure Python string matching, so anything
# near this is a regression, not noise.
ROUTING_P95_BUDGET_MS = 50.0

# Twenty commands across the routes a voice command can take. Every one is
# side-effect-free once stubbed. Destructive commands are left out on purpose:
# a confirmation would open the microphone.
BENCH_COMMANDS = [
    "what time is it",
    "what is today's date",
    "what is my battery level",
    "take a screenshot",
    "open notepad",
    "open calculator",
    "open chrome",
    "search google for python decorators",
    "search youtube for lofi music",
    "set volume to 30",
    "volume up by 10",
    "mute the volume",
    "add note buy milk",
    "read my notes",
    "what is the capital of france",
    "remember that my sister is called Ana",
    "send me the report file from my desktop",
    "tell me a joke",
    "what can you do",
    "open google",
]


def percentile(values, pct):
    """Nearest-rank percentile; values need not be sorted."""
    if not values:
        raise ValueError("no samples")
    ordered = sorted(values)
    rank = max(1, math.ceil(pct / 100.0 * len(ordered)))
    return ordered[rank - 1]


@contextmanager
def stubbed_router(brain_calls):
    """Stub every side effect the router can reach.

    The desktop, browser, volume and notes stubs come from the smoke test, so
    the benchmark and the smoke test cannot drift apart. The brain stub is
    added here: smoke never sends a command to the model.
    """
    from assistant import commands, stuck
    from assistant.smoke_test import _patched_command_side_effects

    original_ask_ai = commands.ask_ai

    def fake_ask_ai(*args, **kwargs):
        brain_calls.append(args[0] if args else "")
        return None

    commands.ask_ai = fake_ask_ai
    try:
        with _patched_command_side_effects([]):
            yield commands
    finally:
        commands.ask_ai = original_ask_ai
        # The router records every unhandled phrase in stuck's in-memory
        # history. Benchmark phrases must not leak into that history, or the
        # next "you keep failing" check in this process reports them.
        stuck.forget_unhandled()


def run_bench(reps):
    """Return {command: [seconds, ...]} after `reps` timed rounds."""
    brain_calls = []
    samples = {command: [] for command in BENCH_COMMANDS}
    with stubbed_router(brain_calls) as commands:
        # One untimed pass first, so imports and lazy state do not land in
        # the first round.
        for command in BENCH_COMMANDS:
            commands.execute_command(command)
        for _ in range(reps):
            for command in BENCH_COMMANDS:
                started = time.perf_counter()
                commands.execute_command(command)
                samples[command].append(time.perf_counter() - started)
    return samples


def format_table(samples):
    lines = [f"{'command':<42} {'p50 ms':>8} {'p95 ms':>8} {'max ms':>8}"]
    every = []
    for command, values in samples.items():
        every.extend(values)
        ms = [value * 1000 for value in values]
        lines.append(f"{command[:42]:<42} {statistics.median(ms):8.2f} "
                     f"{percentile(ms, 95):8.2f} {max(ms):8.2f}")
    ms = [value * 1000 for value in every]
    lines.append("-" * 70)
    lines.append(f"{'all routes':<42} {statistics.median(ms):8.2f} "
                 f"{percentile(ms, 95):8.2f} {max(ms):8.2f}")
    return "\n".join(lines), percentile(ms, 95)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--reps", type=int, default=25,
                        help="timed rounds over the 20 commands (default 25)")
    args = parser.parse_args(argv)
    if args.reps < 1:
        parser.error("--reps must be at least 1")

    # Keep benchmark writes (audit, journal, latency samples) out of the real
    # data/ folder. TEJAS_DATA_DIR is read by every runtime store.
    sys.path.insert(0, ROOT)
    # ignore_cleanup_errors: a command that touches the control plane keeps
    # control.db open, and Windows will not delete an open file. The result
    # must still print; a leftover temp folder is harmless.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as data_dir:
        os.environ["TEJAS_DATA_DIR"] = data_dir
        samples = run_bench(args.reps)

    table, overall_p95 = format_table(samples)
    print(table)
    verdict = "within" if overall_p95 < ROUTING_P95_BUDGET_MS else "OVER"
    print(f"routing p95 {overall_p95:.2f} ms is {verdict} the "
          f"{ROUTING_P95_BUDGET_MS:.0f} ms budget")
    return 0 if overall_p95 < ROUTING_P95_BUDGET_MS else 1


if __name__ == "__main__":
    sys.exit(main())
