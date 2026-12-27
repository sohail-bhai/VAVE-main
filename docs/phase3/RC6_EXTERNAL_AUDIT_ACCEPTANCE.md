# ALINA — RC6 Independent External Audit Corrections Acceptance Report

- **Date:** 2026-12-27
- **Branch:** `work/alina-overnight-intelligence-integration` (review branch target: `origin/feature/alina-rc6-independent-review`)
- **Base Checkpoint Preserved:** `1592ebd132b0f9df271154f4e24745d38d035d10` (descending from `34e402f`)
- **Verified Code SHA:** `82966fd2eb79f2e5b8a74533b32a4ce1e2e7e04f` (commits `91c8c69`, `e5a8c3d`, `f98c240`, `82966fd`)
- **Owner `config.json` SHA-256:** `B0BC0F15D39A5C3BEF6979AD7DB074F749B6192BB4C25AAAB1EB07F590EA0942` (verified unchanged)
- **Constraints Honoured:** Local text LLM `<=3B` (`qwen2.5:3b` only), cloud routing disabled, zero live integrations/accounts/desktop/audio, self-evolution disabled by default, `F-07` open, no merge to `main`, no RC6 tag, WP-3F.2 not started.

## 1. All 13 External Findings — Resolution Matrix

| External ID | DEF ID | Status | Severity | Failing-First Evidence (`tests/test_rc6_external_audit.py`) | Fix Summary |
|---|---|---|---|---|---|
| `RC6-01` | `DEF-43` | **Confirmed & Corrected** | P0 | `"Error sending email: refused"`, `"Error drafting email: refused"`, `'{"ok":false,"status":"failed"}'`, `{"uncertain": True}`, `{"ok": True, "uncertain": True}` all returned `SUCCEEDED` | `execution_result.py` + `agent_tools.py::_result_ok()` handle `"error "` prefix, bounded JSON/Python dict parsing (`32768` chars), `uncertain=True` ahead of `ok=True`, contradictory envelopes, and malformed envelope hints (`UNCERTAIN`, `Verification.NONE`). |
| `RC6-02` | `DEF-44` | **Confirmed & Corrected** | P0 | `TimeoutError` from `ws_send_email` produced `['ws', 'ws']` calls when SMTP unconfigured | `email_tasks.py::send_email()` separates explicit pre-dispatch unavailability (`not_configured`/`needs_auth`/`auth_expired`) from post-dispatch failure/timeout; never retries or falls back to SMTP after live dispatch starts. Safe pre-dispatch SMTP fallback preserved. |
| `RC6-03` | `DEF-45` | **Confirmed & Corrected** | P0 | Limited listing returning only `A` deleted cached live `B` | `drive.list_drive_files()` surfaces `next_page_token`/`truncated`; `drive_indexer.sync_drive_index()` preserves unvisited records on bounded/truncated/paginated listings and supports `authoritative_delete`/`deleted_ids`. |
| `RC6-04` | `DEF-45` | **Confirmed & Corrected** | P0 | Empty demo listing wiped both cached live records (`A`, `B`) | `sync_drive_index()` isolates demo listings (`status="demo_isolated"`, `deleted=0`) whenever live entries exist, refuses account mismatches (`account_changed`), and stops cleanly on cancellation. |
| `RC6-05` | `DEF-46` | **Confirmed & Corrected** | P1 | JSON `"password": "my secret pass with spaces"`, quoted spaces, and multiline PEM body leaked raw | Added central fail-closed `assistant/secret_redaction.py` (`sanitize_text`, `contains_secret`) reusing `secrets.redact_if_initialized`, wired into `memory.py`, `chat_memory.py`, `site_memory.py`, `folder_knowledge.py`, and `drive_indexer.py` (pre-chunking). |
| `RC6-06` | `DEF-46` | **Confirmed & Corrected** | P1 | Drive `semantic_search` fallback returned raw `password` in snippet | Both ChromaDB and fallback snippet paths in `drive_indexer.semantic_search()` now pass snippets through `secret_redaction.sanitize_text()`. |
| `RC6-07` | `DEF-47` | **Confirmed & Corrected** | P1 | Concurrent invalidation during retrieval cached stale `'Secret remembered fact'` under the new generation | `memory.get_relevant_memories_text()` captures `(start_gen, start_col_id)` before ChromaDB query and commits to cache only if both still match under `_cache_lock` (lock never held across DB I/O). |
| `RC6-08` | `DEF-48` | **Confirmed & Corrected** | P1 | 20 cached records + `limit=1` triggered `20` `read_drive_file()` calls | `semantic_search()` searches local metadata first (`0` remote calls by default); optional `allow_remote_fetch=True` caps reads at `max_fallback_reads=3`, `limit`, and cancellation. |
| `RC6-09` | `DEF-49` | **Confirmed & Corrected** | P1 | `max_chars=64` returned `1002` chars in `get_relevant_memories_text()` | Both `get_relevant_memories_text()` and `query_document()` strictly enforce `len(out) <= max_chars` including prefixes/separators/source labels (`max_chars <= 0` → `""`), skipping oversized entries rather than truncating meaning/negations. |
| `RC6-10` | `DEF-50` | **Confirmed & Corrected** | P1 | Unverified live send (`verified=False`) returned `status="sent"` and logged `"Sent an email"` | `gmail.py` + `routes_workspace.py` return `status="submitted"` (`"draft_submitted"` for unverified drafts) with `Verification.REPORTED`; `"sent"`/`"drafted"` reserved strictly for `verified=True`. |
| `RC6-11` | `DEF-43` | **Confirmed & Corrected** | P1 | Malformed JSON envelopes (`'{"ok": false, "status": '`) returned `SUCCEEDED` | `_parse_structured_dict_text()` detects malformed envelope hints and returns `ActionStatus.UNCERTAIN` (`Verification.NONE`). |
| `RC6-12` | `DEF-51` | **Confirmed & Corrected** | P1 | `upsert()` raising `RuntimeError` deleted old chunks, reported `ok=True`, and counted generated chunks as persisted | `sync_drive_index()` and `export_to_drive()` upsert BEFORE pruning stale tail chunks, preserve old valid chunks/metadata on failure, return `ok=False` (`partial`/`failed`), and report stage counters (`discovered`, `fetched`, `extracted`, `sanitized`, `chunks_generated`, `chunks_persisted`, `metadata_committed`, `failed_files`, `skipped_files`, `unvisited_preserved`). |
| `RC6-13` | `DEF-52` | **Confirmed & Corrected** | P2 | `run_tests.py` lacked recursive SHA-256 create/modify/delete manifest diff | Added `directory_manifest()` and `diff_directory_manifests()` in `scripts/run_tests.py` and wired deletion detection into `main()`, separating intentional `test_history.json` bookkeeping. |

## 2. Before-and-After Measurements

- **Drive `semantic_search` remote `read_drive_file()` calls (`RC6-08`, `limit=1`):**
  - `1` record: `1` → **`0`** (default) / `<=1` (opt-in)
  - `20` records: `20` → **`0`** (default) / `<=3` (opt-in)
  - `100` records: `100` → **`0`** (default) / `<=3` (opt-in)
  - `1000` records: `1000` → **`0`** (default) / `<=3` (opt-in)
- **Memory `max_chars=64` enforcement (`RC6-09`):** `1002` chars → **`<=64`** chars (`max_chars=0` → `""`).
- **Focused regression suites:** `14/14` in `test_rc6_external_audit.py` (`3.266s`), `22/22` in `test_site_memory` + `test_chat_memory` (`2.972s`), `145/145` across 12 impacted suites (`10.978s`), and `55/55` after `82966fd` debug-logging fix (`test_no_new_silent_handlers` + `test_execution_result*` + `test_rc6_external_audit`).
- **Clean detached-worktree full gate (`82966fd2eb79f2e5b8a74533b32a4ce1e2e7e04f`, `E:\tmp` isolation, proxy cleared):**
  - `python -m compileall -q main.py assistant gui vave_gui.py`: exit `0`
  - `python main.py --smoke-test`: `11/11 passed.` (exit `0`)
  - `python -m assistant.capability_sheet --check`: `current` (exit `0`)
  - `python scripts/phase3_audit.py --check`: `CHECK OK` (`rows=467`, `E0=14, E1=124, E2=266, E3=63`, `VERIFIED WORKING=256`, `PARTIALLY WORKING=31`, `UNVERIFIED=86`, `BLOCKED BY OWNER ACTION=49`, `BLOCKED BY ENVIRONMENT=39`, `DECOMMISSIONED=5`, `BROKEN=1`; exit `0`)
  - `python scripts/run_tests.py --strict-warnings`: `273` modules, **`Ran 3729 tests in 1178.226s`**, **`OK (skipped=3)`** (exit `0`)
  - Isolation & config: `real config unchanged: True`, `SENTINEL_HASH_MATCH=True`, zero unexpected new/modified/deleted files in `data/` (only allow-listed `startup.json` appeared in the detached worktree's `data/`; `6` temp files written inside isolated `E:\tmp` `VAVE_DATA_DIR`, removed after gate).
- **Note on `82966fd`:** The initial gate on `f98c240` passed `3,728/3,729`; the sole failure was `test_no_new_bare_except_pass_handlers` on two new `except ...: pass` handlers in `assistant/execution_result.py`. `82966fd` logs only the exception type at `debug` level (never raw values) and resolved the ratchet cleanly.

## 3. Safe Index Rebuild Guidance (No Owner Indexes Touched)

Pre-fix ChromaDB indexes for opted-in local folders (`folder_knowledge`) and cached Google Drive (`google_drive_index`) may contain unredacted credentials persisted before `09cb0ae`/`e726663`/this fix. **No owner index was inspected, deleted, or rebuilt during this audit.** When ready, owners can safely rebuild by deleting the specific collection/index via the app's forget/delete helpers (or removing only the stale ChromaDB collection) and re-running `index_folder()` / `sync_drive_index(full_reindex=True)` with the sanitized ingestion pipeline.

## 4. Remaining Limitations

- `DriveSemanticIndexer._last_account_id` is currently tracked in memory rather than persisted in SQLite across process restarts.
- `F-07` remains open pending owner credential rotation.
- Live Google Workspace OAuth, real ChromaDB ONNX embeddings, PDF extraction, `qwen2.5:3b` doc QA, and external coding CLIs remain owner-gated `WP-3H` checks.
- Cross-process durable `notifier` event-ID deduplication and future `schema_version > 1` skew warning remain `P3` items.
