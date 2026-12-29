# ALINA — WP-3F.3A Reminder Lifecycle Completion Report

- **Date:** 2026-12-29
- **Branch:** `feature/alina-wp3f3a-reminder-completion` (branched from `feature/alina-wp3f3-reliability-review` @ `5a8b6b530040c46c3615fcecb0cd69801ada0c79`)
- **Owner `config.json` SHA-256:** `B0BC0F15D39A5C3BEF6979AD7DB074F749B6192BB4C25AAAB1EB07F590EA0942` (verified unchanged)
- **Constraints Honoured:** Exclusive focus on reminder lifecycle; zero WhatsApp queue changes, zero WP-3F.4+ work, zero live notifications/mic/audio/providers, local text LLM `<=3B`, cloud disabled, self-evolution disabled by default, `F-07` open, no merge/tag/ZIP.

## 1. Defects Reproduced & Fixed (`DEF-68` .. `DEF-71`)
Failing-first reproduction (`tests/test_wp3f3a_reminder_lifecycle.py`): **`11 run, 7 FAIL, 1 ERROR`** before fixes -> **`16/16 OK`** after fixes + added lifecycle tests.

| ID | Original Defect | Root Cause | Fix & Evidence |
|---|---|---|---|
| **DEF-68** (P1) | Local reminders (`chat_id="local"`) never delivered (`0` delivered, stayed pending forever). | `deliver_reply()` rejected all unprefixed IDs, and no `"local"` channel existed. | Added [assistant/channels/local.py](../../assistant/channels/local.py) (`LocalChannel`, registered in `channels/__init__.py`) delivering via `system_tasks.notify_user`, redacted in-app inbox (`gui/store.py::add_notification`), and optional TTS obeying `speech_enabled`. Zero LLM/cloud/external messaging/mic calls. Explicit `"local"` routed in `deliver_reply()` while plain numeric IDs (e.g., `"1000"`) remain dropped. Desktop lifecycle (`AssistantController` `start_workers()`/`stop_workers()`) verified. |
| **DEF-69** (P1) | Overdue undelivered reminder silently disappeared when adding at `MAX_REMINDERS=200`. | `reminders.add()` filtered `fire_at > now_epoch`, discarding overdue undelivered items. | Prunes **only** already-`fired` entries (`not e.get("fired")`); returns `None` if all `MAX_REMINDERS` slots hold undelivered items. |
| **DEF-70** (P1) | Delivery succeeded + `fire()` write failed -> reminder suppressed permanently without retrying persistence; concurrent workers lacked an in-flight guard. | `_delivered_unpersisted` was a write-only suppression set with no retry or concurrency lock. | Replaced with bounded `_pending_persist` dict retried independently of delivery at the start of every `_deliver_due_reminders()` round (`MAX_PERSIST_RETRIES=20` -> `"uncertain"`), added `_in_flight` guard preventing concurrent double-delivery, and exposed `reminder_delivery_stats()`. |
| **DEF-71** (P1) | Future `schema_version=2` file with renamed payload field (`"items"` instead of `"reminders"`) overwritten as `v1`. | `store_recovery.read_versioned_json()` checked `"schema_version" in raw and key in raw`, falling through when `key` was renamed. | Validates `schema_version` independently of `key in raw`; rejects bool/invalid/negative/future versions and missing payload keys when `reject_future=True`. Legacy flat lists remain supported. |

## 2. End-to-End Verification Coverage
Tested via real production entry points without mocking `deliver_reply()` for local delivery:
- Voice/text command (`execute_single_command`) -> persisted `reminders.json` -> due after clock advance -> `LocalChannel` -> `notify_user` + `gui.store` + `speech.speak` (enabled vs disabled).
- Zero external integrations enabled (`whatsapp`, `sms`, `ntfy`, `web_push`, `cloud` all off), zero LLM calls, zero microphone calls.
- Failed desktop toast without active GUI listener keeps reminder pending for retry; active GUI listener delivers to inbox.
- Laptop sleep across 2 days delivers daily recurring reminder once and rolls `fire_at` past wake time.
- Capacity `MAX_REMINDERS=200`: preserves overdue undelivered items; prunes already-fired items first.
- Persistence failure after delivery retries `fire()` ONLY once storage recovers (`1` delivery call total, `persist_recovered >= 1`); retry exhaustion marks `"uncertain"` without spamming.
- Concurrent `_deliver_due_reminders()` calls deliver same occurrence once.
- Future `v2` schema with renamed `"items"` key preserved byte-for-field on failed `add()`/`cancel()`; legacy flat list still loads.
- `AssistantController` startup/shutdown invokes `start_workers()` / `stop_workers()`; `NotificationsModal` lists `"local"` reminders and cancels via `chat_id="local"`.

## 3. Final Concurrency Corrections (`DEF-72` .. `DEF-76`)
Failing-first deterministic barrier suite (`tests/test_wp3f3a_concurrency.py`): **`5/5 FAIL`** before fixes -> **`5/5 OK`** after fixes (`110/110` focused suites OK).

| ID | Finding | Fix |
|---|---|---|
| **DEF-72** (P1) | Stale `due()` snapshot re-delivered and double-advanced an already-completed daily reminder. | Added `reminders.get_due_occurrence(entry, now=now)` revalidating `(id, chat_id, fire_at, not fired, fire_at <= now)` immediately before dispatch after claiming `_in_flight`. |
| **DEF-73** (P1) | Cancellation between `due()` and dispatch still delivered the cancelled reminder. | Same authoritative `get_due_occurrence()` check prevents dispatch once cancelled. Already-dispatched notifications cannot be recalled. |
| **DEF-74** (P1) | Concurrent persistence recovery (`_retry_pending_persist` + `fire()`) advanced a daily reminder twice. | Made `reminders.fire()` occurrence-idempotent (exact `fire_at` match within `1e-6`) and claimed `_in_flight` inside `_retry_pending_persist()`; no storage locks held during external notification/speech. |
| **DEF-75** (P2) | Failed desktop toast without a GUI listener duplicated unread GUI inbox entries on every retry. | Added `dedup_key` in-place upsert in `gui/store.py::add_notification()` and `LocalChannel.send_deduped()` via `deliver_reply(..., dedup_key=...)`, keeping `unread_notifications_count` accurate (`1`) and delivery result `False`. |
| **DEF-76** (P1) | Non-integral numeric `schema_version` (`1.5`) was truncated to `1` and overwritten. | Strict `isinstance(raw_ver, int) and not isinstance(raw_ver, bool) and raw_ver >= 0` check in `store_recovery.read_versioned_json()`. |

## 4. Remaining Limitations & Owner-Only Verification (`WP-3H.3`)
- **Exactly-once across hard process crash:** Because completion persistence lives in `reminders.json`, a hard kill *between* an external toast/channel send and the subsequent `fire()` write cannot guarantee strict exactly-once delivery across a restart (in-process retry + `"uncertain"` state handle transient failures cleanly).
- **Physical desktop/audio confirmation (`WP-3H.3`):** Real Windows toast appearance, real TTS audio output, and visual walkthrough of `NotificationsModal` remain deferred to owner-supervised hardware testing.
- **No matrix row promotions:** Matrix counts unchanged pending live verification.
