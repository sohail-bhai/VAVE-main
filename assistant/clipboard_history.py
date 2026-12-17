"""Ring-buffer clipboard history with strict secret redaction (R2.2).

Keeps the most recent non-secret clipboard items (up to 10) in memory so voice
recall ("what did I copy earlier?") works without ever storing API keys, tokens,
passwords, or private keys in history.
"""
from __future__ import annotations

import logging
import re
import threading
from assistant.reliability import lifecycle
import time
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

MAX_ENTRIES = 10
_PREVIEW_LIMIT = 80

_SECRET_PATTERNS = (
    re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{16,}"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{20,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"\bgsk_[A-Za-z0-9]{20,}"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{16,}"),
    re.compile(r"https?://[^\s/:]+:[^\s/@]+@[^\s]+"),
    re.compile(r"(?i)\b(?:api_?key|secret|token|password|passwd)\s*[:=]\s*['\"]?[^\s'\"]{6,}"),
)

_lock = threading.RLock()
_entries: List[Dict[str, object]] = []


def looks_secret(text: str) -> bool:
    """True when `text` resembles an API key, token, private key, or password."""
    sample = str(text or "")
    if not sample.strip():
        return False
    return any(pattern.search(sample) for pattern in _SECRET_PATTERNS)


def _make_preview(text: str, limit: int = _PREVIEW_LIMIT) -> str:
    compact = " ".join(text.split())
    if len(compact) <= limit:
        return compact
    return compact[: limit - 1].rstrip() + "\u2026"


def record_clipboard_entry(
    text: str,
    source: str = "poll",
    now: Optional[float] = None,
) -> Dict[str, object]:
    """Add `text` to the 10-slot ring buffer unless empty, duplicate, or secret."""
    if not isinstance(text, str) or not text.strip():
        return {"recorded": False, "reason": "empty"}
    if looks_secret(text):
        return {"recorded": False, "reason": "secret"}

    ts = time.time() if now is None else float(now)
    entry = {
        "text": text,
        "preview": _make_preview(text),
        "ts": ts,
        "source": str(source or "poll"),
    }
    with _lock:
        if _entries and _entries[-1]["text"] == text:
            return {"recorded": False, "reason": "duplicate"}
        _entries.append(entry)
        if len(_entries) > MAX_ENTRIES:
            del _entries[:-MAX_ENTRIES]
    return {"recorded": True, "reason": "ok", "count": len(_entries)}


def list_clipboard_history(limit: int = MAX_ENTRIES) -> List[Dict[str, object]]:
    """Return newest-first shallow copies of recorded clipboard entries."""
    capped = max(0, min(int(limit), MAX_ENTRIES))
    if capped == 0:
        return []
    with _lock:
        return [dict(item) for item in reversed(_entries[-capped:])]


def get_clipboard_item(index: int = 0) -> Optional[Dict[str, object]]:
    """Fetch entry by 0-based newest-first offset, or None if out of bounds."""
    if index < 0:
        return None
    with _lock:
        pos = len(_entries) - 1 - int(index)
        if pos < 0 or pos >= len(_entries):
            return None
        return dict(_entries[pos])


def clear_clipboard_history() -> None:
    """Remove all buffered clipboard entries."""
    with _lock:
        _entries.clear()


def format_clipboard_recall(query: str = "", index: Optional[int] = None) -> str:
    """Format a spoken/UI summary of clipboard history or matching copy."""
    items = list_clipboard_history()
    if not items:
        return "No non-secret clipboard history is recorded yet."
    if index is not None:
        item = get_clipboard_item(index)
        if item is None:
            return f"Only {len(items)} clipboard item(s) are in history."
        return str(item["text"])

    needle = " ".join((query or "").split()).lower()
    if needle:
        for item in items:
            if needle in str(item["text"]).lower():
                return str(item["text"])
        return f"I could not find '{query}' in your recent clipboard history."

    lines = [f"{i + 1}. {item['preview']}" for i, item in enumerate(items[:5])]
    return "Recent clipboard items: " + " | ".join(lines)


class ClipboardWatcher:
    """Optional background poller syncing non-secret system copies."""

    def __init__(self, poll_seconds: float = 1.5, paste_fn=None):
        self.poll_seconds = max(0.25, float(poll_seconds))
        self._paste_fn = paste_fn
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def poll_once(self) -> Dict[str, object]:
        try:
            paste = self._paste_fn
            if paste is None:
                import pyperclip
                paste = pyperclip.paste
            content = paste()
        except Exception as err:
            logger.debug("Clipboard poll failed: %s", err)
            return {"recorded": False, "reason": "error"}
        return record_clipboard_entry(content if isinstance(content, str) else "", source="poll")

    @lifecycle.serialized
    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()

        def _loop() -> None:
            while not self._stop_event.is_set():
                self.poll_once()
                self._stop_event.wait(self.poll_seconds)

        self._thread = threading.Thread(
            target=_loop, daemon=True, name="vave-clipboard-watcher")
        lifecycle.start_thread(f"clipboard_history:{id(self)}", self._thread, self._stop_event.set)

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            if self._thread is threading.current_thread():
                return
            self._thread.join(timeout=2.0)
            if self._thread.is_alive():
                return
        self._thread = None
