"""Shared test support and isolation base classes for VAVE.

Provides VaveTestCase to ensure tests never write to real user data or leave
leaky global state across runs.
"""

import gc
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path

from assistant import call_context
from assistant import confirm as _confirm
from assistant import guard
from assistant import audit
from assistant import memory
from assistant import config as _config
from assistant.workspace import drive_indexer
from assistant.control import service


# Prefixes test helpers and packaging checks use for their scratch space.
_TEMP_PREFIXES = ("vave_test_data_", "vave-event-test-", "vave-agent-test-",
                  "vave-api-test-", "vave-auth-test-", "vave-hardening-test-",
                  "vave-policy-test-", "vave-broker-test-",
                  "vave-cmd-intel-test-", "vave-shortcut-test-",
                  "vave-shortcut-cmd-test-", "vave-browser-notes-",
                  "vave-", "pip-install-")
_MAX_TEMP_AGE_SECONDS = 24 * 3600


def sweep_stale_test_temp(max_age_seconds: int = _MAX_TEMP_AGE_SECONDS,
                          temp_root=None) -> int:
    """Delete abandoned vave-* scratch directories older than max_age_seconds.

    teardown uses rmtree(ignore_errors=True) because Windows keeps file handles
    open past a test's lifetime; over months that leaves thousands of orphaned
    directories (over a gigabyte) behind. Called once when this module is
    imported, so every full test run cleans up after earlier ones.
    """
    root = Path(temp_root) if temp_root else Path(tempfile.gettempdir())
    now = time.time()
    removed = 0
    try:
        candidates = list(root.iterdir())
    except OSError:
        return 0
    for entry in candidates:
        if not entry.is_dir():
            continue
        name = entry.name
        if not any(name.startswith(prefix) for prefix in _TEMP_PREFIXES):
            continue
        try:
            if now - entry.stat().st_mtime < max_age_seconds:
                continue
            shutil.rmtree(entry, ignore_errors=True)
            removed += 1
        except OSError:
            continue
    return removed


# Sweep once per interpreter, before any test runs.
sweep_stale_test_temp()


class VaveTestCase(unittest.TestCase):
    """Base test case that redirects all data persistence to an isolated temp directory."""

    def setUp(self):
        super().setUp()
        self.temp_dir = tempfile.mkdtemp(prefix="vave_test_data_")
        self._orig_vave_data_dir = os.environ.get("VAVE_DATA_DIR")
        os.environ["VAVE_DATA_DIR"] = self.temp_dir

        # Snapshot module-level state
        self._orig_kill_switch = guard._kill_switch
        self._orig_guard_bus = guard._bus
        # create_app() wires the confirmation broker to its own bus;
        # without this snapshot that bus leaks into later tests, whose
        # async confirmations then stall on a bus nobody answers (60 s).
        # Snapshot AND detach: preserving a leaked bus would keep the
        # leak alive inside harness tests too (Phase 2D gate finding).
        # Tests that need a bus attach their own in setUp.
        self._orig_broker_bus = _confirm._broker._bus
        _confirm._broker._bus = None
        self._orig_control_plane = service._control_plane
        self._orig_audit_path = audit._audit_path

        # Clear context taint and origin
        call_context.clear_taint()
        self._origin_token = call_context.set_origin("voice")
        self._dry_run_token = call_context.set_dry_run(False)
        self._previous_process_dry_run = call_context.set_process_dry_run(False)

        # Point ChromaDB and drive collection at isolated temp directory
        memory.reset_chroma(self.temp_dir)
        drive_indexer.reset_drive_collection()

        # Redirect config reads/writes to the isolated temp directory.
        self._orig_config_file = _config.CONFIG_FILE
        self._orig_local_config_file = _config.LOCAL_CONFIG_FILE
        _config.CONFIG_FILE = Path(self.temp_dir) / "config.json"
        _config.LOCAL_CONFIG_FILE = Path(self.temp_dir) / "config.local.json"

    def tearDown(self):
        # Reset and close any active singletons
        if service._control_plane is not None:
            try:
                service._control_plane.close()
            except Exception:
                pass
            service._control_plane = None

        # Reset drive collection and chroma back to clean state
        drive_indexer.reset_drive_collection()

        # New credential writes may use the shared vault, separate from the
        # control-plane store above. Close it before restoring the profile.
        from assistant.control.secrets import reset_shared_store
        reset_shared_store()

        # Restore module state
        guard._kill_switch = self._orig_kill_switch
        guard._bus = self._orig_guard_bus
        _confirm._broker._bus = self._orig_broker_bus
        audit._audit_path = self._orig_audit_path
        _config.CONFIG_FILE = self._orig_config_file
        _config.LOCAL_CONFIG_FILE = self._orig_local_config_file
        call_context.clear_taint()
        call_context.set_process_dry_run(self._previous_process_dry_run)
        if hasattr(self, "_dry_run_token"):
            call_context.reset_dry_run(self._dry_run_token)
        if hasattr(self, "_origin_token"):
            call_context.reset_origin(self._origin_token)

        # Restore environment
        if self._orig_vave_data_dir is not None:
            os.environ["VAVE_DATA_DIR"] = self._orig_vave_data_dir
        else:
            os.environ.pop("VAVE_DATA_DIR", None)

        memory.reset_chroma()

        # Clean up temporary files
        if os.path.exists(self.temp_dir):
            shutil.rmtree(self.temp_dir, ignore_errors=True)

        # Force garbage collection in the test thread so orphaned Tk/Tcl
        # objects are never finalized later by a worker thread's GC cycle.
        gc.collect()

        super().tearDown()
