"""Centralized bootstrap for VAVE safety, auditing, and event infrastructure.

Ensures that whether VAVE is launched via CLI, GUI dashboard, or API server,
the safety boundary (guard, audit, confirm, overwatch) is always initialized.
"""

import os
import atexit
import time
from pathlib import Path
from typing import Optional

from assistant import events
from assistant import logging_setup
from assistant import audit
from assistant import guard
from assistant import confirm
from assistant import overwatch
import logging
from assistant.reliability import lifecycle

logger = logging.getLogger(__name__)

_bootstrapped = False
_shutdown_registered = False


@lifecycle.serialized
def bootstrap_safety(event_bus: Optional[events.EventBus] = None,
                     audit_path: Optional[Path] = None,
                     max_bytes: int = 5_000_000,
                     backup_count: int = 20,
                     start_runtime_services: bool = True) -> events.EventBus:
    """Configures the global event bus, logging, audit ledger, and safety subsystems."""
    global _bootstrapped, _shutdown_registered
    started = time.monotonic()

    bus = event_bus or events.get_global_event_bus()
    if bus is None:
        bus = events.EventBus(maxsize=2000)
        events.set_global_event_bus(bus)

    logging_setup.configure_logging(event_bus=bus)

    from assistant.config import apply_ollama_models_dir, get_setting
    if get_setting("ollama_models_dir"):
        try:
            apply_ollama_models_dir()
        except (OSError, ValueError):
            logger.debug("Could not apply Ollama model directory.", exc_info=True)

    if audit_path is not None:
        log_path = Path(audit_path)
    else:
        data_dir_env = os.environ.get("VAVE_DATA_DIR")
        if data_dir_env:
            log_path = Path(data_dir_env) / "audit.jsonl"
        else:
            # Never the caller's working directory: a packaged app can be
            # started from anywhere, and that directory may hold an ordinary
            # file named `logs` (real failure: startup with only an
            # 'unauthorised' dialog and no other log). Resolved through the
            # writable profile, same as vave.log (see assistant/paths).
            from assistant import paths
            log_path = paths.log_root() / "audit.jsonl"

    audit.configure(log_path, max_bytes=max_bytes, backup_count=backup_count)
    guard.configure(event_bus=bus)
    confirm.configure(event_bus=bus)
    overwatch.configure(event_bus=bus)

    # The health sweep only touches a control plane that already exists and
    # sleeps before its first run, so short-lived processes pay nothing and a
    # sweep failure can never block startup.
    if start_runtime_services:
        try:
            from assistant import health_sweep
            health_sweep.start()
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)

    # Runtime supervisor is intentionally lightweight and sleeps before its
    # first check. Full microphone/network probes run only via `vave doctor`.
    if start_runtime_services:
        try:
            from assistant.reliability import supervisor

            supervisor.start()
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)

    if not _shutdown_registered:
        atexit.register(shutdown_runtime)
        _shutdown_registered = True

    _bootstrapped = True

    # The dashboard's first paint waits on this function, so its duration is
    # measured rather than estimated. The doctor reports it against a budget.
    try:
        from assistant import startup_budget
        startup_budget.record(time.monotonic() - started)
    except Exception:
        logger.debug("Best-effort step failed; continuing.", exc_info=True)

    return bus


def warm_start() -> bool:
    """Warm the expensive first-use caches, off the main thread.

    Reading the Start menu costs ~1.7s the first time in a process, and that
    cost used to land on the first request that needed to know whether an app
    was installed. Long-lived entry points call this; short-lived ones and the
    test suite do not, so they never pay for it. Never raises.
    """
    try:
        from assistant import system_tasks
        return bool(system_tasks.warm_app_index())
    except Exception:
        return False


def is_bootstrapped() -> bool:
    """Returns True if the safety subsystem has been configured."""
    return _bootstrapped


def resume_interrupted_tasks() -> int:
    """Resume work left running by a previous process. Returns the count.

    Long-lived entry points (voice loop, GUI dashboard) call this at startup;
    one-shot modes (--text, --once, --smoke-test) must not, since a resumed
    background task would outlive them pointlessly. Never raises: a resume
    failure must not block startup.
    """
    try:
        from assistant.config import get_setting

        if not get_setting("auto_resume_tasks", True):
            return 0
        from assistant.control.executor import get_executor
        resumed = get_executor().resume_interrupted()
    except Exception as error:
        logging.getLogger(__name__).info("Task auto-resume skipped: %s", error)
        return 0
    if resumed:
        print(f"Resuming {len(resumed)} interrupted task(s).")
    return len(resumed)


def reset_bootstrap() -> None:
    """Resets bootstrap state for testing."""
    global _bootstrapped
    try:
        from assistant.reliability import supervisor

        supervisor.reset_for_tests()
    except Exception:
        logger.debug("Best-effort step failed; continuing.", exc_info=True)
    try:
        from assistant import health_sweep

        health_sweep.stop()
    except Exception:
        logger.debug("Best-effort step failed; continuing.", exc_info=True)
    _bootstrapped = False


def shutdown_runtime() -> None:
    """Stop managed background workers. Safe to call repeatedly."""
    try:
        from assistant.reliability import lifecycle

        confirm.cancel_pending()
        remaining = lifecycle.shutdown_all(join_timeout=5)
        if not remaining:
            import sys
            executor = sys.modules.get("assistant.control.executor")
            service = sys.modules.get("assistant.control.service")
            secrets_mod = sys.modules.get("assistant.control.secrets")
            if executor is not None:
                executor.reset_executor()
            if service is not None:
                service.reset_control_plane()
            if secrets_mod is not None:
                secrets_mod.reset_shared_store()
        return remaining
    except Exception:
        logger.debug("Best-effort step failed; continuing.", exc_info=True)
