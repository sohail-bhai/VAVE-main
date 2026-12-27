# ALINA — WP-3F.3 Channels, Notifications, Briefs & Reminders Acceptance Report

- **Date:** 2026-12-28
- **Branch:** `feature/alina-wp3f3-channels-reminders` (branched from `feature/alina-wp3f2-integrations` @ `b6eb24d90af8b5bbd8c6db3d034e5d7ea33f71df`)
- **Owner `config.json` SHA-256:** `B0BC0F15D39A5C3BEF6979AD7DB074F749B6192BB4C25AAAB1EB07F590EA0942` (verified unchanged)
- **Constraints Honoured:** Local text LLM `<=3B`, cloud routing disabled, self-evolution disabled by default, `F-07` open, zero live webhooks/SMS/WhatsApp/ntfy/Web Push/Telegram traffic.

## 1. Implemented Items (`3F.3-01` .. `3F.3-08`)

| Item | Status | Summary |
|---|---|---|
| `3F.3-01` | **DONE** | Verified fail-closed Twilio `X-Twilio-Signature` and Meta `X-Hub-Signature-256` verification (`assistant/api/app.py`). |
| `3F.3-02` | **DONE** | Added migration `0028_webhook_idempotency` (`store_migrations.py`) + atomic `claim_webhook_event` / `release_webhook_event` / `prune_webhook_events` (`store.py`), wired into `/api/webhooks/whatsapp` (message `id`) and `/api/webhooks/sms` (`MessageSid`) (`DEF-12`). |
| `3F.3-03` | **DONE** | Added bounded async inbound queue (`MAX_INBOUND_QUEUE=128`) and worker lifecycle helpers (`enqueue_inbound`, `drain_inbound_queue`, `stop_inbound_worker`) in `assistant/channels/whatsapp.py`; webhook returns fast `200` with `{ok, queued, duplicates, dropped}` (`2H-14`). |
| `3F.3-04` | **DONE** | Hardened `assistant/reminders.py` with `store_recovery.read_json`, `schema_version: 1` envelope (migrating legacy flat lists transparently), and PID+thread atomic fsync writes (`DEF-19`). Covered parse/add/due/fire/daily/cancel/scope tests. |
| `3F.3-05` | **DONE** | Added `brief_push.maybe_push()` once-per-day persistence test + fake `ntfy` transport (`T-087`), hardened `web_push.py` to vault generated VAPID private keys (`DEF-13`), drop `BlockedAddress` DNS-rebinding targets as `"dead"`, and write `schema_version: 1` envelopes (`DEF-19`). |
| `3F.3-06` | **DONE** | Verified `T-118`, `T-119`, `B-13`, `B-14`, `I-21` remain `DECOMMISSIONED` in `FEATURE_HEALTH_MATRIX.md`. |
| `3F.3-07` | **DEFERRED (WP-3H.2)** | Owner-authorized live notification test remains deferred to `WP-3H.2`. |
| `3F.3-08` | **DONE** | Focused suites verified green under `PYTHONWARNINGS=error::ResourceWarning`; full clean-worktree gate runs at end of overnight session. |

## 2. Verification Notes
- Focused suites (`tests/test_wp3f3_channels_reminders.py`, `test_channels`, `test_push_delivery`, `test_reminders`, `test_web_push`, `test_store_migrations`, `test_no_new_silent_handlers`): `74/74` verified green under `PYTHONWARNINGS=error::ResourceWarning` (after updating `test_push_delivery.py` for the `schema_version: 1` envelope).
- Note: `tests/test_wp3f3_channels_reminders.py` uses synthetic HMAC secrets, temp SQLite DBs, and fake transports only. No live provider calls.
