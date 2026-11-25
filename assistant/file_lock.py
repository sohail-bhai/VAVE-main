"""Cross-process advisory lock for the small JSON state files TEJAS writes.

The GUI and a CLI run can both touch ``routine_state.json`` or
``model_stats.json``. Each write is atomic, but without a shared lock two
processes can read the same old file and overwrite each other's update. This is
an advisory OS lock on a sidecar ``.lock`` file, so both processes serialise.

The lock is best-effort: if the platform cannot lock (or a stale lock makes it
time out), callers still write rather than dropping data.
"""

from __future__ import annotations

import contextlib
import os
from pathlib import Path
from typing import Iterator

try:  # Windows
    import msvcrt
except ImportError:  # pragma: no cover - POSIX
    msvcrt = None

try:  # POSIX
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None


@contextlib.contextmanager
def locked(path: Path) -> Iterator[None]:
    """Hold an exclusive lock for ``path`` (via a sidecar ``.lock`` file)."""
    lock_path = Path(str(path) + ".lock")
    try:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(lock_path, "a+b")
    except OSError:
        yield
        return

    acquired = False
    try:
        if msvcrt is not None:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            acquired = True
        elif fcntl is not None:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            acquired = True
    except OSError:
        # Another process held it too long, or locking is unavailable. Writing
        # unsynchronised is better than not writing.
        acquired = False

    try:
        yield
    finally:
        if acquired:
            try:
                if msvcrt is not None:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                elif fcntl is not None:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        handle.close()
