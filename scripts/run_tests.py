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
import os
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


# A dependency whose absence turns one import error into hundreds of unrelated
# ones, because most of the suite imports the control plane (cryptography) or the
# API (fastapi, httpx). Listed by module name, not requirement name: this is an
# import probe, not a second copy of requirements.txt.
CORE_MODULES = ("cryptography", "fastapi", "httpx", "psutil", "PIL")


def project_venv_python():
    """The venv interpreter beside this checkout, or None when there is none."""
    candidate = ROOT / (
        "venv/Scripts/python.exe" if os.name == "nt" else "venv/bin/python"
    )
    return candidate if candidate.exists() else None


def relaunch_in_venv(argv) -> int | None:
    """Run again under the project venv when this interpreter is not it.

    Returns the child's exit status, or None when this interpreter is already
    the right one. A global Python without the project's dependencies turns one
    ordinary import error into hundreds of unrelated ones, so the common
    mistake is fixed here instead of reported. ``VAVE_TEST_REEXEC`` stops a venv
    that is itself missing packages from relaunching forever.
    """
    if os.environ.get("VAVE_TEST_REEXEC") == "1":
        return None
    if sys.prefix != sys.base_prefix:  # already inside a virtualenv
        return None
    venv_python = project_venv_python()
    if venv_python is None:
        return None
    print(
        f"[tests] this interpreter is not the project venv ({sys.executable});",
        f"running {venv_python} instead",
        flush=True,
    )
    environment = dict(os.environ, VAVE_TEST_REEXEC="1")
    command = [str(venv_python), str(Path(__file__).resolve()), *argv]
    return subprocess.call(command, cwd=ROOT, env=environment)


def interpreter_warnings() -> list[str]:
    """Sentences to print when this interpreter cannot run the suite.

    Running the suite with a Python outside the project venv reports ~200
    import errors that all reduce to "wrong interpreter". Saying so once, up
    front, is the difference between a one-line fix and an afternoon.
    """
    import importlib.util

    warnings = []
    venv_python = project_venv_python()
    missing = [
        name for name in CORE_MODULES
        if importlib.util.find_spec(name) is None
    ]
    if sys.prefix == sys.base_prefix and venv_python is not None:
        warnings.append(
            f"this interpreter is not the project venv: {sys.executable}"
        )
        warnings.append(f"run instead: {venv_python} scripts/run_tests.py")
    if missing:
        warnings.append(
            "missing packages the suite imports: " + ", ".join(missing)
        )
        warnings.append(
            "install them with: python -m pip install -r requirements.txt"
        )
    return warnings


def modules(fast: bool) -> list[str]:
    chosen = []
    for path in sorted((ROOT / "tests").glob("test_*.py")):
        if fast and path.stem.startswith(SLOW_PREFIXES):
            continue
        chosen.append(f"tests.{path.stem}")
    return chosen


def main(argv=None) -> int:
    arguments = sys.argv[1:] if argv is None else list(argv)
    relaunched = relaunch_in_venv(arguments)
    if relaunched is not None:
        return relaunched

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fast", action="store_true",
                        help="skip GUI, API, browser and model modules")
    parser.add_argument("extra", nargs="*",
                        help="extra arguments passed to unittest")
    args = parser.parse_args(argv)

    for warning in interpreter_warnings():
        print(f"[tests] warning: {warning}", flush=True)

    chosen = modules(args.fast)
    label = "fast" if args.fast else "full"
    print(f"[tests] {label}: {len(chosen)} modules", flush=True)
    command = [sys.executable, "-m", "unittest", *chosen, *args.extra]
    return subprocess.call(command, cwd=ROOT)


if __name__ == "__main__":
    raise SystemExit(main())
