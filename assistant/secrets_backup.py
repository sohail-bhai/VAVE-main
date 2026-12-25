"""Encrypted backup of the credential vault.

`data/secret.key` is deliberately kept outside the database, which means a
lost key file is a lost vault: every stored credential becomes unreadable.
This tool exports the key together with the encrypted secret rows into one
passphrase-protected bundle, so a reinstall or a dead drive is recoverable.

Export refuses when ``VAVE_SECRET_KEY`` supplies the effective key from the
environment: external key material is not copied into a bundle, and a bundle
carrying a different disk key would not open the vault. Restore likewise
refuses while an external key is configured, so it can never silently write a
key that does not match what the running app uses.

Secret values are never written in plaintext. Rows travel in their stored
encrypted form; validation decrypts them transiently only to verify the bundle
key matches and the ciphertext is intact. Legacy bundles may carry plaintext
``cloud_keys`` exported by an older version; restore encrypts those into the
restored vault as scoped rows and publishes only ``secret://`` references to
``config.local.json`` - never the plaintext key in a config file.

    python -m assistant.secrets_backup export --out backup.vault --passphrase "..."
    python -m assistant.secrets_backup verify --in backup.vault --passphrase "..."
    python -m assistant.secrets_backup restore --in backup.vault --passphrase "..." --yes

`restore` refuses to run without `--yes`, and refuses to replace an existing
key without `--force`. A destination that already holds vault rows under a
different or missing key is rejected before anything is written. See
docs/secrets-backup.md for the runbook.

In tests, pass data_dir (or set VAVE_DATA_DIR) to keep the real data
directory untouched.
"""

import argparse
import base64
import contextlib
import json
import logging
import os
import re
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

logger = logging.getLogger(__name__)

BACKUP_VERSION = 1

# The bundle's outer envelope. Version 1 bundles are a bare Fernet token keyed
# with one SHA-256 of the passphrase; version 2 carries its own random salt
# and PBKDF2 count, so two backups of the same vault never share a key and a
# stolen bundle costs a real amount of time per guess.
ENVELOPE_VERSION = 2
MIN_KDF_ITERATIONS = 100_000
MAX_KDF_ITERATIONS = 2_000_000

_NAME = re.compile(r"[A-Za-z0-9_.-]+")
_PROVIDER = re.compile(r"[a-z0-9_.-]+")
_SCOPE_PATTERN = re.compile(r"(?:\*|[A-Za-z0-9_.-]+(?:\.\*)?)")


def _legacy_passphrase_key(passphrase):
    """The pre-envelope key, kept only to read a version 1 bundle."""
    from assistant.control import secrets as secrets_module
    return secrets_module._legacy_key(passphrase)


def _seal(passphrase, payload):
    """Encrypt the inner bundle and wrap it with its PBKDF2 parameters."""
    from assistant.control import secrets as secrets_module
    salt = os.urandom(16)
    iterations = secrets_module.KDF_ITERATIONS
    token = Fernet(secrets_module.derive_key(passphrase, salt, iterations))
    return json.dumps({
        "envelope": ENVELOPE_VERSION,
        "kdf": {"algorithm": secrets_module.KDF_ALGORITHM,
                "iterations": iterations,
                "salt": base64.b64encode(salt).decode("ascii")},
        "payload": token.encrypt(payload).decode("ascii"),
    }).encode("utf-8")


def _unseal(passphrase, raw):
    """Decrypt a bundle, accepting both envelope versions."""
    from assistant.control import secrets as secrets_module
    try:
        envelope = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        envelope = None
    if isinstance(envelope, dict) and envelope.get("envelope") == ENVELOPE_VERSION:
        kdf = envelope.get("kdf") or {}
        try:
            salt = base64.b64decode(str(kdf["salt"]).encode("ascii"))
            iterations = int(kdf.get("iterations"))
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError("The bundle is corrupt.") from error
        # A bundle is a file a person was handed. One claiming a CPU-hour of
        # stretching, or none at all, is refused rather than obeyed.
        if not MIN_KDF_ITERATIONS <= iterations <= MAX_KDF_ITERATIONS:
            raise ValueError("The bundle asks for an unsupported key derivation.")
        token = str(envelope.get("payload") or "")
        try:
            return Fernet(secrets_module.derive_key(passphrase, salt,
                                                     iterations)).decrypt(
                token.encode("ascii"))
        except (InvalidToken, TypeError, ValueError) as error:
            raise ValueError("Wrong passphrase, or the bundle is corrupt.") from error
    if isinstance(envelope, dict):
        raise ValueError("Unsupported bundle version.")

    # A version 1 bundle: the whole file was one token under one SHA-256.
    try:
        return Fernet(_legacy_passphrase_key(passphrase)).decrypt(raw)
    except (InvalidToken, TypeError, ValueError) as error:
        raise ValueError("Wrong passphrase, or the bundle is corrupt.") from error


def _external_key_active():
    return bool(os.environ.get("VAVE_SECRET_KEY", "").strip())


def _cloud_keys():
    """Legacy plaintext cloud keys still present in config, if any.

    Migrated profiles keep provider keys as vault rows and ``cloud_api_keys``
    holds ``secret://`` references; those are already covered by the secret
    rows exported here, so references are not copied into the bundle.
    """
    from assistant import config
    from assistant.control.secrets import REFERENCE
    try:
        data = config.load_config()
    except Exception:
        return {}
    rows = data.get("cloud_api_keys")
    if not isinstance(rows, dict):
        return {}
    result = {}
    for name, value in rows.items():
        if not isinstance(name, str) or not _PROVIDER.fullmatch(name):
            continue
        if not isinstance(value, str):
            continue
        text = value.strip()
        if not text or REFERENCE.fullmatch(text):
            continue
        result[name] = text
    return result


def resolve_data_dir(data_dir=None):
    """The data directory this backup reads from or writes to."""
    override = data_dir or os.environ.get("VAVE_DATA_DIR")
    if override:
        return Path(override)
    from assistant import paths
    return paths.data_root()


def export_bundle(out_path, passphrase, data_dir=None):
    """Bundle secret.key plus the encrypted secret rows into one vault file."""
    if _external_key_active():
        raise ValueError(
            "VAVE_SECRET_KEY is set; external key material is not exported. "
            "Unset it to back up the file-key vault, or back up the external "
            "key separately.")
    base = resolve_data_dir(data_dir)
    key_path = base / "secret.key"
    if not key_path.exists():
        raise FileNotFoundError(f"No key file at {key_path}; nothing to back up.")
    key_bytes = key_path.read_bytes().strip()
    from assistant.control.secrets import is_fernet_key
    if not is_fernet_key(key_bytes):
        raise ValueError(f"The key file at {key_path} is not a valid Fernet key.")

    # A backup must not create the database it is reading. On a fresh install
    # there is simply nothing stored yet.
    db_path = base / "control.db"
    rows = []
    if db_path.exists():
        from assistant.control.store import ControlStore
        store = ControlStore(db_path)
        try:
            rows = store.list_secrets()
        finally:
            store.close()

    cloud_keys = _cloud_keys()
    bundle = {
        "version": BACKUP_VERSION,
        "exported_at": time.time(),
        "key": base64.b64encode(key_bytes).decode("ascii"),
        "cloud_keys": cloud_keys,
        "secrets": [
            {
                "name": row["name"],
                "ciphertext": row["ciphertext"],
                "description": row.get("description", "") or "",
                "allowed_capabilities": row.get("allowed_capabilities", "") or "",
                "created_at": row.get("created_at", 0.0),
                "updated_at": row.get("updated_at", 0.0),
            }
            for row in rows
        ],
    }
    payload = _seal(passphrase, json.dumps(bundle).encode("utf-8"))
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(payload)
    return {"path": str(out), "secrets": len(rows),
            "cloud_keys": len(cloud_keys)}


def _read_bundle(bundle_path, passphrase):
    payload = _unseal(passphrase, Path(bundle_path).read_bytes())
    try:
        bundle = json.loads(payload.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as error:
        raise ValueError("The bundle is corrupt.") from error
    if not isinstance(bundle, dict) or bundle.get("version") != BACKUP_VERSION:
        raise ValueError("Unsupported bundle version.")
    if "key" not in bundle or "secrets" not in bundle:
        raise ValueError("The bundle is corrupt.")
    return bundle


def _validate_scope(scope, name):
    if scope is None:
        return ""
    if not isinstance(scope, str):
        raise ValueError(f"Secret row {name!r} has an invalid scope.")
    parts = [part.strip() for part in scope.split(",") if part.strip()]
    for part in parts:
        if not _SCOPE_PATTERN.fullmatch(part):
            raise ValueError(f"Secret row {name!r} has an invalid scope.")
    return ",".join(parts)


def _validate_bundle(bundle):
    """Validate bundle shape, key, rows, scopes and legacy cloud keys.

    Returns (key_bytes, secret_rows, cloud_keys). Any mismatch or malformed
    row raises ValueError before a caller is allowed to write anything.
    """
    from assistant.control.secrets import is_fernet_key
    try:
        key_bytes = base64.b64decode(str(bundle.get("key") or "").encode("ascii"),
                                     validate=True)
    except (ValueError, TypeError) as error:
        raise ValueError("The bundle key is not valid base64.") from error
    if not is_fernet_key(key_bytes):
        raise ValueError("The bundle key is not a valid Fernet key.")
    try:
        fernet = Fernet(key_bytes)
    except ValueError as error:
        raise ValueError("The bundle key is not a valid Fernet key.") from error

    raw_rows = bundle.get("secrets")
    if not isinstance(raw_rows, list):
        raise ValueError("The bundle secret rows are invalid.")
    rows = []
    seen = set()
    for raw in raw_rows:
        if not isinstance(raw, dict):
            raise ValueError("The bundle secret rows are invalid.")
        name = raw.get("name")
        if not isinstance(name, str) or not _NAME.fullmatch(name):
            raise ValueError("The bundle contains a secret row with an invalid name.")
        if name in seen:
            raise ValueError(f"The bundle contains duplicate secret row {name!r}.")
        seen.add(name)
        ciphertext = raw.get("ciphertext")
        if not isinstance(ciphertext, str) or not ciphertext:
            raise ValueError(f"The bundle secret row {name!r} has no ciphertext.")
        try:
            fernet.decrypt(ciphertext.encode("ascii"))
        except (InvalidToken, UnicodeEncodeError, TypeError, ValueError) as error:
            raise ValueError(
                f"The bundle secret row {name!r} does not match the bundle key.") from error
        description = raw.get("description", "")
        if description is None:
            description = ""
        if not isinstance(description, str):
            raise ValueError(f"The bundle secret row {name!r} has an invalid description.")
        scope = _validate_scope(raw.get("allowed_capabilities", ""), name)
        created_at = raw.get("created_at", 0.0)
        updated_at = raw.get("updated_at", 0.0)
        try:
            created_at = float(created_at or 0.0)
            updated_at = float(updated_at or 0.0)
        except (TypeError, ValueError) as error:
            raise ValueError(f"The bundle secret row {name!r} has invalid timestamps.") from error
        rows.append({
            "name": name,
            "ciphertext": ciphertext,
            "description": description,
            "allowed_capabilities": scope,
            "created_at": created_at,
            "updated_at": updated_at,
        })

    raw_cloud = bundle.get("cloud_keys")
    if raw_cloud is None:
        raw_cloud = {}
    if not isinstance(raw_cloud, dict):
        raise ValueError("The bundle cloud keys are invalid.")
    cloud = {}
    for provider, value in raw_cloud.items():
        if not isinstance(provider, str) or not _PROVIDER.fullmatch(provider):
            raise ValueError("The bundle contains an invalid cloud provider name.")
        if not isinstance(value, str):
            raise ValueError(f"The bundle cloud key for {provider!r} is invalid.")
        text = value.strip()
        if not text:
            continue
        if "secret://" in text:
            raise ValueError(f"The bundle cloud key for {provider!r} is a reference, not a legacy key.")
        cloud[provider] = text
    return key_bytes, rows, cloud


def verify_bundle(bundle_path, passphrase):
    """Decrypt and describe a bundle. Never writes anything."""
    bundle = _read_bundle(bundle_path, passphrase)
    _key_bytes, rows, cloud = _validate_bundle(bundle)
    return {
        "version": bundle["version"],
        "exported_at": bundle.get("exported_at", 0.0),
        "secrets": len(rows),
        "names": sorted(row["name"] for row in rows),
        "cloud_keys": len(cloud),
        "cloud_providers": sorted(cloud),
        "scopes": {row["name"]: row["allowed_capabilities"] for row in rows},
    }


def _existing_secret_rows(db_path):
    if not db_path.exists():
        return []
    try:
        with contextlib.closing(sqlite3.connect(str(db_path))) as database:
            found = database.execute(
                "SELECT name, ciphertext FROM sqlite_master "
                "WHERE type='table' AND name='secrets'").fetchone()
            if found is None:
                return []
            columns = [row[1] for row in database.execute("PRAGMA table_info(secrets)")]
            if "name" not in columns or "ciphertext" not in columns:
                return []
            return [dict(zip(("name", "ciphertext"), row)) for row in
                    database.execute("SELECT name, ciphertext FROM secrets")]
    except sqlite3.Error as error:
        raise ValueError("The destination vault database is unreadable.") from error


def _atomic_write_key(key_path, key_bytes):
    key_path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".secret-key-", dir=str(key_path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(key_bytes)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, key_path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    try:
        key_path.chmod(0o600)
    except OSError:
        logger.warning("Could not restrict permissions on the restored key file")


def _write_rows_transactional(db_path, rows):
    from assistant.control.store import ControlStore
    store = ControlStore(db_path)
    try:
        with store._lock:
            connection = store._connection
            try:
                for row in rows:
                    connection.execute(
                        "INSERT INTO secrets (name, ciphertext, description, "
                        "allowed_capabilities, created_at, updated_at) "
                        "VALUES (?, ?, ?, ?, ?, ?) "
                        "ON CONFLICT(name) DO UPDATE SET ciphertext=excluded.ciphertext, "
                        "description=excluded.description, "
                        "allowed_capabilities=excluded.allowed_capabilities, "
                        "updated_at=excluded.updated_at",
                        (row["name"], row["ciphertext"], row["description"],
                         row["allowed_capabilities"], row["created_at"],
                         row["updated_at"]),
                    )
                connection.commit()
            except BaseException:
                connection.rollback()
                raise
    finally:
        store.close()


def _restore_rows_snapshot(db_path, rows, existed):
    if not existed:
        for suffix in ("", "-wal", "-shm"):
            try:
                Path(str(db_path) + suffix).unlink()
            except FileNotFoundError:
                logger.debug("Restored database file already removed")
            except OSError:
                logger.warning("Could not remove restored database file")
        return
    try:
        from assistant.control.store import ControlStore
        store = ControlStore(db_path)
        try:
            with store._lock:
                connection = store._connection
                try:
                    connection.execute("DELETE FROM secrets")
                    for row in rows:
                        connection.execute(
                            "INSERT INTO secrets (name, ciphertext, description, "
                            "allowed_capabilities, created_at, updated_at) "
                            "VALUES (?, ?, ?, ?, ?, ?)",
                            (row["name"], row["ciphertext"],
                             row.get("description", ""),
                             row.get("allowed_capabilities", ""),
                             row.get("created_at", 0.0),
                             row.get("updated_at", 0.0)),
                        )
                    connection.commit()
                except BaseException:
                    connection.rollback()
        finally:
            store.close()
    except Exception as error:
        logger.warning("Could not restore secret rows after a failed restore (%s)",
                       type(error).__name__)


def _publish_cloud_refs(refs):
    """Merge vault references for restored legacy cloud keys into local config."""
    from assistant import config
    from assistant.filelock import hold
    primary_path = Path(config.CONFIG_FILE)
    local_path = Path(config.LOCAL_CONFIG_FILE)
    with config._write_lock(), hold(str(local_path) + ".lock"):
        primary = config._read_json_object(primary_path) if primary_path.exists() else {}
        local = config._read_json_object(local_path) if local_path.exists() else {}
        existing_primary = primary.get("cloud_api_keys")
        existing_local = local.get("cloud_api_keys")
        merged = {}
        if isinstance(existing_primary, dict):
            merged.update(existing_primary)
        if isinstance(existing_local, dict):
            merged.update(existing_local)
        merged.update(refs)
        local["cloud_api_keys"] = merged
        local, _ = config.validate_config(local)
        config._atomic_write_text(local_path, json.dumps(local, indent=4),
                                  ".config-local.")
        config.reset_config_cache()


def restore_bundle(bundle_path, passphrase, data_dir=None, yes=False, force=False):
    """Write the key and secret rows back. Explicit flags only, no surprises."""
    if not yes:
        raise PermissionError("Refusing to overwrite credentials without --yes.")
    if _external_key_active():
        raise ValueError(
            "VAVE_SECRET_KEY is set; unset the external key before restoring "
            "a vault key from a bundle.")
    bundle = _read_bundle(bundle_path, passphrase)
    key_bytes, rows, cloud = _validate_bundle(bundle)
    base = resolve_data_dir(data_dir)
    key_path = base / "secret.key"
    db_path = base / "control.db"
    existing_key = key_path.read_bytes().strip() if key_path.exists() else None
    if existing_key is not None and not force:
        raise FileExistsError(
            f"A key already exists at {key_path}; pass --force to replace it.")
    existing_rows = _existing_secret_rows(db_path)
    if existing_rows:
        if existing_key is None:
            raise ValueError(
                "Destination database already holds secrets but no key file; "
                "refusing to restore over it.")
        if existing_key != key_bytes:
            raise ValueError(
                "Destination vault uses a different key; refusing to replace "
                "it and strand existing secrets.")
        try:
            existing_fernet = Fernet(existing_key)
            for row in existing_rows:
                existing_fernet.decrypt(str(row["ciphertext"]).encode("ascii"))
        except (InvalidToken, UnicodeEncodeError, TypeError, ValueError) as error:
            raise ValueError(
                "Destination vault database does not match its key; refusing "
                "to restore over it.") from error

    from assistant.control.secrets import (
        CLOUD_MAP_PREFIX, CLOUD_MAP_SCOPE, SecretStore)
    planned_rows = list(rows)
    by_name = {row["name"]: row for row in planned_rows}
    cloud_refs = {}
    for provider, value in sorted(cloud.items()):
        name = CLOUD_MAP_PREFIX + provider
        existing = by_name.get(name)
        if existing is not None:
            try:
                plaintext = Fernet(key_bytes).decrypt(
                    existing["ciphertext"].encode("ascii")).decode("utf-8")
            except (InvalidToken, UnicodeDecodeError, UnicodeEncodeError, ValueError) as error:
                raise ValueError(f"Stored secret row {name!r} conflicts with its bundle cloud key.") from error
            if plaintext != value:
                raise ValueError(
                    f"Bundle cloud key for {provider!r} conflicts with stored "
                    f"secret row {name!r}.")
        else:
            ciphertext = Fernet(key_bytes).encrypt(value.encode("utf-8")).decode("ascii")
            latest = max((row["updated_at"] for row in planned_rows), default=0.0)
            new_row = {
                "name": name,
                "ciphertext": ciphertext,
                "description": "Imported legacy cloud credential.",
                "allowed_capabilities": CLOUD_MAP_SCOPE,
                "created_at": latest,
                "updated_at": latest,
            }
            planned_rows.append(new_row)
            by_name[name] = new_row
        cloud_refs[provider] = f"secret://{name}"

    # Check legacy cloud references against existing config before any write.
    if cloud_refs:
        from assistant import config
        layers = []
        for path in (Path(config.CONFIG_FILE), Path(config.LOCAL_CONFIG_FILE)):
            if path.exists():
                try:
                    raw = config._read_json_object(path)
                except Exception as error:
                    raise ValueError("Active configuration is unreadable; refusing to restore.") from error
                cloud_existing = raw.get("cloud_api_keys")
                if isinstance(cloud_existing, dict):
                    layers.append(cloud_existing)
        for mapping in layers:
            for provider, ref in cloud_refs.items():
                existing_value = mapping.get(provider)
                if not existing_value:
                    continue
                if isinstance(existing_value, str) and (
                        existing_value == ref or existing_value.strip() == cloud[provider]):
                    continue
                raise ValueError(
                    f"Configuration already has a different cloud credential "
                    f"for {provider!r}; refusing to overwrite it.")

    base.mkdir(parents=True, exist_ok=True)
    db_existed = db_path.exists()
    try:
        _atomic_write_key(key_path, key_bytes)
        _write_rows_transactional(db_path, planned_rows)
        # Verify the restored vault reopens and decrypts what the bundle held.
        from assistant.control.store import ControlStore
        check_store = ControlStore(db_path)
        try:
            check_vault = SecretStore(check_store, key=key_bytes)
            for row in rows:
                check_vault.reveal(row["name"], capability="*")
            for provider, value in cloud.items():
                expected = cloud[provider]
                if check_vault.reveal(CLOUD_MAP_PREFIX + provider,
                                      capability="model.cloud.chat") != expected:
                    raise ValueError("Restored cloud credential failed verification.")
        finally:
            check_store.close()
        if cloud_refs:
            _publish_cloud_refs(cloud_refs)
    except BaseException:
        _restore_rows_snapshot(db_path, existing_rows, db_existed)
        try:
            if existing_key is None:
                key_path.unlink(missing_ok=True)
            else:
                _atomic_write_key(key_path, existing_key)
        except OSError:
            logger.warning("Could not roll back the key file after a failed restore")
        raise
    return {"path": str(key_path), "secrets": len(rows),
            "cloud_keys": len(cloud_refs)}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Back up or restore the assistant credential vault.")
    sub = parser.add_subparsers(dest="command", required=True)

    exp = sub.add_parser("export", help="Write an encrypted bundle of the key and vault.")
    exp.add_argument("--out", required=True)
    exp.add_argument("--passphrase", required=True)
    exp.add_argument("--data-dir", default="")

    ver = sub.add_parser("verify", help="Decrypt and describe a bundle without writing.")
    ver.add_argument("--in", dest="bundle", required=True)
    ver.add_argument("--passphrase", required=True)

    res = sub.add_parser("restore", help="Write the key and vault back from a bundle.")
    res.add_argument("--in", dest="bundle", required=True)
    res.add_argument("--passphrase", required=True)
    res.add_argument("--data-dir", default="")
    res.add_argument("--yes", action="store_true",
                     help="Required: acknowledge overwriting credentials.")
    res.add_argument("--force", action="store_true",
                     help="Required when a key file already exists.")

    args = parser.parse_args(argv)
    try:
        if args.command == "export":
            result = export_bundle(args.out, args.passphrase, args.data_dir or None)
            print(f"Exported {result['secrets']} secret(s) and "
                  f"{result['cloud_keys']} cloud key(s) to {result['path']}.")
        elif args.command == "verify":
            info = verify_bundle(args.bundle, args.passphrase)
            names = ", ".join(info["names"]) if info["names"] else "(none)"
            print(f"Bundle v{info['version']}: {info['secrets']} secret(s): {names}.")
            print(f"Cloud keys: {info['cloud_keys']} "
                  f"({', '.join(info['cloud_providers']) or 'none'}).")
        elif args.command == "restore":
            result = restore_bundle(args.bundle, args.passphrase,
                                    args.data_dir or None, yes=args.yes, force=args.force)
            print(f"Restored {result['secrets']} secret(s) and "
                  f"{result['cloud_keys']} cloud key(s); key at {result['path']}.")
    except (FileNotFoundError, ValueError, PermissionError, FileExistsError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
