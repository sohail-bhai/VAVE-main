"""Cold-start and module import profiler for VAVE desktop entrypoints."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent

DEFAULT_PROBES = (
    ("import_config", "import assistant.config"),
    ("import_controller", "import assistant.controller"),
    ("import_overlay", "import gui.overlay"),
    ("import_gui_app", "import gui.app"),
    ("import_main", "import main"),
)


def measure_import_ms(
    statement: str,
    python_exe: Optional[str] = None,
    cwd: Optional[Path] = None,
    timeout: float = 30.0,
) -> float:
    """Measure fresh-process import duration in milliseconds."""
    py = python_exe or sys.executable
    snippet = (
        "import time; t0 = time.perf_counter(); "
        f"{statement}; "
        "print((time.perf_counter() - t0) * 1000.0)"
    )
    proc = subprocess.run(
        [py, "-c", snippet],
        cwd=str(cwd or REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=True,
    )
    return round(float(proc.stdout.strip().splitlines()[-1]), 2)


def run_benchmark(
    probes=DEFAULT_PROBES,
    measurer: Optional[Callable[[str], float]] = None,
) -> Dict[str, object]:
    """Run all import probes and summarize millisecond timings."""
    measure = measurer or measure_import_ms
    results: List[Dict[str, object]] = []
    started = time.monotonic()
    for name, stmt in probes:
        ms = float(measure(stmt))
        results.append({"probe": name, "statement": stmt, "ms": round(ms, 2)})
    gui_ms = next((r["ms"] for r in results if r["probe"] == "import_gui_app"), 0.0)
    return {
        "probes": results,
        "gui_app_import_ms": gui_ms,
        "elapsed_wall_s": round(time.monotonic() - started, 3),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark VAVE cold-start import timings.")
    parser.add_argument("--json", action="store_true", help="Emit JSON report.")
    args = parser.parse_args(argv)

    report = run_benchmark()
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        for row in report["probes"]:
            print(f"{row['probe']:20s} {row['ms']:8.2f} ms  ({row['statement']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
