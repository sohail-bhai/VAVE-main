"""Bi-directional Google Drive Semantic Indexer.

Synchronizes Google Drive documents with local ChromaDB vector memory,
supporting:
- Incremental Pull/Ingest: Scans Drive, detects new/updated files, chunks text,
  and indexes into ChromaDB with SQLite state tracking.
- Stale Chunk Pruning: Automatically deletes embeddings for removed Drive files.
- Natural Language Semantic Search: Vector similarity queries against indexed Drive content.
- Bi-directional Push/Export: Uploads documents to Google Drive and indexes them immediately.
- Graceful Demo/Offline Mode: Operates seamlessly using mock data when Google OAuth is inactive.
"""

import logging
import time
import re
import threading
from typing import List, Dict, Any, Optional

from assistant.workspace.drive import list_drive_files, read_drive_file, upload_drive_file, _mock_drive_files
from assistant.control.store import ControlStore

logger = logging.getLogger(__name__)

# Drive collection name in ChromaDB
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
            from assistant.memory import chroma_client, _memory_enabled
            if _memory_enabled and chroma_client is not None:
                _drive_collection = chroma_client.get_or_create_collection(
                    name=COLLECTION_NAME,
                    metadata={"hnsw:space": "cosine"}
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

        # Attempt to break on newline or sentence boundary
        split_idx = text.rfind("\n", start + chunk_size // 2, end)
        if split_idx == -1:
            split_idx = text.rfind(". ", start + chunk_size // 2, end)
            if split_idx != -1:
                split_idx += 1  # include period

        if split_idx == -1 or split_idx <= start:
            split_idx = end

        chunk = text[start:split_idx].strip()
        if chunk:
            chunks.append(chunk)

        start = max(split_idx, start + chunk_size - overlap)

    return [c for c in chunks if c]


class DriveSemanticIndexer:
    """Orchestrates bi-directional synchronization and semantic querying for Google Drive."""

    def __init__(self, store: Optional[ControlStore] = None):
        self._store = store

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

    def sync_drive_index(
        self,
        full_reindex: bool = False,
        limit: int = 50,
        *,
        authoritative_delete: bool = False,
        deleted_ids: Optional[List[str]] = None,
        account_id: str = "",
    ) -> Dict[str, Any]:
        """Scans Google Drive, ingests updated files, and preserves unvisited knowledge.

        - Never treats a limited, truncated, paginated, or demo listing as
          authoritative deletion of cached live files (RC6-03 / RC6-04).
        - Sanitizes credentials BEFORE chunking, embedding, or persisting.
        - Upserts new chunks BEFORE pruning stale tail chunks; preserves valid
          old chunks and SQLite metadata whenever read or upsert fails
          (RC6-11 / RC6-12).
        - Returns stage-level counters distinguishing generated vs persisted chunks.
        """
        from assistant.secret_redaction import sanitize_text
        from assistant.workspace.result import is_cancelled

        if is_cancelled():
            return {
                "live": False, "demo": False, "ok": False, "status": "cancelled",
                "notice": "Cancelled before Drive sync.", "indexed": 0, "updated": 0,
                "deleted": 0, "discovered": 0, "fetched": 0, "extracted": 0,
                "sanitized": 0, "chunks_generated": 0, "chunks_persisted": 0,
                "chunks_added": 0, "metadata_committed": 0, "failed_files": [],
                "skipped_files": [], "unvisited_preserved": len(self.store.list_drive_sync_files()),
                "total_files": self.store.get_drive_sync_summary().get("total_files", 0),
                "total_chunks": self.store.get_drive_sync_summary().get("total_chunks", 0),
                "last_sync_at": self.store.get_drive_sync_summary().get("last_sync_at", 0.0),
            }

        req_limit = max(1, int(limit))
        drive_files = list_drive_files(limit=req_limit)
        if not getattr(drive_files, "ok", True):
            existing = self.store.list_drive_sync_files()
            return {
                "live": bool(getattr(drive_files, "live", False)),
                "demo": bool(getattr(drive_files, "demo", False)),
                "ok": False,
                "status": str(getattr(drive_files, "status", "unavailable")),
                "notice": str(getattr(drive_files, "notice", "")),
                "error": str(getattr(drive_files, "error", "")),
                "indexed": 0, "updated": 0, "deleted": 0,
                "discovered": 0, "fetched": 0, "extracted": 0, "sanitized": 0,
                "chunks_generated": 0, "chunks_persisted": 0, "chunks_added": 0,
                "metadata_committed": 0, "failed_files": [], "skipped_files": [],
                "unvisited_preserved": len(existing),
                "total_files": self.store.get_drive_sync_summary().get("total_files", 0),
                "total_chunks": self.store.get_drive_sync_summary().get("total_chunks", 0),
                "last_sync_at": self.store.get_drive_sync_summary().get("last_sync_at", 0.0),
            }

        is_demo = bool(getattr(drive_files, "demo", False))
        is_live = bool(getattr(drive_files, "live", True)) and not is_demo
        next_page_token = str(getattr(drive_files, "next_page_token", "") or "")
        is_truncated = bool(getattr(drive_files, "truncated", False)) or bool(next_page_token) or (len(drive_files) >= req_limit)

        current_sync_files = {f["file_id"]: f for f in self.store.list_drive_sync_files()}

        # Prevent demo listings from contaminating or erasing cached live records.
        has_live_records = any(
            not str(rec.get("file_id") or "").startswith("mock_")
            for rec in current_sync_files.values()
        )
        if is_demo and has_live_records:
            summary = self.store.get_drive_sync_summary()
            return {
                "live": False, "demo": True, "ok": False, "status": "demo_isolated",
                "notice": "Demo listing ignored to protect existing live Drive index.",
                "indexed": 0, "updated": 0, "deleted": 0,
                "discovered": len(drive_files), "fetched": 0, "extracted": 0, "sanitized": 0,
                "chunks_generated": 0, "chunks_persisted": 0, "chunks_added": 0,
                "metadata_committed": 0, "failed_files": [], "skipped_files": [],
                "unvisited_preserved": len(current_sync_files),
                "total_files": summary.get("total_files", 0),
                "total_chunks": summary.get("total_chunks", 0),
                "last_sync_at": summary.get("last_sync_at", 0.0),
            }

        # Account-isolation guard (if caller passes account_id and store tracks a different account).
        clean_account = str(account_id or "").strip()
        stored_account = str(getattr(self, "_last_account_id", "") or "")
        if is_live and clean_account and stored_account and clean_account != stored_account:
            summary = self.store.get_drive_sync_summary()
            return {
                "live": True, "demo": False, "ok": False, "status": "account_changed",
                "notice": "Connected Google account changed; refusing to modify prior account index.",
                "indexed": 0, "updated": 0, "deleted": 0,
                "discovered": len(drive_files), "fetched": 0, "extracted": 0, "sanitized": 0,
                "chunks_generated": 0, "chunks_persisted": 0, "chunks_added": 0,
                "metadata_committed": 0, "failed_files": [], "skipped_files": [],
                "unvisited_preserved": len(current_sync_files),
                "total_files": summary.get("total_files", 0),
                "total_chunks": summary.get("total_chunks", 0),
                "last_sync_at": summary.get("last_sync_at", 0.0),
            }
        if is_live and clean_account:
            self._last_account_id = clean_account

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
        failed_files: List[str] = []
        skipped_files: List[str] = []
        seen_file_ids = set()
        cancelled = False

        for file_meta in drive_files:
            if is_cancelled():
                cancelled = True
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

            existing_record = current_sync_files.get(file_id)
            is_new = existing_record is None
            has_changed = (
                is_new
                or full_reindex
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
                if isinstance(file_data, dict) and file_data.get("ok") is False:
                    logger.warning("Skipping Drive file %s after read failure (%s); preserving prior index.",
                                   file_id, file_data.get("status"))
                    failed_files.append(str(file_id))
                    continue
                content = file_data.get("content", "") if isinstance(file_data, dict) else ""
                fetched_count += 1
            else:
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

            # Upsert new chunks FIRST so a failed upsert never destroys prior valid chunks.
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
                        "source_mode": "demo" if is_demo else "live",
                    }
                    for i in range(len(chunks))
                ]
                try:
                    collection.upsert(
                        documents=chunks,
                        ids=chunk_ids,
                        metadatas=metadatas,
                    )
                    upserted_chunk_ids = chunk_ids
                except Exception as e:
                    upsert_failed = True
                    failed_files.append(str(file_id))
                    logger.error("Failed indexing chunks into ChromaDB for %s: %s", file_id, e)

            if upsert_failed:
                # Preserve previous valid chunks and SQLite metadata untouched.
                continue

            # Prune only extra stale tail chunks AFTER upsert succeeded.
            if collection is not None and not is_new:
                old_count = int(existing_record.get("chunk_count") or 0)
                if old_count > len(chunks):
                    stale_tail = [f"drive_{file_id}_chunk_{i}" for i in range(len(chunks), old_count)]
                    try:
                        collection.delete(ids=stale_tail)
                    except Exception as e:
                        logger.debug("Failed deleting stale tail chunks for %s: %s", file_id, e)

            persisted_for_file = len(upserted_chunk_ids) if collection is not None else len(chunks)
            try:
                self.store.save_drive_sync_file(
                    file_id=file_id,
                    name=name,
                    mime_type=mime_type,
                    modified_time=modified_time,
                    last_indexed_at=now,
                    chunk_count=persisted_for_file,
                    web_view_link=web_view_link,
                )
                metadata_committed += 1
            except Exception as e:
                # Roll back newly added chunks ONLY for new files (never destroy old valid chunks).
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

        # Authoritative deletion ONLY:
        # 1. Explicit deleted_ids passed by caller (from authoritative change log), OR
        # 2. Complete, non-demo, non-truncated, non-cancelled listing when authoritative_delete=True.
        to_delete: List[str] = []
        if deleted_ids:
            to_delete.extend(str(fid) for fid in deleted_ids if fid in current_sync_files)
        elif (authoritative_delete and not is_demo and not is_truncated
              and not cancelled and not failed_files):
            to_delete.extend(fid for fid in current_sync_files if fid not in seen_file_ids)

        for stale_file_id in dict.fromkeys(to_delete):
            stale_record = current_sync_files[stale_file_id]
            if collection is not None:
                try:
                    collection.delete(where={"file_id": {"$eq": stale_file_id}})
                except Exception:
                    try:
                        old_count = int(stale_record.get("chunk_count") or 0)
                        old_ids = [f"drive_{stale_file_id}_chunk_{i}" for i in range(old_count)]
                        if old_ids:
                            collection.delete(ids=old_ids)
                    except Exception as e:
                        logger.debug("Failed deleting stale chunks for %s: %s", stale_file_id, e)
            self.store.delete_drive_sync_file(stale_file_id)
            deleted_count += 1

        unvisited_preserved = sum(
            1 for fid in current_sync_files
            if fid not in seen_file_ids and fid not in set(to_delete)
        )
        summary = self.store.get_drive_sync_summary()
        has_errors = bool(failed_files) or cancelled
        if cancelled:
            status = "cancelled"
            ok = False
        elif failed_files and (indexed_count + updated_count == 0):
            status = "failed"
            ok = False
        elif failed_files:
            status = "partial"
            ok = False
        elif is_demo:
            status = "demo"
            ok = True
        else:
            status = "success"
            ok = True

        return {
            "live": is_live,
            "demo": is_demo,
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
            "skipped_files": skipped_files,
            "unvisited_preserved": unvisited_preserved,
            "truncated": is_truncated,
            "total_files": summary.get("total_files", 0),
            "total_chunks": summary.get("total_chunks", 0),
            "last_sync_at": summary.get("last_sync_at", 0.0),
        }

    def semantic_search(
        self,
        query: str,
        limit: int = 5,
        mime_type: Optional[str] = None,
        *,
        allow_remote_fetch: bool = False,
        max_fallback_reads: int = 3,
    ) -> List[Dict[str, Any]]:
        """Queries the vector index for semantically similar Drive content.

        - Sanitizes every returned snippet via central credential redaction.
        - Fallback uses local indexed metadata first with zero remote fetches
          unless ``allow_remote_fetch=True``, and strictly bounds remote reads
          by ``max_fallback_reads``, ``limit``, and cancellation (RC6-08).
        """
        from assistant.secret_redaction import sanitize_text
        from assistant.workspace.result import is_cancelled, is_demo_enabled

        if not query or not query.strip():
            return []
        max_hits = max(1, int(limit))

        collection = _get_drive_collection()
        if collection is not None and collection.count() > 0:
            try:
                where_filter = {"mime_type": {"$eq": mime_type}} if mime_type else None
                results = collection.query(
                    query_texts=[query],
                    n_results=min(max_hits, collection.count()),
                    where=where_filter,
                )
                docs = results.get("documents", [[]])[0]
                metas = results.get("metadatas", [[]])[0]
                distances = results.get("distances", [[]])[0] if "distances" in results else []

                matches = []
                for idx, doc in enumerate(docs):
                    meta = metas[idx] if idx < len(metas) else {}
                    distance = distances[idx] if idx < len(distances) else 0.0
                    score = round(max(0.0, 1.0 - float(distance)), 3)
                    safe_doc, _ = sanitize_text(str(doc or ""))
                    matches.append({
                        "file_id": meta.get("file_id", ""),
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

        q_lower = query.lower()
        fallback_matches: List[Dict[str, Any]] = []
        indexed_files = self.store.list_drive_sync_files()
        candidate_files = indexed_files if indexed_files else (_mock_drive_files if is_demo_enabled() else [])

        # Pass 1: local metadata / cached content ONLY (0 remote API calls).
        unmatched_remote: List[Dict[str, Any]] = []
        for f in candidate_files:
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
                    "file_id": f.get("file_id") or f.get("id", ""),
                    "name": name,
                    "mime_type": f.get("mime_type") or f.get("mimeType", "text/plain"),
                    "snippet": safe_snippet,
                    "relevance": 0.75,
                    "web_view_link": f.get("web_view_link") or f.get("webViewLink", ""),
                    "chunk_index": 0,
                })
            elif not raw_content and "file_id" in f:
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
                        "file_id": f.get("file_id") or f.get("id", ""),
                        "name": name,
                        "mime_type": f.get("mime_type") or f.get("mimeType", "text/plain"),
                        "snippet": safe_snippet,
                        "relevance": 0.75,
                        "web_view_link": f.get("web_view_link") or f.get("webViewLink", ""),
                        "chunk_index": 0,
                    })

        return fallback_matches[:max_hits]

    def export_to_drive(self, name: str, content: str, mime_type: str = "text/plain") -> Dict[str, Any]:
        """Uploads a file to Google Drive and immediately indexes it in the vector store."""
        uploaded = upload_drive_file(name=name, content=content, mime_type=mime_type)
        file_id = uploaded.get("id")

        if not file_id:
            return {
                "live": bool(uploaded.get("live", False)),
                "demo": bool(uploaded.get("demo", False)),
                "ok": False,
                "status": str(uploaded.get("status") or "error"),
                "notice": str(uploaded.get("notice") or ""),
                "error": uploaded.get("error", "Upload failed"),
                "indexed": False,
            }

        now = time.time()
        modified_time = uploaded.get("modifiedTime") or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
        web_view_link = uploaded.get("webViewLink", "")
        from assistant.secret_redaction import sanitize_text
        redacted_content, had_redaction = sanitize_text(content)
        chunks = chunk_text(redacted_content)

        upserted_chunk_ids = []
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
                }
                for i in range(len(chunks))
            ]
            try:
                collection.upsert(documents=chunks, ids=chunk_ids, metadatas=metadatas)
                upserted_chunk_ids = chunk_ids
            except Exception as e:
                upsert_failed = True
                logger.error("Failed indexing exported file into ChromaDB: %s", e)

        is_demo = bool(uploaded.get("demo", False))
        is_live = bool(uploaded.get("live", False)) and not is_demo
        if upsert_failed:
            return {
                "live": is_live,
                "demo": is_demo,
                "ok": False,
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

        persisted_count = len(upserted_chunk_ids) if collection is not None else len(chunks)
        try:
            self.store.save_drive_sync_file(
                file_id=file_id,
                name=name,
                mime_type=mime_type,
                modified_time=modified_time,
                last_indexed_at=now,
                chunk_count=persisted_count,
                web_view_link=web_view_link,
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
            "demo": is_demo,
            "ok": True,
            "status": "demo" if is_demo else "success",
            "notice": str(uploaded.get("notice") or ""),
            "file_id": file_id,
            "name": name,
            "mime_type": mime_type,
            "chunks_generated": len(chunks),
            "chunks_persisted": persisted_count,
            "chunks_indexed": persisted_count,
            "web_view_link": web_view_link,
            "indexed": True,
        }


# Global instance
indexer = DriveSemanticIndexer()
