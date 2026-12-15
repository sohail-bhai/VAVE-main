# ADR-0006: Decommission Telegram — the mobile app and PWA are the remote channels

Status: **Accepted (owner decision), implemented in Phase 2C.1**
(commits `06f7e73`, `90b9244`, `e99a7dc`, `7c19980` + docs).

## Context

VAVE grew a full Telegram remote surface: a long-poll bot
(`assistant/telegram_sync.py`, `telegram_worker.py`, `telegram_files.py`,
`telegram_media.py`) with per-chat roles (owner/family/guest), a single
command queue, inline-button approvals, file exchange both ways, remote
screen view/tap/scroll, photo analysis, voice-note transcription,
reminders, digest/policy/quiet phone controls, and project/self-evolution
commands from chat.

Meanwhile the native app (`mobile/app/`) and the served PWA
(`mobile/pwa/`) became the owner's intended remote channels, sharing the
same control plane, approvals store, file handoff, push (WebPush/ntfy)
and device pairing. Maintaining two full remote surfaces doubles the
attack surface and the test burden for one user.

## Decision

Remove Telegram entirely. The mobile app and PWA are the remote
interaction channels; SMS/WhatsApp/voice chat channels
(`assistant/channels/`) remain as opt-in lean channels.

## What was removed (`90b9244`)

- Modules: `assistant/telegram_sync.py`, `telegram_worker.py`,
  `telegram_files.py`, `telegram_media.py` (deleted).
- Tools: `send_telegram_update`, `send_telegram_screenshot`
  (registry, schemas, capabilities, tiers, routing groups, guard
  `REACHES_OUTWARD`). Tools 144→142, capabilities 145→143.
- Notifier `TelegramChannel`; confirm-broker Telegram forwarding
  (inline buttons); speech reply forwarding to Telegram; brief-push
  Telegram leg; `approvals.notify_pending()` and `main --notify`.
- Config defaults: `telegram_bot_token`, `telegram_chat_id`,
  `telegram_peers`, `notify_telegram`, safety origin `telegram`.
  Config keys 154→150 (top-level). Operational services 32→30.
- Doctor Telegram check + stale-lock repair; GUI Telegram origin;
  voice "pair telegram" handler; API overview `telegram` fields.
- Tests: 5 telegram-only files deleted; telegram-only classes extracted
  from shared suites (full list in `e99a7dc` commit message).

## What was preserved, and where it lives now

Shared infrastructure was kept; only its Telegram embodiment went away:

| Capability | Survives as |
|---|---|
| Notification policy + delivery | `notify_policy.decide()` unchanged; Notifier channels WebPush + ntfy. Setting renamed `notify_telegram_policy` → `notify_phone_policy`, legacy key still read as fallback (`notify_policy.current_policy`) |
| Approvals | Confirm broker async path; unanswered questions persist to `data/pending_approvals.json` and are answered in app/PWA approvals screens or CLI |
| Remote execution | Control plane/API unchanged; chat-channel owner commands run on the channels queue |
| Role gate + chat command classification | Moved verbatim into `assistant/channels/base.py` (`_ROLE_DEFAULTS`, `_command_action`, `_role_allows`, `_question_answer`) — `06f7e73` |
| Single command queue + reminder firing | `channels/base.py` workers (`start_workers`/`stop_workers`), started by API `main()` and the desktop controller where the bridge used to start |
| Device authentication/pairing | Unchanged (device tokens, `/api/pair*`, app `connect` flow) |
| File handoff | `/api/files/*` (browse/search/download/upload), shared-folder tools server-side |
| Emergency stop | GUI/hotkey, chat `/kill` (channels), API `/api/emergency-stop`, PWA button |
| Credential vault | Unchanged. `CONFIG_SECRETS` retains the `telegram_bot_token` mapping so legacy profiles still migrate/flag correctly; nothing resolves it |
| Other channels | WhatsApp, SMS, Twilio voice untouched |

## Migration for existing profiles

- Old `config.json` files containing `telegram_*` keys still load: the
  loader tolerates unknown keys, and `update_setting` (edit points)
  rejects them so they cannot be re-written through the app.
- Legacy key names stay in the scrub/redact lists (`config.SECRET_KEYS`,
  `diagnostics._DROPPED_KEYS`, `settings_transfer._SECRET_EXACT_KEYS`)
  on purpose: a leftover plaintext token in an old profile is still
  scrubbed from shared-config writes, flagged by doctor, and refused in
  transfer bundles. This is protective infrastructure, not a feature.
- `notify_telegram_policy` values in old profiles keep working via the
  fallback read; `notify_telegram` (master switch) was TelegramChannel-
  only and has no consumer — leaving it in a profile is harmless.
- **Security:** decommissioning removes the code, not the leak. The
  format-real bot token committed in `afdae0f2` and present in pushed
  history (F-07) must still be rotated/revoked by the owner. No history
  was rewritten and no credential was touched by this phase.

## Consequences and known gaps

Feature parity between the deleted Telegram surface and the app/PWA is
recorded in `docs/foundation/TELEGRAM_PARITY.md`. Unavailable-after-
removal items (remote tap/scroll, photo→analysis flow, voice-note
transcription, family/guest chat roles, in-app reminder management,
gap-approval from chat) are **recorded gaps for later owner review** —
this phase intentionally implements none of them.

## Rollback

Revert `90b9244`→`06f7e73` (and the docs commits) on the stabilization
branch; the deleted modules are recoverable verbatim from `e8a02ef`.
No data migration was performed (config defaults only shrank; user
profiles were not rewritten), so rollback needs no data recovery.
Nothing was pushed.
