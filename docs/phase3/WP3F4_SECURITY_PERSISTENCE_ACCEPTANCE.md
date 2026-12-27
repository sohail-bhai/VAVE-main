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
3. Run credential migration explicitly on a copy/staging profile first, then confirm `doctor_selftest.check_shared_config_secrets()` reports `PASS` without any plaintext keys remaining.
