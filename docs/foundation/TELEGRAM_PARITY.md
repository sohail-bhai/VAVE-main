# Telegram removal — dependency inventory & mobile parity matrix (Phase 2C.1)

Owner decision (ADR-0006): Telegram is decommissioned; the native app and
the PWA are the remote channels. This document records (a) what depended
on Telegram and where it went, and (b) feature parity between the deleted
Telegram surface and the surviving clients. **Gaps are recorded, not
implemented** — they are inputs to later owner review. "Supported" below
means code-present in the surviving tree (Phase 1 registry evidence);
live-device proof remains D-13 debt for every row.

## 1. Dependency inventory (audit result)

Audit method: case-insensitive `telegram` sweep over `assistant/`, `gui/`,
`main.py`, `scripts/`, `tests/`, `mobile/`, `showcase/`, packaging files —
84 files, 764 hits before removal. Classification:

**Telegram-specific (deleted):** `assistant/telegram_sync.py`,
`telegram_worker.py`, `telegram_files.py`, `telegram_media.py`; tools
`send_telegram_update`/`send_telegram_screenshot` (registry, schemas,
capabilities, tiers, routing groups); config keys `telegram_bot_token`,
`telegram_chat_id`, `telegram_peers`, `notify_telegram`, safety origin
`telegram`; doctor Telegram check + lock repair; GUI origin entry;
voice pair-telegram handler; 5 test files (`test_telegram_*`) and 7
telegram-only test classes/methods in shared suites.

**Shared infrastructure with a Telegram branch (branch removed,
infrastructure kept):**

| Touchpoint | Kept mechanism |
|---|---|
| `control/notifier.py` TelegramChannel | WebPush + ntfy channels; `notify_policy` gate (key renamed, legacy fallback) |
| `confirm.py` `_send_to_telegram` | Async broker; stored approvals answered via app/PWA/CLI |
| `channels/base.py` telegram_sync helpers + plain-chat fallback | Gate/classifier/queue/reminder-firer moved into `channels/base.py` (`06f7e73`); unprefixed chat ids now drop |
| `brief_push.py` Telegram leg | ntfy leg |
| `speech.py` origin forwarding | Remote origins (`mobile`, `sms`, `whatsapp`) still suppress desktop audio; replies go to their channel |
| `approvals.py` `notify_pending`, `main --notify` | `--approvals` listing; approvals screens |
| `api/app.py`/`controller.py` bridge start-stop | `channels.start_workers/stop_workers` at the same points |
| `api/routes_system.py` overview `telegram` fields | removed (clients updated: PWA row, RN types) |
| `reliability/diagnostics.py` | Remote-channels check now reports paired devices |
| scrub lists (`config.SECRET_KEYS`, diagnostics dropped keys, settings_transfer, secrets `CONFIG_SECRETS`) | **Retained deliberately** — legacy plaintext still flagged/scrubbed/refused export |

**Incidental (kept):** `tasks_apps.py` "telegram" → web.telegram.org
website shortcut (generic dictionary entry, not an integration);
`.gitignore` runtime-pid lines removed.

## 2. Parity matrix

Telegram function = surface at `e8a02ef` (deleted worker verbs/files).
PWA = `mobile/pwa/`; RN = `mobile/app/`.

| # | Telegram function | PWA | RN app | Verdict |
|---|---|---|---|---|
| 1 | Free-text owner commands (role-gated queue → `execute_command`) | chat/execute flows | remote/chat screens | **Supported** |
| 2 | Inline-button approvals (`/yes` `/no` callbacks + confirm forwarding) | Approvals screen (list + answer) | `approvals.tsx` | **Supported** (different UX; no inline buttons) |
| 3 | `/approvals`, `/approve <id>` (re-run), `/deny <id>` | approvals endpoints/UI | `approvals.tsx` | **Supported** |
| 4 | `/kill` emergency stop from chat | Emergency-stop button | not located in this pass | **Partial** — verify RN surface |
| 5 | `/remind …` set + firing to the asking chat | Server reminders + channels `/remind`; firing preserved via channels worker | no reminder UI located | **Partial** — settable via API/channels; no app UI |
| 6 | `/remind list`, `/remind cancel <id>` | not located | not located | **Unavailable** — recorded gap |
| 7 | `/file <path>` from shared folders (50 MB) | Files browse/download | `files.tsx` tab | **Supported** |
| 8 | Send a document/photo to VAVE → `data/inbox/` (25 MB) | Files upload (`/api/files/upload`) | files tab exists; upload unverified | **Partial** |
| 9 | `/screen` screenshot to phone | Screenshot tab (`/api/system/screenshot`) | remote screen unverified | **Partial** |
| 10 | `/tap <x> <y>`, `/scroll`, `/readscreen` remote control | not located | not located | **Unavailable** — recorded gap (server remote-input primitives exist; no client flow) |
| 11 | Photo message → vision analysis with caption | upload exists; analyze flow not located | not located | **Unavailable** — recorded gap |
| 12 | Voice note → transcribe → execute | not located | not located | **Unavailable** — recorded gap |
| 13 | `/digest` pull of held-back notifications | Daily brief + digest server-side | brief screens (`away`) | **Partial** |
| 14 | `/policy`, `/quiet` from the phone | settings keys (`notify_phone_policy`, `notify_quiet_hours`) via config/desktop | same server keys | **Partial** — settable, no phone command/UI located |
| 15 | Roles owner/family/guest + `/allow` `/remove` `/peers` `/whoami` (telegram_peers) | Paired devices are owner-equivalent tokens; no family/guest tier | same | **Unavailable** — by-design difference; recorded gap |
| 16 | Per-chat memory recall + `/forget` in remote chat | chat context server-side (channels); app chat history separate | same | **Partial** |
| 17 | `/project`, `/status`, `/gaps`, `/approve_gap`, `/reject_gap` from chat | desktop tools exist; gap approvals via GUI/CLI | security/away screens partial | **Partial** — recorded gap for mobile gap-approval flow |
| 18 | 6-digit pairing handshake (`/pair <code>`) | Device pairing (`--pair`, connect flow) | `connect.tsx` | **Supported** (different flow) |
| 19 | Daily brief push to phone | ntfy leg kept; brief in app | brief screens | **Supported** |
| 20 | Approval/failure/security pushes | WebPush (same quiet policy) | via PWA/ntfy | **Supported** |
| 21 | `/status`-style system text (battery/model/gaps) | System overview (incl. battery/disk/model kv) | overview via API | **Supported** (richer in apps) |

## 3. Recorded gaps for later owner review (not implemented here)

1. Remote screen control (`/tap`/`/scroll`) — no client flow.
2. Photo → vision analysis from the phone.
3. Voice-note transcription → command.
4. Family/guest (non-owner) remote roles.
5. In-app reminder management (list/cancel) and reminder UI of any kind.
6. Gap approval (`approve_gap`) from mobile.
7. RN emergency-stop surface — verify presence; PWA has it.
8. Digest/policy/quiet phone controls as first-class UI.

## 4. Counts after removal (reconciled mechanically)

Tools 144→**142** (`AVAILABLE_FUNCTIONS`), capabilities 145→**143**
(`TOOL_CAPABILITIES`), config keys 154→**150** top-level (leaf 193→183;
safety `telegram` origin block removed), endpoints **117** (unchanged —
only overview payload fields removed), operational background services
32→**30** (B-13/B-14 telegram threads gone; channels workers are part of
the channels service row, registered with lifecycle as
`channel_commands`/`channel_reminders`).
