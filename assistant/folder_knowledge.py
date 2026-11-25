"""Opt-in folder knowledge: make a folder's text searchable by TEJAS.

Nothing is indexed until a folder is listed in ``knowledge_folders`` in
config.json, so the default install still knows nothing about the user's
files. Indexing is capped by file count and by size per file, skips build and
dependency directories, and only reads text formats - a folder of videos or
photos costs nothing.
"""
from __future__ import annotations

import hashlib
import logging
import os
import threading
from pathlib import Path

from assistant.config import get_setting

logger = logging.getLogger(__name__)

TEXT_SUFFIXES = frozenset({
    ".txt", ".md", ".markdown", ".rst", ".log", ".csv", ".tsv",
    ".py", ".js", ".ts", ".json", ".yaml", ".yml", ".toml", ".ini",
    ".cfg", ".conf", ".html", ".htm", ".xml", ".sql", ".sh", ".bat",
    ".ps1", ".java", ".c", ".h", ".cpp", ".cs", ".go", ".rs",
})

SKIP_DIRECTORIES = frozenset({
    ".git", ".svn", "node_modules", "__pycache__", ".venv", "venv",
    "build", "dist", ".idea", ".vs", ".mypy_cache", ".pytest_cache",
    "chroma_db",
})

DEFAULT_MAX_FILES = 200
DEFAULT_MAX_FILE_BYTES = 2 * 1024 * 1024
CHUNK_SIZE = 900
CHUNK_OVERLAP = 120

# One index pass at a time: two voice requests would otherwise interleave
# writes and prune each other's chunks.
_indexing = threading.Event()


def configured_folders() -> list:
    """The folders the user opted into, expanded and de-duplicated."""
    raw = get_setting("knowledge_folders", []) or []
    if isinstance(raw, str):
        raw = [raw]
    folders = []
    seen = set()
    for entry in raw:
        text = str(entry or "").strip()
        if not text:
            continue
        path = Path(os.path.expandvars(os.path.expanduser(text)))
        key = str(path).lower()
        if key in seen:
            continue
        seen.add(key)
        folders.append(path)
    return folders


def _document_collection():
    """The shared document collection, or None when memory is off.

    Deliberately does not reset the client: another module owns ChromaDB's
    lifetime, and re-opening it here would drop its collections mid-session.
    """
    try:
        from assistant import memory
        if not memory._memory_enabled:
            return None
        return memory.document_collection
    except Exception:
        logger.info("[Knowledge] Semantic memory is unavailable")
        return None


def _read_text(path: Path, max_bytes: int) -> str:
    with open(path, "r", encoding="utf-8", errors="ignore") as handle:
        return handle.read(max_bytes)


def _chunks(text: str) -> list:
    text = " ".join(text.split())
    if not text:
        return []
    chunks = []
    start = 0
    while start < len(text):
        end = start + CHUNK_SIZE
        chunks.append(text[start:end])
        if end >= len(text):
            break
        start = max(start + 1, end - CHUNK_OVERLAP)
    return chunks


def _candidate_files(folder: Path):
    for root, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs
                         if d.lower() not in SKIP_DIRECTORIES
                         and not d.startswith("."))
        for name in sorted(files):
            path = Path(root) / name
            if path.suffix.lower() in TEXT_SUFFIXES:
                yield path


def index_folder(folder: Path | str, max_files: int | None = None,
                 max_file_bytes: int | None = None,
                 collection=None) -> dict:
    """Index one folder. Returns a small report; never raises for one file."""
    folder = Path(os.path.expandvars(os.path.expanduser(str(folder))))
    max_files = int(max_files if max_files is not None
                    else get_setting("knowledge_max_files", DEFAULT_MAX_FILES))
    max_file_bytes = int(
        max_file_bytes if max_file_bytes is not None
        else get_setting("knowledge_max_file_bytes", DEFAULT_MAX_FILE_BYTES))

    report = {"folder": str(folder), "files": 0, "chunks": 0,
              "skipped": 0, "pruned": 0, "truncated": False,
              "errors": [], "failed": []}
    if not folder.is_dir():
        report["errors"].append("Not a folder")
        return report

    collection = collection or _document_collection()
    if collection is None:
        report["errors"].append("Semantic memory is unavailable")
        return report

    # Python's hash() is salted per process, so ids built from it changed on
    # every restart and re-indexing duplicated the folder instead of
    # replacing it. A digest is stable across runs. Not a security use:
    # it names a folder, it protects nothing.
    folder_key = hashlib.sha1(str(folder).lower().encode(
        "utf-8", "ignore"), usedforsecurity=False).hexdigest()[:12]
    root_real = folder.resolve()
    examined = 0
    current_ids = set()
    for path in _candidate_files(folder):
        examined += 1
        if examined > max_files:
            report["truncated"] = True
            break
        try:
            # A symlink inside an opted-in folder can point anywhere. Index
            # only files that really live under this folder.
            path.resolve().relative_to(root_real)
        except (OSError, ValueError):
            logger.info("[Knowledge] Skipped link outside folder: %s", path)
            report["skipped"] += 1
            continue

        try:
            if path.stat().st_size > max_file_bytes:
                report["skipped"] += 1
                continue
            text = _read_text(path, max_file_bytes)
        except OSError as error:
            logger.info("[Knowledge] Skipped %s: %s", path, error)
            report["skipped"] += 1
            continue

        chunks = _chunks(text)
        if not chunks:
            report["skipped"] += 1
            continue

        relative = str(path.relative_to(folder)).replace("\\", "/")
        ids = [f"folder:{folder_key}:{relative}:{index}"
               for index in range(len(chunks))]
        metadatas = [{"source": str(path), "folder": str(folder),
                      "file": relative} for _ in chunks]
        try:
            if hasattr(collection, "upsert"):
                collection.upsert(documents=chunks, ids=ids,
                                  metadatas=metadatas)
            else:
                collection.add(documents=chunks, ids=ids, metadatas=metadatas)
        except Exception as error:
            logger.info("[Knowledge] Could not index %s: %s", path, error)
            report["failed"].append(str(path.name))
            report["skipped"] += 1
            continue
        current_ids.update(ids)
        report["files"] += 1
        report["chunks"] += len(chunks)

    # A deleted or renamed file leaves its old chunks behind; they would keep
    # answering searches with text that no longer exists. Pruning is skipped
    # when the walk hit the file cap, because the unvisited files' chunks are
    # not stale - they are just outside this pass.
    if not report["truncated"]:
        report["pruned"] = _prune_stale(collection, folder, current_ids)

    return report


def _prune_stale(collection, folder: Path, current_ids: set) -> int:
    """Delete chunks for this folder that this pass did not produce."""
    getter = getattr(collection, "get", None)
    deleter = getattr(collection, "delete", None)
    if getter is None or deleter is None:
        return 0
    try:
        result = getter(where={"folder": str(folder)})
    except Exception as error:
        logger.info("[Knowledge] Could not list old chunks for %s: %s",
                    folder, error)
        return 0
    if not isinstance(result, dict):
        return 0

    stale = [str(item) for item in (result.get("ids") or [])
             if str(item) not in current_ids]
    pruned = 0
    # Bounded batches: some vector stores cap the size of a delete request.
    for start in range(0, len(stale), 400):
        batch = stale[start:start + 400]
        try:
            deleter(ids=batch)
            pruned += len(batch)
        except Exception as error:
            logger.info("[Knowledge] Could not prune old chunks for %s: %s",
                        folder, error)
            break
    return pruned


def index_configured_folders() -> list:
    return [index_folder(folder) for folder in configured_folders()]


def _summarise(reports: list) -> str:
    if not reports:
        return ("No folders are listed for indexing. Add them to "
                "'knowledge_folders' in config.json first.")
    parts = []
    errors = 0
    for report in reports:
        name = Path(report.get("folder", "?")).name or report.get("folder")
        if report.get("errors"):
            errors += 1
            parts.append(f"{name}: {report['errors'][0]}")
            continue
        line = f"{name}: {report.get('files', 0)} files, {report.get('chunks', 0)} chunks"
        if report.get("pruned"):
            line += f", {report['pruned']} stale chunks removed"
        if report.get("truncated"):
            line += " (stopped at the file cap)"
        if report.get("skipped"):
            line += f", {report['skipped']} skipped"
        if report.get("failed"):
            line += f", {len(report['failed'])} failed to store"
        parts.append(line)
    if errors:
        parts.append("Check that those folders exist and semantic memory is on.")
    return "Folder knowledge: " + "; ".join(parts) + "."


def _index_in_background(say) -> None:
    """Index off the command thread, then report once, when it is done."""
    try:
        say(_summarise(index_configured_folders()))
    except Exception:
        logger.exception("[Knowledge] Background indexing failed")
        say("Folder indexing failed. Check the log for the error.")
    finally:
        _indexing.clear()


def handle_knowledge_request(command: str) -> bool:
    """Voice/text route. True when the command was about folder knowledge."""
    text = " ".join(str(command or "").lower().split()).strip(" ?.!")
    if not text:
        return False

    if any(phrase in text for phrase in (
            "index my folders", "index my knowledge folders",
            "refresh folder knowledge", "refresh the folder index",
            "reindex my folders", "re-index my folders")):
        from assistant.speech import speak
        if not configured_folders():
            # Nothing to do, so answer now instead of starting a thread.
            speak(_summarise([]))
            return True
        if _indexing.is_set():
            speak("Folder indexing is already running.")
            return True
        # A 200-file pass can take minutes. The voice loop must stay free
        # while it runs, so the work goes to a thread and the summary arrives
        # when it is actually finished.
        _indexing.set()
        speak("Indexing the folders you opted into. I will tell you when it is done.")
        threading.Thread(target=_index_in_background, args=(speak,),
                         daemon=True, name="tejas-folder-index").start()
        return True

    if any(phrase in text for phrase in (
            "what folders do you know", "list knowledge folders",
            "list my knowledge folders", "which folders do you know",
            "folder knowledge status")):
        from assistant.speech import speak
        folders = configured_folders()
        if not folders:
            speak("I am not indexing any folders yet. Add them to "
                  "knowledge_folders in config.json, then ask me to index "
                  "my knowledge folders.")
        else:
            speak("I am set up to know: "
                  + "; ".join(str(folder) for folder in folders)
                  + ". Ask me to index my knowledge folders to refresh it.")
        return True

    return False
