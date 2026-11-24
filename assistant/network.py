"""Is this machine online right now?

Home cards used to say "Internet · Online" from a cached probe with no age.
This module answers the question cheaply and tells the caller how old the
answer is, so the interface can say "Online" only when that is still true.
"""

from __future__ import annotations

import socket
import time
from typing import Dict

CACHE_SECONDS = 30.0
PROBE_HOST = "1.1.1.1"
PROBE_PORT = 443

_value = None          # last answer, True/False
_checked_at = 0.0
_last_error = ""


def _probe(host: str = PROBE_HOST, port: int = PROBE_PORT,
           timeout: float = 1.0) -> bool:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.settimeout(timeout)
        return sock.connect_ex((host, port)) == 0
    except OSError:
        return False
    finally:
        sock.close()


def is_online(refresh: bool = False) -> bool:
    """Cached connectivity answer. One second at most on a cold probe."""
    global _value, _checked_at, _last_error
    now = time.monotonic()
    if not refresh and _value is not None and now - _checked_at < CACHE_SECONDS:
        return _value
    ok = _probe()
    _value = ok
    _checked_at = now
    _last_error = "" if ok else f"no route to {PROBE_HOST}:{PROBE_PORT}"
    return ok


def status(refresh: bool = False) -> Dict[str, object]:
    """What the interface needs: the answer, its label and its age."""
    ok = is_online(refresh=refresh)
    age = max(0, int(time.monotonic() - _checked_at)) if _checked_at else 0
    return {
        "online": ok,
        "label": "Online" if ok else "Offline",
        "age_seconds": age,
        "detail": "" if ok else _last_error,
    }


def reset_cache() -> None:
    """Tests only: forget the cached answer."""
    global _value, _checked_at, _last_error
    _value = None
    _checked_at = 0.0
    _last_error = ""
