"""Back up the whole data folder, not one store at a time.

``secrets_backup`` covers the credential vault; everything else under ``data/``
- the journal, tasks, approvals, memory, notes, telemetry - had no copy story
at all. This zips the folder into one timestamped archive so "move to a new
machine" and "I broke a JSON file" are recoverable.

    python -m assistant.data_backup                 # data/backups/data-<stamp>.zip
    python -m assistant.data_backup --out copy.zip
    python -m assistant.data_backup --list
    python -m assistant.data_backup --restore copy.zip --into data-new

The archive holds the profile's ordinary state: notes, tasks, approvals and the
journal. It excludes the vault key (``secret.key``), the vault's encrypted rows,
credential-bearing raw files (OAuth token/credentials files, ``config.local.json``)
and the browser profile (Phase 2G D6/L8), so losing an archive does not hand
over the credentials. Credentials are recovered separately from the encrypted
bundle written by ``python -m assistant.secrets_backup export``; an ordinary
archive alone cannot reveal or re-enable them. The control database is copied
through SQLite's own backup API while VAVE is running, so a write in progress
cannot leave a half-copied ``control.db`` in the archive.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
import uuid
import zipfile
from pathlib import Path

DEFAULT_KEEP = 5

# Rebuilt on next use or secret/corrupt residue; never worth archiving in ordinary bundles.
_SKIP_SUFFIXES = (".tmp", ".wal", ".shm", ".partial", ".vault", ".corrupt", ".bad", ".pem", ".key")
_SKIP_NAMES = {"startup.json", ".vave-voice.lock", ".vave-gui.lock",
               ".vave-server.lock", "secret.key", "config.local.json",
               "credentials.json", "token.json", "token_workspace.json",
               "push_subscriptions.json", ".env"}
_SQLITE_SUFFIXES = (".db", ".db3", ".sqlite", ".sqlite3")
_SKIP_DIRS = {"browser_profile"}
_VAULT_TABLES = ("secret_recovery", "secrets")


def data_dir() -> Path:
    """The profile VAVE keeps its state in - the same resolution the notes
    and eval paths use. It used to ignore the `vave_data_dir` setting, so a
    configured profile was backed up under the wrong root."""
    from assistant import paths
    return paths.data_dir()


def _is_skippable(path: Path, root: Path) -> bool:
    name = path.name
    lower = name.lower()
    if (name in _SKIP_NAMES or lower in _SKIP_NAMES
            or lower.endswith(_SKIP_SUFFIXES)
            or lower.startswith(".env.")
            or (lower.startswith("token_") and lower.endswith(".json"))
            or (lower.startswith("client_secret") and lower.endswith(".json"))
            or ".bad" in lower
            or (lower.startswith("config.pre-import.") and lower.endswith(".bak"))):
        return True
    try:
        parts = path.relative_to(root).parts
    except (ValueError, IndexError):
        return True
    if not parts or parts[0] == "backups":
        return True
    return any(part in _SKIP_DIRS for part in parts)


def _scrub_vault_rows(database: Path) -> None:
    """Remove encrypted vault rows from an ordinary archive snapshot.

    The archive carries no key, so restored vault rows could never be decrypted
    and would block a fresh key for the restored profile. The vault is backed
    up and restored only through the encrypted ``secrets_backup`` bundle.
    """
    try:
        with contextlib.closing(sqlite3.connect(str(database))) as conn:
            tables = {row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            for table in _VAULT_TABLES:
                if table in tables:
                    conn.execute(f"DELETE FROM {table}")
            conn.commit()
    except sqlite3.Error as error:
        raise OSError(f"could not remove vault rows from {database.name}: {error}") from error


def _snapshot_sqlite(source: Path, target: Path) -> None:
    """Copy a live SQLite database. Raises OSError naming the store on failure.

    The live file is never copied directly: a raw copy taken during a write
    can be torn, so a store that cannot be snapshotted fails the whole backup.
    """
    try:
        with contextlib.closing(sqlite3.connect(str(source))) as src, \
                contextlib.closing(sqlite3.connect(str(target))) as dst:
            src.backup(dst)
    except (sqlite3.Error, OSError) as error:
        raise OSError(f"could not snapshot {source.name}: {error}") from error


def _publish(partial: Path, target: Path) -> None:
    """Rename a finished archive into place, but only if it reads back whole.

    A damaged archive under a real name would be counted by _prune and could
    push out an older good one, so a failure deletes the partial instead.
    """
    try:
        with zipfile.ZipFile(partial) as archive:
            if archive.testzip() is not None:
                raise OSError("an entry is damaged")
            json.loads(archive.read("backup-manifest.json"))
    except (zipfile.BadZipFile, KeyError, ValueError, OSError) as error:
        raise OSError(f"backup did not verify: {error}") from error
    _replace_retry(partial, target)


def _replace_retry(partial: Path, target: Path) -> None:
    """os.replace, retrying the transient denial Windows gives a rename that
    races another backup publishing to the same name: two backups finishing
    together would otherwise leave the unlucky one failing after doing all
    the work, and "the last verified publish wins" would not be true."""
    last_error = None
    for attempt in range(6):
        try:
            os.replace(partial, target)
            return
        except PermissionError as error:
            last_error = error
            time.sleep(0.05 * (attempt + 1))
    raise last_error


def create(out=None, root=None, keep=DEFAULT_KEEP) -> Path:
    """Write one archive and return its path.

    ``root`` defaults to the data folder; ``out`` may be a file or a folder.
    Old archives in the default backup folder are pruned to ``keep``.
    """
    root = Path(root) if root is not None else data_dir()
    if not root.is_dir():
        raise FileNotFoundError(f"no data folder at {root}")

    stamp = time.strftime("%Y%m%d-%H%M%S")
    if out is None:
        target = root / "backups" / f"data-{stamp}.zip"
    else:
        target = Path(out)
        if target.is_dir() or not target.suffix:
            target = target / f"data-{stamp}.zip"
    target.parent.mkdir(parents=True, exist_ok=True)
    # Written beside the target and renamed only once it verifies, so a failed
    # run leaves the last good archive untouched. The staging name carries the
    # PID and a nonce so two backups at the same destination cannot clobber
    # each other's half-written archive; when they finish together the last
    # verified publish wins and both are whole archives.
    partial = target.with_name(
        f".{target.name}.{os.getpid()}-{uuid.uuid4().hex[:8]}.partial")
    partial.unlink(missing_ok=True)
    try:
        _write_archive(partial, root)
        _publish(partial, target)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    if out is None and keep:
        _prune(target.parent, keep)
    return target


def _write_archive(partial: Path, root: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="vave-backup-") as scratch:
        scratch = Path(scratch)
        with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as archive:
            manifest = {"created": time.time(), "root": str(root), "files": []}
            for path in sorted(root.rglob("*")):
                if not path.is_file() or _is_skippable(path, root):
                    continue
                relative = path.relative_to(root)
                if path.suffix.lower() in _SQLITE_SUFFIXES:
                    copy = scratch / f"{len(manifest['files'])}-{relative.name}"
                    _snapshot_sqlite(path, copy)
                    _scrub_vault_rows(copy)
                    archive.write(copy, str(relative).replace("\\", "/"))
                    manifest["files"].append({"name": str(relative),
                                              "bytes": copy.stat().st_size})
                    continue
                archive.write(path, str(relative).replace("\\", "/"))
                try:
                    manifest["files"].append({"name": str(relative),
                                              "bytes": path.stat().st_size})
                except OSError:
                    manifest["files"].append({"name": str(relative), "bytes": 0})
            archive.writestr("backup-manifest.json", json.dumps(manifest, indent=2))


def _prune(folder: Path, keep: int) -> None:
    archives = sorted(folder.glob("data-*.zip"), key=lambda p: p.stat().st_mtime,
                      reverse=True)
    for old in archives[keep:]:
        try:
            old.unlink()
        except OSError:
            pass


def list_archives(root=None):
    folder = (Path(root) if root is not None else data_dir()) / "backups"
    if not folder.is_dir():
        return []
    return sorted(folder.glob("data-*.zip"), key=lambda p: p.stat().st_mtime,
                  reverse=True)


def restore(archive, into) -> list:
    """Unpack an archive into a new folder, checking it before anything appears.

    Refuses a folder that already has files, a damaged archive, unsafe member
    names, a manifest that lists files the archive lacks, and any database that
    fails SQLite's integrity check. Everything is unpacked into a staging folder
    first, so a failed restore leaves nothing at ``into``.
    """
    archive, into = Path(archive), Path(into)
    if into.exists() and (not into.is_dir() or any(into.iterdir())):
        raise FileExistsError(f"{into} already has files; restore into a new folder")
    staging = into.with_name(into.name + ".restoring")
    shutil.rmtree(staging, ignore_errors=True)
    try:
        with zipfile.ZipFile(archive) as zf:
            damaged = zf.testzip()
            if damaged is not None:
                raise OSError(f"archive is damaged at {damaged}")
            try:
                manifest = json.loads(zf.read("backup-manifest.json"))
                listed = {str(entry["name"]).replace("\\", "/") for entry in manifest["files"]}
            except (KeyError, TypeError, ValueError) as error:
                raise OSError(f"archive has no readable manifest: {error}") from error
            staging.mkdir(parents=True)
            root = staging.resolve()
            for info in zf.infolist():
                if info.filename == "backup-manifest.json":
                    continue
                if info.is_dir():
                    continue
                # Refuse Unix symlink entries so restore cannot plant links outside root (DEF-78).
                if (info.external_attr >> 16) & 0o170000 == 0o120000:
                    raise OSError(f"symlink not allowed in archive: {info.filename}")
                dest = (staging / info.filename).resolve()
                if Path(info.filename).is_absolute() or not dest.is_relative_to(root):
                    raise OSError(f"unsafe path in archive: {info.filename}")
                dest.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as source, dest.open("wb") as target:
                    shutil.copyfileobj(source, target)

        present = {p.relative_to(staging).as_posix() for p in staging.rglob("*") if p.is_file()}
        missing = listed - present
        if missing:
            raise OSError(f"archive is missing listed files: {sorted(missing)}")
        for db in staging.rglob("*"):
            if not db.is_file() or db.suffix.lower() not in _SQLITE_SUFFIXES:
                continue
            try:
                with contextlib.closing(sqlite3.connect(str(db))) as conn:
                    verdict = conn.execute("pragma integrity_check").fetchone()[0]
            except sqlite3.Error as error:
                verdict = str(error)
            if verdict != "ok":
                raise OSError(f"{db.name} failed its integrity check: {verdict}")
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    if into.exists():
        into.rmdir()
    staging.rename(into)
    return sorted(listed)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", help="archive path, or folder for the archive")
    parser.add_argument("--root", help="data folder to back up")
    parser.add_argument("--keep", type=int, default=DEFAULT_KEEP,
                        help=f"how many archives to keep (default {DEFAULT_KEEP})")
    parser.add_argument("--list", action="store_true",
                        help="list existing archives and exit")
    parser.add_argument("--restore", metavar="ARCHIVE",
                        help="unpack ARCHIVE into --into after checking it")
    parser.add_argument("--into", help="new folder to restore into (with --restore)")
    args = parser.parse_args(argv)

    if args.restore:
        if not args.into:
            parser.error("--restore needs --into FOLDER")
        try:
            files = restore(args.restore, args.into)
        except (OSError, zipfile.BadZipFile) as error:
            print(f"Could not restore: {error}", file=sys.stderr)
            return 1
        print(f"Restored {len(files)} files into {args.into}")
        return 0

    if args.list:
        archives = list_archives(args.root)
        if not archives:
            print("No backups yet.")
            return 0
        for archive in archives:
            size = archive.stat().st_size / 1024
            print(f"  {archive}  ({size:.0f} KB)")
        return 0

    try:
        target = create(out=args.out, root=args.root, keep=args.keep)
    except (OSError, FileNotFoundError) as error:
        print(f"Could not back up: {error}", file=sys.stderr)
        return 1
    print(f"Backed up to {target} ({target.stat().st_size / 1024:.0f} KB)")
    with zipfile.ZipFile(target) as zf:
        if "secret.key" in zf.namelist():
            print("Note: this archive contains secret.key. Anyone with it can read the vault; keep it private.")
        else:
            print("Note: the vault key, vault rows, push subscriptions, OAuth files, "
                  "pre-import config backups, .vault bundles, and corrupt residue are "
                  "excluded from this archive. Recover credentials from the encrypted "
                  "bundle made by `python -m assistant.secrets_backup export`.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
