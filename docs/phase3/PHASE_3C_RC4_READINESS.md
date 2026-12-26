# Phase 3C Consolidated Acceptance & RC4 Report

**Date:** 2026-12-26  
**Candidate branch:** `feature/alina-automation-stabilization-rc4` (descending from `5bd0ae4`)  
**Preserved checkpoints:**
- `origin/main`: `c94f218f2232351ad333c56b3446ec2a607356ed`
- `origin/feature/cloud-intelligence-rc1`: `1de15638dfb254e4222dd84bbecb3bfff7291a33`
- `origin/feature/alina-stabilization-rc2`: `5dbce90d86221902f1c055843b24d7a868cc56e6`
- `origin/feature/alina-core-stabilization-rc3`: `6d483441bc37ceab1e8e5123a8569732e3b9f9ef`
- `origin/feature/alina-browser-stabilization-wp3c1`: `ee71debecef392e82a34db4c2279d56fa2c1f96b`
- `origin/feature/alina-desktop-stabilization-wp3c2`: `6298c93aa2aac2fb5f6d820abfc614879a4de339`
- `origin/feature/alina-vision-stabilization-wp3c3`: `7dc254b0c8ae687cd307ee730438134d265f2493`
- `origin/feature/alina-files-stabilization-wp3c4`: `5bd0ae4c6744f69c4f2080cb2b8355263b744104`

## 1. Baseline vs Current Reconciled Evidence (467 Rows)

Historical Phase 3A.1 snapshot is preserved verbatim in [PHASE_3A1_BASELINE_SNAPSHOT.json](PHASE_3A1_BASELINE_SNAPSHOT.json). Only rows backed by direct assertion-bearing tests were updated (29 Phase 3C rows); live-gated rows stay honestly `BLOCKED BY ENVIRONMENT`.

| Metric | Phase 3A.1 Baseline | RC4 Reconciled | Delta |
|---|---:|---:|---:|
| `E0` | 14 | 14 | 0 |
| `E1` | 153 | 126 | -27 |
| `E2` | 237 | 264 | +27 |
| `E3` | 63 | 63 | 0 |
| `E4` | 0 | 0 | 0 |
| `VERIFIED WORKING` | 229 | 256 | +27 |
| `PARTIALLY WORKING` | 29 | 28 | -1 (`T-012`) |
| `BROKEN` | 3 | 1 | -2 (`T-126`, `T-128`) |
| `UNVERIFIED` | 114 | 89 | -25 |
| `BLOCKED BY ENVIRONMENT` | 38 | 39 | +1 (`T-126` live UIA) |
| `BLOCKED BY OWNER ACTION` | 49 | 49 | 0 |
| `DECOMMISSIONED` | 5 | 5 | 0 |

## 2. RC4 Independent Hardening Additions (`DEF-38`..`DEF-42`)

- **`DEF-38` (atomic create-only publication):** `_publish_create_only()` (`os.link()` with `O_CREAT|O_EXCL` fallback) prevents concurrent destination creation from being overwritten on `overwrite=False` across `tasks_files._atomic_write_bytes()`, `compress_to_zip()`, `files.save_upload()`, and `files.move()`.
- **`DEF-39` (cross-volume move data loss):** `files.move()` snapshots `(st_ino, st_size, st_mtime_ns, sha256)` (and recursive directory manifests), verifies staging checksum, and re-verifies source identity/contents before publish and before unlink so equal-length edits or added entries never cause source data loss.
- **`DEF-40` (archive source/destination collision):** `compress_to_zip()` refuses `.zip` self-replacement, `src == dest`, `os.path.samefile()` aliases, and `output_path` inside source directory; streams in 64 KB chunks with per-chunk cancel checks; excludes temp staging file; validates expected member set + `testzip()`; reports skipped protected files honestly.
- **`DEF-41` (strict `fsync`):** `_fsync_file()` propagates genuine storage errors (`EIO`, `ENOSPC`, `EDQUOT`, `EROFS`, `EACCES`, `EPERM`) and ignores only explicitly unsupported errnos (`EINVAL`, `ENOSYS`, `ENOTSUP`, `EOPNOTSUPP`) across `tasks_files.py`, `files.py`, and `focus_mode.py`.
- **`DEF-42` (vision scope tightening):** `read_screen_text()` restricts UIA document extraction strictly to `active_window and region is None`, discards stale results if foreground window switches mid-read, and keeps `region` strictly pixel-scoped across Tesseract → RapidOCR → VLM. Multilingual OCR limits (accented scripts, Hindi/Devanagari, Telugu, Arabic) remain documented future work.

## 3. WP-3C.5 Final Hardening (All 11 Rows)

- `OverwatchEngine`: strict `_active` + generation-counter fencing (`stale_worker_drops`), `DENIAL_COOLDOWN_SECONDS=30.0` preventing `ToolDenied` approval storms, pause/resume/status, `RLock`, bounded dedup maps (`<= 512`), `0.25s` minimum scan interval, exponential backoff, `T-146` capability-only (`origin="overwatch"`).
- `tests/test_origin_isolation.py::OverwatchScopeTests`: updated fixture to establish `_active = True` rather than weakening production checks.
- `workspace_start.run_workspace()`: `skip_completed` checks path existence before skipping so vanished files/folders are never silently suppressed.
- `focus_mode.py`: atomic `mkstemp` + strict `_fsync_file()` + `os.replace`, `NaN`/`inf` rejection, repeated-stop honesty.
- `netflix_playback.py`: sign-in wall detection, unavailable/ambiguous profile, failed navigation, unverified playback tests.

## 4. Cross-System Behavioural Acceptance (`tests/test_phase3c_cross_system_acceptance.py`)

12 synthetic multi-system workflows verified: browser→file, desktop→save, OCR→guarded Overwatch action, workspace partial failure, owner stop during monitoring, cancelled file transfer, browser post-side-effect timeout (`UNCERTAIN`), routine prerequisite uncertainty (`_AmbiguousStepError`), mid-paste clipboard change preservation, uncertain paste no-retry, foreground switch before input (`BLOCKED`), and cloud-vision unavailable → local Ollama fallback.

## 5. Remaining Blockers & Owner-Gated Live Checklist

- **Release blocker (open):** `F-07` (`DEF-01` / `DEF-02`, owner secret rotation & vault migration).
- **Deferred (unchanged):** `DEF-26`, `DEF-27`, `DEF-28` stay assigned to `WP-3E.1`.
- **Live verification (`WP-3H.2` / `WP-3H.3`):** interactive Windows desktop (`NotepadWorkflowTests`, `NetflixPlaybackTests` live model, DPI calibration), live `SetFileDropList` / Explorer COM / cross-volume NTFS / phone handoff, live Ollama VLM & native `tesseract.exe` (absent), live Overwatch UIA monitoring, mic/audio hardware.
- **Recommended next step:** Begin **Phase 3D** (voice/text/conversation) or **WP-3E.1** (`DEF-26..28`). Cloud routing remains disabled by default; `config.json` untouched.
