"""Explicit profile credential migration; never invoked during ordinary startup.

Config and vault cannot share a transaction. Publication order therefore matters:
verify encrypted destination, atomically publish the local reference, then remove
only that successfully migrated primary value. A failure leaves either the old
source or a verified reference. Retrying reconciles the interrupted publication.
"""
from __future__ import annotations

import copy
import json
import logging
import re
from pathlib import Path

from assistant.control.secrets import (
    CLOUD_MAP_PREFIX, CLOUD_MAP_SCOPE, CLOUD_MAP_SETTING, CONFIG_SECRETS,
    REFERENCE, SecretNotFound, SecretCorrupt,
)

logger = logging.getLogger(__name__)
_MISSING = object()


def _units(primary, local):
    for setting, (name, scope) in CONFIG_SECRETS.items():
        yield setting, None, name, scope
    shared_map = primary.get(CLOUD_MAP_SETTING, {})
    local_map = local.get(CLOUD_MAP_SETTING, {})
    if not isinstance(shared_map, dict) or not isinstance(local_map, dict):
        logger.warning("Cloud credential map is invalid; leaving it untouched")
        return
    for provider in sorted(set(shared_map) | set(local_map)):
        if not re.fullmatch(r"[a-z0-9_.-]+", provider):
            logger.warning("Noncanonical cloud provider key; leaving it untouched")
            continue
        yield CLOUD_MAP_SETTING, provider, CLOUD_MAP_PREFIX + provider, CLOUD_MAP_SCOPE


def _read_unit(config, setting, provider):
    if provider is None:
        return config.get(setting, _MISSING)
    return config.get(setting, {}).get(provider, _MISSING)


def _resolve(store, value, scope):
    if value is _MISSING:
        return _MISSING
    if not isinstance(value, str):
        raise ValueError("Invalid credential value type")
    ref = REFERENCE.fullmatch(value)
    if ref:
        # Verify the reference is usable by the intended scope before any
        # source is touched. Scope checks are shared with callback migration.
        text = store.reveal(ref.group(1), capability="*")
        store._verify_migration_scope(ref.group(1), scope, text)
        return text
    if "secret://" in value:
        raise ValueError("Embedded credential reference cannot be migrated")
    return value


def _write_unit(config, setting, provider, value):
    if provider is None:
        if value is _MISSING:
            config.pop(setting, None)
        else:
            config[setting] = value
        return
    mapping = config.setdefault(setting, {})
    if value is _MISSING:
        mapping.pop(provider, None)
        if not mapping:
            config.pop(setting, None)
    else:
        mapping[provider] = value


def _migrate_profile_locked(store, primary_path, local_path, primary, local,
                            *, write_primary=True):
    """Migrate active units while the caller already holds both writer locks.

    ``primary`` and ``local`` are the freshly read documents. When the caller
    is rebuilding a corrupt/missing primary from a backup, ``write_primary`` is
    False: verified references are still published locally first, the returned
    primary mapping has those units removed, and the caller commits the
    sanitized primary document in its own atomic step.
    Returns ``(moved_names, primary, local)``.
    """
    from assistant import config

    moved = []
    for setting, provider, name, scope in list(_units(primary, local)):
        shared_raw = _read_unit(primary, setting, provider)
        local_raw = _read_unit(local, setting, provider)
        if shared_raw is _MISSING and local_raw is _MISSING:
            continue
        try:
            shared_value = _resolve(store, shared_raw, scope)
            local_value = _resolve(store, local_raw, scope)
            # An explicit empty local setting is a real override,
            # never a reason to resurrect a disabled credential.
            if (shared_value is not _MISSING and local_value is not _MISSING
                    and shared_value and shared_value != local_value):
                logger.warning("Credential source conflict for %s; retained", setting)
                continue
            value = local_value if local_value is not _MISSING else shared_value
            if not value or value is _MISSING:
                continue
            preferred = local_raw if local_raw is not _MISSING else shared_raw
            ref = REFERENCE.fullmatch(preferred)
            if ref:
                reference = preferred
                verified_name = ref.group(1)
            else:
                status = store._classify(name, value)
                if status not in ("plaintext", "duplicate_equal"):
                    logger.warning("Credential vault conflict for %s; retained", setting)
                    continue
                if status == "plaintext":
                    try:
                        store.put(name, value, description="Imported profile credential",
                                  allowed_capabilities=scope, only_if_absent=True)
                    except ValueError:
                        # A concurrent process inserted the row. Verify, do not overwrite.
                        logger.warning("Concurrent insert for %s; verifying existing row", name)
                store._verify_migration_scope(name, scope, value)
                reference = f"secret://{name}"
                verified_name = name
            if local_raw != reference:
                new_local = copy.deepcopy(local)
                _write_unit(new_local, setting, provider, reference)
                config._atomic_write_text(local_path, json.dumps(new_local, indent=4), ".config-local.")
                local = new_local
            if shared_raw is not _MISSING:
                new_primary = copy.deepcopy(primary)
                _write_unit(new_primary, setting, provider, _MISSING)
                if write_primary:
                    config._atomic_write_text(primary_path, json.dumps(new_primary, indent=4), ".config.")
                primary = new_primary
            if shared_raw is not _MISSING or local_raw != reference:
                store._clear_verified_recovery(verified_name, value)
                moved.append(verified_name)
        except (ValueError, SecretNotFound, PermissionError):
            logger.warning("Credential could not be verified for %s; retained", setting)
    return moved, primary, local


def migrate_profile_config(store):
    """Migrate only unambiguous active credentials; keep conflicts and backups.

    Both config writers' OS locks are held. No plaintext backups are created.
    Historical backups, retired keys and OAuth files need separate owner review.
    Returns the existing API's list of successfully migrated secret names.
    """
    from assistant import config
    from assistant.filelock import hold
    with config._write_lock(), hold(str(config.LOCAL_CONFIG_FILE) + ".lock"):
        primary_path = Path(config.CONFIG_FILE)
        local_path = Path(config.LOCAL_CONFIG_FILE)
        primary = config._read_json_object(primary_path) if primary_path.exists() else {}
        local = config._read_json_object(local_path) if local_path.exists() else {}
        try:
            moved, _, _ = _migrate_profile_locked(
                store, primary_path, local_path, primary, local)
        finally:
            config.reset_config_cache()
    return moved


def stage_setting(store, setting, value):
    """Stage new values as encrypted rows before publishing config references.

    A conflicting canonical row is never overwritten; a fresh scoped row is
    used so a failed config write cannot alter the old active credential.
    Existing rows are not deleted automatically (they may have other callers).
    """
    import uuid

    def stage(name, scope, raw):
        if not isinstance(raw, str):
            raise ValueError("Credential must be text")
        if not raw:
            return raw
        ref = REFERENCE.fullmatch(raw)
        if ref:
            text = store.reveal(ref.group(1), capability="*")
            store._verify_migration_scope(ref.group(1), scope, text)
            return raw
        if "secret://" in raw:
            raise ValueError("Embedded credential references are not supported")
        status = store._classify(name, raw)
        if status == "duplicate_equal":
            try:
                store._verify_migration_scope(name, scope, raw)
                return f"secret://{name}"
            except (SecretNotFound, PermissionError):
                # Do not widen the scope of an existing credential.
                status = "divergent"
        if status == "corrupt":
            raise SecretCorrupt("Existing credential cannot be decrypted")
        if status != "plaintext":
            name += "." + uuid.uuid4().hex
        try:
            store.put(name, raw, description="Application credential",
                      allowed_capabilities=scope, only_if_absent=True)
        except ValueError:
            # Concurrent insertion of the canonical row: allocate a distinct
            # staging row; never overwrite the first writer's credential.
            name += "." + uuid.uuid4().hex
            store.put(name, raw, description="Application credential",
                      allowed_capabilities=scope, only_if_absent=True)
        store._verify_migration_scope(name, scope, raw)
        return f"secret://{name}"

    if setting == CLOUD_MAP_SETTING:
        if not isinstance(value, dict):
            raise ValueError("Cloud credentials must be an object")
        result = {}
        for provider, raw in value.items():
            if not isinstance(provider, str) or not re.fullmatch(r"[a-z0-9_.-]+", provider):
                raise ValueError("Cloud provider credential name is invalid")
            result[provider] = stage(CLOUD_MAP_PREFIX + provider, CLOUD_MAP_SCOPE, raw)
        return result
    name, scope = CONFIG_SECRETS[setting]
    return stage(name, scope, value)
