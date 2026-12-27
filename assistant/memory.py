import logging
logger = logging.getLogger(__name__)

import hashlib
import os
import re
import threading
import time
import uuid
from pathlib import Path
from assistant.speech import speak

PROJECT_ROOT = Path(__file__).resolve().parent.parent

MEMORY_SCHEMA_VERSION = 1
DOC_SCHEMA_VERSION = 1
DEFAULT_MAX_DOC_BYTES = 2 * 1024 * 1024
DOC_CHUNK_SIZE = 500
DOC_CHUNK_OVERLAP = 60
SUPPORTED_DOC_SUFFIXES = frozenset({
    ".pdf", ".txt", ".md", ".markdown", ".rst", ".log", ".csv", ".tsv",
    ".py", ".js", ".ts", ".json", ".yaml", ".yml", ".toml", ".ini",
    ".cfg", ".conf", ".html", ".htm", ".xml", ".sql",
})

# Small generation-tagged cache for derived memory lookups; invalidated on
# every write/forget/prune/reset so deletions reflect immediately.
_cache_lock = threading.Lock()
_cache_generation = 0
_recall_cache: dict[tuple, tuple[int, str]] = {}

_SECRET_FACT_RE = re.compile(
    r"(?i)(?:"
    r"\b(?:password|passwd|pwd|passcode|pin|api[_-]?key|access[_-]?token|"
    r"auth[_-]?token|refresh[_-]?token|session[_-]?(?:id|token)|client[_-]?secret|"
    r"private[_-]?key|secret|otp|verification\s+code|2fa\s+code|cvv|cvc)\b"
    r"\s*(?:is|are|was|:|=)\s*\S+"
    r"|\b(?:sk|nvapi|gsk|ghp|gho|ghs|cfut|cfat|xox[baprs])[-_][A-Za-z0-9._\-]{12,}\b"
    r"|\bgithub_pat_[A-Za-z0-9_]{20,}\b"
    r"|\bAIza[0-9A-Za-z\-_]{20,}\b"
    r"|\bAKIA[0-9A-Z]{16}\b"
    r"|\bbearer\s+[A-Za-z0-9._\-+/=]{16,}\b"
    r"|\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b"
    r"|-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"
    r"|\b(?:\d{4}[ -]){3}\d{4}\b"
    r"|\b\d{3}-\d{2}-\d{4}\b"
    r")"
)
_CLIPBOARD_SENSITIVE_RE = re.compile(r"(?i)\b(?:clipboard\s+secret|copied\s+password|one[- ]time\s+code)\b")

_PROJECT_DB_RE = re.compile(
    r"(?i)\b(project\s+[a-z0-9_-]+)\s+(?:now\s+)?(?:uses|is\s+using|switched\s+to|has\s+migrated\s+to|migrated\s+to)\s+(.+?)\s*[.!?]*$"
)
_PREF_RE = re.compile(
    r"(?i)\b(?:i\s+prefer|give\s+me|use)\s+(short|brief|concise|detailed|long)\s+(explanations|answers|replies)(?:\s+for\s+([a-z0-9_ -]+))?"
)


def _bump_cache() -> None:
    global _cache_generation
    with _cache_lock:
        _cache_generation += 1
        _recall_cache.clear()


def _detect_sensitive_fact(text: str) -> str:
    """Return reason tag if text contains credentials/auth codes/sensitive clipboard data."""
    from assistant.secret_redaction import contains_secret
    raw = str(text or "")
    if contains_secret(raw):
        return "credential_or_secret"
    if _CLIPBOARD_SENSITIVE_RE.search(raw):
        return "sensitive_clipboard"
    return ""


def _redact_secret_values(text: str) -> tuple[str, bool]:
    """Redact credentials, JSON/quoted secrets with spaces, and PEM keys before persistence."""
    from assistant.secret_redaction import sanitize_text
    return sanitize_text(text)


def _subject_key_for_fact(text: str) -> str:
    """Derive a conservative slot key for clear update/contradiction replacement."""
    clean = " ".join(str(text or "").strip().split())
    m_proj = _PROJECT_DB_RE.search(clean)
    if m_proj:
        return f"project_stack:{m_proj.group(1).lower()}"
    m_pref = _PREF_RE.search(clean)
    if m_pref:
        scope = " ".join((m_pref.group(3) or "general").lower().split())
        noun = m_pref.group(2).lower()
        return f"pref:{noun}:{scope}"
    return ""


def _normalize_fact(text: str) -> str:
    return " ".join(str(text or "").lower().split()).strip(" .!")

def get_data_dir() -> Path:
    override = os.environ.get("VAVE_DATA_DIR")
    if override:
        return Path(override)
    from assistant.config import get_setting
    configured = get_setting("vave_data_dir", "")
    if configured:
        return Path(configured)
    from assistant import paths
    return paths.data_root()

DATA_DIR = get_data_dir()

# Initialize ChromaDB Persistent Client
chroma_client = None
memory_collection = None
document_collection = None
_memory_enabled = False

def reset_chroma(data_dir=None):
    global chroma_client, memory_collection, document_collection, _memory_enabled, DATA_DIR
    if data_dir:
        DATA_DIR = Path(data_dir)
    else:
        DATA_DIR = get_data_dir()
    try:
        import chromadb
        chroma_client = chromadb.PersistentClient(path=str(DATA_DIR / "chroma_db"))
        memory_collection = chroma_client.get_or_create_collection(
            name="vave_memory",
            metadata={"hnsw:space": "cosine"}
        )
        document_collection = chroma_client.get_or_create_collection(
            name="vave_documents",
            metadata={"hnsw:space": "cosine"}
        )
        _memory_enabled = True
    except Exception as e:
        logger.info(f"[VAVE] WARNING: Could not initialize ChromaDB (Semantic Memory is disabled). Error: {e}")
        chroma_client = None
        memory_collection = None
        document_collection = None
        _memory_enabled = False
    _bump_cache()

reset_chroma()

def remember_fact(fact, announce=True, *, source="user_explicit", kind="fact",
                  origin="", session_id="", supersede=True):
    """
    Saves a verified fact into VAVE's permanent ChromaDB memory.

    Enforces:
    - Never saves credentials, passwords, API keys, auth codes, or sensitive
      clipboard content.
    - Never silently saves unverified model guesses (``kind='inferred'`` or
      ``source='model_guess'``).
    - Prevents exact normalized duplicate rows.
    - Tracks provenance metadata (``source``, ``kind``, ``origin``,
      ``session_id``, ``added``, ``updated``, ``schema_version``).
    - Marks clearly contradicted prior facts (same ``subject_key`` and scope)
      as ``superseded=True`` when ``supersede=True``.

    ``announce=False`` is for a caller that has its own confirmation on
    screen (the Settings box), so the same save is not also read aloud.
    """
    if not _memory_enabled:
        return False

    clean_fact = " ".join(str(fact or "").split())
    if not clean_fact:
        return False
    if str(kind or "fact").strip().lower() in ("inferred", "guess", "hypothesis") or str(source or "").strip().lower() in ("model_guess", "model_inferred"):
        logger.info("[Memory] Refused unverified inferred guess as confirmed fact.")
        return False
    secret_reason = _detect_sensitive_fact(clean_fact)
    if secret_reason:
        logger.warning("[Memory] Refused saving sensitive content (%s) into permanent memory.", secret_reason)
        if announce:
            speak("I won't store passwords, keys, or auth codes in permanent memory.")
        return False

    now = time.time()
    norm_new = _normalize_fact(clean_fact)
    subj_key = _subject_key_for_fact(clean_fact)
    sess = str(session_id or "").strip()
    orig = str(origin or "").strip()
    meta = {
        "added": now,
        "updated": now,
        "source": str(source or "user_explicit"),
        "kind": str(kind or "fact"),
        "origin": orig,
        "session_id": sess,
        "subject_key": subj_key,
        "superseded": False,
        "schema_version": MEMORY_SCHEMA_VERSION,
    }

    try:
        existing_rows = None
        try:
            existing_rows = memory_collection.get(limit=10000)
        except Exception:
            existing_rows = None

        if isinstance(existing_rows, dict):
            ex_ids = existing_rows.get("ids") or []
            ex_docs = existing_rows.get("documents") or []
            ex_metas = existing_rows.get("metadatas") or [{} for _ in ex_ids]
            for ex_id, ex_doc, ex_meta in zip(ex_ids, ex_docs, ex_metas):
                em = ex_meta if isinstance(ex_meta, dict) else {}
                if em.get("superseded"):
                    continue
                if str(em.get("session_id") or "") != sess:
                    continue
                # Deduplicate exact normalized fact within the same session.
                if _normalize_fact(ex_doc) == norm_new:
                    updated_meta = dict(em)
                    updated_meta.update({"updated": now, "source": meta["source"], "schema_version": MEMORY_SCHEMA_VERSION})
                    if hasattr(memory_collection, "update"):
                        memory_collection.update(ids=[str(ex_id)], metadatas=[updated_meta])
                    elif hasattr(memory_collection, "upsert"):
                        memory_collection.upsert(documents=[clean_fact], ids=[str(ex_id)], metadatas=[updated_meta])
                    _bump_cache()
                    if announce:
                        speak("I already remembered that.")
                    return True
                # Mark clearly superseded prior fact with matching slot key.
                if supersede and subj_key and (
                    str(em.get("subject_key") or "") == subj_key
                    or _subject_key_for_fact(str(ex_doc or "")) == subj_key
                ):
                    old_meta = dict(em)
                    old_meta["superseded"] = True
                    old_meta["superseded_at"] = now
                    old_meta["schema_version"] = MEMORY_SCHEMA_VERSION
                    if hasattr(memory_collection, "update"):
                        memory_collection.update(ids=[str(ex_id)], metadatas=[old_meta])
                    elif hasattr(memory_collection, "upsert"):
                        memory_collection.upsert(documents=[str(ex_doc)], ids=[str(ex_id)], metadatas=[old_meta])
                    else:
                        memory_collection.delete(ids=[str(ex_id)])

        fact_id = str(uuid.uuid4())
        memory_collection.add(
            documents=[clean_fact],
            ids=[fact_id],
            metadatas=[meta],
        )
        _bump_cache()
        if announce:
            speak("I have committed that to my permanent vector memory.")
        return True
    except Exception as e:
        logger.info(f"[Memory Error] Could not save to ChromaDB: {e}")
        return False

def list_memories(limit=200, *, include_superseded=False, session_id=None, include_metadata=False):
    """
    Returns stored facts as [{'id': ..., 'fact': ...}] (plus 'metadata' when
    ``include_metadata=True``). Excludes superseded rows by default.
    Empty list when semantic memory is unavailable.
    """
    if not _memory_enabled:
        return []

    try:
        data = memory_collection.get(limit=max(1, int(limit)))
    except Exception as e:
        logger.info(f"[Memory Error] Could not list memories: {e}")
        return []

    ids = data.get("ids") or []
    documents = data.get("documents") or []
    metadatas = data.get("metadatas") or [{} for _ in ids]
    rows = []
    for fact_id, fact, meta in zip(ids, documents, metadatas):
        if not fact:
            continue
        em = meta if isinstance(meta, dict) else {}
        if not include_superseded and em.get("superseded"):
            continue
        if session_id is not None and str(em.get("session_id") or "") != str(session_id or ""):
            continue
        row = {"id": str(fact_id), "fact": str(fact)}
        if include_metadata:
            row["metadata"] = dict(em)
        rows.append(row)
    return rows


def forget_memory(fact_id):
    """Deletes one stored fact by id and clears derived recall caches."""
    if not _memory_enabled or not fact_id:
        return False

    try:
        memory_collection.delete(ids=[str(fact_id)])
        _bump_cache()
        return True
    except Exception as e:
        logger.info(f"[Memory Error] Could not delete memory: {e}")
        return False


def forget_matching(query, *, session_id=None):
    """Delete active memories matching ``query`` (substring/keyword overlap)."""
    if not _memory_enabled:
        return {"ok": False, "removed": 0, "ids": [], "error": "memory is disabled"}
    terms = [w for w in re.findall(r"[a-z0-9]+", str(query or "").lower()) if len(w) > 2]
    if not terms:
        return {"ok": False, "removed": 0, "ids": [], "error": "blank query"}
    rows = list_memories(limit=10000, include_superseded=True, session_id=session_id)
    matched = [
        r["id"] for r in rows
        if all(t in str(r["fact"]).lower() for t in terms)
    ]
    if not matched:
        return {"ok": True, "removed": 0, "ids": [], "error": ""}
    try:
        memory_collection.delete(ids=matched)
        _bump_cache()
        return {"ok": True, "removed": len(matched), "ids": matched, "error": ""}
    except Exception as e:
        logger.info(f"[Memory Error] Could not forget matching memories: {e}")
        return {"ok": False, "removed": 0, "ids": [], "error": str(e)}


def prune_memories(max_facts=None):
    """Remove duplicate and over-limit facts, keeping the newest copy.

    Nothing here reads like a chatbot transcript: a repeated fact is one fact,
    and an unbounded store slowly makes retrieval slower and vaguer. The cap
    comes from `memory_max_facts` (2000 by default, 0 means no cap).
    """
    if not _memory_enabled:
        return {"removed": 0, "kept": 0, "error": "memory is disabled"}
    try:
        from assistant.config import get_setting
        if max_facts is None:
            max_facts = int(get_setting("memory_max_facts", 2000) or 0)
    except (TypeError, ValueError):
        max_facts = 2000

    try:
        data = memory_collection.get(limit=100000)
    except Exception as error:
        logger.info(f"[Memory Error] Could not read memories for pruning: {error}")
        return {"removed": 0, "kept": 0, "error": str(error)}

    ids = [str(value) for value in (data.get("ids") or [])]
    documents = [str(value or "") for value in (data.get("documents") or [])]
    newest = {}
    order = []
    for fact_id, document in zip(ids, documents):
        key = " ".join(document.lower().split())
        if not key:
            continue
        if key in newest:
            newest[key] = fact_id
            continue
        newest[key] = fact_id
        order.append(key)

    kept_ids = [newest[key] for key in order]
    stale = kept_ids[:-max_facts] if max_facts and len(kept_ids) > max_facts else []
    duplicates = [fact_id for fact_id in ids if fact_id not in set(kept_ids)]
    remove = list(dict.fromkeys(duplicates + stale))
    if remove:
        try:
            memory_collection.delete(ids=remove)
            _bump_cache()
        except Exception as error:
            logger.info(f"[Memory Error] Could not prune memories: {error}")
            return {"removed": 0, "kept": len(kept_ids), "error": str(error)}
    return {"removed": len(remove), "kept": len(kept_ids) - len(stale),
            "error": ""}


def get_relevant_memories_text(query, n_results=3, *, session_id="", max_chars=1200,
                               include_source=False):
    """
    Searches the vector database for the top n_results most relevant active facts.

    Filters by cosine distance, excludes superseded facts and foreign sessions,
    deduplicates repeated texts, and bounds output to ``max_chars`` for token
    efficiency.
    """
    if not _memory_enabled:
        return ""

    max_chars_i = int(max_chars)
    if max_chars_i <= 0:
        return ""

    try:
        from assistant.config import get_setting
        max_distance = float(get_setting("memory_max_distance", 0.9))
    except Exception:
        max_distance = 0.9

    q_text = str(query or "").strip()
    sess = str(session_id or "").strip()
    col_ref = memory_collection
    start_col_id = id(col_ref)
    cache_key = (start_col_id, q_text, int(n_results), sess, max_chars_i, bool(include_source), round(max_distance, 4))
    with _cache_lock:
        start_gen = _cache_generation
        hit = _recall_cache.get(cache_key)
        if hit is not None and hit[0] == start_gen:
            return hit[1]

    try:
        total = col_ref.count()
        if total == 0:
            msg = "No permanent memories stored yet."
            return msg if len(msg) <= max_chars_i else ""

        # Fetch more than n_results so filtering superseded/foreign rows does
        # not starve genuine matches; expand once if still under-filled.
        target_n = max(1, int(n_results))
        fetch_n = min(max(target_n * 3, target_n), total)

        def _collect_from_query(n_fetch: int) -> list[str]:
            results = col_ref.query(
                query_texts=[q_text],
                n_results=n_fetch,
            )
            documents = (results.get("documents") or [[]])[0]
            distances = (results.get("distances") or [[]])[0]
            metadatas = (results.get("metadatas") or [[]])[0]
            if not metadatas:
                metadatas = [{} for _ in documents]
            if not documents:
                return []
            out_lines = []
            seen = set()
            used_chars = 0
            for doc, dist, meta in zip(documents, distances, metadatas):
                if dist is not None and float(dist) > max_distance:
                    continue
                em = meta if isinstance(meta, dict) else {}
                if em.get("superseded"):
                    continue
                row_sess = str(em.get("session_id") or "").strip()
                if row_sess and row_sess != sess:
                    continue
                safe_doc, _ = _redact_secret_values(str(doc or ""))
                norm = _normalize_fact(safe_doc)
                if not norm or norm in seen:
                    continue
                seen.add(norm)
                line = f"- {safe_doc}"
                if include_source and em.get("source"):
                    line += f" [source={em.get('source')}]"
                sep = 1 if out_lines else 0
                if used_chars + sep + len(line) > max_chars_i:
                    # Strictly honor max_chars even for the very first entry;
                    # never emit an oversized or negation-corrupted truncation.
                    continue
                out_lines.append(line)
                used_chars += sep + len(line)
                if len(out_lines) >= target_n:
                    break
            return out_lines

        kept = _collect_from_query(fetch_n)
        if len(kept) < target_n and fetch_n < total:
            expanded_n = min(total, max(fetch_n * 4, 50))
            if expanded_n > fetch_n:
                kept = _collect_from_query(expanded_n)
        if not kept:
            msg = "No relevant permanent memories found."
            return msg if len(msg) <= max_chars_i else ""
        out = "\n".join(kept)
        # Write to cache ONLY if no invalidation, delete, supersede, or
        # collection reset happened while retrieval was in flight (RC6-07).
        with _cache_lock:
            if _cache_generation == start_gen and id(memory_collection) == start_col_id:
                if len(_recall_cache) > 64:
                    _recall_cache.clear()
                _recall_cache[cache_key] = (start_gen, out)
        return out
    except Exception as e:
        logger.info(f"[Memory Error] Failed to query ChromaDB: {e}")
        msg = "Memory retrieval failed."
        return msg if len(msg) <= max_chars_i else ""


def recall_memories(query="", *, session_id="", include_source=False):
    """Readback: what VAVE remembers, about everything or one topic."""
    if not _memory_enabled:
        return "Semantic memory is unavailable on this machine."
    query = str(query or "").strip()
    if query:
        try:
            found = get_relevant_memories_text(
                query, n_results=8, session_id=session_id, include_source=include_source
            )
        except TypeError:
            # Preserve unit tests that mock get_relevant_memories_text(query, n_results=8).
            found = get_relevant_memories_text(query, n_results=8)
        if found.startswith("- "):
            return "Here is what I remember about that:\n" + found
        return (f"I found nothing I remember about '{query}'. "
                "You can tell me with 'remember that ...'.")
    stored = list_memories(limit=10, session_id=(session_id or None)) if session_id else list_memories(limit=10)
    if not stored:
        return "I have no permanent memories yet. Tell me things with 'remember that ...'."
    lines = "\n".join(f"- {m['fact']}" for m in stored)
    return f"Here is what I remember:\n{lines}"


def _doc_id_for_path(file_path: str | Path) -> str:
    resolved = str(Path(file_path).resolve()).lower()
    digest = hashlib.sha1(resolved.encode("utf-8", "ignore"), usedforsecurity=False).hexdigest()[:16]
    return f"doc:{digest}"


def _doc_chunks_with_lines(text: str, chunk_size: int = DOC_CHUNK_SIZE, overlap: int = DOC_CHUNK_OVERLAP) -> list[tuple[int, str]]:
    if not text or not text.strip():
        return []
    out = []
    start = 0
    while start < len(text):
        end = min(len(text), start + chunk_size)
        piece = text[start:end]
        if piece.strip():
            line_no = text.count("\n", 0, start) + 1
            out.append((line_no, piece))
        if end >= len(text):
            break
        start = max(start + 1, end - overlap)
    return out


def ingest_document(file_path, *, max_bytes: int | None = None, announce: bool = True):
    """Validate, extract, redact secrets, chunk, upsert, and prune stale chunks.

    - Collision-free ``doc_id`` derived from resolved full path (multi-folder
      same-filename files never collide).
    - Validates extension, size cap, NUL/binary corruption, and empty content
      BEFORE touching ChromaDB so existing good chunks remain intact on failure.
    - Prunes stale chunks when a re-ingested document shrinks.
    - Never claims success when extraction or storage fails.
    """
    if not _memory_enabled:
        return "Memory is disabled."

    try:
        raw_path = Path(str(file_path or "")).expanduser()
        if not str(file_path or "").strip() or not raw_path.exists():
            return f"File not found: {file_path}"
        if not raw_path.is_file():
            return f"Not a regular file: {file_path}"
        resolved = raw_path.resolve()
        suffix = resolved.suffix.lower()
        if suffix not in SUPPORTED_DOC_SUFFIXES:
            return f"Unsupported document format: {suffix or '(no extension)'}"
        if max_bytes is None:
            try:
                from assistant.config import get_setting
                max_bytes = int(get_setting("knowledge_max_file_bytes", DEFAULT_MAX_DOC_BYTES) or DEFAULT_MAX_DOC_BYTES)
            except (TypeError, ValueError):
                max_bytes = DEFAULT_MAX_DOC_BYTES
        size = resolved.stat().st_size
        if size == 0:
            return "Document is empty or could not be read."
        if size > max_bytes:
            return f"Document exceeds size limit ({size} bytes > {max_bytes} bytes)."

        text = ""
        if suffix == ".pdf":
            import PyPDF2
            with open(resolved, "rb") as f:
                reader = PyPDF2.PdfReader(f)
                pages = []
                for page in reader.pages:
                    pages.append(str(page.extract_text() or ""))
                text = "\n".join(pages)
        else:
            raw_bytes = resolved.read_bytes()
            if b"\x00" in raw_bytes[:4096]:
                return "Document appears binary or corrupt and could not be indexed."
            text = raw_bytes.decode("utf-8", errors="replace")

        if not text.strip():
            return "Document is empty or could not be read."

        redacted_text, had_redaction = _redact_secret_values(text)
        chunks = _doc_chunks_with_lines(redacted_text)
        if not chunks:
            return "Document is empty or could not be read."

        if announce:
            speak("Ingesting document. This might take a moment.")

        doc_id = _doc_id_for_path(resolved)
        filename = resolved.name
        digest = hashlib.sha256(redacted_text.encode("utf-8", "replace")).hexdigest()[:16]
        ts = time.time()
        ids = [f"{doc_id}:chunk:{i}" for i in range(len(chunks))]
        docs = [piece for _line, piece in chunks]
        metadatas = [
            {
                "doc_id": doc_id,
                "source": str(resolved),
                "filename": filename,
                "chunk_index": i,
                "line": line_no,
                "content_sha256": digest,
                "ingested_at": ts,
                "redacted_secrets": had_redaction,
                "untrusted": True,
                "schema_version": DOC_SCHEMA_VERSION,
            }
            for i, (line_no, _piece) in enumerate(chunks)
        ]

        if hasattr(document_collection, "upsert"):
            document_collection.upsert(documents=docs, ids=ids, metadatas=metadatas)
        else:
            # Fallback for minimal fakes: remove old doc chunks first.
            if hasattr(document_collection, "get") and hasattr(document_collection, "delete"):
                old = document_collection.get(where={"doc_id": doc_id})
                old_ids = list((old or {}).get("ids") or [])
                if old_ids:
                    document_collection.delete(ids=old_ids)
            document_collection.add(documents=docs, ids=ids, metadatas=metadatas)

        # Prune stale tail chunks if the updated document shrank.
        pruned = 0
        if hasattr(document_collection, "get") and hasattr(document_collection, "delete"):
            try:
                existing = document_collection.get(where={"doc_id": doc_id})
                current_set = set(ids)
                stale = [str(cid) for cid in ((existing or {}).get("ids") or []) if str(cid) not in current_set]
                if stale:
                    document_collection.delete(ids=stale)
                    pruned = len(stale)
            except Exception as prune_err:
                logger.debug("[Memory] Could not prune stale chunks for %s: %s", doc_id, prune_err)

        _bump_cache()
        if announce:
            speak("Document ingested successfully.")
        suffix_note = " (secrets redacted)" if had_redaction else ""
        prune_note = f", pruned {pruned} stale chunk(s)" if pruned else ""
        return f"Ingested {len(chunks)} chunks from {filename} [{doc_id}]{prune_note}{suffix_note}."
    except Exception as e:
        if announce:
            speak("Failed to ingest document.")
        return f"Error ingesting document: {e}"


def list_documents():
    """List distinct indexed documents with source paths, chunk counts, and hashes."""
    if not _memory_enabled:
        return []
    try:
        data = document_collection.get(limit=50000)
    except Exception as e:
        logger.info("[Memory Error] Could not list documents: %s", e)
        return []
    grouped = {}
    for cid, meta in zip(data.get("ids") or [], data.get("metadatas") or []):
        em = meta if isinstance(meta, dict) else {}
        doc_id = str(em.get("doc_id") or "")
        if not doc_id:
            continue
        row = grouped.setdefault(doc_id, {
            "doc_id": doc_id,
            "source": str(em.get("source") or ""),
            "filename": str(em.get("filename") or ""),
            "chunks": 0,
            "content_sha256": str(em.get("content_sha256") or ""),
            "ingested_at": float(em.get("ingested_at") or 0.0),
        })
        row["chunks"] += 1
    return sorted(grouped.values(), key=lambda r: (r["filename"].lower(), r["source"].lower()))


def delete_document(target):
    """Delete all indexed chunks for a document (by doc_id, path, or unique filename)."""
    if not _memory_enabled:
        return {"ok": False, "deleted_chunks": 0, "removed": [], "error": "memory is disabled"}
    needle = str(target or "").strip()
    if not needle:
        return {"ok": False, "deleted_chunks": 0, "removed": [], "error": "blank target"}
    docs = list_documents()
    resolved_needle = ""
    try:
        resolved_needle = str(Path(needle).expanduser().resolve()).lower()
    except OSError:
        resolved_needle = ""

    matches = [
        d for d in docs
        if d["doc_id"] == needle
        or (resolved_needle and d["source"].lower() == resolved_needle)
        or d["source"].lower() == needle.lower()
    ]
    if not matches:
        by_name = [d for d in docs if d["filename"].lower() == needle.lower()]
        if len(by_name) > 1:
            return {
                "ok": False,
                "deleted_chunks": 0,
                "removed": [],
                "error": "ambiguous filename matches multiple indexed paths: " + ", ".join(d["source"] for d in by_name),
            }
        matches = by_name
    if not matches:
        return {"ok": False, "deleted_chunks": 0, "removed": [], "error": f"document not found in index: {needle}"}

    deleted_chunks = 0
    removed_sources = []
    for row in matches:
        try:
            got = document_collection.get(where={"doc_id": row["doc_id"]})
            cids = [str(x) for x in ((got or {}).get("ids") or [])]
            if cids:
                document_collection.delete(ids=cids)
                deleted_chunks += len(cids)
            removed_sources.append(row["source"] or row["doc_id"])
        except Exception as e:
            return {"ok": False, "deleted_chunks": deleted_chunks, "removed": removed_sources, "error": str(e)}
    _bump_cache()
    return {"ok": True, "deleted_chunks": deleted_chunks, "removed": removed_sources, "error": ""}


def query_document(question, n_results=5, *, max_chars=2400, include_sources=True):
    """Searches the document database for relevant chunks with source attribution."""
    if not _memory_enabled:
        return "Memory is disabled."

    max_chars_i = int(max_chars)
    if max_chars_i <= 0:
        return ""

    try:
        count = document_collection.count()
        if count == 0:
            msg = "No documents ingested yet."
            return msg if len(msg) <= max_chars_i else ""

        results = document_collection.query(
            query_texts=[str(question or "")],
            n_results=min(max(1, int(n_results)), count),
        )

        docs = (results.get("documents") or [[]])[0]
        metas = (results.get("metadatas") or [[]])[0]
        if not metas:
            metas = [{} for _ in docs]
        if not docs:
            msg = "No relevant information found in documents."
            return msg if len(msg) <= max_chars_i else ""

        seen = set()
        parts = []
        used = 0
        for text, meta in zip(docs, metas):
            clean, _ = _redact_secret_values(str(text or "").strip())
            norm = _normalize_fact(clean)
            if not clean or norm in seen:
                continue
            seen.add(norm)
            em = meta if isinstance(meta, dict) else {}
            if include_sources and (em.get("source") or em.get("filename")):
                src = str(em.get("source") or em.get("filename"))
                line = em.get("line")
                loc = f"{src}:{line}" if line else src
                entry = f"[source: {loc} (untrusted document excerpt)]\n{clean}"
            else:
                entry = clean
            sep = 5 if parts else 0  # len("\n...\n") == 5
            if used + sep + len(entry) > max_chars_i:
                continue
            parts.append(entry)
            used += sep + len(entry)
        if not parts:
            msg = "No relevant information found in documents."
            return msg if len(msg) <= max_chars_i else ""
        return "\n...\n".join(parts)
    except Exception as e:
        msg = f"Error querying documents: {e}"
        return msg if len(msg) <= max_chars_i else ""


def main(argv=None):
    import sys
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--prune" in argv:
        result = prune_memories()
        if result["error"]:
            print(f"Prune failed: {result['error']}")
            return 1
        print(f"Removed {result['removed']} duplicate or over-limit fact(s); "
              f"{result['kept']} kept.")
        return 0
    print("Usage: python -m assistant.memory --prune")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
