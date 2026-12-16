"""Downloads inbox: preview where each download would go before moving it.

The preview computes a suggested folder and name for every file in the
Downloads folder and moves nothing. A move happens only after an explicit
yes (the voice confirmation or the dashboard's Move button call the same
``apply_download`` function). Every destination folder is resolved through
``assistant.files.resolve``, so a target outside the shared folders is
refused. A name clash gets a numbered name; nothing is overwritten. Each
move records a receipt so ``undo_last`` moves the file back.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import time
from pathlib import Path

from assistant import files, receipts
from assistant.config import get_setting

logger = logging.getLogger(__name__)

_KINDS = (
    ("images", {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg", ".heic"}),
    ("documents", {".pdf", ".doc", ".docx", ".txt", ".md", ".rtf", ".odt",
                   ".xls", ".xlsx", ".ppt", ".pptx", ".csv", ".tsv"}),
    ("archives", {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2"}),
    ("audio", {".mp3", ".wav", ".flac", ".m4a", ".ogg"}),
    ("video", {".mp4", ".mkv", ".mov", ".avi", ".webm"}),
    ("installers", {".exe", ".msi", ".apk", ".dmg", ".deb"}),
)
DEFAULT_FOLDER_NAMES = {
    "images": "Pictures", "documents": "Documents", "archives": "Archives",
    "audio": "Music", "video": "Videos", "installers": "Installers",
    "other": "Other",
}


def downloads_dir() -> Path:
    override = os.environ.get("VAVE_DOWNLOADS_DIR")
    if override:
        return Path(override).expanduser()
    return Path.home() / "Downloads"


def kind_for(name: str) -> str:
    suffix = Path(str(name or "")).suffix.lower()
    for kind, suffixes in _KINDS:
        if suffix in suffixes:
            return kind
    return "other"


def _suggest_name(folder: Path, name: str) -> str:
    """The file's own name, or a numbered name when it already exists."""
    if not (folder / name).exists():
        return name
    stem, suffix = Path(name).stem, Path(name).suffix
    index = 2
    while (folder / f"{stem}-{index}{suffix}").exists():
        index += 1
    return f"{stem}-{index}{suffix}"


def _target_folder(kind: str):
    """(folder Path, error text). The folder always comes from files.resolve."""
    configured = get_setting("downloads_inbox_folders", {}) or {}
    raw = configured.get(kind) if isinstance(configured, dict) else None
    try:
        if raw:
            return files.resolve(str(raw)), ""
        shares = files.shares()
        if not shares:
            return None, ("Nothing is shared yet. Add folders to `file_shares` "
                          "in config.json.")
        folder_name = DEFAULT_FOLDER_NAMES.get(kind, "Other")
        return files.resolve(f"{shares[0].name}/{folder_name}"), ""
    except files.FileAccessError as error:
        return None, str(error)


def preview() -> list:
    """Suggested destination for every file in Downloads. Moves nothing."""
    source_dir = downloads_dir()
    if not source_dir.is_dir():
        return []
    rows = []
    try:
        entries = sorted(source_dir.iterdir(), key=lambda p: p.name.lower())
    except OSError as error:
        logger.info("[Downloads] Could not list %s: %s", source_dir, error)
        return []
    for path in entries:
        try:
            if not path.is_file() or path.name.startswith("."):
                continue
        except OSError:
            continue
        kind = kind_for(path.name)
        folder, error = _target_folder(kind)
        row = {"source": str(path), "name": path.name, "kind": kind,
               "target_folder": str(folder) if folder else "",
               "destination_name": "", "destination": "",
               "ok": folder is not None, "reason": error}
        if folder is not None:
            suggested = _suggest_name(folder, path.name)
            row["destination_name"] = suggested
            row["destination"] = str(folder / suggested)
        rows.append(row)
    return rows


def preview_message(rows=None) -> str:
    source_dir = downloads_dir()
    if not source_dir.is_dir():
        return f"No Downloads folder found at {source_dir}."
    rows = preview() if rows is None else rows
    if not rows:
        return "Downloads is empty."
    parts = []
    for row in rows:
        if row["ok"]:
            folder_name = Path(row["target_folder"]).name
            name = row["name"]
            if row["destination_name"] != name:
                name = f"{name} (saved as {row['destination_name']})"
            parts.append(f"{name} -> {folder_name}")
        else:
            parts.append(f"{row['name']} cannot move: {row['reason']}")
    return f"{len(rows)} file(s) in Downloads: " + "; ".join(parts[:10])


def apply_download(entry: dict):
    """Move one previewed file. Returns (ok, sentence). Caller asks first."""
    if not isinstance(entry, dict):
        return False, "Nothing to move."
    source = Path(str(entry.get("source") or ""))
    if not source.is_file():
        return False, f"{source.name or 'That file'} is no longer there."
    try:
        source.resolve().relative_to(downloads_dir().resolve())
    except (OSError, ValueError):
        return False, f"{source.name} is not in the Downloads folder."
    folder_raw = str(entry.get("target_folder") or "").strip()
    if not folder_raw:
        return False, str(entry.get("reason") or "No allowed folder for this file.")
    try:
        folder = files.resolve(folder_raw)
    except files.FileAccessError as error:
        return False, str(error)
    if not folder.is_dir():
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            return False, f"Could not create {folder.name}: {error}"
    destination_name = _suggest_name(folder, source.name)
    destination = folder / destination_name
    # Record the receipt before the move: if the process stops between the
    # move and the next line, undo can still put the file back. A failed move
    # discards the receipt it just wrote.
    receipt_at = receipts.record_move(
        str(source), str(destination),
        description=f"moving {source.name} to {folder.name}")
    try:
        shutil.move(str(source), str(destination))
    except OSError as error:
        receipts.discard(receipt_at)
        return False, f"Could not move {source.name}: {error}"
    return True, f"Moved {source.name} to {folder.name} as {destination_name}."


def _confirm_move(message: str) -> bool:
    from assistant import call_context, confirm
    # Phase 2D: missing origin stays missing (deny-safe) — never invent
    # the local voice principal for a confirmation question.
    try:
        origin = call_context.get_origin() or ""
    except Exception:
        origin = ""
    return bool(confirm.ask(message, origin, tool="move_file", tier="sensitive"))


def handle_downloads_command(command) -> bool:
    """Voice/text route for the downloads inbox. True when it handled it."""
    text = " ".join(str(command or "").lower().split()).strip(" .!?")
    if not text:
        return False
    preview_only = bool(re.match(
        r"^(?:preview|show|check|view)\s+(?:my\s+|the\s+)?downloads"
        r"(?:\s+inbox)?$", text))
    sort_it = bool(re.match(
        r"^(?:(?:sort(?:\s+out)?|tidy|organi[sz]e|clean(?:\s+up)?|move)\s+"
        r"(?:my\s+|the\s+)?downloads(?:\s+inbox)?|downloads\s+inbox)$", text))
    if not preview_only and not sort_it:
        return False
    from assistant.speech import speak

    source_dir = downloads_dir()
    if not source_dir.is_dir():
        speak(f"No Downloads folder found at {source_dir}.")
        return True
    rows = preview()
    if not rows:
        speak("Downloads is empty.")
        return True
    if preview_only:
        speak(preview_message(rows))
        return True
    movable = [row for row in rows if row["ok"]]
    if not movable:
        speak(preview_message(rows))
        return True
    question = preview_message(rows) + f" Move {len(movable)} file(s) now?"
    if not _confirm_move(question):
        speak("Nothing moved.")
        return True
    moved = 0
    failures = []
    for row in movable:
        ok, message = apply_download(row)
        if ok:
            moved += 1
        else:
            failures.append(message)
    reply = f"Moved {moved} file(s)."
    if failures:
        reply += " " + "; ".join(failures[:3]) + "."
    speak(reply)
    return True
