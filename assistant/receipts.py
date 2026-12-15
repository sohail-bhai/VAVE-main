"""Receipts for actions that can honestly be reversed, kept across restarts.

`assistant.undo` holds a callable that reverses the last thing *this process*
did. That is useless the moment VAVE restarts - which is exactly when a user
notices "I did not mean to clear my notes". A receipt is the durable form: the
file's previous content, recorded before the change, applied by `undo`.

Only actions with a real inverse get one. A sent email does not, and nothing
here pretends otherwise.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import threading
import time
from pathlib import Path

logger = logging.getLogger(__name__)

KEEP = 25
MAX_AGE_SECONDS = 24 * 3600
MAX_FILE_BYTES = 500_000
_lock = threading.RLock()


def _path(directory=None) -> Path:
    """The receipt file for one runtime folder.

    A caller that already resolved a profile (notes, when `vave_data_dir` or
    VAVE_DATA_DIR points elsewhere) passes it, so the receipt lands beside the
    file it protects instead of in a folder that has nothing to do with it.
    """
    if directory is not None:
        return Path(directory) / "receipts.jsonl"
    from assistant.memory import get_data_dir

    return get_data_dir() / "receipts.jsonl"


def _read(directory=None) -> list:
    try:
        text = _path(directory).read_text(encoding="utf-8")
    except OSError:
        return []
    rows = []
    for line in text.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue  # one torn line must not hide the rest
        if isinstance(row, dict) and row.get("kind"):
            rows.append(row)
    return rows


def _write(rows, directory=None) -> None:
    path = _path(directory)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text(
            "".join(json.dumps(row) + "\n" for row in rows[-KEEP:]),
            encoding="utf-8")
        os.replace(temporary, path)
    except OSError:
        pass


def record_restore_file(path, description="", directory=None) -> None:
    """Remember a text file's contents before something changes it.

    Stored as text, not a hash: the point is to be able to put the file back.
    A binary, non-regular path, or a file too large to hold in the ledger is
    never given a `"before": None` receipt, because that marker means the file
    did not exist beforehand and undo would delete it.
    """
    target = Path(path)
    existed = target.exists()
    before = None
    if existed:
        try:
            if not target.is_file() or target.stat().st_size > MAX_FILE_BYTES:
                return
            before = target.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return
    entry = {
        "kind": "restore_file",
        "path": str(target),
        "before": before,
        "existed": existed,
        "description": str(description or f"the change to {target.name}"),
        "at": time.time(),
    }
    if directory is not None:
        entry["directory"] = str(directory)
    with _lock:
        rows = _read(directory)
        rows.append(entry)
        _write(rows, directory)
    try:
        from assistant.undo import announce
        announce(entry["description"])
    except Exception:
        logger.debug("Undo announcement failed; the receipt is already saved.",
                     exc_info=True)


def record_move(source, destination, description="", directory=None):
    """Remember a move so undo can put the file back where it was.

    Recorded before the file moves: if the process stops between the move and
    the next line, the receipt already exists and undo can still put it back.
    Returns the receipt's timestamp so the caller can discard it on failure.
    """
    at = time.time()
    entry = {
        "kind": "move_file",
        "path": str(source),
        "destination": str(destination),
        "description": str(description or f"moving {Path(str(source)).name}"),
        "at": at,
    }
    if directory is not None:
        entry["directory"] = str(directory)
    with _lock:
        rows = _read(directory)
        rows.append(entry)
        _write(rows, directory)
    return at


def discard(at, directory=None) -> None:
    """Remove one receipt whose action did not happen after all."""
    with _lock:
        rows = [row for row in _read(directory) if row.get("at") != at]
        _write(rows, directory)


def recent(directory=None) -> list:
    """Unexpired receipts, newest last."""
    cutoff = time.time() - MAX_AGE_SECONDS
    with _lock:
        return [row for row in _read(directory)
                if float(row.get("at", 0) or 0) >= cutoff]


def latest(directory=None):
    rows = recent(directory)
    return rows[-1] if rows else None


def _apply_restore_file(entry):
    target = Path(str(entry.get("path") or ""))
    if not target.name:
        return False, "the receipt does not name a file"
    before = entry.get("before")
    try:
        if before is None:
            if entry.get("existed") is True:
                return False, f"previous contents of {target.name} were not saved"
            if target.exists():
                target.unlink()
            return True, f"removed {target.name}"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(str(before), encoding="utf-8")
        return True, f"restored {target.name}"
    except OSError as error:
        return False, f"could not restore {target.name}: {error}"


def _apply_move_file(entry):
    source = Path(str(entry.get("path") or ""))
    destination = Path(str(entry.get("destination") or ""))
    if not destination.exists():
        return False, f"could not move {destination.name} back: it is not there"
    if source.exists():
        return False, f"could not move {destination.name} back: {source.name} is there"
    try:
        source.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(destination), str(source))
        return True, f"moved {destination.name} back to {source.parent.name}"
    except OSError as error:
        return False, f"could not move {destination.name} back: {error}"


_KINDS = {"restore_file": _apply_restore_file, "move_file": _apply_move_file}


def undo_last(directory=None):
    """Apply the newest receipt. Returns (ok, sentence).

    The receipt is consumed on success so the same undo cannot run twice; a
    failure keeps it, because the user may fix the cause (a locked file) and
    try again.
    """
    with _lock:
        entry = latest(directory)
        if not entry:
            return False, ""
        handler = _KINDS.get(str(entry.get("kind")))
        if handler is None:
            return False, f"no undo is available for {entry.get('kind')}"
        folder = directory if directory is not None else entry.get("directory")
        ok, detail = handler(entry)
        if ok:
            rows = [row for row in _read(folder)
                    if not (row.get("at") == entry.get("at")
                            and row.get("path") == entry.get("path"))]
            _write(rows, folder)
        description = str(entry.get("description") or "the last change")
        return ok, detail + f" ({description})"


def clear(directory=None) -> None:
    """Tests only."""
    with _lock:
        _write([], directory)
