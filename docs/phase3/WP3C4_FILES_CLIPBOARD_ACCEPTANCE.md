# WP-3C.4 — Local/Shared Files, Clipboard & Data Transforms Acceptance Report

**Date:** 2026-12-26  
**Base checkpoint:** `feature/alina-vision-stabilization-wp3c3` @ `7dc254b`  
**Work state:** Checkpoint committed & verified on `feature/alina-files-stabilization-wp3c4` (`config.json` untouched).  
**Scope:** 28 assigned rows (`T-002`, `T-029`, `T-031`, `T-035`, `T-047`, `T-048`, `T-070`, `T-073`, `T-088`, `T-089`, `T-094`, `T-121`, `T-142`, `T-143`, `V-20`, `V-23`, `A-064..072`, `C-12`, `B-16`, `P-11`).  
**Owner blockers / deferred:** `F-07` remains open; `DEF-26`/`DEF-27`/`DEF-28` stay tracked for `WP-3E.1`.

## 1. Defects Fixed & Hardening Applied

1. **Atomic temp+fsync+replace writes (`assistant/tasks_files.py`, `assistant/files.py`):**
   - Added `_atomic_write_bytes()` and applied it to `write_file()`, `create_spreadsheet()` (`.csv`, `.tsv`, `.xlsx`), and `files.save_upload()`.
   - On write error, locked target, disk full, stream failure, or cancellation, the sibling `.tmp` file is cleaned up and any pre-existing target file remains byte-identical.
   - `write_file()` and `create_spreadsheet()` verify output existence and byte size after replacement; `write_file()` rejects folder targets and `None` content, preserves existing file permissions (`os.chmod`), supports `overwrite=False`, rejects read-only targets, and enforces `expected_mtime_ns`/`expected_size` concurrency guards.
2. **Verified atomic zip compression & ambiguity refusal (`assistant/tasks_files.py::compress_to_zip`, `copy_file_to_clipboard`):**
   - `compress_to_zip()` now writes to a sibling temp file, polls `call_context.check_cancelled()` per entry, runs `zipfile.ZipFile.testzip()` integrity check before `os.replace()`, and cleans up temp files on failure/cancellation. Original source files are preserved.
   - Both `compress_to_zip()` and `copy_file_to_clipboard()` now refuse multiple exact basename matches instead of silently selecting `candidates[0]`.
3. **File read, BOM & directory listing accuracy (`assistant/tasks_files.py::read_file`, `analyse_file`, `list_directory`):**
   - `list_directory()` distinguishes missing paths and file-instead-of-folder honestly.
   - `read_file()` handles UTF-8 BOM (`utf-8-sig`), explicitly rejects folders, binary NUL-byte files, and invalid UTF-8 sequences without silently mangling bytes; `analyse_file()` decodes with `utf-8-sig` so BOM-prefixed JSON/CSV parses cleanly.
4. **Shared-files sandbox & cross-volume move safety (`assistant/files.py::make_folder`, `move`):**
   - `make_folder()` now enforces Windows reserved device names (`CON`, `PRN`, `AUX`, `NUL`, `COM1..9`, `LPT1..9`), colon/ADS rejection, and hidden-name refusal matching `save_upload()`.
   - `move()` rejects same-path moves, moving a folder into itself/descendant, colon/reserved leaf names, stages cross-volume (`st_dev` mismatch) transfers to a sibling `.moving` target with size verification before unlinking source, and verifies source removed + destination exists.
5. **Clipboard integrity & secret-safe history (`assistant/system_tasks.py::read_clipboard`, `write_clipboard`):**
   - `read_clipboard()` inspects `clipboard_guard.snapshot_clipboard()` so images (`CF_DIB`), file drops (`CF_HDROP`), or locked clipboards are reported honestly instead of `"Clipboard is empty."`.
   - `write_clipboard()` rejects `None`, performs read-back verification, and replaces silent `except: pass` with `logger.debug`. Both preserve `clipboard_history` secret filtering.

## 2. Direct Test Coverage (All 4 Previously E1 / UNVERIFIED WP-3C.4 Tools)

All 4 previously `E1 / UNVERIFIED` rows now have direct isolated-temp-dir behavioural tests in [test_wp3c4_files_clipboard_transforms.py](../../tests/test_wp3c4_files_clipboard_transforms.py):
- `T-070` `list_directory`
- `T-088` `read_clipboard`
- `T-094` `recall_clipboard_history`
- `T-142` `write_clipboard` *(closes its `DEF-10` zero-test-mention gap)*

Combined with existing suites (`test_files`, `test_clipboard_voice`, `test_workflow_execution_fixes`, `test_downloads_inbox`, `test_edge_cases_phase17`, `test_task_quality`, `test_workspace_gateway`, `test_no_new_silent_handlers`, `test_no_silent_errors`):
- **Targeted suite result:** **`224/224 OK` in `8.476s`.**

## 3. Complete 28-Row WP-3C.4 Evidence Summary

| Group | Rows | Automated Evidence | Status |
|---|---|---|---|
| Local file tools | `T-002`, `T-029`, `T-031`, `T-035`, `T-047`, `T-070`, `T-089`, `T-143` | `test_wp3c4_files_clipboard_transforms`, `test_edge_cases_phase17`, `test_task_quality`, `test_workflow_execution_fixes` (all isolated temp dirs) | Verified locally (E2) |
| Shared files & sandbox | `T-048`, `T-073`, `T-121`, `P-11`, `C-12` | `test_wp3c4_files_clipboard_transforms`, `test_files`, `test_workspace_gateway` | Verified locally (E2) |
| Clipboard & history | `T-088`, `T-094`, `T-142`, `V-20`, `B-16` | `test_wp3c4_files_clipboard_transforms`, `test_clipboard_voice` (live OS clipboard formats pending Phase 3H.3) | Verified locally (E2) |
| Downloads inbox | `V-23` | `test_downloads_inbox` | Verified locally (E2) |
| Files API routes | `A-064`..`A-072` (9 rows) | `test_api` (TestClient), `test_api_route_surface` | Verified locally (E3) |

## 4. Remaining Limitations & Live Verification (Phase 3H.3)

- Real Windows `SetFileDropList` paste into a live target application (`T-031`) and live Explorer COM folder inspection (`T-047`) require an authorized interactive desktop session.
- Real cross-volume NTFS move behavior and live phone upload/download handoff remain Phase 3H.2/3H.3 checks.
