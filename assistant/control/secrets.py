"""Where credentials live, so agents never hold them.

An agent that needs to send mail is given `secret://email_app_password`, not
the password. The reference is resolved at the moment the tool is called, by
this module, inside the control plane. What crosses the model's context, the
timeline, the logs and the API is the reference.

Values are encrypted at rest with a key that lives outside the database, so a
copied `control.db` is not a copied set of credentials.
"""

import base64
import hashlib
import logging
import os
import re
import stat
import threading
import time
import uuid
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from assistant.control.models import matches_pattern, now

logger = logging.getLogger(__name__)

# How an agent refers to a secret it must never see.
REFERENCE = re.compile(r"secret://([A-Za-z0-9_.-]+)")

# The key is kept beside the database but never inside it. Both live under
# the writable profile on an installed copy (see assistant/paths).
from assistant import paths as _paths
DEFAULT_KEY_PATH = _paths.data_root() / "secret.key"

# Environment wins, so a deployment can hand the key in without a file.
KEY_ENVIRONMENT_VARIABLE = "VAVE_SECRET_KEY"

# Credentials that currently sit in config.json, and the names & scopes they take here.
# Phase 2G widened this from the two legacy rows to every active source and
# retired Telegram (ADR-0006): telegram names are flagged, never copied.
CONFIG_SECRETS = {
    "email_app_password": ("email_app_password", "google.gmail.*,email.*"),
    "featherless_api_key": ("featherless_api_key", "model.cloud.*,cloud.*"),
    "cloud_api_key": ("cloud_api_key", "model.cloud.*,cloud.*"),
    "gitlab_token": ("gitlab_token", "gitlab.*"),
    "github_token": ("github_token", "github.*"),
    "homeassistant_token": ("homeassistant_token", "home.*"),
    "whatsapp_access_token": ("whatsapp_access_token", "channels.whatsapp.*"),
    "whatsapp_verify_token": ("whatsapp_verify_token", "channels.whatsapp.*"),
    "whatsapp_app_secret": ("whatsapp_app_secret", "channels.whatsapp.*"),
    "twilio_account_sid": ("twilio_account_sid", "channels.sms.*,channels.voice.*"),
    "twilio_auth_token": ("twilio_auth_token", "channels.sms.*,channels.voice.*"),
    "web_push_vapid_private": ("web_push_vapid_private", "push.*"),
    "vave_server_token": ("vave_server_token", "remote.*"),
    "ntfy_topic": ("ntfy_topic", "notify.*"),
}

# The per-provider map (cloud_api_keys) becomes one secret per provider:
# cloud_api_keys_<provider>, never the whole map as a single credential.
CLOUD_MAP_SETTING = "cloud_api_keys"
CLOUD_MAP_PREFIX = "cloud_api_keys_"
CLOUD_MAP_SCOPE = "model.cloud.*,cloud.*"

RETIRED_CONFIG_SECRETS = frozenset({
    "telegram_bot_token",
    "telegram_chat_id",
    "openai_api_key",
    "anthropic_api_key",
})


class SecretNotFound(Exception):
    """A reference pointed at a secret that does not exist."""


class SecretCorrupt(SecretNotFound):
    """The row exists but cannot be read with this key (wrong/corrupt).

    A subclass of SecretNotFound so existing handlers keep working, while
    migration and diagnostics can tell 'missing' from 'unreadable'.
    """


class SecretKeyError(Exception):
    """The key file exists but is empty/unusable. Never silently replaced."""


def _default_key_path() -> Path:
    """Beside the database: the data folder follows VAVE_DATA_DIR, as control.db does."""
    override = os.environ.get("VAVE_DATA_DIR")
    if override:
        return Path(override) / "secret.key"
    return _paths.data_root() / "secret.key"


def load_key(path=None, *, require_existing=False):
    """Find or create the encryption key.

    A key file is created with owner-only permissions. It is deliberately not
    stored in the database: copying `control.db` must not copy the ability to
    read what is in it.
    """
    from_environment = os.environ.get(KEY_ENVIRONMENT_VARIABLE, "").strip()
    if from_environment:
        return _coerce_key(from_environment)

    key_path = Path(path) if path else _default_key_path()
    key_path.parent.mkdir(parents=True, exist_ok=True)
    from assistant.filelock import hold
    import tempfile
    with hold(str(key_path) + ".lock"):
        if key_path.exists():
            content = key_path.read_text(encoding="utf-8").strip()
            if not content:
                raise SecretKeyError("Secret key file is empty; refusing to replace it.")
            return _coerce_key(content)
        if require_existing:
            raise SecretKeyError("Existing encrypted credentials require the original key.")
        key = Fernet.generate_key()
        fd, temporary = tempfile.mkstemp(prefix=".secret-key-", dir=key_path.parent)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(key)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, key_path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        try:
            key_path.chmod(stat.S_IRUSR | stat.S_IWUSR)
        except OSError:
            logger.warning("Could not restrict credential key permissions")
        return key


# A passphrase has to become a Fernet key somehow, and one SHA-256 of it is
# a dictionary attack away from the plaintext. PBKDF2 makes every guess cost
# real time instead: ~0.2 s per candidate at this count, not microseconds.
# The salt is fixed because an environment passphrase must derive the same
# key on every start and has nowhere to store a random one; a passphrase
# backup carries its own salt in the bundle (assistant.secrets_backup).
KDF_ALGORITHM = "pbkdf2-sha256"
KDF_ITERATIONS = 600_000
KDF_APPLICATION_SALT = b"vave secret-store passphrase v2"


def _as_bytes(value):
    return value.encode("utf-8") if isinstance(value, str) else value


def is_fernet_key(value):
    """Whether a value is already a real (random) Fernet key."""
    try:
        Fernet(_as_bytes(value))
        return True
    except (ValueError, TypeError):
        return False


def derive_key(passphrase, salt, iterations=KDF_ITERATIONS):
    """Stretch a passphrase into a Fernet key with PBKDF2-HMAC-SHA256."""
    material = hashlib.pbkdf2_hmac("sha256", _as_bytes(passphrase),
                                   salt, max(1, int(iterations)))
    return base64.urlsafe_b64encode(material)


def _legacy_key(value):
    """The pre-PBKDF2 derivation. Read-only, so an old vault still opens."""
    return base64.urlsafe_b64encode(hashlib.sha256(_as_bytes(value)).digest())


def _coerce_key(value):
    """Accept a real Fernet key, or stretch any passphrase into one."""
    raw = _as_bytes(value)
    if is_fernet_key(raw):
        return raw
    return derive_key(raw, KDF_APPLICATION_SALT)


class SecretStore:
    """Stores credentials encrypted, and resolves references to them."""

    def __init__(self, store, key=None):
        self.store = store
        # Either a real Fernet key or a passphrase to stretch; the bundle
        # path hands a passphrase, the store path hands the key file.
        self._fernet = Fernet(_coerce_key(key) if key is not None else load_key(
            require_existing=bool(store.list_secrets() or store.list_secret_recovery())))
        # A vault written before PBKDF2 was unlocked by one SHA-256 of the
        # same passphrase. Kept only as a read fallback, so an upgrade does
        # not lock the owner out of their own credentials.
        self._legacy_fernet = None
        if key is not None and not is_fernet_key(_as_bytes(key)):
            self._legacy_fernet = Fernet(_legacy_key(_as_bytes(key)))
        self._lock = threading.RLock()
        self._plaintext_cache = None

    # -- keeping ------------------------------------------------------------

    def put(self, name, value, description="", allowed_capabilities="",
            only_if_absent=False):
        """Store or replace a secret. The value never comes back out of here.

        ``only_if_absent`` is compare-and-insert for migration staging: an
        existing row raises ValueError instead of being overwritten.
        """
        if not name:
            raise ValueError("A secret needs a name.")

        with self._lock:
            fields = dict(name=name,
                          ciphertext=self._fernet.encrypt(str(value).encode("utf-8")).decode(),
                          description=description,
                          allowed_capabilities=allowed_capabilities or "", updated_at=now())
            if only_if_absent:
                if not self.store.insert_secret(**fields):
                    raise ValueError(f"Secret '{name}' already exists.")
            else:
                self.store.save_secret(**fields)
            self._plaintext_cache = None
        return self.describe(name)

    def delete(self, name):
        with self._lock:
            deleted = self.store.delete_secret(name)
            self._plaintext_cache = None
            return deleted

    def names(self):
        return [row["name"] for row in self.store.list_secrets()]

    def has(self, name):
        return self.store.get_secret(name) is not None

    def describe(self, name):
        """What a client may know about a secret: everything except its value."""
        row = self.store.get_secret(name)
        if row is None:
            return None
        return {
            "name": row["name"],
            "description": row["description"] or "",
            "reference": f"secret://{row['name']}",
            "allowed_capabilities": row.get("allowed_capabilities", "") or "",
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def list(self):
        return [self.describe(name) for name in self.names()]

    # -- using --------------------------------------------------------------

    def reveal(self, name, capability=""):
        """The real value. Only the control plane calls this, at the last moment."""
        row = self.store.get_secret(name)
        if row is None:
            raise SecretNotFound(f"There is no secret called '{name}'.")

        allowed = row.get("allowed_capabilities", "") or ""
        if allowed and capability != "*":
            patterns = [p.strip() for p in allowed.split(",") if p.strip()]
            if not any(matches_pattern(p, capability) for p in patterns):
                raise PermissionError(
                    f"Secret '{name}' requires capability matching [{allowed}], "
                    f"but requested with capability '{capability}'."
                )

        try:
            return self._fernet.decrypt(row["ciphertext"].encode()).decode("utf-8")
        except InvalidToken as error:
            if self._legacy_fernet is not None:
                try:
                    return self._legacy_fernet.decrypt(
                        row["ciphertext"].encode()).decode("utf-8")
                except InvalidToken:
                    pass
            raise SecretCorrupt(
                f"'{name}' cannot be read with this key. Was the key replaced?"
            ) from error

    def resolve(self, value, capability=""):
        """Replace `secret://name` references anywhere in a value.

        Strings, lists and dicts are walked, so a whole set of tool arguments
        can be resolved in one call just before the tool runs.
        """
        if isinstance(value, str):
            return REFERENCE.sub(lambda match: self.reveal(match.group(1), capability=capability), value)
        if isinstance(value, dict):
            return {key: self.resolve(item, capability=capability) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return type(value)(self.resolve(item, capability=capability) for item in value)
        return value

    def references(self, value):
        """Which secrets a value asks for, without resolving any of them."""
        return sorted(set(REFERENCE.findall(value if isinstance(value, str)
                                            else str(value))))

    # -- keeping values out of everything else ------------------------------

    def redact(self, text):
        """Replace any stored secret that appears in text with its reference.

        Belt and braces: nothing should ever put a value here, so anything
        this catches is a bug that would otherwise reach a log or a phone.
        Values are cached (invalidated by put/delete) because this runs on
        every timeline event: without the cache each call costs a query per
        secret plus a Fernet decryption per secret.
        """
        if not text:
            return text

        result = str(text)
        for name, value in self._plaintexts().items():
            if value and value in result:
                result = result.replace(value, f"secret://{name}")
        return result

    def _plaintexts(self):
        """name -> value for every stored secret, cached until put/delete.

        Note: rows written straight to the store (secrets restore) bypass
        this; restore is an operator-driven, restart-adjacent operation, so
        the next process starts cold and correct.
        """
        with self._lock:
            if self._plaintext_cache is None:
                found = {}
                for name in self.names():
                    try:
                        found[name] = self.reveal(name, capability="*")
                    except (SecretNotFound, PermissionError):
                        continue
                self._plaintext_cache = found
            return dict(self._plaintext_cache)

    # -- migration ----------------------------------------------------------

    def resolve_setting(self, value, default="", capability=""):
        """Resolve ``secret://`` references in a value, or return ``default``.

        Unlike :meth:`resolve`, a failure here never propagates and never
        leaks the reference: an outbound integration must not build a request
        from an unresolved ``secret://`` reference (that yields a permanent
        HTTP 404 on every poll). If nothing can be resolved, ``default`` is
        returned. ``capability`` binds the lookup to the consuming feature
        (Phase 2G G05): scoped secrets refuse an empty capability instead of
        the old blanket ``*``; unscoped secrets still resolve.
        """
        if not isinstance(value, str) or "secret://" not in value:
            return value
        try:
            return self.resolve(value, capability=capability)
        except Exception as error:                       # missing key/secret/db
            logger.warning("Could not resolve secret reference (%s)", type(error).__name__)
            return default

    # -- config migration (Phase 2G L3, ADR-0005 protocol) -----------------

    def _migration_units(self, config_get, config_set=None):
        """(unit_id, name, scope, value, publish) for every bound source.

        ``publish(ref)`` writes the reference back for that unit (a no-op in
        preview). Values are read fresh here so preview and apply classify
        the same bytes.
        """
        def publish_setting(setting):
            def publish(ref):
                if config_set is not None:
                    config_set(setting, ref)
            return publish

        def publish_map_entry(provider):
            def publish(ref):
                if config_set is None:
                    return
                current = config_get(CLOUD_MAP_SETTING, {}) or {}
                updated = dict(current)
                updated[provider] = ref
                config_set(CLOUD_MAP_SETTING, updated)
            return publish

        units = []
        for setting, (name, scope) in CONFIG_SECRETS.items():
            units.append((setting, name, scope, config_get(setting, ""),
                          publish_setting(setting)))
        raw_map = config_get(CLOUD_MAP_SETTING, {}) or {}
        if isinstance(raw_map, dict):
            for provider in sorted(raw_map):
                unit_id = f"{CLOUD_MAP_SETTING}[{provider}]"
                clean = str(provider).strip().lower()
                if clean != provider or not re.fullmatch(r"[a-z0-9_.-]+", clean):
                    logger.warning("Skipping noncanonical cloud provider key during migration")
                    continue
                units.append((unit_id, f"{CLOUD_MAP_PREFIX}{clean}",
                              CLOUD_MAP_SCOPE, raw_map.get(provider, ""),
                              publish_map_entry(provider)))
        return units

    def _classify(self, name, value):
        text = "" if value is None else str(value)
        if not text.strip():
            return "empty"
        refs = REFERENCE.findall(text)
        if refs and REFERENCE.fullmatch(text.strip()):
            return "already_reference" if self.has(refs[0]) else "missing_reference"
        if refs:
            return "embedded_reference"
        row = self.store.get_secret(name)
        if row is None:
            return "plaintext"
        try:
            existing = self.reveal(name, capability="*")
        except SecretCorrupt:
            return "corrupt"
        except SecretNotFound:
            return "plaintext"
        return "duplicate_equal" if existing == text else "divergent"

    def preview_config_secrets(self, config_get=None):
        """Read-only census: unit -> status. Never shows values."""
        if config_get is None:
            from assistant.config import get_setting
            config_get = get_setting
        result = {}
        for unit_id, name, _scope, value, _pub in self._migration_units(config_get):
            result[unit_id] = self._classify(name, value)
        for setting in sorted(RETIRED_CONFIG_SECRETS):
            if config_get(setting, ""):
                result[setting] = "retired"
        return result

    def _verify_migration_scope(self, name, scope, value):
        # Every intended pattern must be covered by a stored pattern. Avoid
        # widening an existing row just to make a migration succeed.
        row = self.store.get_secret(name)
        allowed = (row or {}).get("allowed_capabilities", "") or ""
        if allowed:
            patterns = {part.strip() for part in allowed.split(",")}
            if not set(scope.split(",")).issubset(patterns) and "*" not in patterns:
                raise PermissionError("Existing credential has incompatible scope")
        if self.reveal(name, capability="*") != value:
            raise SecretCorrupt("Credential changed during migration")

    def _clear_verified_recovery(self, name, value):
        for row in self.store.list_secret_recovery():
            if row["name"] != name:
                continue
            try:
                equal = self._fernet.decrypt(row["ciphertext"].encode()).decode() == value
            except InvalidToken:
                continue
            if equal:
                self.store.delete_secret_recovery(row["operation_id"], name)

    def import_from_config(self, config_get=None, config_set=None,
                           preview_only=False):
        """Move credentials out of config, leaving references behind.

        ADR-0005 protocol per unit: encrypted recovery record, staged
        compare-and-insert, cold verify by decrypting and comparing exact
        bytes, only then publish the reference. Existing equal rows are
        reused; divergent or corrupt rows are conflicts and are never
        overwritten. Retired (Telegram) residue is flagged in preview and
        never copied. Returns the moved secret names (legacy contract).
        """
        if preview_only:
            return []
        if config_get is None and config_set is None:
            from assistant.credential_migration import migrate_profile_config
            return migrate_profile_config(self)
        if config_get is None or config_set is None:
            from assistant.config import get_setting, update_setting
            config_get = config_get or get_setting
            config_set = config_set or update_setting

        units = self._migration_units(config_get, config_set)

        moved = []
        for unit_id, name, scope, value, publish in units:
            text = "" if value is None else str(value)
            if not text.strip() or REFERENCE.search(text):
                continue
            status = self._classify(name, text)
            if status in ("divergent", "corrupt"):
                logger.warning("Config migration conflict for %s (%s); "
                               "leaving both copies untouched", unit_id, status)
                continue
            if status == "duplicate_equal":
                # Verify the existing row is actually usable by the intended
                # consumer, not merely decryptable using the administrative scope.
                try:
                    self._verify_migration_scope(name, scope, text)
                except (PermissionError, SecretNotFound):
                    logger.warning("Config migration scope conflict for %s", unit_id)
                    continue
                publish(f"secret://{name}")
                self._clear_verified_recovery(name, text)
                moved.append(name)
                continue
            operation_id = f"migrate-{uuid.uuid4().hex[:16]}"
            try:
                self.store.save_secret_recovery(
                    operation_id, name,
                    self._fernet.encrypt(text.encode("utf-8")).decode())
                self.put(name, text,
                         description=f"Moved out of config ({unit_id}).",
                         allowed_capabilities=scope, only_if_absent=True)
                if self.reveal(name, capability="*") != text:
                    raise SecretCorrupt(f"verify mismatch for {name}")
                recovery = self.store.get_secret_recovery(operation_id, name)
                if recovery is None or self._fernet.decrypt(
                        recovery["ciphertext"].encode()).decode("utf-8") != text:
                    raise SecretCorrupt(f"recovery verify mismatch for {name}")
            except Exception:
                # Never delete a row which another writer might have changed.
                # Keep the encrypted recovery record and the legacy source.
                raise
            # On failed publication both the verified row and encrypted
            # recovery record remain; a retry reconciles the equal row.
            self._verify_migration_scope(name, scope, text)
            publish(f"secret://{name}")
            self._clear_verified_recovery(name, text)
            moved.append(name)
        return moved


def resolve_setting(value, default="", capability=""):
    """Resolve ``secret://`` references in a config value at the last moment.

    The outbound integrations (e-mail) read a token or password straight
    from config, where the stored value is normally a ``secret://name``
    reference. A request built from an unresolved reference fails confusingly
    (a permanent HTTP 404 on every poll). On any failure this returns
    ``default`` (empty string) rather than the reference, so a caller never
    builds a request from one.
    """
    if not isinstance(value, str) or "secret://" not in value:
        return value
    try:
        return _shared_secret_store().resolve_setting(
            value, default=default, capability=capability)
    except Exception as error:                            # store/key unavailable
        logger.warning("Could not open secret store to resolve reference (%s)",
                       type(error).__name__)
        return default


_shared_store = None
_shared_store_profile = None
_shared_lock = threading.Lock()


def _profile_key():
    try:
        from assistant.control.store import get_default_db_path
        return (str(get_default_db_path().resolve()), str(_default_key_path().resolve()))
    except Exception:
        return (str(_default_key_path()),)


def _shared_secret_store():
    """One SecretStore for the whole process.

    resolve_setting() is called from speech output, notifications and
    system tasks. Building a ControlStore per call leaks SQLite
    handles on Windows (database is locked) and re-runs every migration on
    every lookup.
    """
    global _shared_store, _shared_store_profile
    profile = _profile_key()
    with _shared_lock:
        if _shared_store is not None and _shared_store_profile != profile:
            old, _shared_store = _shared_store, None
            closer = getattr(old.store, "close", None)
            if callable(closer):
                try:
                    closer()
                except Exception:
                    logger.debug("Best-effort step failed; continuing.", exc_info=True)
        if _shared_store is None:
            from assistant.control.store import ControlStore
            database = ControlStore()
            try:
                _shared_store = SecretStore(database, key=load_key(
                    require_existing=bool(database.list_secrets() or database.list_secret_recovery())))
            except Exception:
                database.close()
                raise
            _shared_store_profile = profile
        return _shared_store


def reset_shared_store():
    """Drop the cached store, closing it. Tests call this between data dirs."""
    global _shared_store, _shared_store_profile
    with _shared_lock:
        store, _shared_store = _shared_store, None
        _shared_store_profile = None
    if store is not None:
        closer = getattr(store.store, "close", None)
        if callable(closer):
            try:
                closer()
            except Exception:
                logger.debug("Best-effort step failed; continuing.", exc_info=True)


def redact_if_initialized(text, *, fail_closed: bool = False):
    """Best-effort vault redaction using the existing shared store only.

    When ``store is None`` the optional vault is intentionally uninitialized and
    ``text`` is returned unchanged. When ``store`` *is* initialized and
    ``store.redact()`` fails, setting ``fail_closed=True`` propagates the error
    so callers like ``secret_redaction.sanitize_text()`` can fail closed.
    """
    with _shared_lock:
        store = _shared_store
    if store is None or not text:
        return text
    try:
        return store.redact(text)
    except Exception:
        if fail_closed:
            raise
        return text
