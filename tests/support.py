"""Shared test support and isolation base classes for TEJAS.

Provides TejasTestCase to ensure tests never write to real user data or leave
leaky global state across runs.
"""

import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path

from assistant import call_context
from assistant import guard
from assistant import audit
from assistant import memory
from assistant.workspace import drive_indexer
from assistant.control import service


# Prefixes test helpers and packaging checks use for their scratch space.
_TEMP_PREFIXES = ("tejas_test_data_", "tejas-event-test-", "tejas-agent-test-",
                  "tejas-api-test-", "tejas-auth-test-", "tejas-hardening-test-",
                  "tejas-policy-test-", "tejas-broker-test-",
                  "tejas-cmd-intel-test-", "tejas-shortcut-test-",
                  "tejas-shortcut-cmd-test-", "tejas-browser-notes-",
                  "tejas-", "pip-install-")
_MAX_TEMP_AGE_SECONDS = 24 * 3600


def sweep_stale_test_temp(max_age_seconds: int = _MAX_TEMP_AGE_SECONDS,
                          temp_root=None) -> int:
    """Delete abandoned tejas-* scratch directories older than max_age_seconds.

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


class TejasTestCase(unittest.TestCase):
    """Base test case that redirects all data persistence to an isolated temp directory."""

    def setUp(self):
        super().setUp()
        self.temp_dir = tempfile.mkdtemp(prefix="tejas_test_data_")
        self._orig_tejas_data_dir = os.environ.get("TEJAS_DATA_DIR")
        os.environ["TEJAS_DATA_DIR"] = self.temp_dir

        # Snapshot module-level state
        self._orig_kill_switch = guard._kill_switch
        self._orig_guard_bus = guard._bus
        self._orig_control_plane = service._control_plane
        self._orig_audit_path = audit._audit_path

        # Clear context taint and origin
        call_context.clear_taint()
        self._origin_token = call_context.set_origin("voice")

        # Point ChromaDB and drive collection at isolated temp directory
        memory.reset_chroma(self.temp_dir)
        drive_indexer.reset_drive_collection()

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

        # Restore module state
        guard._kill_switch = self._orig_kill_switch
        guard._bus = self._orig_guard_bus
        audit._audit_path = self._orig_audit_path
        call_context.clear_taint()
        if hasattr(self, "_origin_token"):
            call_context.reset_origin(self._origin_token)

        # Restore environment
        if self._orig_tejas_data_dir is not None:
            os.environ["TEJAS_DATA_DIR"] = self._orig_tejas_data_dir
        else:
            os.environ.pop("TEJAS_DATA_DIR", None)

        memory.reset_chroma()

        # Clean up temporary files
        if os.path.exists(self.temp_dir):
            shutil.rmtree(self.temp_dir, ignore_errors=True)

        super().tearDown()
