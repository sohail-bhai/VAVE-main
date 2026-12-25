"""A crash that explains itself.

Two entry points:
- `install()` replaces sys.excepthook and threading.excepthook so an
  unhandled exception is logged with full context instead of vanishing.
- `report_callback_exception(exc, val, tb)` is bound to the Tk app, so a
  failing UI callback shows a calm dialog instead of silently freezing or
  dying in the console the user never sees.

The CLI keeps its default process behaviour (log, then exit non-zero); the
GUI additionally offers copy-details and a log path.
"""
from __future__ import annotations

import logging
import platform
import sys
import threading
import traceback

logger = logging.getLogger(__name__)

_dialog_opener = None  # set by the GUI; a callable(report_text) -> None


def app_version() -> str:
    """The running version, from the installed metadata or pyproject.toml."""
    try:
        from importlib.metadata import version
        return version("vave")
    except Exception:
        logger.debug("Best-effort step failed; continuing.", exc_info=True)
    try:
        import tomllib
        from pathlib import Path
        pyproject = Path(__file__).resolve().parent.parent / "pyproject.toml"
        with pyproject.open("rb") as fh:
            return str(tomllib.load(fh)["project"]["version"])
    except Exception:
        return "unknown"


def format_report(exc_type, exc, tb) -> str:
    """Full, copyable crash text: version, platform, and the traceback."""
    return "\n".join([
        f"ALINA {app_version()}",
        f"Python {platform.python_version()} on {platform.system()} "
        f"{platform.release()}",
        "",
        "".join(traceback.format_exception(exc_type, exc, tb)),
    ])


def _log_crash(exc_type, exc, tb, where: str) -> str:
    report = format_report(exc_type, exc, tb)
    logger.error("Unhandled exception (%s):\n%s", where, report)
    return report


def _cli_excepthook(exc_type, exc, tb):
    _log_crash(exc_type, exc, tb, "main thread")
    sys.__excepthook__(exc_type, exc, tb)


def _thread_excepthook(args):
    _log_crash(args.exc_type, args.exc_value, args.exc_traceback,
               f"thread {args.thread.name}")


def install() -> None:
    """Log any unhandled exception, in the main thread and in workers.

    Main-thread behaviour is unchanged (the default excepthook still runs, so
    the process still exits non-zero); worker threads only log, which is
    already the interpreter default - the difference is the log line.
    """
    sys.excepthook = _cli_excepthook
    threading.excepthook = _thread_excepthook


def set_dialog_opener(opener) -> None:
    """Register the GUI's dialog function. `opener(report_text)`."""
    global _dialog_opener
    _dialog_opener = opener


def report_callback_exception(exc, val, tb) -> None:
    """Tk callback exception handler bound to the dashboard app.

    A failing callback must never kill the poll loop or the window. Log it,
    then show a calm dialog with copyable details; if the dialog itself
    fails, the log line is still there.
    """
    report = _log_crash(type(exc), val, tb, "tk callback")
    if _dialog_opener is not None:
        try:
            _dialog_opener(report)
        except Exception:
            logger.error("Crash dialog failed to open.",
                         exc_info=True, stacklevel=2)
