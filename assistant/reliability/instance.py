"""Cross-process singleton locks for long-lived ALINA roles.

One implementation, not two. ``assistant.instance_guard`` holds an operating
system lock for the life of the process, so a crash releases it and a launcher
that has locked the file but not yet written anything is never mistaken for a
stale one.

This module used to keep a second scheme beside it - a ``.vave-<role>.pid`` file
whose PID was probed for liveness. The two could not see each other: a process
holding ``.vave-gui.lock`` did not stop one taking ``.vave-gui.pid``, so the
"only one dashboard" rule held only because every current launcher happened to
take both. ``InstanceLock`` is now an adapter over the guard, which keeps the
API the launchers already use.

The guard is re-entrant on purpose (one entry point calling another must not
block itself). That is switched off here: a launcher asking twice in one process
is a double start, not a nested call.
"""

from __future__ import annotations

import os
from pathlib import Path

from assistant import instance_guard


class InstanceLock:
    """One long-lived role's lock, held by the operating system."""

    def __init__(self, role, directory=None):
        self.role = "".join(
            char for char in str(role).lower() if char.isalnum() or char in "-_"
        ) or "runtime"
        self.directory = Path(directory) if directory else None
        self.path = None
        self.acquired = False
        self.owner_pid = None
        self._lease = None

    def acquire(self):
        # Asking twice on the same object is not a second start; taking a new
        # lease here would fail (the OS sees this process already holding the
        # file) and overwrite the live one, leaving its handle open until exit.
        if self.acquired:
            return True
        lease = instance_guard.acquire(
            self.role, directory=self.directory, reentrant=False)
        self._lease = lease
        self.path = lease.path
        self.acquired = bool(lease.acquired)
        # The guard records this process's PID in the lock file it holds, so
        # the holder of a busy lock is the same number the owner reports.
        self.owner_pid = (os.getpid() if self.acquired else lease.holder_pid) or None
        return self.acquired

    def release(self):
        lease, self._lease = self._lease, None
        if lease is None or not self.acquired:
            self.acquired = False
            return False
        lease.release()
        self.acquired = False
        return True

    def __enter__(self):
        if not self.acquire():
            raise RuntimeError(
                f"ALINA role '{self.role}' is already running under PID "
                f"{self.owner_pid}."
            )
        return self

    def __exit__(self, *_exc):
        self.release()
