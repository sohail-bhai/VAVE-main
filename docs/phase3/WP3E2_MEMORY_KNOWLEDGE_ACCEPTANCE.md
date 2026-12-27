# WP-3E.2 — Memory, Documents & Folder Knowledge Acceptance Report

**Status:** Implemented, reviewed & committed locally on `work/alina-overnight-intelligence-integration` (`f4ab05a`, `e063b0a`, `16dc60d`, `7a81970`, `cce4645`).
**Base Checkpoint:** `feature/alina-intelligence-routing-hardening-wp3e1` (`34e402f`, descending from `4e0558e`).
**Scope:** 9 rows (`T-005`, `T-006`, `T-067`, `T-095`, `T-098`, `V-22`, `B-17`, `B-18`, `I-13`), `DEF-10` (`ingest_document`), `DEF-19` (`chat_memory` + `site_memory` schema versioning).
**Constraints honoured:** `cloud_brain_enabled=false`, `cloud_zero_cost_only=true`, `cloud_allow_personal_context=false`, zero live hosted requests, zero owner API keys, zero personal docs ingested, `config.json` untouched (`B0BC0F15D39A5C3BEF6979AD7DB074F749B6192BB4C25AAAB1EB07F590EA0942`), `F-07` open, `T-086` assigned to `WP-3E.3`, no `WP-3E.4` work started, uncommitted & unpushed.

---

## 1. Memory Architecture Inventory (Part 7)

| Memory Type | Owner Module | Storage Location | Retrieval Policy | Retention & Limits | Schema Version | Deletion Behaviour |
|---|---|---|---|---|---|---|
| Current conversation context | `assistant/ai_brain.py`, `assistant/brain_prompts.py` | In-memory `conversation_history` list | Sent per turn (trimmed newest-first) | `MAX_HISTORY_MESSAGES=10`, `MAX_HISTORY_CHARS=12000` | N/A (ephemeral) | Popped on failure/cancel; cleared on restart |
| Temporary working memory / task context | `assistant/call_context.py` | `contextvars` (`_chat_context`, `_untrusted_source`, `_action_sink`) | Scoped to active request/thread | Single request lifetime | N/A (ephemeral) | Cleared via `clear_taint()` / scope exit |
| Phone / channel chat memory | `assistant/chat_memory.py` | `<data_dir>/chat_memory.json` | Direct recall (`is_recall`) + last 4 turns in context | `TURNS_PER_CHAT=40`, max 500 chars/turn, auto secret redaction | `schema_version=1` (reads legacy flat dict) | `forget(chat_id)` removes that chat only |
| Explicitly saved personal preferences | `assistant/config.py` / `assistant/memory.py` | `config.json` (settings) / ChromaDB `vave_memory` | Distance-filtered RAG (`memory_max_distance=0.9`), scoped by `subject_key` | `memory_max_facts=2000` | `MEMORY_SCHEMA_VERSION=1` | `forget_memory(id)`, `forget_matching(query)`, cache invalidated |
| Long-term factual memory | `assistant/memory.py` | `<data_dir>/chroma_db` (`vave_memory`) | Cosine distance + active/non-superseded + `session_id` isolation + `max_chars=1200` | `memory_max_facts=2000`, secret & guess refusal | `MEMORY_SCHEMA_VERSION=1` | `forget_memory(id)`, `forget_matching(query)`, `prune_memories()`, `_bump_cache()` |
| Project-specific / folder knowledge | `assistant/folder_knowledge.py`, `assistant/knowledge_refresh.py` | `<data_dir>/chroma_db` (`vave_documents`) | Opt-in `knowledge_folders` only; word-overlap ranked top 3 passages; skips deleted files | `knowledge_max_files=200`, `knowledge_max_file_bytes=2MB`, `CHUNK_SIZE=900` | Metadata `untrusted=True`, resolved `folder_key` | `delete_indexed_file()`, `delete_indexed_folder()`, stale prune on re-index |
| Explicit user notes | `assistant/notes.py` | `<data_dir>/notes.txt` | `read_notes()` speaks last 5 lines | Append-only text file with undo receipt | Plain text lines (`[timestamp] note`) | `clear_notes()` (with undo receipt) |
| Document knowledge (single ingest) | `assistant/memory.py` (`ingest_document`, `query_document`) | `<data_dir>/chroma_db` (`vave_documents`) | Top-k cosine query with `source:line` attribution & `max_chars=2400` | `DEFAULT_MAX_DOC_BYTES=2MB`, `DOC_CHUNK_SIZE=500`, secrets redacted | `DOC_SCHEMA_VERSION=1` (`doc_id=sha1(resolved)`) | `delete_document(doc_id\|path\|unique_name)`, stale tail prune on shrink |
| Site-specific memory | `assistant/site_memory.py` | `<data_dir>/site_notes.json` | Exact domain lookup, framed as untrusted advisory note | `MAX_NOTES_PER_SITE=8`, `MAX_NOTE_CHARS=200`, refuses secrets | `schema_version=1` (reads legacy flat dict) | `forget(url)` deletes domain entry |
| Task history & execution evidence | `assistant/task_journal.py`, `assistant/audit.py`, `assistant/control/store.py` | `<data_dir>/` SQLite + JSONL | Explicit journal/status reads; separate from RAG memory | Controlled by store retention | SQLite migrations (`P-06`) | Managed by control store |

---

## 2. Existing vs Improved Behaviour Summary

1. **Long-term memory (`assistant/memory.py`):**
   - **Before:** No secret/credential block, no model-guess refusal, no duplicate prevention on save, no contradiction superseding, minimal metadata (`{"added": ts}`), no session isolation, no cache invalidation, `ingest_document` collided on basename across folders, used `add()` instead of `upsert()`, never pruned stale chunks on shrink, had no `list_documents()`/`delete_document()`, and returned raw chunks without source attribution.
   - **After:** Blocks credentials/passwords/API keys/auth codes/sensitive clipboard content and unverified model guesses; deduplicates normalized facts; tracks full provenance (`source`, `kind`, `origin`, `session_id`, `subject_key`, `superseded`, `schema_version=1`); supersedes contradicted single-slot facts (`project_stack:*`, `pref:*`); supports `forget_matching()`; generation-tagged recall cache includes `id(memory_collection)` + `max_distance` and invalidates immediately on every write/delete/prune/reset; `ingest_document` uses resolved-path SHA-1 `doc_id`, validates format/size/NUL corruption before touching ChromaDB, redacts secrets, upserts atomically, prunes tail chunks on shrink, and preserves source:line attribution in `query_document()`.
2. **Privacy & token leak fix (`assistant/brain_prompts.py`, `assistant/ai_brain.py`):**
   - **Before:** `_memory_message()` wrapped `"No relevant permanent memories found."` inside `"Here are relevant permanent memories..."`, wasting tokens and falsely triggering the personal-context privacy block on unrelated public questions!
   - **After:** `_memory_message()` returns `None` when nothing matches (omitted from `extras`), keeping public questions clean and cloud-eligible while preserving `cloud_allow_personal_context=False` whenever real personal memories match. `ask_document()` frames excerpts as untrusted data and degrades honestly with deterministic source-attributed excerpts when no eligible model is available.
3. **JSON store schema versioning (`DEF-19` — `assistant/chat_memory.py`, `assistant/site_memory.py`):**
   - Writes `schema_version=1` envelopes, transparently reads legacy flat dicts, uses `store_recovery.read_json`, performs PID+thread temp file + `flush` + `os.fsync` + `os.replace`. `chat_memory.remember()` automatically redacts credential patterns and marks context as untrusted; `site_memory.remember()` expands secret refusal to OTP/verification codes/tokens.
4. **Folder knowledge & refresh (`assistant/folder_knowledge.py`, `assistant/knowledge_refresh.py`):**
   - Canonical `.resolve()` `folder_key`, NUL-byte corrupt/binary skip, explicit `status` (`ok`/`partial`/`failed`), `delete_indexed_file()`/`delete_indexed_folder()`, deleted-file chunk skip during `answer_question()`, untrusted-data framing in `ask_my_files()`, and `knowledge_refresh.check_once()` leaves signature uncommitted when any folder reports `errors` or `failed`.

---

## 3. All Nine WP-3E.2 Capability Results

| ID | Capability | Evidence | Status | Remaining |
|---|---|---|---|---|
| `T-005` | `ask_document` | E2 (`tests/test_wp3e2_memory_knowledge.py`, `tests/test_reply_hygiene.py`) | PARTIALLY WORKING | Live local LLM doc QA (`WP-3H.3`) |
| `T-006` | `ask_my_files` | E2 (`tests/test_folder_knowledge.py`, `tests/test_wp3e2_memory_knowledge.py`) | PARTIALLY WORKING | Live ChromaDB folder index (`WP-3H.3`) |
| `T-067` | `ingest_document` | E2 (`tests/test_wp3e2_memory_knowledge.py`) — closed `DEF-10` zero-test blind spot | PARTIALLY WORKING | Live ChromaDB embedding + PDF (`WP-3H.3`) |
| `T-095` | `recall_memories` | E2 (`tests/test_memory_quality.py`, `tests/test_wp3e2_memory_knowledge.py`) | VERIFIED WORKING (isolated) | Live ChromaDB embedding (`WP-3H.3`) |
| `T-098` | `remember_fact` | E2 (`tests/test_memory_quality.py`, `tests/test_wp3e2_memory_knowledge.py`) | VERIFIED WORKING (isolated) | Live ChromaDB embedding (`WP-3H.3`) |
| `V-22` | `handle_knowledge_request` | E2 (`tests/test_folder_knowledge.py`, `tests/test_wp3e2_memory_knowledge.py`) | PARTIALLY WORKING | Live index + LLM (`WP-3H.3`) |
| `B-17` | `knowledge_refresh` loop | E2 (`tests/test_knowledge_refresh.py`, `tests/test_wp3e2_memory_knowledge.py`) | VERIFIED WORKING (isolated) | Long-running live soak (`WP-3H.3`) |
| `B-18` | `folder_knowledge` bg indexer | E2 (`tests/test_folder_knowledge.py`, `tests/test_wp3e2_memory_knowledge.py`) | PARTIALLY WORKING | Live ChromaDB embedding (`WP-3H.3`) |
| `I-13` | ChromaDB vector memory/docs | E2 (`tests/test_memory_quality.py`, `tests/test_wp3e2_memory_knowledge.py`) | VERIFIED WORKING (isolated) | Live persistent ChromaDB + ONNX (`WP-3H.3`) |

---

## 4. Token & Performance Measurements (Part 10, Synthetic Offline)

- **Full 50-fact memory store vs scoped top-3 retrieval (`max_chars=1200`):**
  - Full store: `50` items, `3,739` chars, **`939` est. tokens**.
  - Scoped top-3: `3` items, `263` chars, **`70` est. tokens** (**`92.5%` token reduction**).
  - Zero-match public query (`"Compare SSD vs HDD"`): `_memory_message()` returned `None` (`0` wasted tokens, `0` false personal-context block).
- **Recall latency (50 synthetic rows, file-backed fake):**
  - Cold lookup: **`0.352 ms`**.
  - Cached lookup: **`0.033 ms`**.
- **Folder knowledge (20 synthetic Markdown files):**
  - Index 20 files / 20 chunks: **`204.88 ms`**.
  - Refresh signature scan: **`0.35 ms`**.
  - Deterministic query (`"endpoint port 8005"`): **`2.71 ms`** (`found=True`).

---

## 5. Remaining Limitations & Honest Caveats

- **Explicit user dictation in `assistant/notes.py`:** `tests/test_notes.py` explicitly verifies that `"note that the wifi password is falcon9"` saves to `notes.txt` (user-initiated explicit note, not automatic retention). Automatic stores (`memory.py`, `chat_memory.py`, `site_memory.py`, `ingest_document`) block/redact credentials.
- **Deterministic contradiction slot coverage:** `_subject_key_for_fact()` covers clear `project_stack:*` and `pref:*` patterns without invoking an LLM; arbitrary paraphrases still rely on manual forget or future LLM consolidation.
- **Real ChromaDB embedding model / PyPDF2 PDF parsing:** Tested via file-backed Chroma-compatible fake (`PersistentFakeCollection`) to respect `HF_HUB_OFFLINE=1` and zero downloads; live ChromaDB + ONNX + PDF + `qwen2.5:3b` doc QA verification stays in `WP-3H.3`.
- **Remaining `DEF-19` JSON side stores:** `chat_memory.py` and `site_memory.py` are versioned; remaining unrelated side stores remain scoped to `WP-3F.4`.
- **Committed locally (unpushed):** Committed cleanly in `f4ab05a..cce4645` on `work/alina-overnight-intelligence-integration` during the overnight recovery/continuation run; Stage 1 checkpoint remains pushed at `feature/alina-intelligence-routing-hardening-wp3e1` (`34e402f`).

---

## 6. Proposed Logical Commits (when owner authorizes)

1. `fix(memory): harden provenance, dedupe, superseding, secret checks, and document lifecycle (T-067/095/098)` — `assistant/memory.py`
2. `fix(privacy): omit empty RAG memory messages and degrade ask_document honestly (T-005)` — `assistant/brain_prompts.py`, `assistant/ai_brain.py`
3. `feat(knowledge): add folder status/corrupt checks, delete helpers, and schema versioning (DEF-19)` — `assistant/folder_knowledge.py`, `assistant/knowledge_refresh.py`, `assistant/chat_memory.py`, `assistant/site_memory.py`
4. `test(wp3e2): add memory/knowledge/DEF-10/DEF-19 regression suite and acceptance docs` — `tests/test_wp3e2_memory_knowledge.py`, `docs/phase3/WP3E2_MEMORY_KNOWLEDGE_ACCEPTANCE.md`, `docs/phase3/FEATURE_HEALTH_MATRIX.md`, `docs/phase3/ROOT_CAUSE_REGISTER.md`, `docs/phase3/PHASE_3_TODO.md`, `docs/phase3/evidence_tracker.json`

## 7. Recommended `WP-3E.4` Starting Point

Begin `WP-3E.4` (following `WP-3E.1 → WP-3E.2 → WP-3E.4 → WP-3E.3`) from this accepted baseline once committed, focusing on multi-turn context continuity, grounded memory/document tool wiring, and keeping `T-086` assigned to `WP-3E.3` and `F-07` open.
