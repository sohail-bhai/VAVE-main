# ALINA — WP-3F.3 Reliability Re-Assessment & Completion Report

- **Date:** 2026-12-28
- **Branch:** `feature/alina-wp3f3-reliability-review` (branched from `feature/alina-wp3g-api-mcp-hygiene` @ `4f7105c09602a0370f2e619ef593885ba9b83151`)
- **Owner `config.json` SHA-256:** `B0BC0F15D39A5C3BEF6979AD7DB074F749B6192BB4C25AAAB1EB07F590EA0942` (verified unchanged)
- **Constraints Honoured:** Local text LLM `<=3B`, cloud routing disabled, self-evolution disabled by default, `F-07` open, zero live webhooks/SMS/WhatsApp/ntfy/Web Push/Telegram calls, zero merges/tags/ZIPs.

## 1. Original WP-3F.3 Requirements vs. Actual Status

| Item | Original Requirement | Previous Claim | Actual Finding on Re-Audit | Current Status |
|---|---|---|---|---|
| `3F.3-01` | Webhook signature validation | DONE | Verified fail-closed Twilio HMAC-SHA1 and Meta `X-Hub-Signature-256`. | **DONE (automated)** |
| `3F.3-02` | Idempotency store keyed by message id / `MessageSid` with TTL | DONE | Migration `0028` existed, **but** failed `route_text()` exceptions left claims stuck for 24h, permanently dropping retries (`DEF-66`). | **FIXED (automated)** |
| `3F.3-03` | Async WhatsApp inbound ack + queue (`2H-14`) | DONE | Bounded `queue.Queue(128)` existed, **but** exceptions swallowed silently without claim release or stats (`DEF-66`). Hard-crash durability after HTTP `200` ack remains a known limitation (volatile in-memory queue). | **FIXED with documented limitation** |
| `3F.3-04` | Reminder parse/add/due/fire tests + **local reminder command + GUI list** | DONE (overstated!) | **6 real bugs found:** silent write failures (`DEF-61`), ID collision + cross-chat `fire()` (`DEF-62`), v2->v1 downgrade (`DEF-63`), **missing** local command handler, **missing** GUI list, `route_text()` `None`-deref, undelivered reminder deleted (`DEF-64`). | **FIXED (automated; GUI headless pending live visual check in 3H.3)** |
| `3F.3-05` | Brief push loop + ntfy/Web Push fake-transport tests; `T-087` | DONE (overstated!) | **Broken in production:** `brief_push.deliver_brief()` called nonexistent `NtfyChannel.target()`/`_publish()`; `NtfyChannel` used bare `urlopen`; `maybe_push()` lacked lock; `web_push` swallowed write errors; `Notifier` counted `False` as delivered (`DEF-65`, `DEF-67`). | **FIXED (automated)** |
| `3F.3-06` | Telegram rows remain decommissioned (`T-118/119`, `B-13/14`, `I-21`) | DONE | Verified `DECOMMISSIONED` in `FEATURE_HEALTH_MATRIX.md`. | **DONE** |
| `3F.3-07` | Owner-authorized live notification test (`3H.2`) | DEFERRED | Owner-only live verification required. | **DEFERRED (`WP-3H.2`)** |
| `3F.3-08` | Gate green; commit; matrix/todo updated | DONE | Re-verified in clean detached worktree `--strict-warnings` gate (see final summary). | **DONE (re-verified)** |

## 2. Defects Reproduced & Fixed (`DEF-61` .. `DEF-67`)
All 21 failing-first assertions reproduced in `tests/test_wp3f3_reliability_repro.py` (before fix: `22 run, 16 FAIL, 5 ERROR`; after fix with 5 extra tests: **`27/27 OK`**, plus combined WP-3F.3/3F.4 suites green).

1. **`DEF-61` (P1) — Reminders silent persistence failure & fail-open reads** (`assistant/reminders.py`):
   - Before: `_write()` swallowed errors; `add()`/`cancel()`/`fire()` returned success; `_read()` returned `[]` on `PermissionError`, risking wiping the file on next `add()`.
   - After: `_write()` returns `bool`; mutators call `_read(strict=True)` and return `None` on read error, unsupported schema, full active capacity, or write failure.
2. **`DEF-62` (P1) — Reminder ID collision & cross-chat deletion on `fire()`** (`assistant/reminders.py`):
   - Before: two reminders created at the same millisecond for the same `fire_at` received identical IDs (`600123`); `fire()` matched `id` only, removing another chat's reminder; `parse_when("in 0 minutes tea")` succeeded; `parse_when` ignored mocked `_now()` for `localtime()`.
   - After: `uuid.uuid4().hex[:6]` suffix + collision loop; `fire()` matches both `id` and `chat_id`; `parse_when()` uses `_now()` and rejects `amount <= 0`.
3. **`DEF-63` (P1) — Future schema v2 downgraded to v1, losing unknown metadata** (`assistant/store_recovery.py`):
   - Before: `read_versioned_json()` warned and returned payload; mutators rewrote the file as `schema_version: 1`, dropping `future_meta`.
   - After: added `UnsupportedSchemaError` and `StoreReadError` with opt-in `reject_future=True` / `raise_on_read_error=True`, enforced by strict mutators across `reminders.py`, `web_push.py`, and `brief_push.py` (preserving backward compatibility for `read_versioned_json`'s default read-only mode).
4. **`DEF-64` (P1) — Missing local reminder UX, `route_text` crash, undelivered reminder firing** (`assistant/commands.py`, `gui/widgets/notifications_modal.py`, `assistant/channels/base.py`):
   - Added deterministic `handle_reminder_command()` wired into `execute_single_command()` (create/list/cancel without LLM calls).
   - Added compact Reminders section with Cancel action to `gui/widgets/notifications_modal.py`.
   - Guarded `route_text()` against `reminders.add() -> None`.
   - Extracted `_deliver_due_reminders()` which fires reminders ONLY when `deliver_reply()` returns truthy, keeping failed deliveries pending for retry, and suppressing duplicate spam via bounded `_delivered_unpersisted` if `fire()` persistence fails after delivery.
5. **`DEF-65` (P1) — `brief_push` broken `NtfyChannel` contract, bare `urlopen`, concurrency race** (`assistant/control/notifier.py`, `assistant/brief_push.py`):
   - Added `NtfyChannel.target()`, `_send_http()` (via `web_api.open_checked()` with `block_downgrade=True`, `reject_cross_origin_credentials=True`, bounded read, sanitized errors), and `_publish()`.
   - Serialized `brief_push.maybe_push()` with `_push_lock` so concurrent ticks cannot double-send.
   - `_save_state()` verifies strict read first and returns `bool` (`state_persisted: False` if persistence failed).
6. **`DEF-66` (P1) — Webhook claim retention on processing failure** (`assistant/channels/whatsapp.py`, `assistant/api/app.py`):
   - Processing exceptions release the SQLite idempotency claim via `on_error` (WhatsApp) / `try/except` (SMS) so provider retries succeed.
   - Outbound `whatsapp.send() -> False` does NOT release the claim or re-run `route_text()`, avoiding duplicate real-world side effects; recorded via `inbound_stats()["outbound_failed"]`.
   - Queue overflow releases claim and returns `{"ok": False, "dropped": 1}`.
7. **`DEF-67` (P2) — `web_push` silent write failures & `Notifier` false-positive delivery stat** (`assistant/web_push.py`, `assistant/control/notifier.py`):
   - `subscribe()` raises on write error or future schema; `unsubscribe()` returns `False` on write failure or future schema.
   - `Notifier._deliver_loop()` counts explicit `False` return as `delivery_stats["failed"]`.

## 3. Remaining Limitations & Owner-Dependent Verification
- **Volatile WhatsApp queue:** Because `whatsapp._inbound_queue` is in-memory, a hard process crash/kill *after* HTTP `200` ack and *before* worker execution can still lose that queued message. Moving to a durable SQLite inbound job table is recommended as a follow-up architectural enhancement if strict crash-proof webhook ingestion is required for production hosting.
- **Live local reminder toast/sound delivery:** Local reminders (`chat_id="local"`) are listed and cancellable in CLI/voice commands and `NotificationsModal`; wiring a live desktop toast channel for due `"local"` reminders remains part of live desktop verification (`WP-3H.3`).
- **Owner-only live checks (`3F.3-07` / `WP-3H.2`):** Real Twilio SMS/Voice, Meta WhatsApp Cloud API, live `ntfy`, Web Push in a real browser with TLS, and visual walkthrough of `NotificationsModal` reminders section.
- **No matrix row promotions:** Matrix counts remain unchanged pending real owner-authorized live verification.
