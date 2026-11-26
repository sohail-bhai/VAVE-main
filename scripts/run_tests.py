"""Run the suite, fast or full.

The full suite takes about six minutes because a dozen modules open Tk
windows, start API servers, drive Chromium or call the local model. That is
the right gate for a release and the wrong wait for a one-line fix, so the
same tests are available in two sets:

    python scripts/run_tests.py --fast    # skips the slow, environment-heavy modules
    python scripts/run_tests.py           # everything, exactly as CI runs it

The fast set is chosen by module name, not by a second copy of the tests:
there is nothing to keep in sync when a test is added.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Anything that builds a window, binds a port, launches a browser or calls a
# model. Prefix match, so test_gui_cloud_layout and test_gui_wizard follow
# test_gui without being listed twice.
SLOW_PREFIXES = (
    "test_gui",
    "test_api",
    "test_browser",
    "test_chromium_click_path",
    "test_mobile_pwa",
    "test_local_server",
    "test_drive_indexer",
    "test_google_api",
    "test_gmail_verified",
    "test_workspace",
    "test_usefulness",
    "test_orchestrator",
    "test_model_routing",
    "test_cloud_brain",
    "test_doctor",
    "test_media_and_window",
    "test_ocr_click",
    "test_region_select",
)


def modules(fast: bool) -> list[str]:
    chosen = []
    for path in sorted((ROOT / "tests").glob("test_*.py")):
        if fast and path.stem.startswith(SLOW_PREFIXES):
            continue
        chosen.append(f"tests.{path.stem}")
    return chosen


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fast", action="store_true",
                        help="skip GUI, API, browser and model modules")
    parser.add_argument("extra", nargs="*",
                        help="extra arguments passed to unittest")
    args = parser.parse_args(argv)

    chosen = modules(args.fast)
    label = "fast" if args.fast else "full"
    print(f"[tests] {label}: {len(chosen)} modules", flush=True)
    command = [sys.executable, "-m", "unittest", *chosen, *args.extra]
    return subprocess.call(command, cwd=ROOT)


if __name__ == "__main__":
    raise SystemExit(main())
