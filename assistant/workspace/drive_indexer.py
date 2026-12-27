"""Bi-directional Google Drive Semantic Indexer.

Synchronizes Google Drive documents with local ChromaDB vector memory, with:
- Durable Google account ownership (DEF-53): derived strictly from
  authenticated ``auth.get_connected_account_id()``, persisted in SQLite and
  ChromaDB metadata, filtered on every search/fallback/export/delete, and
  quarantining legacy unowned records.
- Strict demo/live isolation (DEF-54): demo sync/export live exclusively in
  ephemeral in-memory storage on the indexer instance; demo never writes to
  persistent SQLite or ChromaDB, live searches never return demo records, and
  demo searches never return live records.
- Truthful persistence & durable deletion (DEF-55): unavailable ChromaDB
  reports ``status="metadata_only"``, ``indexed=False``, ``chunks_persisted=0``;
  failed vector deletions persist ``pending_delete=1`` (hidden from active
  search and retried on subsequent syncs/restarts); failed stale tail-chunk
  cleanup reports ``status="partial"``.
- Bounded fallback retrieval (RC6-08) and pre-chunk credential redaction
  (RC6-05 / RC6-06).
"""

import logging
import re
import threading
import time
from typing import Any, Dict, List, Optional

from assistant.control.store import ControlStore
from assistant.workspace import auth as ws_auth
from assistant.workspace.drive import (
    _mock_drive_files,
    list_drive_files,
    read_drive_file,
    upload_drive_file,
)

logger = logging.getLogger(__name__)

COLLECTION_NAME = "google_drive_index"

_drive_collection = None
_indexer_initialized = False
_drive_collection_lock = threading.Lock()


def _get_drive_collection():
    """Initializes or retrieves the persistent ChromaDB collection for Drive documents."""
    global _drive_collection, _indexer_initialized
    if _drive_collection is not None:
        return _drive_collection

    with _drive_collection_lock:
        if _drive_collection is not None:
            return _drive_collection
        try:
            from assistant.memory import _memory_enabled, chroma_client
            if _memory_enabled and chroma_client is not None:
                _drive_collection = chroma_client.get_or_create_collection(
                    name=COLLECTION_NAME,
                    metadata={"hnsw:space": "cosine"},
                )
                _indexer_initialized = True
                return _drive_collection
        except Exception as e:
            logger.debug("ChromaDB not available for drive indexer: %s", e)

    return None


def reset_drive_collection():
    """Resets the cached Drive collection to allow testing or path redirection."""
    global _drive_collection, _indexer_initialized
    with _drive_collection_lock:
        _drive_collection = None
        _indexer_initialized = False


def chunk_text(text: str, chunk_size: int = 600, overlap: int = 100) -> List[str]:
    """Splits text into overlapping chunks respecting sentence/line boundaries."""
    if not text or not text.strip():
        return []

    text = re.sub(r"\r\n", "\n", text).strip()
    if len(text) <= chunk_size:
        return [text]

    chunks = []
    start = 0
    while start < len(text):
        end = start + chunk_size
        if end >= len(text):
            chunks.append(text[start:].strip())
            break

        split_idx = text.rfind("\n", start + chunk_size // 2, end)
        if split_idx == -1:
            split_idx = text.rfind(". ", start + chunk_size // 2, end)
            if split_idx != -1:
                split_idx += 1

        if split_idx == -1 or split_idx <= start:
            split_idx = end

        chunk = text[start:split_idx].strip()
        if chunk:
            chunks.append(chunk)

        start = max(split_idx, start + chunk_size - overlap)

    return [c for c in chunks if c]


def _resolve_trusted_account_id() -> str:
    """Resolve authenticated Google account ID strictly from trusted OAuth state."""
    return str(ws_auth.get_connected_account_id() or "").strip()


def _auth_session_changed(start_gen: int, expected_account: str) -> bool:
    """True if auth generation bumped OR resolved account identity changed."""
    if ws_auth.get_auth_generation() != start_gen:
        return True
    current = _resolve_trusted_account_id()
    return current != expected_account


def _prune_stale_chunks_after_upsert(collection, file_id: str, account_id: str,
                                     keep_ids: List[str], old_count: int) -> bool:
    """Delete leftover chunks for ``(file_id, account_id)`` not in ``keep_ids``.

    Works across outage recovery even if SQLite recorded ``chunk_count=0`` while
    ChromaDB still held older chunks from a prior version. Returns True if clean.
    """
    if collection is None:
        return True
    keep_set = set(keep_ids)
    stale_ids: List[str] = [
        f"drive_{file_id}_chunk_{i}"
        for i in range(len(keep_ids), max(len(keep_ids), int(old_count or 0)))
        if f"drive_{file_id}_chunk_{i}" not in keep_set
    ]
    if hasattr(collection, "get"):
        try:
            existing = collection.get(where={"$and": [
                {"file_id": {"$eq": file_id}},
                {"account_id": {"$eq": account_id}},
            ]})
            for cid in (existing or {}).get("ids") or ():
                if cid not in keep_set and cid not in stale_ids:
                    stale_ids.append(cid)
        except Exception as err:
            logger.debug("Could not enumerate existing chunks for %s: %s", file_id, type(err).__name__)
    if not stale_ids:
        return True
    try:
        collection.delete(ids=stale_ids)
        return True
    except Exception as err:
        logger.warning("Failed deleting stale tail chunks for %s: %s", file_id, err)
        return False


class DriveSemanticIndexer:
    """Orchestrates bi-directional synchronization and semantic querying for Google Drive."""

    def __init__(self, store: Optional[ControlStore] = None):
        self._store = store
        # Isolated ephemeral demo storage: never persisted to live SQLite or ChromaDB.
        self._demo_records: Dict[str, Dict[str, Any]] = {}
        self._demo_chunks: Dict[str, List[Dict[str, Any]]] = {}

    @property
    def store(self) -> ControlStore:
        if self._store is None:
            self._store = ControlStore()
        return self._store

    @store.setter
    def store(self, value: Optional[ControlStore]):
        self._store = value

    def close(self):
        """Closes the underlying store connection."""
        if self._store is not None:
            self._store.close()
            self._store = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()
        return False

    def _empty_sync_result(
        self,
        *,
        live: bool,
        demo: bool,
        ok: bool,
        status: str,
        notice: str = "",
        error: str = "",
        discovered: int = 0,
        unvisited_preserved: int = 0,
        account_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        summary = self.store.get_drive_sync_summary(account_id=account_id)
        out = {
            "live": live,
            "demo": demo,
            "ok": ok,
            "status": status,
            "notice": notice,
            "indexed": 0,
            "updated": 0,
            "deleted": 0,
            "discovered": discovered,
            "fetched": 0,
            "extracted": 0,
            "sanitized": 0,
            "chunks_generated": 0,
            "chunks_persisted": 0,
            "chunks_added": 0,
            "metadata_committed": 0,
            "failed_files": [],
            "failed_deletions": [],
            "stale_cleanup_failed": [],
            "skipped_files": [],
            "unvisited_preserved": unvisited_preserved,
            "total_files": summary.get("total_files", 0),
            "total_chunks": summary.get("total_chunks", 0),
            "pending_delete_count": summary.get("pending_delete_count", 0),
            "legacy_unowned_count": summary.get("legacy_unowned_count", 0),
            "last_sync_at": summary.get("last_sync_at", 0.0),
        }
        if error:
            out["error"] = error
        return out

    def _sync_demo_ephemeral(self, drive_files, full_reindex: bool) -> Dict[str, Any]:
        """Store demo Drive listings exclusively in ephemeral in-memory state."""
        from assistant.secret_redaction import sanitize_text
        from assistant.workspace.result import is_cancelled

        # Protect any existing live records (never mutate live SQLite/ChromaDB).
        live_owners = self.store.distinct_drive_accounts()
        if live_owners or self.store.list_drive_sync_files(include_legacy=True, include_pending_delete=True):
            return self._empty_sync_result(
                live=False,
                demo=True,
                ok=False,
                status="demo_isolated",
                notice="Demo listing ignored to protect existing live Drive index.",
                discovered=len(drive_files),
                unvisited_preserved=len(self.store.list_drive_sync_files(include_legacy=True)),
            )

        indexed = 0
        updated = 0
        discovered = 0
        fetched = 0
        extracted = 0
        sanitized = 0
        chunks_generated = 0
        skipped: List[str] = []
        cancelled = False

        for file_meta in drive_files:
            if is_cancelled():
                cancelled = True
                break
            file_id = str(file_meta.get("id") or "")
            if not file_id:
                continue
            discovered += 1
            name = file_meta.get("name", "Untitled")
            mime_type = file_meta.get("mimeType", "text/plain")
            modified_time = file_meta.get("modifiedTime", "")
            web_view_link = file_meta.get("webViewLink", "")
            existing = self._demo_records.get(file_id)
            is_new = existing is None
            if not is_new and not full_reindex and modified_time == existing.get("modified_time"):
                skipped.append(file_id)
                continue

            content = str(file_meta.get("content") or "")
            if not content:
                file_data = read_drive_file(file_id)
                content = str(file_data.get("content") or "") if isinstance(file_data, dict) else ""
            fetched += 1
            if content:
                extracted += 1
            redacted, had_red = sanitize_text(content)
            if had_red:
                sanitized += 1
            chunks = chunk_text(redacted)
            chunks_generated += len(chunks)
            self._demo_records[file_id] = {
                "file_id": file_id,
                "name": name,
                "mime_type": mime_type,
                "modified_time": modified_time,
                "last_indexed_at": time.time(),
                "chunk_count": len(chunks),
                "web_view_link": web_view_link,
                "source_mode": "demo",
            }
            self._demo_chunks[file_id] = [
                {
                    "file_id": file_id,
                    "name": name,
                    "mime_type": mime_type,
                    "snippet": c,
                    "web_view_link": web_view_link,
                    "chunk_index": i,
                }
                for i, c in enumerate(chunks)
            ]
            if is_new:
                indexed += 1
            else:
                updated += 1

        total_demo_chunks = sum(len(v) for v in self._demo_chunks.values())
        return {
            "live": False,
            "demo": True,
            "ok": not cancelled,
            "status": "cancelled" if cancelled else "demo",
            "notice": str(getattr(drive_files, "notice", "") or "[Demo Mode] Indexed in ephemeral memory only."),
            "indexed": indexed,
            "updated": updated,
            "deleted": 0,
            "discovered": discovered,
            "fetched": fetched,
            "extracted": extracted,
            "sanitized": sanitized,
            "chunks_generated": chunks_generated,
            "chunks_persisted": 0,
            "chunks_ephemeral": total_demo_chunks,
            "chunks_added": 0,
            "metadata_committed": 0,
            "failed_files": [],
            "failed_deletions": [],
            "stale_cleanup_failed": [],
            "skipped_files": skipped,
            "unvisited_preserved": 0,
            "total_files": len(self._demo_records),
            "total_chunks": total_demo_chunks,
            "last_sync_at": time.time(),
        }

    def _delete_vector_chunks(self, collection, file_id: str, account_id: str, old_count: int) -> bool:
        """Delete vector chunks for ``file_id`` owned by ``account_id``.

        Returns True only when deletion is confirmed (or zero chunks existed).
        """
        if collection is None:
            return old_count <= 0
        try:
            collection.delete(where={"$and": [
                {"file_id": {"$eq": file_id}},
                {"account_id": {"$eq": account_id}},
            ]})
            return True
        except Exception:
            if old_count <= 0:
                return False
            old_ids = [f"drive_{file_id}_chunk_{i}" for i in range(old_count)]
            try:
                collection.delete(ids=old_ids)
                return True
            except Exception as err:
                logger.warning(
                    "Vector delete failed for Drive file %s (%s); retaining pending_delete state.",
                    file_id, type(err).__name__,
                )
                return False

    def sync_drive_index(
        self,
        full_reindex: bool = False,
        limit: int = 50,
        *,
        authoritative_delete: bool = False,
        deleted_ids: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Synchronize Google Drive documents with durable account isolation and honest counters."""
        from assistant.secret_redaction import sanitize_text
        from assistant.workspace.result import is_cancelled

        if is_cancelled():
            return self._empty_sync_result(
                live=False, demo=False, ok=False, status="cancelled",
                notice="Cancelled before Drive sync.",
                unvisited_preserved=len(self.store.list_drive_sync_files()),
            )

        start_gen = ws_auth.get_auth_generation()
        req_limit = max(1, int(limit))
        drive_files = list_drive_files(limit=req_limit)
        if not getattr(drive_files, "ok", True):
            return self._empty_sync_result(
                live=bool(getattr(drive_files, "live", False)),
                demo=bool(getattr(drive_files, "demo", False)),
                ok=False,
                status=str(getattr(drive_files, "status", "unavailable")),
                notice=str(getattr(drive_files, "notice", "")),
                error=str(getattr(drive_files, "error", "")),
                unvisited_preserved=len(self.store.list_drive_sync_files()),
            )

        is_demo = bool(getattr(drive_files, "demo", False))
        is_live = bool(getattr(drive_files, "live", True)) and not is_demo
        if is_demo:
            return self._sync_demo_ephemeral(drive_files, full_reindex=full_reindex)

        # Live path: require unchanged auth generation and trusted account identity (fail closed).
        if ws_auth.get_auth_generation() != start_gen:
            return self._empty_sync_result(
                live=True, demo=False, ok=False, status="account_changed",
                notice="Google authentication changed during Drive listing; sync aborted.",
                discovered=len(drive_files),
                unvisited_preserved=len(self.store.list_drive_sync_files(include_legacy=True)),
            )
        current_account = _resolve_trusted_account_id()
        if not current_account:
            return self._empty_sync_result(
                live=True, demo=False, ok=False, status="account_identity_unavailable",
                notice="Could not verify connected Google account identity; Drive index unchanged.",
                discovered=len(drive_files),
                unvisited_preserved=len(self.store.list_drive_sync_files(include_legacy=True)),
            )
        if _auth_session_changed(start_gen, current_account):
            return self._empty_sync_result(
                live=True, demo=False, ok=False, status="account_changed",
                notice="Google authentication changed while resolving account identity; sync aborted.",
                discovered=len(drive_files),
                unvisited_preserved=len(self.store.list_drive_sync_files(include_legacy=True)),
            )

        existing_owners = self.store.distinct_drive_accounts()
        other_owners = [a for a in existing_owners if a != current_account]
        if other_owners:
            return self._empty_sync_result(
                live=True, demo=False, ok=False, status="account_changed",
                notice="Connected Google account differs from the indexed account; prior index preserved.",
                discovered=len(drive_files),
                unvisited_preserved=len(self.store.list_drive_sync_files(include_legacy=True)),
                account_id=current_account,
            )

        next_page_token = str(getattr(drive_files, "next_page_token", "") or "")
        is_truncated = (
            bool(getattr(drive_files, "truncated", False))
            or bool(next_page_token)
            or (len(drive_files) >= req_limit)
        )

        # Load account-owned active AND pending_delete records (never legacy unowned rows).
        all_acct_records = {
            f["file_id"]: f
            for f in self.store.list_drive_sync_files(
                account_id=current_account,
                include_pending_delete=True,
                include_legacy=False,
            )
        }
        active_records = {
            fid: rec for fid, rec in all_acct_records.items()
            if not rec.get("pending_delete") and rec.get("sync_status") != "pending_delete"
        }
        pending_delete_records = {
            fid: rec for fid, rec in all_acct_records.items()
            if rec.get("pending_delete") or rec.get("sync_status") == "pending_delete"
        }

        collection = _get_drive_collection()
        indexed_count = 0
        updated_count = 0
        deleted_count = 0
        discovered_count = 0
        fetched_count = 0
        extracted_count = 0
        sanitized_count = 0
        chunks_generated = 0
        chunks_persisted = 0
        metadata_committed = 0
        had_metadata_only = False
        failed_files: List[str] = []
        failed_deletions: List[str] = []
        stale_cleanup_failed: List[str] = []
        skipped_files: List[str] = []
        seen_file_ids = set()
        cancelled = False
        account_changed_midflight = False

        for file_meta in drive_files:
            if is_cancelled():
                cancelled = True
                break
            if _auth_session_changed(start_gen, current_account):
                account_changed_midflight = True
                break
            file_id = file_meta.get("id")
            if not file_id:
                continue

            discovered_count += 1
            seen_file_ids.add(file_id)
            name = file_meta.get("name", "Untitled")
            mime_type = file_meta.get("mimeType", "text/plain")
            modified_time = file_meta.get("modifiedTime", "")
            web_view_link = file_meta.get("webViewLink", "")

            existing_record = active_records.get(file_id)
            is_new = existing_record is None
            existing_status = str((existing_record or {}).get("sync_status") or "active")
            needs_vector_recovery = existing_status in ("metadata_only", "partial")
            has_changed = (
                is_new
                or full_reindex
                or needs_vector_recovery
                or (modified_time and modified_time != existing_record.get("modified_time"))
            )
            if not has_changed:
                skipped_files.append(str(file_id))
                continue

            content = file_meta.get("content", "")
            if not content:
                try:
                    file_data = read_drive_file(file_id)
                except Exception as read_err:
                    logger.error("Failed reading Drive file %s: %s", file_id, type(read_err).__name__)
                    failed_files.append(str(file_id))
                    continue
                if _auth_session_changed(start_gen, current_account):
                    account_changed_midflight = True
                    break
                if isinstance(file_data, dict) and file_data.get("ok") is False:
                    if str(file_data.get("status") or "") == "account_changed":
                        account_changed_midflight = True
                        break
                    logger.warning(
                        "Skipping Drive file %s after read failure (%s); preserving prior index.",
                        file_id, file_data.get("status"),
                    )
                    failed_files.append(str(file_id))
                    continue
                content = file_data.get("content", "") if isinstance(file_data, dict) else ""
            fetched_count += 1
            if content:
                extracted_count += 1

            redacted_content, had_redaction = sanitize_text(content)
            if had_redaction:
                sanitized_count += 1
            chunks = chunk_text(redacted_content)
            chunks_generated += len(chunks)
            now = time.time()

            if not chunks:
                logger.warning("No indexable text chunks extracted for Drive file %s (%s)", file_id, name)

            # Final auth check BEFORE mutating vector store or SQLite.
            if _auth_session_changed(start_gen, current_account):
                account_changed_midflight = True
                break

            upserted_chunk_ids: List[str] = []
            upsert_failed = False
            if collection is not None and chunks:
                chunk_ids = [f"drive_{file_id}_chunk_{i}" for i in range(len(chunks))]
                metadatas = [
                    {
                        "file_id": file_id,
                        "name": name,
                        "mime_type": mime_type,
                        "web_view_link": web_view_link,
                        "modified_time": modified_time,
                        "chunk_index": i,
                        "untrusted": True,
                        "redacted_secrets": had_redaction,
                        "source_mode": "live",
                        "account_id": current_account,
                    }
                    for i in range(len(chunks))
                ]
                try:
                    collection.upsert(documents=chunks, ids=chunk_ids, metadatas=metadatas)
                    upserted_chunk_ids = chunk_ids
                except Exception as e:
                    upsert_failed = True
                    failed_files.append(str(file_id))
                    logger.error("Failed indexing chunks into ChromaDB for %s: %s", file_id, e)

            if upsert_failed:
                continue

            # Prune ALL stale chunks not in upserted_chunk_ids (handles empty replacement
            # and outage recovery where SQLite previously recorded chunk_count=0).
            tail_failed = False
            if collection is not None and not is_new:
                old_count = int(existing_record.get("chunk_count") or 0)
                if not _prune_stale_chunks_after_upsert(
                    collection, file_id, current_account, upserted_chunk_ids, old_count
                ):
                    tail_failed = True
                    stale_cleanup_failed.append(str(file_id))

            # Verify auth generation once more before committing SQLite metadata.
            if _auth_session_changed(start_gen, current_account):
                if collection is not None and is_new and upserted_chunk_ids:
                    try:
                        collection.delete(ids=upserted_chunk_ids)
                    except Exception:
                        logger.debug("Rollback delete failed after auth change for %s.", file_id, exc_info=True)
                account_changed_midflight = True
                break

            # NEVER count generated chunks as persisted when ChromaDB is unavailable.
            if collection is not None:
                persisted_for_file = len(upserted_chunk_ids)
                if tail_failed:
                    row_status = "partial"
                elif not chunks:
                    row_status = "empty"
                else:
                    row_status = "active"
            else:
                persisted_for_file = 0
                if chunks or not is_new:
                    row_status = "metadata_only"
                    had_metadata_only = True
                else:
                    row_status = "metadata_only"
                    had_metadata_only = True

            try:
                self.store.save_drive_sync_file(
                    file_id=file_id,
                    name=name,
                    mime_type=mime_type,
                    modified_time=modified_time,
                    last_indexed_at=now,
                    chunk_count=max(persisted_for_file, int(existing_record.get("chunk_count") or 0)) if tail_failed else persisted_for_file,
                    web_view_link=web_view_link,
                    account_id=current_account,
                    pending_delete=0,
                    sync_status=row_status,
                    source_mode="live",
                )
                metadata_committed += 1
            except Exception as e:
                if collection is not None and is_new and upserted_chunk_ids:
                    try:
                        collection.delete(ids=upserted_chunk_ids)
                    except Exception:
                        logger.debug("Rollback delete failed for %s.", file_id, exc_info=True)
                logger.error("Failed saving drive sync state for %s: %s", file_id, e)
                raise

            if is_new:
                indexed_count += 1
            else:
                updated_count += 1
            chunks_persisted += persisted_for_file

        # Deletion queue: skip if auth changed mid-flight.
        to_delete: List[str] = []
        if not account_changed_midflight:
            to_delete.extend(pending_delete_records.keys())
            if deleted_ids:
                to_delete.extend(str(fid) for fid in deleted_ids if fid in active_records)
            elif (authoritative_delete and not is_truncated
                  and not cancelled and not failed_files):
                to_delete.extend(fid for fid in active_records if fid not in seen_file_ids)

        for stale_file_id in dict.fromkeys(to_delete):
            if is_cancelled():
                cancelled = True
                break
            if _auth_session_changed(start_gen, current_account):
                account_changed_midflight = True
                break
            stale_record = all_acct_records.get(stale_file_id)
            if stale_record is None:
                continue
            self.store.mark_drive_sync_pending_delete(stale_file_id, account_id=current_account)
            old_count = int(stale_record.get("chunk_count") or 0)
            if self._delete_vector_chunks(collection, stale_file_id, current_account, old_count):
                self.store.delete_drive_sync_file(stale_file_id, account_id=current_account)
                deleted_count += 1
            else:
                failed_deletions.append(stale_file_id)

        unvisited_preserved = sum(
            1 for fid in active_records
            if fid not in seen_file_ids and fid not in set(to_delete)
        )
        summary = self.store.get_drive_sync_summary(account_id=current_account)

        if account_changed_midflight:
            status = "account_changed"
            ok = False
        elif cancelled:
            status = "cancelled"
            ok = False
        elif failed_files and (indexed_count + updated_count == 0) and not deleted_count:
            status = "failed"
            ok = False
        elif failed_files or failed_deletions or stale_cleanup_failed:
            status = "partial"
            ok = False
        elif had_metadata_only:
            status = "metadata_only"
            ok = True
        else:
            status = "success"
            ok = True

        return {
            "live": is_live,
            "demo": False,
            "ok": ok,
            "status": status,
            "notice": str(getattr(drive_files, "notice", "")),
            "indexed": indexed_count,
            "updated": updated_count,
            "deleted": deleted_count,
            "discovered": discovered_count,
            "fetched": fetched_count,
            "extracted": extracted_count,
            "sanitized": sanitized_count,
            "chunks_generated": chunks_generated,
            "chunks_persisted": chunks_persisted,
            "chunks_added": chunks_persisted,
            "metadata_committed": metadata_committed,
            "failed_files": failed_files,
            "failed_deletions": failed_deletions,
            "stale_cleanup_failed": stale_cleanup_failed,
            "skipped_files": skipped_files,
            "unvisited_preserved": unvisited_preserved,
            "truncated": is_truncated,
            "total_files": summary.get("total_files", 0),
            "total_chunks": summary.get("total_chunks", 0),
            "pending_delete_count": summary.get("pending_delete_count", 0),
            "legacy_unowned_count": summary.get("legacy_unowned_count", 0),
            "last_sync_at": summary.get("last_sync_at", 0.0),
        }

    def _search_demo_ephemeral(self, query: str, max_hits: int, mime_type: Optional[str]) -> List[Dict[str, Any]]:
        from assistant.secret_redaction import sanitize_text
        from assistant.workspace.result import is_cancelled

        q_lower = query.lower()
        q_tokens = [tok for tok in re.findall(r"[a-z0-9]+", q_lower) if len(tok) >= 3]
        scored: List[tuple] = []
        if self._demo_chunks:
            for file_id, chunk_list in self._demo_chunks.items():
                for c in chunk_list:
                    if is_cancelled():
                        break
                    if mime_type and c.get("mime_type") != mime_type:
                        continue
                    hay = f"{c.get('name', '')} {c.get('snippet', '')}".lower()
                    if q_lower in hay:
                        score = 0.9
                    elif q_tokens:
                        matched = sum(1 for tok in q_tokens if tok in hay)
                        if not matched:
                            continue
                        score = round(0.5 + 0.35 * (matched / len(q_tokens)), 3)
                    else:
                        continue
                    safe_snip, _ = sanitize_text(str(c.get("snippet") or "")[:300])
                    scored.append((score, {
                        "file_id": file_id,
                        "name": c.get("name", "Untitled"),
                        "mime_type": c.get("mime_type", "text/plain"),
                        "snippet": safe_snip,
                        "relevance": score,
                        "web_view_link": c.get("web_view_link", ""),
                        "chunk_index": c.get("chunk_index", 0),
                        "demo": True,
                    }))
            scored.sort(key=lambda item: item[0], reverse=True)
            return [item[1] for item in scored[:max_hits]]

        for f in _mock_drive_files:
            if is_cancelled():
                break
            if mime_type and f.get("mimeType") != mime_type:
                continue
            name = str(f.get("name") or "")
            raw_content = str(f.get("content") or "")
            hay = f"{name} {raw_content}".lower()
            if q_lower in hay:
                score = 0.9
            elif q_tokens:
                matched = sum(1 for tok in q_tokens if tok in hay)
                if not matched:
                    continue
                score = round(0.5 + 0.35 * (matched / len(q_tokens)), 3)
            else:
                continue
            safe_snip, _ = sanitize_text(raw_content[:300])
            scored.append((score, {
                "file_id": f.get("id", ""),
                "name": name,
                "mime_type": f.get("mimeType", "text/plain"),
                "snippet": safe_snip,
                "relevance": score,
                "web_view_link": f.get("webViewLink", ""),
                "chunk_index": 0,
                "demo": True,
            }))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [item[1] for item in scored[:max_hits]]

    def semantic_search(
        self,
        query: str,
        limit: int = 5,
        mime_type: Optional[str] = None,
        *,
        allow_remote_fetch: bool = False,
        max_fallback_reads: int = 3,
    ) -> List[Dict[str, Any]]:
        """Queries account-owned live vectors/metadata (or ephemeral demo store when demo is enabled)."""
        from assistant.secret_redaction import sanitize_text
        from assistant.workspace.result import is_cancelled, is_demo_enabled

        if not query or not query.strip():
            return []
        max_hits = max(1, int(limit))

        start_gen = ws_auth.get_auth_generation()
        current_account = _resolve_trusted_account_id()
        if not current_account:
            # Disconnected: NEVER expose cached live vectors or metadata.
            if is_demo_enabled():
                return self._search_demo_ephemeral(query, max_hits, mime_type)
            return []

        # Exclude pending_delete and legacy unowned records from active search.
        active_records = {
            r["file_id"]: r
            for r in self.store.list_drive_sync_files(
                account_id=current_account,
                include_pending_delete=False,
                include_legacy=False,
            )
        }
        # Vector search ONLY serves records whose vector state is currently active
        # (never stale v1 chunks behind a metadata_only/partial/empty row).
        vector_ready_ids = {
            fid for fid, r in active_records.items()
            if str(r.get("sync_status") or "active") == "active"
        }

        collection = _get_drive_collection()
        if collection is not None and collection.count() > 0:
            try:
                clauses = [
                    {"account_id": {"$eq": current_account}},
                    {"source_mode": {"$eq": "live"}},
                ]
                if mime_type:
                    clauses.append({"mime_type": {"$eq": mime_type}})
                where_filter = {"$and": clauses}
                results = collection.query(
                    query_texts=[query],
                    n_results=min(max_hits, collection.count()),
                    where=where_filter,
                )
                if _auth_session_changed(start_gen, current_account):
                    return []
                docs = results.get("documents", [[]])[0]
                metas = results.get("metadatas", [[]])[0]
                distances = results.get("distances", [[]])[0] if "distances" in results else []

                matches = []
                for idx, doc in enumerate(docs):
                    meta = metas[idx] if idx < len(metas) else {}
                    fid = str(meta.get("file_id") or "")
                    # Defense in depth: post-filter even if collection mock ignores `where`.
                    if meta.get("account_id") != current_account:
                        continue
                    if meta.get("source_mode") != "live":
                        continue
                    if fid not in vector_ready_ids:
                        continue
                    distance = distances[idx] if idx < len(distances) else 0.0
                    score = round(max(0.0, 1.0 - float(distance)), 3)
                    safe_doc, _ = sanitize_text(str(doc or ""))
                    matches.append({
                        "file_id": fid,
                        "name": meta.get("name", "Untitled"),
                        "mime_type": meta.get("mime_type", ""),
                        "snippet": safe_doc,
                        "relevance": score,
                        "web_view_link": meta.get("web_view_link", ""),
                        "chunk_index": meta.get("chunk_index", 0),
                    })
                return matches[:max_hits]
            except Exception as e:
                logger.error("ChromaDB semantic search failed: %s", e)

        # Pass 1: account-owned local metadata only (0 remote API calls).
        q_lower = query.lower()
        fallback_matches: List[Dict[str, Any]] = []
        unmatched_remote: List[Dict[str, Any]] = []
        for f in active_records.values():
            if is_cancelled() or len(fallback_matches) >= max_hits:
                break
            if mime_type and (f.get("mime_type") or f.get("mimeType")) != mime_type:
                continue
            name = str(f.get("name") or "")
            raw_content = str(f.get("content") or f.get("snippet") or "")
            if q_lower in name.lower() or (raw_content and q_lower in raw_content.lower()):
                safe_snippet, _ = sanitize_text(
                    raw_content[:300] if raw_content else f"Matched keyword '{query}' in file {name}."
                )
                fallback_matches.append({
                    "file_id": f.get("file_id", ""),
                    "name": name,
                    "mime_type": f.get("mime_type", "text/plain"),
                    "snippet": safe_snippet,
                    "relevance": 0.75,
                    "web_view_link": f.get("web_view_link", ""),
                    "chunk_index": 0,
                })
            elif not raw_content:
                unmatched_remote.append(f)

        # Pass 2: optional bounded remote fetches only when caller opted in.
        if allow_remote_fetch and len(fallback_matches) < max_hits:
            reads_cap = max(0, int(max_fallback_reads))
            reads_done = 0
            for f in unmatched_remote:
                if is_cancelled() or len(fallback_matches) >= max_hits or reads_done >= reads_cap:
                    break
                reads_done += 1
                try:
                    d_info = read_drive_file(f["file_id"])
                except Exception as err:
                    logger.debug("Fallback read_drive_file failed for %s: %s", f.get("file_id"), type(err).__name__)
                    continue
                if isinstance(d_info, dict) and d_info.get("ok") is False:
                    continue
                raw_content = str((d_info or {}).get("content") or "") if isinstance(d_info, dict) else ""
                name = str(f.get("name") or "")
                if q_lower in name.lower() or q_lower in raw_content.lower():
                    safe_snippet, _ = sanitize_text(raw_content[:300])
                    fallback_matches.append({
                        "file_id": f.get("file_id", ""),
                        "name": name,
                        "mime_type": f.get("mime_type", "text/plain"),
                        "snippet": safe_snippet,
                        "relevance": 0.75,
                        "web_view_link": f.get("web_view_link", ""),
                        "chunk_index": 0,
                    })

        return fallback_matches[:max_hits]

    def export_to_drive(self, name: str, content: str, mime_type: str = "text/plain") -> Dict[str, Any]:
        """Uploads a file to Google Drive and indexes it safely without demo/live cross-contamination."""
        from assistant.secret_redaction import sanitize_text

        start_gen = ws_auth.get_auth_generation()
        start_account = _resolve_trusted_account_id()
        uploaded = upload_drive_file(name=name, content=content, mime_type=mime_type)
        file_id = uploaded.get("id")
        is_demo = bool(uploaded.get("demo", False))
        is_live = bool(uploaded.get("live", False)) and not is_demo

        if not file_id or (uploaded.get("ok") is False and str(uploaded.get("status") or "") != "account_changed"):
            return {
                "live": is_live,
                "demo": is_demo,
                "ok": False,
                "uploaded": False,
                "status": str(uploaded.get("status") or "error"),
                "notice": str(uploaded.get("notice") or ""),
                "error": uploaded.get("error", "Upload failed"),
                "indexed": False,
                "chunks_generated": 0,
                "chunks_persisted": 0,
                "chunks_indexed": 0,
            }

        now = time.time()
        modified_time = uploaded.get("modifiedTime") or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
        web_view_link = uploaded.get("webViewLink", "")
        redacted_content, had_redaction = sanitize_text(content)
        chunks = chunk_text(redacted_content)

        # Determine demo mode BEFORE any persistent indexing or SQLite write!
        if is_demo:
            self._demo_records[file_id] = {
                "file_id": file_id,
                "name": name,
                "mime_type": mime_type,
                "modified_time": modified_time,
                "last_indexed_at": now,
                "chunk_count": len(chunks),
                "web_view_link": web_view_link,
                "source_mode": "demo",
            }
            self._demo_chunks[file_id] = [
                {
                    "file_id": file_id,
                    "name": name,
                    "mime_type": mime_type,
                    "snippet": c,
                    "web_view_link": web_view_link,
                    "chunk_index": i,
                }
                for i, c in enumerate(chunks)
            ]
            return {
                "live": False,
                "demo": True,
                "ok": True,
                "uploaded": True,
                "status": "demo",
                "notice": str(uploaded.get("notice") or "[Demo Mode] Stored in ephemeral demo memory only."),
                "file_id": file_id,
                "name": name,
                "mime_type": mime_type,
                "chunks_generated": len(chunks),
                "chunks_persisted": 0,
                "chunks_ephemeral": len(chunks),
                "chunks_indexed": len(chunks),
                "web_view_link": web_view_link,
                "indexed": True,
            }

        # Live export: verify auth generation & account identity remained stable.
        # Upload already succeeded; NEVER retry the upload if auth changed or indexing fails.
        if (str(uploaded.get("status") or "") == "account_changed"
                or ws_auth.get_auth_generation() != start_gen
                or (start_account and _resolve_trusted_account_id() != start_account)):
            return {
                "live": is_live,
                "demo": False,
                "ok": False,
                "uploaded": True,
                "status": "account_changed",
                "notice": f"Uploaded '{name}' (ID: {file_id}), but Google authentication changed before local indexing; upload not retried.",
                "file_id": file_id,
                "name": name,
                "mime_type": mime_type,
                "chunks_generated": len(chunks),
                "chunks_persisted": 0,
                "chunks_indexed": 0,
                "web_view_link": web_view_link,
                "indexed": False,
            }

        current_account = start_account or _resolve_trusted_account_id()
        if not current_account:
            return {
                "live": is_live,
                "demo": False,
                "ok": False,
                "uploaded": True,
                "status": "partial",
                "notice": f"Uploaded '{name}' (ID: {file_id}), but could not verify Google account identity for local indexing.",
                "file_id": file_id,
                "name": name,
                "mime_type": mime_type,
                "chunks_generated": len(chunks),
                "chunks_persisted": 0,
                "chunks_indexed": 0,
                "web_view_link": web_view_link,
                "indexed": False,
            }

        other_owners = [a for a in self.store.distinct_drive_accounts() if a != current_account]
        if other_owners:
            return {
                "live": is_live,
                "demo": False,
                "ok": False,
                "uploaded": True,
                "status": "account_changed",
                "notice": f"Uploaded '{name}' (ID: {file_id}), but local index belongs to a different Google account.",
                "file_id": file_id,
                "name": name,
                "mime_type": mime_type,
                "chunks_generated": len(chunks),
                "chunks_persisted": 0,
                "chunks_indexed": 0,
                "web_view_link": web_view_link,
                "indexed": False,
            }

        upserted_chunk_ids: List[str] = []
        upsert_failed = False
        collection = _get_drive_collection()
        if collection is not None and chunks:
            chunk_ids = [f"drive_{file_id}_chunk_{i}" for i in range(len(chunks))]
            metadatas = [
                {
                    "file_id": file_id,
                    "name": name,
                    "mime_type": mime_type,
                    "web_view_link": web_view_link,
                    "modified_time": modified_time,
                    "chunk_index": i,
                    "untrusted": True,
                    "redacted_secrets": had_redaction,
                    "source_mode": "live",
                    "account_id": current_account,
                }
                for i in range(len(chunks))
            ]
            try:
                collection.upsert(documents=chunks, ids=chunk_ids, metadatas=metadatas)
                upserted_chunk_ids = chunk_ids
            except Exception as e:
                upsert_failed = True
                logger.error("Failed indexing exported file into ChromaDB: %s", e)

        if upsert_failed:
            return {
                "live": is_live,
                "demo": False,
                "ok": False,
                "uploaded": True,
                "status": "partial",
                "notice": f"Uploaded '{name}' (ID: {file_id}), but vector indexing failed.",
                "file_id": file_id,
                "name": name,
                "mime_type": mime_type,
                "chunks_generated": len(chunks),
                "chunks_persisted": 0,
                "chunks_indexed": 0,
                "web_view_link": web_view_link,
                "indexed": False,
            }

        has_vectors = collection is not None and (len(upserted_chunk_ids) > 0 or not chunks)
        persisted_count = len(upserted_chunk_ids) if collection is not None else 0
        row_status = "active" if has_vectors else "metadata_only"

        try:
            self.store.save_drive_sync_file(
                file_id=file_id,
                name=name,
                mime_type=mime_type,
                modified_time=modified_time,
                last_indexed_at=now,
                chunk_count=persisted_count,
                web_view_link=web_view_link,
                account_id=current_account,
                pending_delete=0,
                sync_status=row_status,
                source_mode="live",
            )
        except Exception as e:
            if collection is not None and upserted_chunk_ids:
                try:
                    collection.delete(ids=upserted_chunk_ids)
                except Exception:
                    logger.debug("Best-effort rollback failed.", exc_info=True)
            logger.error("Failed saving exported file record in store: %s", e)
            raise

        return {
            "live": is_live,
            "demo": False,
            "ok": True,
            "uploaded": True,
            "status": "success" if has_vectors else "metadata_only",
            "notice": (
                str(uploaded.get("notice") or "")
                if has_vectors
                else f"Uploaded '{name}' (ID: {file_id}) and saved metadata; vector index unavailable."
            ),
            "file_id": file_id,
            "name": name,
            "mime_type": mime_type,
            "chunks_generated": len(chunks),
            "chunks_persisted": persisted_count,
            "chunks_indexed": persisted_count,
            "metadata_committed": 1,
            "web_view_link": web_view_link,
            "indexed": has_vectors,
        }


# Global instance
indexer = DriveSemanticIndexer()
