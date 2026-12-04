"""Hand a file to the phone through a one-time download link.

The Files page used to say "Sent to your phone" without sending anything.
This copies the chosen file into ``data/handoff`` under an unguessable token
and returns a link the phone can open while the local server is running. The
link expires, and the copied file is removed when it does.

The token is the secret: it is long, random, single-file and time-limited,
and it burns on download. Serving spends the token - ``take`` is what the
route calls, and once the downloads it allows are used up the link is dead
even though the TTL has not elapsed. ``resolve`` only looks; it never spends.

Nothing outside the handoff folder can be served, whatever token is asked for.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import threading
import time
from pathlib import Path
from typing import Dict, Optional

DEFAULT_TTL_SECONDS = 24 * 3600
MAX_BYTES = 512 * 1024 * 1024

# How many times a link may be opened before it is spent. One by default:
# a handoff is a transfer, not a file host.
DEFAULT_MAX_DOWNLOADS = 1

# Read-modify-write of a token's metadata happens under this lock, so two
# requests arriving together cannot both spend the last download.
_meta_lock = threading.Lock()


def _data_dir() -> Path:
    override = os.environ.get("VAVE_DATA_DIR")
    if override:
        base = Path(override)
    else:
        from assistant import paths
        base = paths.data_root()
    return base


def handoff_dir() -> Path:
    return _data_dir() / "handoff"


def _meta_path(token: str) -> Path:
    return handoff_dir() / f"{token}.json"


def _safe_name(name: str) -> str:
    cleaned = "".join(ch for ch in str(name or "file")
                      if ch.isalnum() or ch in " ._-()[]")
    return cleaned.strip()[:120] or "file"


def _read_meta(token: str) -> Optional[Dict[str, object]]:
    try:
        data = json.loads(_meta_path(token).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _write_meta(token: str, meta: Dict[str, object]) -> bool:
    try:
        _meta_path(token).write_text(json.dumps(meta, indent=2), encoding="utf-8")
        return True
    except OSError:
        return False


def _stored_path(token: str, meta: Dict[str, object]) -> Optional[Path]:
    """The copied file for this metadata, refusing anything outside the folder."""
    folder = handoff_dir().resolve()
    candidate = (folder / str(meta.get("stored") or "")).resolve()
    try:
        candidate.relative_to(folder)
    except ValueError:
        return None
    return candidate


def create(path: str | Path, base_url: str,
           ttl_seconds: int = DEFAULT_TTL_SECONDS,
           max_downloads: int = DEFAULT_MAX_DOWNLOADS) -> Dict[str, object]:
    """Copy one file and return its expiring link.

    Raises FileNotFoundError, IsADirectoryError or ValueError for anything
    that cannot be handed over.
    """
    source = Path(path).expanduser()
    if not source.is_file():
        raise FileNotFoundError(f"{source} is not a file")
    size = source.stat().st_size
    if size > MAX_BYTES:
        raise ValueError("That file is too large to hand over.")

    base = str(base_url or "").strip().rstrip("/")
    if not base:
        raise ValueError("The phone connection is not running.")
    # The server reports "192.168.1.20:8765", which is not a URL on its own.
    # A bare address may only be a host with an optional port; anything else
    # (javascript:, file:, a path) is refused rather than dressed up as http.
    if "://" in base:
        scheme, _, rest = base.partition("://")
        if scheme.lower() not in ("http", "https") or not rest:
            raise ValueError("That is not an address the phone can open.")
    else:
        if not re.fullmatch(r"[A-Za-z0-9.\-\[\]:]+", base):
            raise ValueError("That is not an address the phone can open.")
        base = f"http://{base}"

    # Drop anything that expired while nobody was looking.
    purge_expired()

    try:
        ttl = max(60, int(ttl_seconds))
    except (TypeError, ValueError):
        ttl = DEFAULT_TTL_SECONDS

    try:
        downloads = max(1, int(max_downloads))
    except (TypeError, ValueError):
        downloads = DEFAULT_MAX_DOWNLOADS

    token = secrets.token_urlsafe(24)
    folder = handoff_dir()
    folder.mkdir(parents=True, exist_ok=True)
    stored_name = f"{token}-{_safe_name(source.name)}"
    target = folder / stored_name
    shutil.copy2(source, target)

    expires_at = time.time() + ttl
    with _meta_lock:
        if not _write_meta(token, {
            "token": token,
            "name": source.name,
            "stored": stored_name,
            "size": size,
            "created_at": time.time(),
            "expires_at": expires_at,
            "max_downloads": downloads,
            "downloads": 0,
        }):
            try:
                target.unlink()
            except OSError:
                pass
            raise OSError("Could not record the handoff.")

    return {
        "url": f"{base}/handoff/{token}",
        "name": source.name,
        "size": size,
        "expires_at": expires_at,
        "max_downloads": downloads,
    }


def resolve(token: str) -> Optional[Path]:
    """The stored file for a live token, or None. Never spends the token.

    Purges it when expired. A spent token - one whose downloads are used up -
    resolves to nothing, so a second open of a one-time link finds a dead one.
    """
    token = str(token or "").strip()
    if not token or not all(ch.isalnum() or ch in "-_" for ch in token):
        return None
    with _meta_lock:
        meta = _read_meta(token)
        if meta is None or _is_spent(meta):
            return None
        candidate = _stored_path(token, meta)

    if float(meta.get("expires_at") or 0) and time.time() > float(meta["expires_at"]):
        purge_token(token)
        return None
    if candidate is None or not candidate.is_file():
        return None
    return candidate


def _is_spent(meta: Dict[str, object]) -> bool:
    """Whether every download this link allows has been used."""
    try:
        limit = int(meta.get("max_downloads") or DEFAULT_MAX_DOWNLOADS)
    except (TypeError, ValueError):
        limit = DEFAULT_MAX_DOWNLOADS
    try:
        used = int(meta.get("downloads") or 0)
    except (TypeError, ValueError):
        used = 0
    return used >= max(1, limit)


def take(token: str) -> Optional[Dict[str, object]]:
    """Spend one download of a live token and return what to serve.

    This is what the serving route calls. The count moves under a lock, so two
    requests racing for the last download cannot both win. The caller serves
    the returned file and then calls ``after_send`` to clear it away.
    """
    token = str(token or "").strip()
    if not token or not all(ch.isalnum() or ch in "-_" for ch in token):
        return None
    expired = False
    candidate = None
    with _meta_lock:
        meta = _read_meta(token)
        if meta is None or _is_spent(meta):
            return None
        if float(meta.get("expires_at") or 0) and time.time() > float(meta["expires_at"]):
            expired = True
        else:
            candidate = _stored_path(token, meta)
            if candidate is None or not candidate.is_file():
                return None
            try:
                meta["downloads"] = int(meta.get("downloads") or 0) + 1
            except (TypeError, ValueError):
                meta["downloads"] = 1
            meta["last_download_at"] = time.time()
            _write_meta(token, meta)
    if expired:
        purge_token(token)
        return None
    return {
        "token": token,
        "path": candidate,
        "name": resolve_name(token),
        "remaining": max(0, int(meta.get("max_downloads") or 1)
                         - int(meta.get("downloads") or 0)),
    }


def after_send(token: str) -> bool:
    """Clear a handoff away once its downloads are used up. For after a send.

    Returns True when something was removed. A token that still has downloads
    left is kept until they are spent or it expires.
    """
    token = str(token or "").strip()
    with _meta_lock:
        meta = _read_meta(token)
    if meta is None:
        return False
    if _is_spent(meta) or (float(meta.get("expires_at") or 0)
                           and time.time() > float(meta["expires_at"])):
        purge_token(token)
        return True
    return False


def resolve_name(token: str) -> str:
    """The original file name for a live token, or a safe fallback."""
    token = str(token or "").strip()
    if not token or not all(ch.isalnum() or ch in "-_" for ch in token):
        return "download"
    with _meta_lock:
        meta = _read_meta(token)
    if meta is None:
        return "download"
    name = _safe_name(str(meta.get("name") or ""))
    return name if name and name != "file" else "download"


def token_from(value: str) -> str:
    """The token in a handoff link, or the value itself when it is one.

    The person revoking a link pastes what they shared, and that is as likely
    to be the whole URL as the token alone.
    """
    raw = str(value or "").strip().strip("<>\"'")
    if not raw:
        return ""
    tail = raw.rstrip("/").rsplit("/", 1)[-1].split("?", 1)[0].split("#", 1)[0]
    tail = tail.strip()
    # No lowercasing: a token is `secrets.token_urlsafe`, case and all.
    if tail and all(ch.isalnum() or ch in "-_" for ch in tail):
        return tail
    return ""

def purge_token(token: str) -> bool:
    """Remove one handoff's metadata and file, refusing paths outside it."""
    try:
        meta = json.loads(_meta_path(token).read_text(encoding="utf-8"))
        stored = str(meta.get("stored") or "")
    except (OSError, ValueError):
        stored = ""

    targets = [_meta_path(token)]
    if stored:
        folder = handoff_dir().resolve()
        candidate = (folder / stored).resolve()
        try:
            candidate.relative_to(folder)
        except ValueError:
            # A tampered metadata file must not delete anything outside.
            candidate = None
        if candidate is not None:
            targets.append(candidate)

    removed = False

    for path in targets:
        try:
            path.unlink()
            removed = True
        except OSError:
            pass
    return removed


def purge_expired(now: Optional[float] = None) -> int:
    """Remove expired handoffs. Returns how many were removed."""
    now = time.time() if now is None else float(now)
    folder = handoff_dir()
    if not folder.is_dir():
        return 0
    removed = 0
    for meta_path in folder.glob("*.json"):
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            expires_at = float(meta.get("expires_at") or 0)
        except (OSError, ValueError):
            continue
        if expires_at and now > expires_at:
            purge_token(meta_path.stem)
            removed += 1
    return removed
