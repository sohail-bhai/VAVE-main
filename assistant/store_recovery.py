"""Set a corrupt JSON store aside instead of crashing on it or overwriting it.

A store that is present but not valid JSON is moved to ``<name>.bad`` (or
``<name>.bad-<n>`` when that name is taken). It is never deleted: the user may
want to look at it, and the next save would otherwise replace it silently.
A missing file is normal (first run), and a file that cannot be read because
of permissions is left where it is: moving it would not repair anything.
"""

import errno
import json
import logging
import os
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List

logger = logging.getLogger(__name__)

_UNSUPPORTED_FSYNC_ERRNOS = {
    code for code in (
        getattr(errno, "EINVAL", None),
        getattr(errno, "ENOSYS", None),
        getattr(errno, "ENOTSUP", None),
        getattr(errno, "EOPNOTSUPP", None),
    ) if code is not None
}

# Sentence per store, kept for this process, so a Settings card or the doctor
# can still say "could not be read" after the bad file has been moved away.
_problems: Dict[str, str] = {}


def problem(path) -> str:
    """Why this store was set aside in this process, or '' when it was not."""
    return _problems.get(str(Path(path)), "")


def quarantine(path, error) -> str:
    """Move an unreadable store aside. Returns a sentence a user can read."""
    path = Path(path)
    sentence = _move_aside(path, error)
    _problems[str(path)] = sentence
    return sentence


def _move_aside(path: Path, error) -> str:
    target = path.with_name(path.name + ".bad")
    number = 2
    while target.exists():
        target = path.with_name(f"{path.name}.bad-{number}")
        number += 1
    try:
        os.replace(path, target)
    except OSError:
        logger.warning("Could not move unreadable %s aside", path, exc_info=True)
        return f"{path.name} could not be read: {error}"
    logger.warning("Unreadable %s moved aside to %s: %s", path.name, target.name, error)
    return f"{path.name} could not be read; kept as {target.name}"


def read_json(path, default: Any) -> Any:
    """Parsed JSON from ``path``.

    Missing or unreadable (permissions) gives ``default`` and leaves the file
    alone. Present but not valid JSON gives ``default`` and moves the file aside,
    so the caller's next save cannot overwrite the evidence.
    """
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return default
    except OSError:
        logger.warning("Could not read %s", path, exc_info=True)
        return default
    except ValueError as error:  # not UTF-8
        quarantine(path, error)
        return default
    try:
        return json.loads(text)
    except ValueError as error:
        quarantine(path, error)
        return default


def kept_copies(path) -> List[Path]:
    """Set-aside copies of one store: ``<name>.bad``, ``<name>.bad-<n>``, ``<name>.corrupt``."""
    path = Path(path)
    if not path.parent.is_dir():
        return []
    found = set(path.parent.glob(path.name + ".bad*"))
    found.update(path.parent.glob(path.name + ".corrupt"))
    return sorted(found)


class UnsupportedSchemaError(ValueError):
    """Raised when a store uses a newer schema_version than this build supports."""


class StoreReadError(OSError):
    """Raised when a store exists on disk but could not be read."""


def read_versioned_json(
    path,
    key: str,
    *,
    expected_version: int = 1,
    default_factory: Callable[[], Any] = list,
    reject_future: bool = False,
    raise_on_read_error: bool = False,
) -> Any:
    """Read ``{"schema_version": N, key: payload}`` or migrate a legacy flat payload.

    Logs a warning when ``schema_version > expected_version`` (forward skew).
    When ``reject_future=True``, raises ``UnsupportedSchemaError`` so writers
    cannot silently downgrade future envelopes or drop unknown metadata (DEF-63).
    When ``raise_on_read_error=True``, raises ``StoreReadError`` on non-ENOENT
    ``OSError`` so writers never overwrite unreadable files with empty defaults.
    Quarantines corrupt JSON files via ``read_json()`` instead of wiping them.
    """
    target = Path(path)
    if raise_on_read_error:
        try:
            text = target.read_text(encoding="utf-8")
        except FileNotFoundError:
            return default_factory()
        except OSError as error:
            logger.warning("Could not read %s", target, exc_info=True)
            raise StoreReadError(f"Could not read {target.name}: {error}") from error
        except ValueError as error:
            quarantine(target, error)
            return default_factory()
        try:
            raw = json.loads(text)
        except ValueError as error:
            quarantine(target, error)
            return default_factory()
    else:
        raw = read_json(target, None)
    if raw is None:
        return default_factory()
    if isinstance(raw, dict) and "schema_version" in raw:
        raw_ver = raw.get("schema_version")
        if isinstance(raw_ver, bool) or not isinstance(raw_ver, int) or raw_ver < 0:
            ver = None
        else:
            ver = raw_ver
        if ver is None:
            logger.warning("Invalid schema_version in %s; refusing unsafe read.", target.name)
            if reject_future:
                raise UnsupportedSchemaError(f"Invalid schema_version in {target.name}")
            return default_factory()
        if ver > expected_version:
            logger.warning(
                "Store %s has newer schema_version=%d (expected <= %d); reading defensively.",
                target.name, ver, expected_version,
            )
            if reject_future:
                raise UnsupportedSchemaError(
                    f"Store {target.name} has newer schema_version={ver} (expected <= {expected_version})"
                )
        if key not in raw:
            logger.warning(
                "Store %s schema_version=%d missing expected field %r.",
                target.name, ver, key,
            )
            if reject_future:
                raise UnsupportedSchemaError(
                    f"Store {target.name} schema_version={ver} missing expected field {key!r}"
                )
            return default_factory()
        return raw.get(key)
    return raw


def write_versioned_json(
    path,
    key: str,
    payload: Any,
    *,
    schema_version: int = 1,
    indent: int | None = None,
) -> None:
    """Atomically persist ``{"schema_version": schema_version, key: payload}``.

    Uses a PID+thread-scoped temp file, flushes, fsyncs (ignoring only
    explicitly unsupported fsync errnos), and replaces atomically.
    """
    if isinstance(schema_version, bool) or not isinstance(schema_version, int) or schema_version < 0:
        raise ValueError(f"schema_version must be a non-negative int, got {schema_version!r}")
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    envelope = {"schema_version": schema_version, key: payload}
    tmp = target.with_name(f"{target.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(envelope, handle, ensure_ascii=False, indent=indent)
            handle.flush()
            try:
                os.fsync(handle.fileno())
            except OSError as err:
                if err.errno not in _UNSUPPORTED_FSYNC_ERRNOS:
                    raise
        os.replace(tmp, target)
    except Exception:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            logger.debug("Could not remove temp file %s", tmp, exc_info=True)
        raise
