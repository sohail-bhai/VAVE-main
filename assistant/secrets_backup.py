"""Encrypted backup of the credential vault.

`data/secret.key` is deliberately kept outside the database, which means a
lost key file is a lost vault: every stored credential becomes unreadable.
This tool exports the key together with the encrypted secret rows into one
passphrase-protected bundle, so a reinstall or a dead drive is recoverable.

Nothing here ever decrypts a secret value. The rows travel in their stored
(encrypted) form; the bundle only re-keys the package. The free cloud brain's
per-provider keys live in `config.local.json` rather than the vault, so they
are copied into the same encrypted bundle; otherwise a reinstall would lose
every provider key while the backup claimed to be complete.

    python -m assistant.secrets_backup export --out backup.vault --passphrase "..."
    python -m assistant.secrets_backup verify --in backup.vault --passphrase "..."
    python -m assistant.secrets_backup restore --in backup.vault --passphrase "..." --yes

`restore` refuses to run without `--yes`, and refuses to replace an existing
key without `--force`. See docs/secrets-backup.md for the runbook.

In tests, pass data_dir (or set VAVE_DATA_DIR) to keep the real data
directory untouched.
"""

import argparse
import base64
import json
import os
import sys
import time
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

BACKUP_VERSION = 1

# The bundle's outer envelope. Version 1 bundles are a bare Fernet token keyed
# with one SHA-256 of the passphrase; version 2 carries its own random salt
# and PBKDF2 count, so two backups of the same vault never share a key and a
# stolen bundle costs a real amount of time per guess.
ENVELOPE_VERSION = 2
MIN_KDF_ITERATIONS = 100_000
MAX_KDF_ITERATIONS = 2_000_000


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


def _cloud_keys():
    """The cloud brain's per-provider keys, which live outside the vault."""
    from assistant import config
    try:
        data = config.load_config()
    except Exception:
        return {}
    rows = data.get("cloud_api_keys")
    if not isinstance(rows, dict):
        return {}
    return {str(name): str(value) for name, value in rows.items()
            if str(value or "").strip()}


def resolve_data_dir(data_dir=None):
    """The data directory this backup reads from or writes to."""
    override = data_dir or os.environ.get("VAVE_DATA_DIR")
    if override:
        return Path(override)
    from assistant import paths
    return paths.data_root()


def export_bundle(out_path, passphrase, data_dir=None):
    """Bundle secret.key plus the encrypted secret rows into one vault file."""
    base = resolve_data_dir(data_dir)
    key_path = base / "secret.key"
    if not key_path.exists():
        raise FileNotFoundError(f"No key file at {key_path}; nothing to back up.")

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
        "key": base64.b64encode(key_path.read_bytes()).decode("ascii"),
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


def verify_bundle(bundle_path, passphrase):
    """Decrypt and describe a bundle. Never writes anything."""
    bundle = _read_bundle(bundle_path, passphrase)
    cloud = bundle.get("cloud_keys")
    return {
        "version": bundle["version"],
        "exported_at": bundle.get("exported_at", 0.0),
        "secrets": len(bundle["secrets"]),
        "names": sorted(row["name"] for row in bundle["secrets"]),
        "cloud_keys": len(cloud) if isinstance(cloud, dict) else 0,
        "cloud_providers": sorted(cloud) if isinstance(cloud, dict) else [],
        "scopes": {row["name"]: row.get("allowed_capabilities", "")
                   for row in bundle["secrets"]},
    }


def restore_bundle(bundle_path, passphrase, data_dir=None, yes=False, force=False):
    """Write the key and secret rows back. Explicit flags only, no surprises."""
    if not yes:
        raise PermissionError("Refusing to overwrite credentials without --yes.")
    bundle = _read_bundle(bundle_path, passphrase)
    base = resolve_data_dir(data_dir)
    key_path = base / "secret.key"
    if key_path.exists() and not force:
        raise FileExistsError(
            f"A key already exists at {key_path}; pass --force to replace it.")

    base.mkdir(parents=True, exist_ok=True)
    key_path.write_bytes(base64.b64decode(bundle["key"].encode("ascii")))
    try:
        import stat
        key_path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass

    from assistant.control.store import ControlStore
    store = ControlStore(base / "control.db")
    try:
        restored = 0
        for row in bundle["secrets"]:
            store.save_secret(
                name=row["name"],
                ciphertext=row["ciphertext"],
                description=row.get("description", ""),
                allowed_capabilities=row.get("allowed_capabilities", ""),
                updated_at=row.get("updated_at"),
            )
            restored += 1
    finally:
        store.close()

    # Cloud keys are plain settings rather than vault rows, so they are merged
    # back through the config writer that keeps them in config.local.json.
    cloud = bundle.get("cloud_keys") or {}
    restored_keys = 0
    if isinstance(cloud, dict) and cloud:
        from assistant import config
        existing = config.load_config().get("cloud_api_keys")
        merged = dict(existing) if isinstance(existing, dict) else {}
        for name, value in cloud.items():
            if str(value or "").strip():
                merged[str(name)] = str(value)
                restored_keys += 1
        config.update_setting("cloud_api_keys", merged)
    return {"path": str(key_path), "secrets": restored,
            "cloud_keys": restored_keys}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Back up or restore the VAVE credential vault.")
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
