"""Hand a file to the phone through a one-time download link.

The Files page used to say "Sent to your phone" without sending anything.
This copies the chosen file into ``data/handoff`` under an unguessable token
and returns a link the phone can open while the local server is running. The
link expires, and the copied file is removed when it does.

The token is the secret: it is long, random, single-file and time-limited.
Nothing outside the handoff folder can be served, whatever token is asked for.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import time
from pathlib import Path
from typing import Dict, Optional

DEFAULT_TTL_SECONDS = 24 * 3600
MAX_BYTES = 512 * 1024 * 1024


def _data_dir() -> Path:
    override = os.environ.get("TEJAS_DATA_DIR")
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


def create(path: str | Path, base_url: str,
           ttl_seconds: int = DEFAULT_TTL_SECONDS) -> Dict[str, object]:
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

    token = secrets.token_urlsafe(24)
    folder = handoff_dir()
    folder.mkdir(parents=True, exist_ok=True)
    stored_name = f"{token}-{_safe_name(source.name)}"
    target = folder / stored_name
    shutil.copy2(source, target)

    expires_at = time.time() + ttl
    _meta_path(token).write_text(json.dumps({
        "token": token,
        "name": source.name,
        "stored": stored_name,
        "size": size,
        "created_at": time.time(),
        "expires_at": expires_at,
    }, indent=2), encoding="utf-8")

    return {
        "url": f"{base}/handoff/{token}",
        "name": source.name,
        "size": size,
        "expires_at": expires_at,
    }


def resolve(token: str) -> Optional[Path]:
    """The stored file for a live token, or None. Purges it when expired."""
    token = str(token or "").strip()
    if not token or not all(ch.isalnum() or ch in "-_" for ch in token):
        return None
    meta_path = _meta_path(token)
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        expires_at = float(meta.get("expires_at") or 0)
        stored = str(meta.get("stored") or "")
    except (OSError, ValueError):
        return None

    folder = handoff_dir().resolve()
    candidate = (folder / stored).resolve()
    try:
        candidate.relative_to(folder)
    except ValueError:
        return None

    if expires_at and time.time() > expires_at:
        purge_token(token)
        return None
    if not candidate.is_file():
        return None
    return candidate


def resolve_name(token: str) -> str:
    """The original file name for a live token, or a safe fallback."""
    token = str(token or "").strip()
    if not token or not all(ch.isalnum() or ch in "-_" for ch in token):
        return "download"
    try:
        meta = json.loads(_meta_path(token).read_text(encoding="utf-8"))
        name = _safe_name(str(meta.get("name") or ""))
        return name if name and name != "file" else "download"
    except (OSError, ValueError):
        return "download"


def purge_token(token: str) -> None:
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

    for path in targets:
        try:
            path.unlink()
        except OSError:
            pass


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
