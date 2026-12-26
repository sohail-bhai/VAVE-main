"""Safe clipboard snapshot, format inspection and sequence-guarded restore.

Shared by desktop typing (tasks_windows.type_text) and WP-3C.4 clipboard/file
operations so temporary clipboard writes never silently destroy non-text
formats (images, file drops, HTML, RTF) or clobber a newer copy made by the
user while an action was in flight.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
import sys

logger = logging.getLogger(__name__)

# Standard Windows plain-text / system-derived formats that pyperclip can
# represent faithfully without losing binary or rich data.
_WIN_TEXT_FORMATS = frozenset({
    1,   # CF_TEXT
    7,   # CF_OEMTEXT
    13,  # CF_UNICODETEXT
    16,  # CF_LOCALE
})

_WIN_FORMAT_NAMES = {
    1: "CF_TEXT",
    2: "CF_BITMAP",
    3: "CF_METAFILEPICT",
    6: "CF_TIFF",
    7: "CF_OEMTEXT",
    8: "CF_DIB",
    9: "CF_PALETTE",
    13: "CF_UNICODETEXT",
    14: "CF_ENHMETAFILE",
    15: "CF_HDROP",
    16: "CF_LOCALE",
    17: "CF_DIBV5",
}


@dataclass(frozen=True)
class ClipboardSnapshot:
    """Point-in-time classification of the system clipboard."""

    kind: str  # "empty" | "text" | "non_text" | "unavailable"
    text: str | None = None
    formats: tuple[str, ...] = ()
    seq: int | None = None
    error: str = ""

    @property
    def is_safe_to_replace(self) -> bool:
        """True only when original state can be restored faithfully."""
        return self.kind in ("empty", "text")


def current_sequence() -> int | None:
    """Return Win32 GetClipboardSequenceNumber() when available, else None."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        return int(ctypes.windll.user32.GetClipboardSequenceNumber())
    except Exception:
        logger.debug("GetClipboardSequenceNumber failed.", exc_info=True)
        return None


def _win32_format_name(fmt: int) -> str:
    if fmt in _WIN_FORMAT_NAMES:
        return _WIN_FORMAT_NAMES[fmt]
    try:
        import win32clipboard
        name = win32clipboard.GetClipboardFormatName(fmt)
        if name:
            return str(name)
    except Exception:
        logger.debug("GetClipboardFormatName(%s) failed.", fmt, exc_info=True)
    return f"FORMAT_{fmt}"


def _inspect_win32_formats() -> tuple[list[int], int | None] | None:
    """Enumerate live Win32 clipboard formats without mutating content.

    Returns (format_ids, seq) or None if the clipboard could not be opened.
    """
    if sys.platform != "win32":
        return None
    try:
        import win32clipboard
    except ImportError:
        return None
    seq = current_sequence()
    opened = False
    try:
        win32clipboard.OpenClipboard()
        opened = True
        fmts: list[int] = []
        fmt = win32clipboard.EnumClipboardFormats(0)
        while fmt:
            fmts.append(int(fmt))
            fmt = win32clipboard.EnumClipboardFormats(fmt)
        return fmts, seq
    except Exception:
        logger.debug("Win32 clipboard inspection failed.", exc_info=True)
        return None
    finally:
        if opened:
            try:
                win32clipboard.CloseClipboard()
            except Exception:
                logger.debug("CloseClipboard failed.", exc_info=True)


def snapshot_clipboard() -> ClipboardSnapshot:
    """Inspect and snapshot the current clipboard without modifying it."""
    if sys.platform == "win32":
        inspected = _inspect_win32_formats()
        if inspected is None:
            return ClipboardSnapshot(
                kind="unavailable",
                seq=current_sequence(),
                error="clipboard could not be opened",
            )
        fmts, seq = inspected
        if not fmts:
            return ClipboardSnapshot(kind="empty", text="", formats=(), seq=seq)
        names = tuple(_win32_format_name(f) for f in fmts)
        non_text = [f for f in fmts if f not in _WIN_TEXT_FORMATS]
        if non_text:
            # Rich HTML/RTF/custom formats, images (CF_DIB), or file lists (CF_HDROP)
            # cannot be restored by pyperclip.copy(text).
            return ClipboardSnapshot(kind="non_text", formats=names, seq=seq)

    try:
        import pyperclip
        text = pyperclip.paste()
    except Exception as exc:
        return ClipboardSnapshot(
            kind="unavailable",
            seq=current_sequence(),
            error=str(exc),
        )
    if text is None:
        return ClipboardSnapshot(kind="unavailable", seq=current_sequence(), error="paste returned None")
    s = str(text)
    if s == "" and sys.platform != "win32":
        return ClipboardSnapshot(kind="empty", text="", seq=current_sequence())
    return ClipboardSnapshot(kind="text", text=s, formats=("CF_UNICODETEXT",), seq=current_sequence())


def _empty_win32_clipboard() -> bool:
    import win32clipboard
    opened = False
    try:
        win32clipboard.OpenClipboard()
        opened = True
        win32clipboard.EmptyClipboard()
        return True
    except Exception:
        logger.debug("EmptyClipboard failed.", exc_info=True)
        return False
    finally:
        if opened:
            try:
                win32clipboard.CloseClipboard()
            except Exception:
                logger.debug("CloseClipboard failed after empty.", exc_info=True)


def restore_clipboard(
    snapshot: ClipboardSnapshot | None,
    *,
    expected_text: str,
    expected_seq: int | None = None,
) -> bool:
    """Restore `snapshot` only if we still own the clipboard contents.

    Checks both the Win32 sequence number (when available) and the live text
    value so a newer copy made by the user or another app is never clobbered.
    """
    if snapshot is None or not snapshot.is_safe_to_replace:
        return False
    if expected_seq is not None:
        live_seq = current_sequence()
        if live_seq is not None and live_seq != expected_seq:
            return False
    try:
        import pyperclip
        if pyperclip.paste() != expected_text:
            return False
        if snapshot.kind == "empty":
            if sys.platform == "win32":
                return _empty_win32_clipboard()
            pyperclip.copy("")
            return True
        if snapshot.text is not None:
            pyperclip.copy(snapshot.text)
            return True
    except Exception:
        logger.debug("Clipboard restore skipped.", exc_info=True)
    return False
