# ALINA — RC6 Final Bounded Integrity Corrections Acceptance Report

- **Date:** 2026-12-27
- **Base Checkpoint Preserved:** `8bf603347ad2aa346edf38a8fd41f3462a4708c3` (on `origin/feature/alina-rc6-independent-review`)
- **Verified Code SHA:** `cf2b343a6ee5b6fa0605d7038c4bc3b714940fba` (commits `0ab8dcd`, `b34381e`, `cf2b343`)
- **Owner `config.json` SHA-256:** `B0BC0F15D39A5C3BEF6979AD7DB074F749B6192BB4C25AAAB1EB07F590EA0942` (verified unchanged)
- **Constraints Honoured:** Local text LLM `<=3B` (`qwen2.5:3b` only), zero-cost cloud policy (disabled until manually enabled), self-evolution disabled by default, `F-07` open, no live Google/cloud/audio/desktop operations, no owner data indexing or migration, no merge to `main`, no RC6 tag, `WP-3F.2` not started.

## 1. Finding-by-Finding Matrix

| Section | DEF ID | Severity | Status | Root Cause | Fix & Verification (`tests/test_rc6_final_integrity.py`) |
|---|---|---|---|---|---|
| 1. Persistent Google Account Isolation | `DEF-53` | P0 | **Confirmed & Corrected** | `_last_account_id` existed only in memory; SQLite `drive_sync_state` lacked ownership columns; search/export lacked account filters; production callers passed no trusted identity. | Migration `0027_drive_sync_ownership` (`account_id`, `pending_delete`, `sync_status`, `source_mode`), `auth.get_connected_account_id()` derived from authenticated Drive `about.user` (SHA-256 hashed, cleared on `authorize`/`disconnect`), ownership-scoped `ControlStore` CRUD quarantining legacy unowned rows, removed untrusted `account_id` kwargs from `drive_indexer.py`. Tested across restart, gateway, API routes, and legacy unowned rows. |
| 2. Demo Persistence Isolation | `DEF-54` | P0 | **Confirmed & Corrected** | Demo `export_to_drive()` checked `is_demo` after upserting vectors and writing SQLite metadata. | Demo detection moved before any persistence; demo sync/export live strictly in ephemeral in-memory `_demo_records`/`_demo_chunks` on `DriveSemanticIndexer`. Zero persistent ChromaDB/SQLite writes; live and demo searches isolated in both directions and across restarts. |
| 3. Index Persistence & Deletion Integrity | `DEF-55` | P1 | **Confirmed & Corrected** | Unavailable ChromaDB counted generated chunks as persisted (`indexed=True`); failed vector deletes still removed SQLite rows and returned `ok=True`; tail-chunk failures were only logged at `debug`. | Unavailable ChromaDB returns `status="metadata_only"`, `uploaded=True`, `indexed=False`, `chunks_persisted=0` without retrying uploads. Deletions mark `pending_delete=1` before vector delete (hidden from active search, preserved on failure, retried on restart/next sync). Failed stale tail-chunk cleanup reports `status="partial"`, `ok=False`. |
| 4. Execution Result Edge Cases | `DEF-56` | P1 | **Confirmed & Corrected** | `waiting_approval` was missing from approval status handling; truncated/oversized JSON beginning with `"message"` bypassed malformed-envelope detection. | Added `waiting_approval` / `awaiting_approval` / `needs_approval` / `held_for_approval` → `APPROVAL_REQUIRED`; mapped `metadata_only`; broadened bounded head/tail malformed-envelope detection in `_looks_like_malformed_envelope()` while preserving ordinary prose. |
| 5. Credential Sanitation | `DEF-57` | P1 | **Confirmed & Corrected** | Numeric JSON credential values (`{"pin":1234}`) lacked a matching pattern; `redact_if_initialized()` swallowed exceptions from initialized vault stores instead of failing closed. | Added `_QUOTED_KEY_NUMERIC_VAL_RE` scoped to credential key names (preserving harmless numbers like `port`/`count`). Added `fail_closed=True` parameter so `store is None` stays a no-op while initialized vault errors fail closed to `"[REDACTED_ERROR]"`. |
| 6. Complete Test Isolation Enforcement | `DEF-58` | P2 | **Confirmed & Corrected** | `scripts/run_tests.py` consumed only `manifest_diff["deleted"]` and logged notes without failing the gate on unexpected mutations. | Added `evaluate_isolation_diff()` consuming `added`, `modified`, and `deleted` recursive manifest entries (excluding allow-listed bookkeeping and sidecar suffixes) and failing `main()` on unexpected `data/` mutations. |

## 2. Verification Summary
- **Failing-first reproduction (`tests/test_rc6_final_integrity.py`):** `Ran 12 tests — FAILED (failures=13, errors=3)`.
- **Focused post-fix regression (13 suites, `PYTHONWARNINGS=error::ResourceWarning`):** `Ran 202 tests in 16.978s — OK`.
- **Clean detached-worktree gate (`cf2b343a6ee5b6fa0605d7038c4bc3b714940fba`, `E:\tmp` isolation, proxy cleared):**
  - `python -m compileall -q main.py assistant gui vave_gui.py`: exit `0`
  - `python main.py --smoke-test`: `11/11 passed.` (exit `0`)
  - `python -m assistant.capability_sheet --check`: `current` (exit `0`)
  - `python scripts/phase3_audit.py --check`: `CHECK OK` (`rows=467`, `E0=14, E1=124, E2=266, E3=63`, `VERIFIED WORKING=256`, `PARTIALLY WORKING=31`, `UNVERIFIED=86`, `BLOCKED BY OWNER ACTION=49`, `BLOCKED BY ENVIRONMENT=39`, `DECOMMISSIONED=5`, `BROKEN=1`; exit `0`)
  - `python scripts/run_tests.py --strict-warnings`: `274` modules, **`Ran 3741 tests in 1189.702s`**, **`OK (skipped=3)`** (exit `0`)
  - Recursive isolation & config: `real config unchanged: True`, `SENTINEL_HASH_MATCH=True` (`nested/sentinel.txt`), zero unexpected `added`/`modified`/`deleted` files in `data/` (only allow-listed `startup.json` appeared in detached worktree `data/`; `6` temp files written in isolated `E:\tmp` `VAVE_DATA_DIR`, removed after gate).
  - Incremental secret scan (`8bf6033..cf2b343`): `3` commits, `18` unique files, `0` forbidden paths, `0` secret hits.

## 3. Remaining Limitations
- Existing pre-fix SQLite rows with `account_id = ''` are quarantined (excluded from active live searches/counts/deletions) and were **not** inspected or migrated automatically.
- `drive_sync_state` keeps `file_id` as primary key; cross-account overwrites/deletions are refused with `PermissionError`/`account_changed`. Full multi-account concurrent coexistence inside a single DB is out of scope for this bounded package.
- `F-07` remains open pending owner credential rotation.
- Live Google OAuth, real ChromaDB ONNX embeddings, PDF extraction, `qwen2.5:3b` doc QA, and external coding CLIs remain owner-gated `WP-3H` checks.
- Cross-process durable `notifier` event-ID deduplication and future `schema_version > 1` skew warning remain `P3`.

## 4. Official `WP-3F.2` Scope (Not Started)
From `docs/phase3/PHASE_3_TODO.md` (`WP-3F.2 — Developer, Smart-Home & Generic REST (P1)`):
1. `3F.2-01` Central hardened HTTP opener with cross-host auth redirect refusal.
2. `3F.2-02` Apply to `github_agent`, `gitlab_agent`, `home`, `remote` (`DEF-05`).
3. `3F.2-03` Redirect policy tests (same-host, cross-host, https→http header stripping).
4. `3F.2-04` GitHub/GitLab/Home Assistant/REST tool tests with local fake servers.
5. `3F.2-05` Weather/error path tests (`T-054`).
6. `3F.2-06` CLI-missing explicit results for OpenClaw/OpenCode/Antigravity.
7. `3F.2-07` Owner read-only live evidence; no live merge/push/actuation without owner (`3H.2`).
8. `3F.2-08` Gate green; commit; matrix/todo updated.
