# ALINA — WP-3F.3B Durable WhatsApp Inbound Job Queue Report

- **Date:** 2027-01-02
- **Branch:** `feature/alina-wp3f3b-durable-channels` (branched from `feature/alina-wp3f3a-reminder-completion` @ `6dc94bbc94221ca0f47775c69387d7febf73d297`)
- **Owner `config.json` SHA-256:** `B0BC0F15D39A5C3BEF6979AD7DB074F749B6192BB4C25AAAB1EB07F590EA0942` (verified unchanged)
- **Constraints Honoured:** Zero live WhatsApp/SMS/cloud/LLM calls, zero owner data changes, `F-07` open, `qwen2.5:3b` ceiling preserved, no merge/tag/ZIP.

## 1. Change Summary (`DEF-77`)
Replaced the volatile in-memory WhatsApp inbound `queue.Queue(128)` path in `/api/webhooks/whatsapp` with a durable SQLite-backed job table (`0029_channel_inbound_queue`):
- **Atomic durable acceptance before HTTP `200` ack:** `ControlStore.enqueue_inbound_job()` checks duplicate `(provider, event_id)`, enforces bounded active capacity (`MAX_INBOUND_QUEUE=128`), persists `status='pending'`, and commits before returning `"queued"`. DB errors propagate as HTTP `500` (never false `200`).
- **Crash/restart recovery:** `ControlStore.recover_stale_inbound_jobs()` runs during `create_app()` lifespan startup, moving interrupted `'processing'` rows back to `'retry_pending'` without ever touching `'completed'`, `'outbound_failed'`, or `'dead_letter'` rows.
- **Explicit job lifecycle states:** `pending` -> `processing` (with lease, no DB lock held during execution) -> `completed`, `outbound_failed` (side effects already ran; **never** re-runs `route_text()`), `retry_pending` (backoff), or `dead_letter` (after `max_attempts`).
- **Safe pruning & observability:** `prune_inbound_jobs()` deletes only expired terminal rows; active jobs are never pruned. `inbound_job_stats()` exposes per-state counts.
- **Teardown safety:** `ControlStore` durable methods guard `self._connection is None` to prevent shutdown-race `AttributeError`.

## 2. Verification
- Failing-first suite (`tests/test_wp3f3b_durable_queue.py`): **`6/6 ERROR`** before implementation -> **`6/6 OK`** after.
- Combined focused suites (`test_wp3f3b_durable_queue`, `test_wp3f3_channels_reminders`, `test_wp3f3_reliability_repro`, `test_store_migrations`, `test_channels`): **`77/77 OK`** under `PYTHONWARNINGS=error::ResourceWarning`.
- Full clean detached-worktree `--strict-warnings --json-report` gate verified before push (see delivery summary).

## 3. Remaining Limitations & Next Step
- **Live Meta webhook verification (`WP-3H.2`):** Real Cloud API delivery, retry headers, and TLS endpoint testing remain owner-only.
- **Single-process SQLite lease:** Designed for ALINA's single-host desktop/server architecture; multi-node distributed queues are out of scope.
- **Proposed next run:** Re-audit `WP-3F.4` (backup/restore, doctor, `store_recovery` across remaining JSON stores, and secret-hygiene edge cases).
