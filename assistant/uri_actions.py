"""Notification buttons that come back as a URI.

A Windows toast button cannot call into the process that showed the toast. It
can only launch a URI. So VAVE registers a small ``vave://`` protocol on this
account, and a toast button carries ``vave://approval/approve/3f9a1c``.
Clicking it runs ``main.py --toast-action <uri>``, which answers the stored
approval exactly as ``main.py --approve 3f9a1c`` would.

The URI is never a command: it names one approval by id and says approve or
deny. Anything else in it is refused before anything happens.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

SCHEME = "vave"
KINDS = ("approve", "deny")


def build_uri(kind: str, approval_id: str, nonce: str = "") -> str:
    """The link a toast button carries, for one approval and one answer.

    The id and the nonce are written exactly as given: both are
    case-sensitive values (a nonce compared later with hmac.compare_digest
    must survive the round trip byte for byte). Only the answer kind is
    normalised to lower case.
    """
    clean_kind = str(kind or "").strip().lower()
    if clean_kind not in KINDS:
        raise ValueError("An answer is either approve or deny.")
    clean_id = str(approval_id or "").strip()
    if not clean_id or not all(ch.isalnum() or ch in "-_" for ch in clean_id):
        raise ValueError("That is not an approval id.")
    clean_nonce = str(nonce or "").strip()
    if clean_nonce and (len(clean_nonce) > 64
                        or not all(ch.isalnum() or ch in "-_"
                                   for ch in clean_nonce)):
        raise ValueError("That is not a link nonce.")
    if clean_nonce:
        return f"{SCHEME}://approval/{clean_kind}/{clean_id}/{clean_nonce}"
    return f"{SCHEME}://approval/{clean_kind}/{clean_id}"


def parse_uri(uri: str):
    """``(kind, approval_id, nonce)`` for one of our action links, or None.

    The nonce is "" when the link was made without one. Anything that is not
    exactly one approval answered one way is refused.

    The scheme and the answer kind are matched without regard to case; the
    id and the nonce are taken exactly as written, because both are
    case-sensitive (build_uri writes them that way and the nonce is compared
    with hmac.compare_digest). Lowercasing the whole link here - which is
    what this did - silently changed both.
    """
    raw = str(uri or "").strip()
    prefix = f"{SCHEME}://"
    if raw[:len(prefix)].lower() != prefix:
        return None
    parts = [part for part in raw[len(prefix):].split("/") if part]
    if len(parts) not in (3, 4) or parts[0].lower() != "approval":
        return None
    kind, approval_id = parts[1].lower(), parts[2]
    nonce = parts[3] if len(parts) == 4 else ""
    if kind not in KINDS:
        return None
    if not approval_id or not all(ch.isalnum() or ch in "-_" for ch in approval_id):
        return None
    if nonce and (len(nonce) > 64
                  or not all(ch.isalnum() or ch in "-_" for ch in nonce)):
        return None
    return kind, approval_id, nonce


def _launcher() -> str:
    """The command line that opens a toast action, without a console window."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --toast-action "%1"'
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    interpreter = pythonw if pythonw.is_file() else Path(sys.executable)
    main_py = Path(__file__).resolve().parent.parent / "main.py"
    return f'"{interpreter}" "{main_py}" --toast-action "%1"'


def ensure_registered() -> bool:
    """Register ``vave://`` for this account so toast buttons reach us.

    Best effort: without it the buttons do nothing, which is a worse
    notification rather than a broken run.
    """
    if sys.platform != "win32":
        return False
    try:
        import winreg

        key_path = f"Software\\Classes\\{SCHEME}"
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, "ALINA action link")
            # The marker that makes Windows treat this scheme as a protocol.
            winreg.SetValueEx(key, "URL Protocol", 0, winreg.REG_SZ, "")
        command_path = f"{key_path}\\shell\\open\\command"
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, command_path) as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, _launcher())
        return True
    except OSError as error:
        logger.debug("Could not register the vave:// action protocol: %s",
                     error)
        return False