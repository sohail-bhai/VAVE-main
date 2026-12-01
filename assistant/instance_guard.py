"""One long-lived VAVE per channel per data folder.

Two dashboards open on the same machine both read and write the same control
database: whichever one resumes an interrupted task at startup, both of them
try, and the step runs twice. The API server has the same shape of problem.
A lock file, held for the life of the process, makes the second copy say so
instead of racing.

The lock is taken on an open file with the operating system (msvcrt on
Windows, flock elsewhere), not inferred from a PID that is written into the
file. The OS drops it when the process exits or is killed, so a crashed copy
never blocks a restart, and a launcher that has locked the file but not yet
written its PID is never mistaken for a stale one. The PID is kept only so the
second copy can say who holds the lock.

Deliberately per-name, not global: the dashboard and the API server are
different entry points and are allowed to run together. A folder that cannot
be written just means no lock.
"""

from __future__ import annotations

import atexit
import logging
import os
import threading
from contextlib import contextmanager
from pathlib import Path

from assistant import filelock

logger = logging.getLogger(__name__)

DEFAULT_NAMES = ("voice", "gui", "server")

_lock = threading.Lock()
_held = {}


def data_dir() -> Path:
    override = os.environ.get("VAVE_DATA_DIR")
    if override:
        return Path(override)
    from assistant import paths
    return paths.data_root()


def _lock_path(name: str, directory=None) -> Path:
    base = Path(directory) if directory else data_dir()
    return base / f".vave-{name}.lock"


def _alive(pid: int) -> bool:
    """Whether a process with this PID exists. False when it cannot be told."""
    if pid <= 0:
        return False
    try:
        import psutil
        return psutil.pid_exists(pid)
    except Exception:
        pass
    if os.name == "nt":
        # Unlike POSIX, os.kill(pid, 0) uses TerminateProcess on Windows.
        return True
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except (OSError, AttributeError):
        # Windows raises OSError for a live process the caller may not open;
        # erring towards "alive" keeps a real instance's lock in place.
        return True


class Lease:
    """The result of asking for one channel's lock."""

    def __init__(self, name, path=None, acquired=True, holder_pid=0, fd=None):
        self.name = name
        self.path = path
        self.acquired = acquired
        self.holder_pid = holder_pid
        self._fd = fd

    @property
    def holder(self) -> str:
        return f"PID {self.holder_pid}" if self.holder_pid else "another process"

    def release(self) -> None:
        # The file is never deleted: another process may already be waiting on
        # it, and deleting it would let two launchers lock different files.
        fd, self._fd = self._fd, None
        if fd is None:
            return
        filelock.unlock(fd)
        try:
            os.close(fd)
        except OSError:
            pass
        self.acquired = False


def _read_pid(path: Path) -> int:
    try:
        return int(path.read_text(encoding="utf-8").strip() or 0)
    except (OSError, ValueError):
        return 0


def acquire(name: str = "voice", directory=None,
            reentrant: bool = True) -> Lease:
    """Take ``name``'s lock, or report who holds it.

    Re-entrant inside one process by default: asking twice returns the same
    live lease, because an entry point that calls another must not block
    itself. ``reentrant=False`` is for a launcher-facing caller, where a second
    ask in one process is a second start rather than a nested call.

    ``directory`` names the folder the lock file lives in; it defaults to the
    runtime data folder.
    """
    name = str(name or "voice")
    with _lock:
        if reentrant:
            existing = _held.get(name)
            if existing is not None and existing.acquired:
                return existing

        path = _lock_path(name, directory)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(str(path),
                         os.O_CREAT | os.O_RDWR | getattr(os, "O_BINARY", 0))
        except OSError as error:
            # A read-only or missing data folder is not a reason to refuse to
            # start; the guard is an accident preventer, not a gate.
            logger.info("Could not create the %s lock: %s", name, error)
            return Lease(name, path, acquired=True, holder_pid=0)

        if not filelock.try_lock(fd):
            os.close(fd)
            holder = _read_pid(path)
            logger.info("Another VAVE (%s) already holds the %s lock",
                        holder or "unknown", name)
            return Lease(name, path, acquired=False, holder_pid=holder)

        try:
            os.lseek(fd, 0, os.SEEK_SET)
            os.ftruncate(fd, 0)
            os.write(fd, str(os.getpid()).encode("ascii"))
        except OSError as error:
            # The PID only names the holder in messages; the lock still holds.
            logger.info("Could not record the %s lock PID: %s", name, error)

        lease = Lease(name, path, fd=fd)
        if reentrant:
            _held[name] = lease
        atexit.register(lease.release)
        return lease


@contextmanager
def startup_lease(name):
    """Hold one long-lived launcher lease until that launcher exits."""
    opt_out = os.environ.get("VAVE_ALLOW_MULTI", "").strip().lower()
    lease = Lease(name) if opt_out in ("1", "true", "yes", "on") else acquire(name)
    try:
        yield lease
    finally:
        lease.release()


def release(name: str = "voice") -> None:
    with _lock:
        lease = _held.pop(name, None)
    if lease is not None:
        lease.release()


def release_all() -> None:
    with _lock:
        leases = list(_held.values())
        _held.clear()
    for lease in leases:
        lease.release()


def reset_for_tests() -> None:
    """Drop in-process state and close the handles. Nothing on disk changes.

    Releasing (not just forgetting) matters on Windows: a lease handle left
    open blocks the test's own cleanup from deleting the lock file, which is
    where the suite's intermittent WinError 32 came from.
    """
    with _lock:
        leases = list(_held.values())
        _held.clear()
    for lease in leases:
        lease.release()
