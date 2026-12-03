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
CONFIG_SECRETS = {
    "telegram_bot_token": ("telegram_bot_token", "system.notify,telegram.*"),
    "email_app_password": ("email_app_password", "google.gmail.*,email.*"),
}


class SecretNotFound(Exception):
    """A reference pointed at a secret that does not exist."""


def _default_key_path() -> Path:
    """Beside the database: the data folder follows VAVE_DATA_DIR, as control.db does."""
    override = os.environ.get("VAVE_DATA_DIR")
    if override:
        return Path(override) / "secret.key"
    return DEFAULT_KEY_PATH


def load_key(path=None):
    """Find or create the encryption key.

    A key file is created with owner-only permissions. It is deliberately not
    stored in the database: copying `control.db` must not copy the ability to
    read what is in it.
    """
    from_environment = os.environ.get(KEY_ENVIRONMENT_VARIABLE, "").strip()
    if from_environment:
        return _coerce_key(from_environment)

    key_path = Path(path) if path else _default_key_path()
    if key_path.exists():
        return _coerce_key(key_path.read_text().strip())

    key = Fernet.generate_key()
    key_path.parent.mkdir(parents=True, exist_ok=True)
    key_path.write_bytes(key)
    try:
        key_path.chmod(stat.S_IRUSR | stat.S_IWUSR)      # 0600
    except OSError:
        logger.warning("Could not restrict permissions on %s", key_path)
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
        self._fernet = Fernet(_coerce_key(key) if key is not None else load_key())
        # A vault written before PBKDF2 was unlocked by one SHA-256 of the
        # same passphrase. Kept only as a read fallback, so an upgrade does
        # not lock the owner out of their own credentials.
        self._legacy_fernet = None
        if key is not None and not is_fernet_key(_as_bytes(key)):
            self._legacy_fernet = Fernet(_legacy_key(_as_bytes(key)))
        self._lock = threading.RLock()
        self._plaintext_cache = None

    # -- keeping ------------------------------------------------------------

    def put(self, name, value, description="", allowed_capabilities=""):
        """Store or replace a secret. The value never comes back out of here."""
        if not name:
            raise ValueError("A secret needs a name.")

        with self._lock:
            self.store.save_secret(
                name=name,
                ciphertext=self._fernet.encrypt(str(value).encode("utf-8")).decode(),
                description=description,
                allowed_capabilities=allowed_capabilities or "",
                updated_at=now())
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
            raise SecretNotFound(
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

    def resolve_setting(self, value, default=""):
        """Resolve ``secret://`` references in a value, or return ``default``.

        Unlike :meth:`resolve`, a failure here never propagates and never
        leaks the reference: an outbound integration must not build a request
        from ``secret://telegram_bot_token`` (that yields a permanent HTTP 404
        on every poll). If nothing can be resolved, ``default`` is returned.
        """
        if not isinstance(value, str) or "secret://" not in value:
            return value
        try:
            return self.resolve(value, capability="*")
        except Exception as error:                       # missing key/secret/db
            logger.warning("Could not resolve secret reference: %s", error)
            return default

    def import_from_config(self, config_get=None, config_set=None):
        """Move credentials out of config.json and leave references behind."""
        if config_get is None or config_set is None:
            from assistant.config import get_setting, update_setting
            config_get = config_get or get_setting
            config_set = config_set or update_setting

        moved = []
        for setting, spec in CONFIG_SECRETS.items():
            if isinstance(spec, tuple):
                name, allowed_caps = spec
            else:
                name, allowed_caps = spec, ""
            value = config_get(setting, "")
            if not value or str(value).startswith("secret://"):
                continue
            self.put(name, value, description=f"Moved out of config.json ({setting}).",
                     allowed_capabilities=allowed_caps)
            config_set(setting, f"secret://{name}")
            moved.append(name)
        return moved


def resolve_setting(value, default=""):
    """Resolve ``secret://`` references in a config value at the last moment.

    The outbound integrations (Telegram, e-mail) read a token or password
    straight from config, where the stored value is normally a ``secret://name``
    reference. A request built from an unresolved reference fails confusingly -
    a Telegram token of ``secret://telegram_bot_token`` gives a permanent HTTP
    404 on every poll. On any failure this returns ``default`` (empty string)
    rather than the reference, so a caller never builds a request from one.
    """
    if not isinstance(value, str) or "secret://" not in value:
        return value
    try:
        return _shared_secret_store().resolve_setting(value, default=default)
    except Exception as error:                            # store/key unavailable
        logger.warning("Could not open secret store to resolve reference: %s",
                       error)
        return default


_shared_store = None
_shared_lock = threading.Lock()


def _shared_secret_store():
    """One SecretStore for the whole process.

    resolve_setting() is called from speech output, notifications, telegram
    sync and system tasks. Building a ControlStore per call leaks SQLite
    handles on Windows (database is locked) and re-runs every migration on
    every lookup.
    """
    global _shared_store
    with _shared_lock:
        if _shared_store is None:
            from assistant.control.store import ControlStore
            _shared_store = SecretStore(ControlStore(), key=load_key())
        return _shared_store


def reset_shared_store():
    """Drop the cached store, closing it. Tests call this between data dirs."""
    global _shared_store
    with _shared_lock:
        store, _shared_store = _shared_store, None
    if store is not None:
        closer = getattr(store.store, "close", None)
        if callable(closer):
            try:
                closer()
            except Exception:
                logger.debug("Best-effort step failed; continuing.", exc_info=True)
