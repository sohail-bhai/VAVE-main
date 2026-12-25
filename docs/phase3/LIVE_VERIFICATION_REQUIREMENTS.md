# Live Verification Requirements — Phase 3A

**Audit date:** 2026-12-23 · **Branch:** `deepai-code/stabilization-baseline` · **HEAD:** `a2b4ba1` · **Code candidate:** `bba97a1`

Phase 3A is read-only and did **not** perform live verification, did not contact accounts, did not touch
the owner's desktop and did not read secret values. This file lists what must be verified by the owner or
an authorized live session in Phase 3H (and per-WP checks), so "blocked" is not mistaken for "working".

Rules for all live checks: use test credentials/accounts where possible, store keys only in vault/env,
never paste tokens into docs/logs/commits, prefer read-only calls, stop on unexpected side effects, and do
not re-enable Telegram (ADR-0006).

## 1. Outstanding Phase 2H owner/release blockers (unchanged)

These remain open and are tracked in WP-3H.4. None is closed by this audit.

| ID | Item | Current state (evidence) | Owner action required | Pass evidence |
|---|---|---|---|---|
| `2H-09` / `F-07` | Rotate credentials exposed in pushed git history | Unresolved P0 release blocker; Telegram token, email and cloud keys were committed and pushed in history. No rotation proof in repo. | Rotate Telegram bot token (remains decommissioned), email credentials, cloud provider keys; confirm old values revoked. | Owner-written confirmation date + sanitized `--doctor` result showing rotated values in vault/config; F-07 closed only then. |
| `2H-10` | Owner live profile credential migration to vault | `P-28` migration code/tests exist; live migration not run. `doctor_selftest.check_shared_config_secrets()` returns `WARN`, not `FAIL`. | Back up profile, run 2G migration on owner profile, confirm doctor output, agree whether WARN becomes FAIL. | Backup path recorded, migration exit 0, doctor shows no plaintext shared-secret residue, owner approval. |
| `2H-11` | Installer and clean-VM verification | `M-05` Windows installer exists; no clean-VM install proof in audit. | Build installer, install on clean Windows VM, run smoke/doctor. | VM install log + smoke pass, uninstall/rollback clean. |
| `2H-12` | Live accounts verification | Google, GitHub/GitLab, Home Assistant, cloud providers, push/channels, remote phone are mock/blocked in gate. | Authorize + supply test accounts/keys; run WP-3H.2 checklist. | Sanitized results per §3 below. |
| `2H-13` | Live hardware/desktop/model verification | 3 skipped tests (isolated desktop); mic/wake/TTS/OCR/VLM/Ollama/Overwatch/voice pack unproven live. | Provide isolated interactive desktop session, local models, audio device; run WP-3H.3 checklist. | Isolated desktop gate + device evidence, skips closed or re-tracked. |
| `2H-14` | Remaining technical debt | Webhook robustness, WhatsApp synchronous route, background/retry items. | Address via WP-3F.3/3F.4; track residual debt. | Debt register updated with owner acceptance. |

`F-09`, `F-11`, `F-12` remain tracked without silent closure: F-09 partial credential residue (`DEF-13`,
`DEF-19`), F-11 unwired `coding_supervisor` (`DEF-11`), F-12 recorded in Phase 2H pending register.

## 2. Local, no-account verification (owner-run or isolated machine)

| Check | Command / action | Expected evidence |
|---|---|---|
| Full fast gate | `python scripts/run_tests.py --fast` | exit 0, test count, skip list (3 known live skips) recorded in `data/test_history.json` |
| Slow gate before release | `python scripts/run_tests.py --slow` (per script help) | exit 0 or documented failures |
| Doctor | `python main.py --doctor` / `python main.py --doctor --json` | no unexpected FAIL; 2H-10 status visible; secrets never printed |
| Capability sheet | `python -m assistant.capability_sheet --check` | `current` |
| Read-only audit | `python scripts/phase3_audit.py` | 457 registry rows + 4 new, 142/142 dispatch, 117 live endpoints, 166 config keys |
| Text one-shot | `python main.py --text "what time is it" --no-speech` (isolated state root) | correct deterministic answer, no speech |
| Smoke test | `python main.py --smoke-test` | 11 stubbed checks pass |
| Desktop gate (isolated desktop only) | `python scripts/run_desktop_gate.py` | real-window Notepad tests pass or explicit skip reason; owner desktop untouched |
| Config integrity | SHA-256 of `config.json` before/after | `b0bc0f15d39a5c3bef6979ad7db074f749b6192bb4c25aaab1eb07f590ea0942` (owner baseline) |

## 3. Live external verification matrix (WP-3H.2, owner-authorized, read-only first)

| Area | Matrix rows | What to verify | Suggested safe check | Pass criterion |
|---|---|---|---|---|
| Google OAuth / Gmail | I-15, T-041, T-093, T-117, T-129, A-100..A-104 | Workspace connected state, read unread, draft (not send), summary honesty | Connect test account, read inbox, create draft in Drafts only | Live result `live=true`, no demo text, draft visible in account; disconnected state returns clear error not fake mail |
| Google Drive | I-14, T-045, T-090, T-113, T-116, T-130, T-137, A-105..A-108 | list/read/upload/search/semantic index/export/sync | Upload a small test file, read it, search, delete test file | Real file round-trip; demo fallback labelled when disconnected |
| Google Calendar/Docs/Slides | I-16, T-032, T-033, T-034, T-053, T-109, A-109..A-115 | read schedule, create test event/doc/slides, schedule meeting | Create/delete a test event (or read-only if owner prefers) | Live created IDs returned; `status=confirmed` only for live; demo flag otherwise |
| Cloud model + Ollama | I-01..I-03, I-31, P-15, P-17, P-22, B-06, B-27, V-08, C-09 | model list, tier routing, fallback, unload, eval | Local Ollama chat; one cloud completion with test key; run eval script | Response with provider/tier recorded; no key in logs; unavailable provider yields explicit fallback |
| GitHub | I-18, T-056..T-060 | list/read issues/files | Read-only public/private test repo | Real data returned; cross-host redirect refused |
| GitLab | I-19, T-061..T-066 | list/read issues/files | Read-only test project | Real data returned; no merge/propose live without explicit owner request |
| Home Assistant | I-20, T-030, T-052, T-071 | list devices, read state | Read-only against test instance | Real device state returned; no actuation without owner present |
| Weather | T-054 | current weather | Read-only call | Real response; network failure returns clear error |
| ntfy / Web Push | I-25, I-26, B-15, A-012..A-016 | deliver brief/notification, subscribe device | Send test notification to owner device/topic | Notification received; duplicate webhook/idempotency behavior verified |
| Twilio SMS / Voice and WhatsApp | I-22..I-24, A-008..A-010, A-012..A-016 | signature validation, inbound dedup, async ack, reply | Owner-authorized test number/message | One action per message; invalid signature rejected; no duplicate execution |
| Remote/phone via Tailscale | I-33, M-01, M-02, A-001..A-007 | PWA from second device, WS auth, TLS | Owner phone on LAN/Tailscale, read-only screen | Auth works, no data leak, reconnect works |
| MCP external host | I-27, C-17 | initialize/list/call from an external MCP client | Run stdio server against a test client | Tools list/call/errors protocol-correct |

Telegram rows (`I-21`, `T-118`, `T-119`, `B-13`, `B-14`) are **DECOMMISSIONED** and must not be re-enabled
or live-tested; only the rotated token revocation (`2H-09`) is required.

## 4. Live hardware/desktop/model verification matrix (WP-3H.3)

| Area | Matrix rows | What to verify | Constraints | Pass criterion |
|---|---|---|---|---|
| Isolated desktop gate | S-02, DEF-07 | `run_desktop_gate.py`, real-window Notepad workflows, live model title selection | Isolated interactive desktop; never owner active desktop | 3 skipped tests pass or recorded skip reason; no stray input |
| App/window/input | T-022, T-024..T-027, T-040, T-042, T-046, T-049..T-051, T-074..T-085, T-131, T-135, T-138..T-139 | open/close app, click/type/scroll/drag/focus/window/screenshot/wait | Mock-first; live on isolated desktop only | Actions hit intended target; destructive actions require confirmation |
| Overwatch/auto-click | T-125..T-128, T-145, T-146, V-17, V-19, V-24, V-28, B-22 | start/stop, guard on auto-click, focus mode, workspace, Netflix profile | Isolated desktop; owner present; stop control tested before start | Start/stop reachable; every click guarded by capability/approval; live click only after owner approval |
| OCR/VLM/point-and-ask | T-003, T-092, V-06, V-21, V-30, G-18, G-19, B-20, I-12 | OCR read of screenshot, local VLM analyze, region select, walkthrough | Local models per owner approval; sample non-sensitive screen | OCR text correct; VLM unavailable yields explicit result; no fabricated answer |
| Audio STT/wake | C-04, C-18, B-10, B-11, I-07..I-09 | mic permission, wake word, transcription, emergency stop | Owner microphone; quiet environment; stop phrase tested | Transcript accurate; missing mic explicit; emergency stop works |
| TTS/voice pack | B-08, I-04..I-06, S-09, M-06 | audible output on each engine, mute toggle, voice pack build | Owner speakers; offline fallback check | Audible correct speech; mute works; voice-pack install optional and documented |
| Local memory/doc QA | T-005, T-006, T-067, T-095, T-098, I-13, B-17, B-18 | ingest sample doc, retrieve, answer with local LLM | Temp/test library, not owner private docs | Retrieval and generation reported separately; answer grounded or explicit unavailable |
| Coding CLIs | I-28..I-30, T-104, T-105, T-069, T-072 | CLI present/absent behavior, read-only status commands | No live writes/merges/pushes by agent | Present shows status; absent shows explicit message; no code changes without owner |

## 5. Features requiring owner-side verification (summary)

- **Owner credential actions (P0):** `2H-09` rotation and `2H-10` migration/doctor confirmation — affect
  `P-04`, `P-28`, `I-03`, `I-14`..`I-26`.
- **Owner accounts/integrations:** all Google rows (`I-14`..`I-17`, T/API/V-14), GitHub/GitLab/Home Assistant
  (`T-056`..`T-066`, `T-030`, `T-052`, `T-071`), cloud model keys (`I-03`, `I-31`, `P-15`, `P-17`, `P-22`),
  push/channels (`I-22`..`I-26`, `A-008`..`A-016`), remote/mobile (`I-33`, `M-01`, `M-02`),
  MCP external host (`I-27`, `C-17`).
- **Owner environment/hardware:** isolated desktop + UI Automation (`I-11`, desktop rows, `S-02`), OCR/VLM
  (`I-02`, `I-12`, `T-003`, `T-092`), microphone/wake/TTS (`I-04`..`I-09`, `B-08`, `B-10`, `B-11`),
  local Ollama text/vision (`I-01`, `I-02`, `I-31`), voice pack (`S-09`, `M-06`), Netflix (`V-28`),
  installer/VM (`M-05`, `2H-11`).
- **Owner judgement:** self-evolution default-off decision (`DEF-16`, `D-11`), doctor WARN→FAIL policy
  (`2H-10`), mobile parity scope (gaps 1–8 in `DEF-14`).

## 6. Evidence log template (to fill during 3H)

| Date | WP | Check | Environment | Result (PASS/FAIL/BLOCKED) | Sanitized evidence | Owner |
|---|---|---|---|---|---|---|
| _pending_ | WP-3H.2 | _example: Gmail read_ | _isolated profile, test account_ | _pending_ | _no secrets; status/latency only_ | _owner_ |

No row in this file is marked verified until this log has an entry with dated, sanitized evidence.


## 6. Evidence-level rule from Phase 3A.1

No matrix row has E4 evidence. A mocked test, a FastAPI TestClient and a skipped live test are not
end-to-end proof. A row can be VERIFIED WORKING only at E2 or better, and the capability matrix
reports **0** end-to-end verified families. The live checks below are therefore still required
before any external capability may be described as working live.
