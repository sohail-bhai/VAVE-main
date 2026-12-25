"""Cross-process file locks, held by the operating system.

A lock here belongs to an open file handle. The OS drops it when the process
exits or is killed, so a crash never leaves a lock behind to be guessed at.
Locks are per process: a second handle in the same process conflicts too.
"""

from __future__ import annotations

import os
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path

# Windows locks are byte ranges. The lock sits far past any content so other
# processes can still read the file while it is held.
_LOCK_OFFSET = 1 << 20


def try_lock(fd: int) -> bool:
    """Take the exclusive lock on ``fd`` without waiting. True if we got it."""
    try:
        if os.name == "nt":
            import msvcrt
            os.lseek(fd, _LOCK_OFFSET, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def unlock(fd: int) -> None:
    try:
        if os.name == "nt":
            import msvcrt
            os.lseek(fd, _LOCK_OFFSET, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass


@contextmanager
def locked(path, timeout: float = 10.0):
    """Serialise writers of one JSON store; never fail the write.

    The lock is a sidecar ``<name>.lock`` file beside the store, not the store
    itself: the writes are atomic renames, so an open handle to the old file
    would lock an inode nobody else opens afterwards. When the lock cannot be
    taken (another process holds it, or the folder refuses one) the caller
    still writes: a lost update is better than a lost change.

    This used to live in ``assistant/file_lock.py`` next to this module's
    ``hold()``. Two modules, two policies and two spellings of one idea is how
    they drift, so the advisory form lives here now.
    """
    stack = ExitStack()
    try:
        stack.enter_context(hold(Path(str(path) + ".lock"), timeout=timeout))
    except (TimeoutError, OSError):
        pass
    try:
        yield
    finally:
        stack.close()


@contextmanager
def hold(path, timeout: float = 10.0):
    """Hold the exclusive lock on ``path`` (created if missing) for the block.

    Raises TimeoutError when another process keeps the lock past ``timeout``.
    Deliberately not re-entrant: on Windows a second handle conflicts even
    in one process, and callers rely on that to detect a holder (including
    tests). Composition that must nest uses the config writer lock, which
    tracks its holder explicitly.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(path), os.O_CREAT | os.O_RDWR | getattr(os, "O_BINARY", 0))
    try:
        deadline = time.monotonic() + timeout
        while not try_lock(fd):
            if time.monotonic() >= deadline:
                raise TimeoutError(f"{path.name} is held by another assistant process")
            time.sleep(0.02)
        try:
            yield
        finally:
            unlock(fd)
    finally:
        os.close(fd)
