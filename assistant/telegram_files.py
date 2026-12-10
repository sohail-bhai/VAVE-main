"""Documents and shared files crossing the Telegram bridge.

Moved out of telegram_sync as-is: the multipart sender, the file downloader,
the size-capped inbox for documents the phone hands over, and the chat-side
send of a shared file. The one call back into a sibling - the document
sender - goes through the telegram_sync namespace, so tests patching
assistant.telegram_sync.<name> keep working; telegram_sync re-exports every
name here, so its callers do not change at all.
"""
from __future__ import annotations

import logging
logger = logging.getLogger(__name__)

import json
import os
import re
import urllib.request

# telegram_sync re-exports these names at the bottom of its module, so the
# import must be lazy (deferred to first attribute access) to avoid a
# circular dependency at module load time. Calls into it go through this
# namespace at call time, so tests patching assistant.telegram_sync.<name>
# keep working.
class _LazyModule:
    def __init__(self, module_name):
        self._module_name = module_name
        self._mod = None
    def __getattr__(self, name):
        if self._mod is None:
            import importlib
            self._mod = importlib.import_module(self._module_name)
        return getattr(self._mod, name)


telegram_sync = _LazyModule("assistant.telegram_sync")

def _send_telegram_file(token, chat_id, file_path, caption=None,
                        method="sendPhoto", field="photo",
                        default_type="application/octet-stream"):
    """Send one local file to Telegram via multipart/form-data."""
    if not token or str(token).startswith("secret://"):
        return False
    if not os.path.exists(file_path):
        logger.info(f"[Telegram] File path does not exist: {file_path}")
        return False

    try:
        import uuid
        boundary = f"----WebKitFormBoundary{uuid.uuid4().hex}"
        filename = os.path.basename(file_path)
        content_type = ("image/png" if filename.lower().endswith(".png") else
                        "image/jpeg" if filename.lower().endswith((".jpg", ".jpeg"))
                        else default_type)

        with open(file_path, "rb") as f:
            file_bytes = f.read()

        body = bytearray()
        # chat_id field
        body.extend(f"--{boundary}\r\n".encode("utf-8"))
        body.extend(f'Content-Disposition: form-data; name="chat_id"\r\n\r\n{chat_id}\r\n'.encode("utf-8"))

        # caption field
        if caption:
            body.extend(f"--{boundary}\r\n".encode("utf-8"))
            body.extend(f'Content-Disposition: form-data; name="caption"\r\n\r\n{caption[:1000]}\r\n'.encode("utf-8"))

        # file field
        body.extend(f"--{boundary}\r\n".encode("utf-8"))
        body.extend(f'Content-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'.encode("utf-8"))
        body.extend(f'Content-Type: {content_type}\r\n\r\n'.encode("utf-8"))
        body.extend(file_bytes)
        body.extend(b"\r\n")

        # closing boundary
        body.extend(f"--{boundary}--\r\n".encode("utf-8"))

        url = f"https://api.telegram.org/bot{token}/{method}"
        req = urllib.request.Request(url, data=bytes(body), headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Content-Length": str(len(body))
        })
        with urllib.request.urlopen(req, timeout=25) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return bool(data.get("ok"))
    except Exception as e:
        logger.info(f"[Telegram Error] Could not send file: {e}")
        return False


def _download_telegram_file(token, file_id, timeout=25):
    """Bytes of one file the person sent, or None."""
    try:
        info_url = f"https://api.telegram.org/bot{token}/getFile?file_id={file_id}"
        with urllib.request.urlopen(info_url, timeout=10) as resp:
            info = json.loads(resp.read().decode("utf-8"))
        if not info.get("ok"):
            return None
        file_path = info["result"]["file_path"]
        dl_url = f"https://api.telegram.org/file/bot{token}/{file_path}"
        with urllib.request.urlopen(dl_url, timeout=timeout) as resp_dl:
            return resp_dl.read()
    except Exception:
        logger.info("[Telegram] Could not download file", exc_info=True)
        return None


# Documents the phone may hand over land here, size-capped.
INBOX_DIR = os.path.join(os.path.dirname(__file__), "..", "data", "inbox")
# Legacy location, kept as a module attribute because callers (and tests)
# pin it. `inbox_dir()` below is what actually decides where files land.
_LEGACY_INBOX_DIR = INBOX_DIR
MAX_INBOX_BYTES = 25 * 1024 * 1024
MAX_SEND_BYTES = 50 * 1024 * 1024


def inbox_dir():
    """The inbox folder, in the data folder this machine really uses.

    A fixed path relative to the package wrote into the program folder on an
    installed copy and ignored a profile set by VAVE_DATA_DIR or
    `vave_data_dir`. A pinned INBOX_DIR still wins: the tests set it on the
    telegram_sync namespace, which is where the handler used to read it.
    """
    pinned = getattr(telegram_sync, "INBOX_DIR", INBOX_DIR)
    if pinned != _LEGACY_INBOX_DIR:
        return pinned
    from assistant import paths
    return str(paths.data_dir() / "inbox")


def _handle_incoming_document(token, chat_id, document):
    """Save one document the phone sent into data/inbox. Returns the reply."""
    file_name = os.path.basename(str((document or {}).get("file_name") or "document"))
    safe = re.sub(r"[^A-Za-z0-9 ._-]", "_", file_name)[:120] or "document"
    safe = safe.replace("..", "__")      # no dot-dot survives in the name
    size = int((document or {}).get("file_size") or 0)
    if size > telegram_sync.MAX_INBOX_BYTES:
        return (f"That document is {size // (1024 * 1024)} MB - over the "
                "25 MB limit, so I did not save it.")
    data = telegram_sync._download_telegram_file(token, (document or {}).get("file_id", ""))
    if not data:
        return "Could not download that document."
    if len(data) > telegram_sync.MAX_INBOX_BYTES:
        return "That document is over the 25 MB limit, so I did not save it."
    try:
        folder = inbox_dir()
        os.makedirs(folder, exist_ok=True)
        target = os.path.join(folder, safe)
        stem, ext = os.path.splitext(safe)
        counter = 1
        while os.path.exists(target):
            target = os.path.join(folder, f"{stem} ({counter}){ext}")
            counter += 1
        with open(target, "wb") as handle:
            handle.write(data)
        return f"Saved to data/inbox/{os.path.basename(target)}"
    except OSError as error:
        return f"Could not save that document: {error}"


def _send_file_to_chat(token, chat_id, path_text):
    """Send one shared file to the chat. Returns the reply."""
    from assistant.files import FileAccessError, resolve as resolve_shared
    try:
        target = resolve_shared(path_text)
    except FileAccessError as error:
        return str(error)
    if not target.is_file():
        return "That is not a file. Only files in your shared folders can be sent."
    try:
        if target.stat().st_size > telegram_sync.MAX_SEND_BYTES:
            return "That file is over 50 MB - too large to send here."
    except OSError as error:
        return f"Could not read that file: {error}"
    if telegram_sync.send_telegram_document(token, chat_id, str(target)):
        return f"Sent {target.name}."
    return f"Failed to send {target.name}."
