"""Google Workspace authentication and service factory.

One OAuth client covers Drive, Gmail, Calendar, Docs, Sheets and Slides.

Two rules shape this module:

* **Asking is never authorizing.** Reading the connection state, or building a
  service for a request that arrived over the API, must never open a browser.
  Only `authorize()` does that, and only when a person asked for it.
* **Demo is never silent.** `connection_state()` reports exactly one of three
  states, so a screen can say which one it is showing rather than presenting
  example data as the user's own.
"""

import os
import json
import logging
import threading
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/drive",
    "https://www.googleapis.com/auth/documents",
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/presentations",
]

# States reported by connection_state().
NOT_CONFIGURED = "not_configured"      # no OAuth client downloaded yet
NEEDS_AUTHORIZATION = "needs_authorization"  # client present, no usable token
LIVE = "live"                          # a token that Google will accept

# Refresh tokens live encrypted in the control plane vault, never as
# plaintext JSON next to the code. Files remain as a migration source.
OAUTH_SECRET_NAME = "google_workspace_oauth"
OAUTH_SECRET_SCOPES = "google.*"

_services_cache: Dict[str, Any] = {}
_account_id_cache: Dict[int, str] = {}
_lock = threading.Lock()
_auth_generation = 0
_refresh_breaker = None
_refresh_permanent_failure = False


def _get_refresh_breaker():
    global _refresh_breaker
    if _refresh_breaker is None:
        from assistant.config import get_setting
        from assistant.reliability.circuit_breaker import CircuitBreaker

        _refresh_breaker = CircuitBreaker(
            failure_threshold=get_setting("reliability_failure_threshold", 3),
            recovery_seconds=get_setting("reliability_recovery_seconds", 300),
        )
    return _refresh_breaker


def _reset_refresh_circuit():
    global _refresh_permanent_failure
    _refresh_permanent_failure = False
    if _refresh_breaker is not None:
        _refresh_breaker.record_success()


def get_project_root() -> str:
    """Returns root directory of the VAVE assistant project."""
    # current file is assistant/workspace/auth.py -> parent of parent of parent
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def get_token_paths() -> list:
    root = get_project_root()
    return [os.path.join(root, "token_workspace.json"), os.path.join(root, "token.json")]


def get_token_path() -> str:
    # Prefer existing token file if present, else default to token_workspace.json
    for p in get_token_paths():
        if os.path.exists(p):
            return p
    return os.path.join(get_project_root(), "token_workspace.json")


def get_credentials_path() -> str:
    return os.path.join(get_project_root(), "credentials.json")


def has_client_secrets() -> bool:
    """True once credentials.json from the Google Cloud Console is in place."""
    return os.path.exists(get_credentials_path())


def has_token() -> bool:
    """True once this machine has been authorized at least once."""
    try:
        if _get_secret_store().has(OAUTH_SECRET_NAME):
            return True
    except Exception:
        # A broken vault is not proof that the account is disconnected.
        logger.warning("Secret store failed while checking for a token")
    return any(os.path.exists(p) for p in get_token_paths())


def google_libraries_available() -> bool:
    try:
        import google.oauth2.credentials  # noqa: F401
        import google_auth_oauthlib  # noqa: F401
        import googleapiclient  # noqa: F401
        return True
    except ImportError:
        return False


def _get_secret_store():
    """The shared encrypted vault. Patch point for tests."""
    from assistant.control.secrets import _shared_secret_store
    return _shared_secret_store()


def _save_token_secret(token_json: str) -> bool:
    """Persist and read back the OAuth token, with no plaintext fallback."""
    try:
        store = _get_secret_store()
        store.put(OAUTH_SECRET_NAME, token_json,
                  description="Google Workspace OAuth token (auto refresh).",
                  allowed_capabilities=OAUTH_SECRET_SCOPES)
        return store.reveal(OAUTH_SECRET_NAME, capability="google.oauth") == token_json
    except Exception as error:
        logger.debug("Could not store Google token in vault (%s)", type(error).__name__)
        return False


def _load_token_secret() -> Optional[str]:
    """The vaulted OAuth token JSON, or None."""
    try:
        store = _get_secret_store()
        if not store.has(OAUTH_SECRET_NAME):
            return None
        return store.reveal(OAUTH_SECRET_NAME, capability="google.oauth")
    except Exception as error:
        # Do not resurrect a stale/revoked legacy token when the vault is
        # unreadable. The caller must reconnect or repair the vault.
        logger.warning("Could not read Google token from vault (%s)", type(error).__name__)
        raise


def _delete_token_secret() -> None:
    try:
        _get_secret_store().delete(OAUTH_SECRET_NAME)
    except Exception as error:
        logger.debug("Could not delete Google token from vault: %s", error)


def load_saved_credentials(refresh: bool = True):
    """Load the stored token. Never prompts, never opens a browser.

    The encrypted vault is home now; legacy token files are a one-time
    migration source. Returns valid credentials, or None when the user
    still has to authorize.
    """
    try:
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
    except ImportError:
        logger.warning("Google auth libraries not available.")
        return None

    with _lock:
        load_generation = _auth_generation
    try:
        token_json = _load_token_secret()
    except Exception:
        return None
    if token_json is not None:
        creds = _creds_from_json(token_json)
    else:
        # Compatibility read only. Never migrate/delete a legacy file just
        # because a dashboard queried connection status. Explicit migration
        # is available via migrate_legacy_token below.
        token_path = get_token_path()
        if not os.path.exists(token_path):
            return None
        try:
            with open(token_path, "r", encoding="utf-8") as handle:
                creds = _creds_from_json(handle.read())
        except Exception as error:
            logger.warning("Stored Google token is unreadable (%s)", type(error).__name__)
            return None
        # Until migration or explicit reconnect, legacy access is read-only
        # on disk. Do not silently refresh a legacy credential into the vault.
        return creds if creds is not None and creds.valid else None
    if creds is not None and creds.valid:
        return creds
    if refresh and creds is not None and creds.expired and creds.refresh_token:
        return _try_refresh(creds, Request(), generation=load_generation)
    return None


def _creds_from_json(token_json):
    """Credentials from stored JSON, or None when there is nothing usable."""
    if not token_json:
        return None
    try:
        from google.oauth2.credentials import Credentials
        info = json.loads(token_json)
        # Preserve the originally granted scopes, especially calendar-only
        # legacy tokens. Never assert a broader consent than was granted.
        return Credentials.from_authorized_user_info(info, info.get("scopes"))
    except Exception as error:
        logger.warning("Stored Google token is unreadable (%s)", type(error).__name__)
        return None


def _try_refresh(creds, request, generation: Optional[int] = None):
    """Refresh in place, persisting only to the vault. None on failure."""
    global _refresh_permanent_failure
    with _lock:
        start_generation = _auth_generation if generation is None else generation
        if _auth_generation != start_generation:
            logger.info("Skipping Google credential refresh: auth state changed.")
            return None
    breaker = _get_refresh_breaker()
    if _refresh_permanent_failure or not breaker.allow():
        logger.debug("Google credential refresh suppressed by circuit breaker.")
        return None
    try:
        creds.refresh(request)
    except Exception as error:
        text = str(error)
        if "invalid_grant" in text.lower():
            _refresh_permanent_failure = True
            breaker.trip()
            logger.warning(
                "Google credentials were revoked or expired permanently; "
                "refresh disabled until the user reconnects."
            )
        else:
            breaker.record_failure()
            snapshot = breaker.snapshot()
            if snapshot["failures"] == 1 or snapshot["state"] == "open":
                logger.warning(
                    "Could not refresh Google credentials (%s; circuit=%s).",
                    type(error).__name__,
                    snapshot["state"],
                )
        return None
    with _lock:
        if _auth_generation != start_generation:
            logger.info("Discarding refreshed Google token after concurrent disconnect or reconnect.")
            return None
        if not _save_token_secret(creds.to_json()):
            logger.warning("Refreshed Google token could not be persisted securely.")
            return None
        breaker.record_success()
    return creds


def migrate_legacy_token():
    """Explicit, noninteractive copy of one unambiguous legacy token.

    Never delete legacy files or replace an existing different vault value.
    The operator may remove legacy files separately after verifying access.
    Return only status, never token data.
    """
    from assistant.control.secrets import SecretNotFound
    from assistant.filelock import hold
    from assistant.paths import data_dir
    from pathlib import Path
    with hold(data_dir() / "google-token-migration.lock"):
        candidates = []
        for path in get_token_paths():
            if os.path.exists(path):
                try:
                    text = Path(path).read_text(encoding="utf-8")
                    if _creds_from_json(text) is None:
                        return {"status": "invalid_legacy"}
                    candidates.append(text)
                except (OSError, ValueError):
                    return {"status": "invalid_legacy"}
        if not candidates:
            return {"status": "no_legacy"}
        try:
            if any(json.loads(value) != json.loads(candidates[0]) for value in candidates):
                return {"status": "conflict"}
            store = _get_secret_store()
            value = candidates[0]
            if not store.has(OAUTH_SECRET_NAME):
                try:
                    store.put(OAUTH_SECRET_NAME, value,
                              description="Imported legacy Google OAuth token.",
                              allowed_capabilities=OAUTH_SECRET_SCOPES,
                              only_if_absent=True)
                except ValueError:
                    # Another process inserted it: verify below.
                    logger.warning("Concurrent insert for %s; verifying existing row", OAUTH_SECRET_NAME)
            existing = store.reveal(OAUTH_SECRET_NAME, capability="google.oauth")
            if json.loads(existing) != json.loads(value):
                return {"status": "conflict"}
            return {"status": "verified_copy", "legacy_retained": True}
        except (OSError, ValueError, SecretNotFound, PermissionError):
            return {"status": "vault_unavailable"}


def connection_state() -> Dict[str, object]:
    """What Google access this machine actually has, in one call.

    Cheap enough to call from a screen refresh: it reads files and, at most,
    refreshes an expired token. It never starts an authorization flow.
    """
    if not google_libraries_available():
        return {
            "state": NOT_CONFIGURED,
            "revoked": False,
            "detail": "Google libraries are not installed. "
                      "Run: pip install -r requirements.txt",
        }

    if not has_client_secrets() and not has_token():
        return {
            "state": NOT_CONFIGURED,
            "revoked": False,
            "detail": "Add credentials.json from the Google Cloud Console to "
                      "the VAVE folder, then connect.",
        }

    if load_saved_credentials() is not None:
        return {
            "state": LIVE,
            "revoked": False,
            "detail": "Connected to your Google account.",
        }

    if _refresh_permanent_failure:
        return {
            "state": NEEDS_AUTHORIZATION,
            "revoked": True,
            "reason": "invalid_grant",
            "detail": "Google access expired or was revoked. Reconnect Google to sign in again.",
        }

    return {
        "state": NEEDS_AUTHORIZATION,
        "revoked": False,
        "detail": "Sign in to Google once to finish connecting.",
    }


def is_workspace_live() -> bool:
    """True only when Google will actually answer. Not "a file exists"."""
    return connection_state()["state"] == LIVE


def is_workspace_connected() -> bool:
    """Kept for callers that only ask whether Google is usable right now."""
    return is_workspace_live()


def authorize(open_browser: bool = True) -> Dict[str, str]:
    """Run the OAuth consent flow. Blocks until the person finishes it.

    Only call this from an explicit user action - a button, or a CLI command -
    never from a request handler, which would hang the API on a browser.
    """
    if not google_libraries_available():
        return {"state": NOT_CONFIGURED,
                "detail": "Google libraries are not installed."}

    if not has_client_secrets():
        return {"state": NOT_CONFIGURED,
                "detail": "credentials.json is missing. Download the OAuth "
                          "client from the Google Cloud Console first."}

    try:
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError:
        return {"state": NOT_CONFIGURED,
                "detail": "google-auth-oauthlib is not installed."}

    try:
        flow = InstalledAppFlow.from_client_secrets_file(get_credentials_path(), SCOPES)
        # access_type=offline + prompt=consent is what guarantees a refresh
        # token: without it Google may hand back an access token only, and the
        # connection silently dies an hour later. (The loopback exchange
        # itself uses PKCE inside google-auth-oauthlib.)
        creds = flow.run_local_server(
            port=0, open_browser=open_browser,
            access_type="offline", prompt="consent")
        with _lock:
            global _auth_generation
            _auth_generation += 1
            if not _save_token_secret(creds.to_json()):
                return {"state": NEEDS_AUTHORIZATION,
                        "detail": "Sign-in token could not be stored securely."}
            _reset_refresh_circuit()
            _services_cache.clear()
            _account_id_cache.clear()
    except Exception as error:
        logger.error("Google authorization failed (%s)", type(error).__name__)
        return {"state": NEEDS_AUTHORIZATION, "detail": "Google sign-in failed."}

    return {"state": LIVE, "detail": "Connected to your Google account."}


def disconnect() -> Dict[str, str]:
    """Forget the token on this machine. The Google account is untouched."""
    global _auth_generation
    with _lock:
        _auth_generation += 1
        # Remove legacy copies before deleting the authoritative token. If a
        # removal fails, report incomplete disconnect rather than resurrecting
        # the stale file on the next status refresh.
        for path in get_token_paths():
            try:
                os.remove(path)
            except FileNotFoundError:
                logger.debug("Legacy token file already removed: %s", path)
            except OSError:
                return {"state": NEEDS_AUTHORIZATION,
                        "detail": "Disconnect incomplete: could not remove a legacy token file."}
        try:
            store = _get_secret_store()
            store.delete(OAUTH_SECRET_NAME)
            if store.has(OAUTH_SECRET_NAME):
                raise RuntimeError("Credential still present")
        except Exception:
            return {"state": NEEDS_AUTHORIZATION,
                    "detail": "Disconnect incomplete: could not remove the vaulted token."}
        _services_cache.clear()
        _account_id_cache.clear()
        _reset_refresh_circuit()
    return connection_state()


def get_auth_generation() -> int:
    """Monotonic counter incremented on every authorize() or disconnect()."""
    with _lock:
        return _auth_generation


def get_google_service(service_name: str, version: str):
    """Returns a Google API client, or None when Google is not connected.

    Never interactive: a caller that gets None falls back to demo data and has
    to say so. Captures ``_auth_generation`` before credential lookup/build and
    refuses to cache or return a service built for a stale generation.
    """
    cache_key = f"{service_name}_{version}"
    with _lock:
        start_gen = _auth_generation
        cached = _services_cache.get(cache_key)
    if cached is not None:
        return cached

    creds = load_saved_credentials()
    if not creds:
        return None

    try:
        from googleapiclient.discovery import build
        service = build(service_name, version, credentials=creds,
                        cache_discovery=False)
    except Exception as error:
        logger.error("Failed to build Google service %s (%s): %s",
                     service_name, version, error)
        return None

    with _lock:
        if _auth_generation != start_gen:
            logger.info("Discarding stale Google service %s built before auth change.", cache_key)
            return None
        _services_cache[cache_key] = service
    return service


def get_connected_account_id() -> str:
    """Stable opaque identifier for the currently authenticated Google account.

    Derived strictly from authenticated Drive ``about.user`` metadata, never
    from user- or model-supplied arguments. Returns ``""`` when disconnected,
    when identity cannot be established, or when auth generation changed during
    lookup (fail closed).
    """
    import hashlib

    with _lock:
        gen_before = _auth_generation
    service = get_google_service("drive", "v3")
    if service is None:
        return ""
    with _lock:
        if _auth_generation != gen_before:
            return ""
        gen = _auth_generation
        cache_key = id(service)
        cached = (
            _account_id_cache.get(gen)
            if gen in _account_id_cache and _account_id_cache.get(-cache_key) == str(gen)
            else None
        )
    if cached:
        return cached
    try:
        about = service.about().get(fields="user(permissionId,emailAddress)").execute()
        user = (about or {}).get("user") or {}
        raw_identity = str(user.get("permissionId") or "").strip() or str(user.get("emailAddress") or "").strip().lower()
        if not raw_identity:
            return ""
        digest = hashlib.sha256(f"google-workspace:{raw_identity}".encode("utf-8")).hexdigest()[:24]
        acct_id = f"acct_{digest}"
    except Exception as error:
        logger.debug("Could not resolve connected Google account identity: %s", type(error).__name__)
        return ""
    with _lock:
        if _auth_generation != gen:
            return ""
        _account_id_cache.clear()
        _account_id_cache[gen] = acct_id
        _account_id_cache[-cache_key] = str(gen)
    return acct_id


def get_oauth_credentials():
    """Older name kept for existing callers. Non-interactive."""
    return load_saved_credentials()
