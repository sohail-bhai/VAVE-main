# ALINA — WP-3F.4 Background Services, Credentials, Backup, Doctor & Persistence

- **Date:** 2026-12-28
- **Branch:** `feature/alina-wp3f4-security-persistence` (branched from `feature/alina-wp3f3-channels-reminders` @ `076a0ba93a0c2e6bf592c67070db127c6d821e54`)
- **Owner `config.json` SHA-256:** `B0BC0F15D39A5C3BEF6979AD7DB074F749B6192BB4C25AAAB1EB07F590EA0942` (unchanged)

## 1. Completed Items (`3F.4-01` .. `3F.4-08`)

| Item | Status | Evidence / Summary |
|---|---|---|
| `3F.4-01` | **DONE** | Push subscription storage hardened (`DEF-13`): generated VAPID private key stored in encrypted vault (`secret://web_push_vapid_private`) when available; `BlockedAddress` DNS-rebinding targets dropped; `schema_version: 1` envelope. |
| `3F.4-02` | **DONE** | Added reusable `read_versioned_json()` / `write_versioned_json()` in `assistant/store_recovery.py` with legacy migration, forward-version skew warning (`schema_version > 1`), `.bad` quarantine, and PID+thread atomic fsync writes (`DEF-19`). Adopted in `reminders.py`, `web_push.py`, and `brief_push.py`. |
| `3F.4-03` | **DONE** | Verified backup/restore round-trip (`tests/test_backup_publish.py`, `tests/test_backup_restore_drill.py`, `tests/test_secrets_backup.py`). |
| `3F.4-04` | **DONE** | Verified health sweep & reliability runtime (`tests/test_health_sweep.py`, `tests/test_reliability_runtime.py`). |
| `3F.4-05` | **DONE** | Pinned `doctor_selftest.check_shared_config_secrets()` `WARN` (plaintext, value never logged) and `OK` (`secret://` ref only) policy without changing severity (`P-12`). |
| `3F.4-06` | **DONE** | Migration dry-run/rollback covered by existing vault migration tests + temp-profile runbook below (`P-28`). |
| `3F.4-07` | **OPEN (Owner-only)** | `2H-09` (`F-07` credential rotation) and `2H-10` (live profile migration) remain strictly open pending owner execution. |
| `3F.4-08` | **DONE** | `99/99` existing suites + `7/7` new `test_wp3f4_security_persistence.py` green under strict warnings. |

## 2. Owner Safe Migration Runbook (`2H-10`, Never Run Automatically)
1. Take an encrypted backup via `python -m assistant.data_backup` and `python -m assistant.secrets_backup` to an offline drive.
2. Rotate any historical credentials flagged under `F-07` (`2H-09`).
3. Run credential migration explicitly on a copy/staging profile first, then confirm `doctor_selftest.check_shared_config_secrets()` reports `OK` without any plaintext keys remaining.

## 3. Reliability Re-Audit Corrections (2027-01-02, `feature/alina-wp3f4-reliability-review`)
Failing-first suite (`tests/test_wp3f4_reliability_review.py`): **`6/7 FAIL`** before fixes -> **`7/7 OK`** after fixes.

| ID | Defect | Fix |
|---|---|---|
| **DEF-78** (P1) | `data_backup.py` included `token_*.json`, `client_secret*.json`, `.env`, `*.pem`, `*.key` in ordinary archives, skipped `.sqlite3`/`.db3` integrity checks, reused non-unique temp snapshot names, and did not reject ZIP symlink entries. | Expanded exclusions & SQLite suffix coverage, made temp snapshot paths unique, skipped directory entries cleanly, rejected Unix symlink entries in `restore()`, and integrity-checked all SQLite suffixes. |
| **DEF-79** (P1) | `chat_memory.py` and `site_memory.py` bypassed `read_versioned_json(..., reject_future=True)` and overwrote future `schema_version=2` renamed-key stores as `v1`. | Routed both through `store_recovery.read_versioned_json(..., reject_future=True, raise_on_read_error=True)` and `write_versioned_json()`; mutators return `False` without overwriting unreadable or future-schema stores. |
| **DEF-80** (P1) | `brief_push.due()` returned `True` on future/unreadable `brief_state.json`, causing repeated daily-brief sends. | Switched `due()` to `_load_state(strict=True)` failing closed (`return False`) on `UnsupportedSchemaError` or `StoreReadError`. |
| **DEF-81** (P2) | `store_recovery.write_versioned_json()` silently truncated non-integral `schema_version` (`1.5`, `True`). | Enforced strict `isinstance(schema_version, int) and not isinstance(schema_version, bool) and schema_version >= 0` raising `ValueError`. |
