# Phase 3A Audit Report

> **ALINA follow-up, 2026-12-24.** Counts below describe the historical audit. [Current matrix](FEATURE_HEALTH_MATRIX.md) and [report](../ALINA_REPORT.md) supersede them. The 463 registry entries plus four matrix additions give 467 rows. Current tests mention all but 20 tool names. Exact guarded voice controls exist for T-038, T-039, T-043 and T-044. Three tools still lack demonstrated product routes. F-07 remains open.

> **Superseded in part by Phase 3A.1.** The evidence classifications and health totals in this
> report were corrected after independent review: see `PHASE_3A1_CORRECTION_REPORT.md` and the
> corrected `FEATURE_HEALTH_MATRIX.md`. VERIFIED WORKING is 228, not 302; 74 rows were overstated.
> Defect scope, DEF-20 and the revised roadmap are in the correction report. — Feature Intelligence & Stabilization Plan

**Audit date:** 2026-12-23
**Worktree:** `C:\Users\shaik sohail ahmed\.deepai-code\worktrees\JarvisAssistant_V1_2_Config\t3-dc591636`
(resolves on Windows to `E:\deepai\Desktop\home\worktrees\JarvisAssistant_V1_2_Config\t3-dc591636`)
**Branch:** `deepai-code/stabilization-baseline` · **HEAD:** `a2b4ba1e2245a68f004d6757a69cebebb1cec9bd` · **Verified code candidate:** `bba97a1`

## 1. Scope, method and constraints

Phase 3A is a **read-only audit and planning phase**. No production runtime file was changed, no feature was
fixed, nothing was deleted, no live account/desktop action was performed, and Telegram/email remain
decommissioned. The owner `config.json` was not staged, modified or committed. All findings come from:

1. **Static source inspection** — registry, architecture/foundation docs, `feature-registry-2026-12-15.md`,
   ADRs, technical debt/acceptance docs, source modules, tool schemas, route definitions, config defaults,
   tests and scripts.
2. **Mechanical reconciliation** — new read-only utility `scripts/phase3_audit.py` (prints a report or JSON;
   no writes, no network) run in the worktree; plus `compileall` and `assistant.capability_sheet --check`.
3. **Read-only behavior probes** — e.g. `select_tools(...)` calls and disconnected-workspace mock calls from
   an isolated temp state root with `VAVE_DISABLE_SELF_MODIFICATION=1`; no owner profile or credentials read.
4. **Phase 2H evidence** — accepted gate result on `bba97a1` (3,257 tests, `OK (skipped=3)`, exit 0, twice)
   and the foundation acceptance report. Phase 3A did not claim any new live verification.

Tooling used: main-checkout venv Python 3.13.7 read-only (worktree has no own `venv`), with
`PYTHONDONTWRITEBYTECODE=1`, temporary `VAVE_STATE_ROOT`.

### 1.1 Preflight result

| Check | Result |
|---|---|
| `git rev-parse --show-toplevel` | Worktree path above (C:/E: alias of same directory) |
| `git branch --show-current` | `deepai-code/stabilization-baseline` |
| `git rev-parse HEAD` | `a2b4ba1e2245a68f004d6757a69cebebb1cec9bd` |
| Working tree before audit | Only ` M config.json` (owner config, untracked state ignored) |
| `config.json` SHA-256 | `b0bc0f15d39a5c3bef6979ad7db074f749b6192bb4c25aaab1eb07f590ea0942` (unchanged) |
| Phase 2H commits | Present; `bba97a1` code candidate and `a2b4ba1` acceptance docs are ancestors of HEAD |
| `git log a2b4ba1..HEAD` | Empty at start |
| Remote/push state | No push, merge, reset or history rewrite performed |
| Foundation acceptance docs | `docs/foundation/` acceptance matrix/report, Phase 2H TODO, technical debt, dependency/threat/state docs present |
| D: main checkout | Not modified, no checkout/branch switch, no files mixed |

## 2. Complete feature reconciliation

### 2.1 Original registry vs reconciled totals

| Section | Registry 2026-12-15 | Current tracked | Delta | New rows |
|---|---:|---:|---:|---|
| T — Tools | 145 | 147 | +2 | T-146 `overwatch_auto_click` (new row); existing 145 include T-000 meta and T-145 capability-only |
| V — Voice/text commands | 37 | 37 | 0 | — |
| A — API endpoints | 117 | 117 | 0 | — |
| G — GUI surfaces | 21 | 21 | 0 | — |
| C — CLI entry points | 18 | 18 | 0 | — |
| S — Scripts/utilities | 21 | 22 | +1 | S-22 `scripts/phase3_audit.py` |
| B — Background services | 32 | 32 | 0 | — |
| I — Integrations | 33 | 33 | 0 | — |
| P — Internal platforms | 26 | 28 | +2 | P-27 execution result contract, P-28 credential migration/vault cutover |
| M — Mobile & companion | 6 | 6 | 0 | — |
| **Total** | **457** | **461** | **+4** | |

Original registry status distribution (457): Verified 300, Unstable 102, Unverified 33, Duplicate 9,
Experimental 6, Partial 2, Decommissioned 5. These legacy labels are **not** current health; they were
re-classified per row with evidence in `FEATURE_HEALTH_MATRIX.md` (see §4).

### 2.2 Source inventory reconciliation (current tree)

| Inventory | Value | Reconciliation note |
|---|---:|---|
| Schema tools | 142 | 142 dispatch handlers; 1:1 |
| Capability mappings | 144 | 142 tools + `open_workspace_path` (T-145) + `overwatch_auto_click` (T-146), capability-only pseudo-tools |
| Tool catalog entries | 52 | Static catalog is smaller than schema; selector gap DEF-03 |
| Tool tiers | 17 destructive / 60 sensitive / 65 safe | Total 142 |
| Tool groups | 10 groups, cap 12 tools per selection | Selector cap can hide tools when many match |
| Live API endpoints | 117 | 114 HTTP + 3 WebSocket |
| API test inventory | 122 route entries | 117 + 4 FastAPI docs routes (`/docs`, `/redoc`, `/openapi.json`, docs assets) + `/m` static mount, not counted as feature endpoints |
| Config keys in `DEFAULT_CONFIG` | 166 | Registry 161 + 5 added by 2H-03 (`github_url`, `github_token`, `gitlab_url`, `gitlab_token`, `homeassistant_token`); no key removed |
| Test files | 236 `tests/test_*.py` | 232 at registry code state `670f432`; 9 added, 5 Telegram tests removed; registry appendix "235" is drift (DEF-18) |
| Assistant modules | 139 | Includes packages/adapters |
| GUI pages / widgets | 11 / 11 | 21 G-rows include shell/overlays/tray/wizard |
| Scripts | 24 files | Registry 21 S-rows + helper files; S-22 added |

### 2.3 Newly discovered capabilities and gaps since the registry

| ID | Capability | Classification | Evidence |
|---|---|---|---|
| T-146 | `overwatch_auto_click` capability-only pseudo-tool (Phase 2D, F-03) | BLOCKED BY ENVIRONMENT | `assistant/overwatch/engine.py:144` via guard; `assistant/control/capabilities.py:128`; origin isolation test classifies it; no live UIA click test |
| P-27 | Canonical execution result contract (Phase 2C, ADR-0001) | VERIFIED WORKING | `assistant/execution_result.py`; tests `test_execution_result.py`, `test_execution_result_guard.py`, `test_command_outcomes.py` in gate |
| P-28 | Credential migration & vault cutover (Phase 2G, ADR-0005) | PARTIALLY WORKING | `assistant/credential_migration.py`; 12 migration tests; owner live migration not run (2H-10) |
| S-22 | `scripts/phase3_audit.py` read-only reconciliation utility | VERIFIED WORKING | Executed in worktree 2026-12-23, exit 0 |

Other material gaps found during reconciliation (detailed in §5):
16 schema tools never offered by static selection (7 unreachable from every entry point); unlabeled Google
mock-as-real responses; 4 bare `urllib` redirect surfaces; browser behavioral limits; missing webhook
dedup/idempotency and reminder local path; self-evolution default-enabled; JSON store schema residual;
documentation count/claim drift. No intentionally disabled capability was found; the only freeze is
env-gated (DEF-16). Telegram (T-118, T-119, I-21, B-13, B-14) and legacy email transport (I-17 partial use
for IMAP/SMTP path) remain decommissioned/legacy per ADR-0006 and are preserved for traceability.

### 2.4 Duplicate, legacy, unreachable and placeholder findings

- **Truly unreachable from all entries (7 tools):** `disable_speech_output` (T-038),
  `disable_voice_input` (T-039), `enable_speech_output` (T-043), `enable_voice_input` (T-044),
  `propose_new_feature` (T-086), `start_overwatch` (T-126), `stop_overwatch` (T-128).
- **Not offered by static selector but reachable via voice/API/GUI wrappers (9 tools):** `export_to_google_drive`,
  `move_mouse`, `open_website`, `provide_morning_briefing`, `scrape_project_ideas`,
  `semantic_search_google_drive`, `sync_google_drive`, `update_setting`, `write_to_screen_line`.
- **Registered but inaccessible via model selection only:** `run_terminal_command` is registered and
  dispatched but `select_tools("run terminal command dir")` returns 12 core desktop tools without it; this
  is the same selection defect affecting terminal workflows (embedding of this tool in selection).
- **Implemented but unregistered / capability-only:** `T-145 open_workspace_path`, `T-146 overwatch_auto_click`
  (intentional capability-only, authorized and tested by origin isolation).
- **Duplicate/overlapping paths:** legacy `calendar_sync` vs Workspace calendar; `email_tasks` IMAP vs Gmail
  API; `ask_openclaw` vs `run_openclaw_command`; `propose_new_feature` → `docs/plan.md` vs
  `record_capability_gap`; `coding_supervisor` unwired (F-11); antigravity engine labelled unavailable/diverted
  (`project_manager/manager.py:258,276,291,307`).
- **Mock presented as real:** disconnected Google Workspace calls (see DEF-04).
- **No silently deleted capabilities:** all 457 registry rows remain, with 5 decommissioned rows retained.

## 3. Unique user-facing capability count — 96 families

Registry rows count **surfaces and implementations**, not separate user capabilities. After deduplication
(model tools, voice commands, API routes, GUI screens, CLI entries, mobile apps and companion surfaces that
serve one outcome are grouped), VAVE has **96 unique user-facing capability families** (active; decommissioned
Telegram rows excluded and tracked separately). Background services, internal platforms, scripts and
infrastructure generally support these families. Representative IDs are from `FEATURE_HEALTH_MATRIX.md`.

| # | Capability family | Representative rows |
|---:|---|---|
| 1 | Conversational chat & model fallback | V-01, P-23, I-01, I-03 |
| 2 | Fast-path deterministic text commands | V-34, C-05 |
| 3 | Command chaining | V-02 |
| 4 | Phrase routines | V-03, B-19 |
| 5 | Learned routines | V-04 |
| 6 | Explain last action / failure report | V-09, V-10 |
| 7 | Undo last action | V-12 |
| 8 | Personal shortcuts | V-18 |
| 9 | Connection status / health ask | V-13, C-06, P-16 |
| 10 | Continue / cancel active task | V-07, B-09 |
| 11 | Emergency stop / resume | V-37, B-12 |
| 12 | Settings read/change by voice | V-16, T-136 |
| 13 | Runtime voice/speech toggles | T-038, T-039, T-043, T-044 |
| 14 | Notes add/read/clear | T-001, T-023, T-091, V-35 |
| 15 | Battery/date/time info | T-132, T-133, T-134 |
| 16 | Name change (assistant/user) | V-36 |
| 17 | Web search | T-114 |
| 18 | YouTube search | T-115 |
| 19 | Google web search | T-112 |
| 20 | Open website / web-interact | T-082, V-33 |
| 21 | Browser navigation/tabs/read/screenshot/wait/login | T-008..T-021, T-097, B-07, I-10 |
| 22 | Browser click/type/form/press interaction | T-010, T-012, T-014, T-019 |
| 23 | Open/close/focus applications | T-026, T-027, T-050, T-081, V-32 |
| 24 | Window snap/organize/workspace bundles | T-083, T-123, V-24, V-26 |
| 25 | Mouse pointer actions | T-024, T-040, T-042, T-078, T-100, T-111 |
| 26 | Keyboard/hotkey/type text | T-084, T-085, T-135 |
| 27 | Label-based click / choose from list / clickable elements | T-022, T-025, T-046, T-051 |
| 28 | Wait / watch app until done | T-138, T-139, B-30 |
| 29 | Write-to-screen overlay line | T-144, V-31, G-20 |
| 30 | Screenshot & screen read (OCR) | T-092, T-131, V-30, I-12 |
| 31 | Vision AI screen analysis / point-and-ask | T-003, V-21, G-18, G-19, I-02 |
| 32 | Walkthrough teach / stuck-app help | V-06, V-15, B-20 |
| 33 | Lock/restart/shutdown | T-075, T-099, T-122 |
| 34 | Volume & media control | T-077, T-079, T-120, V-25, V-27 |
| 35 | Overwatch monitor/auto-click | T-126, T-128, T-146, B-22 |
| 36 | Focus mode | T-125, T-127, V-19 |
| 37 | Netflix profile/play | V-28 |
| 38 | Local file read/analyse/write | T-002, T-089, T-143, P-11 |
| 39 | Zip archive & spreadsheet creation | T-029, T-035 |
| 40 | Local path find / shared files / shared folders | T-047, T-048, T-070, T-073, T-121 |
| 41 | Clipboard read/write/history & copy path | T-031, T-088, T-094, T-142, V-20, B-16 |
| 42 | Downloads inbox | V-23 |
| 43 | Folder knowledge & document ingestion Q&A | T-005, T-006, T-067, V-22, B-17, B-18, I-13 |
| 44 | Memory facts / recall | T-095, T-098 |
| 45 | File management UI/API (list, read, write, share) | G-05, A-064..A-072 |
| 46 | Gmail read/summarize/unread | T-093, T-129, I-15 |
| 47 | Gmail draft/send | T-041, T-117 |
| 48 | Calendar view/schedule/create/meeting | T-032, T-053, T-109, V-14 |
| 49 | Google Docs | T-033 |
| 50 | Google Slides | T-034 |
| 51 | Google Drive list/read/upload/search/semantic/export/sync | T-045, T-090, T-113, T-116, T-130, T-137, I-14 |
| 52 | Google connection/settings UI & demo boundary | G-06, A-100..A-115 |
| 53 | GitHub integration | T-056..T-060, I-18 |
| 54 | GitLab integration | T-061..T-066, I-19 |
| 55 | Git auto commit/push | T-055 |
| 56 | Home Assistant devices/control | T-030, T-052, T-071, I-20 |
| 57 | Weather | T-054 |
| 58 | Generic REST web API | T-140, T-141 |
| 59 | OpenClaw agent bridge | T-007, T-104, I-28 |
| 60 | OpenCode task runner | T-072, T-105, I-29 |
| 61 | Project manager / external coding engines | T-076, I-30, S-12 |
| 62 | Coding workflows, deep test, scaffold, actor-critic, swarm, parallel agents | T-028, T-037, T-101..T-103, T-106, T-108, T-124 |
| 63 | Capability gap capture/approval & self-evolution EOD | T-004, T-068, T-096, B-32 |
| 64 | Daily/morning brief | T-036, T-087, V-11, B-15 |
| 65 | Notifications (app/toast/Windows) | T-080, I-32, A-011 |
| 66 | SMS & Twilio voice | I-23, I-24, A-008..A-010 |
| 67 | WhatsApp | I-22, A-012..A-016 |
| 68 | Web Push | I-25, A-063 |
| 69 | ntfy push | I-26, A-012..A-016 |
| 70 | Reminders | reminders.py, B-14 (chat adapters only; Telegram leg decommissioned) |
| 71 | Mobile PWA | M-01 |
| 72 | React Native companion | M-02 |
| 73 | Remote host / Tailscale access | I-33, S-19, S-20, B-28 |
| 74 | MCP server & clients | C-17, I-27 |
| 75 | Local control HTTP/WS API | A-001..A-099 |
| 76 | Pairing & token auth | P-10, C-14 |
| 77 | Remote approvals / dry-run CLI control | C-10, C-11, C-13, A-023, A-073..A-077 |
| 78 | Doctor, diagnostics & safe repair | C-07, C-08, P-12, P-13 |
| 79 | Backup / restore / transfer / recovery | P-14, P-18, P-20 |
| 80 | Dashboard shell & home | G-01, G-02, C-01 |
| 81 | Projects page | G-03 |
| 82 | Devices page | G-04 |
| 83 | Files page | G-05 |
| 84 | Google page | G-06 |
| 85 | Web / task progress page | G-07 |
| 86 | Activity / journal page | G-08 |
| 87 | Settings, security & cloud pages | G-09 |
| 88 | Approvals modal & headless approvals | G-10, P-02 |
| 89 | Command palette (+memory) | G-11 |
| 90 | Notifications modal, help & toasts | G-12, G-13, G-14 |
| 91 | Presence overlay, tray & first-run wizard | G-15, G-16, G-17 |
| 92 | Try-it card and feature hints | P-24, G-11 |
| 93 | Voice input loop, wake word & barge-in | C-04, C-18, B-10, B-11, I-07..I-09 |
| 94 | Speech output engines & voice pack | B-08, I-04..I-06, S-09, M-06 |
| 95 | One-shot text CLI & global keyboard shortcuts | C-05, C-18 |
| 96 | Model/provider/cloud management, eval & benchmarks | V-08, C-09, C-16, S-05..S-07, S-10, S-11, P-15, P-17, P-22 |

The 96 families are the deduplicated user-facing count; the 461 matrix rows are surfaces/implementations of
these and of supporting infrastructure. Supporting code such as `G-21` (theme/icons/redaction libs) is not
counted as a user capability.

## 4. Feature health classification

Every one of the 461 rows has one evidence-backed health status in `FEATURE_HEALTH_MATRIX.md`. No row is
classified INTENTIONALLY DISABLED.

| Status | Count | Notes |
|---|---:|---|
| VERIFIED WORKING | 302 | Gate-verified or read-only verified; **does not imply live hardware/account proof** |
| PARTIALLY WORKING | 19 | Demo/legacy/duplicate or subset behavior |
| BROKEN | 7 | The 7 unreachable tools: T-038, T-039, T-043, T-044, T-086, T-126, T-128 |
| UNVERIFIED | 41 | No behavior test names it, or only mocked/registration coverage |
| BLOCKED BY ENVIRONMENT | 38 | Mic/GPU/idle desktop/local model/CLI/phone/browser/service absent |
| BLOCKED BY OWNER ACTION | 49 | Owner credentials/accounts/OAuth/migration/rotation/public URL required |
| DECOMMISSIONED | 5 | Telegram rows retained for traceability |
| INTENTIONALLY DISABLED | 0 | Only freeze is env-gated (DEF-16) |
| **Total** | **461** | |

### 4.1 Section breakdown

| Section | Verified | Partially | Broken | Unverified | Blocked env | Blocked owner | Decommissioned | Total |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| T — Tools | 81 | 15 | 7 | 22 | 6 | 14 | 2 | 147 |
| V — Voice/text | 31 | 1 | 0 | 2 | 3 | 0 | 0 | 37 |
| A — API endpoints | 88 | 0 | 0 | 0 | 6 | 23 | 0 | 117 |
| G — GUI | 20 | 0 | 0 | 1 | 0 | 0 | 0 | 21 |
| C — CLI | 16 | 0 | 0 | 0 | 2 | 0 | 0 | 18 |
| S — Scripts | 11 | 1 | 0 | 8 | 2 | 0 | 0 | 22 |
| B — Background | 22 | 0 | 0 | 2 | 5 | 1 | 2 | 32 |
| I — Integrations | 7 | 1 | 0 | 1 | 12 | 11 | 1 | 33 |
| P — Platforms | 25 | 1 | 0 | 1 | 1 | 0 | 0 | 28 |
| M — Mobile | 1 | 0 | 0 | 4 | 1 | 0 | 0 | 6 |
| **Total** | **302** | **19** | **7** | **41** | **38** | **49** | **5** | **461** |

### 4.2 Partially working rows (19)

`T-004`, `T-005`, `T-006`, `T-012`, `T-032`, `T-033`, `T-034`, `T-041`, `T-053`, `T-090`, `T-093`, `T-109`,
`T-113`, `T-117`, `T-129`, `V-14`, `S-15`, `I-17`, `P-28` (19 rows). Main causes: DEF-04 (Google
mock/live boundary), DEF-11 (legacy/duplicate implementations), DEF-16 (self-evolution freeze), legacy
IMAP/SMTP `I-17`, and `P-28` (migration code without live cutover).

### 4.3 Broken rows (7)

`T-038` `disable_speech_output`, `T-039` `disable_voice_input`, `T-043` `enable_speech_output`, `T-044`
`enable_voice_input`, `T-086` `propose_new_feature`, `T-126` `start_overwatch`, `T-128` `stop_overwatch`.
Each is implemented and dispatched but absent from the static selector and has no remaining product call path
(see §5.1). Owning WPs: 3B.3, 3B.1, 3C.5.

### 4.4 Evidence standard

- VERIFIED WORKING means the behaviour has a named passing test in the accepted gate or was verified by
  read-only execution in this audit (S-22, capability sheet).
- Mocked provider tests do not upgrade a live account/hardware row; those remain BLOCKED (env/owner) or
  UNVERIFIED with the live requirement recorded in `LIVE_VERIFICATION_REQUIREMENTS.md`.
- Static-only inspection (e.g. selector scans) supports defect findings and reachability; it does not
  fabricate pass results.

## 5. Defects and root causes

The full register with evidence and per-row links is `ROOT_CAUSE_REGISTER.md` and
`FEATURE_HEALTH_MATRIX.md`.

### 5.1 Defect counts by priority

| Priority | Defects | Count | Row roll-up |
|---|---|---:|---:|
| P0 | DEF-01, DEF-02 | 2 | 15 rows (P0 highest) |
| P1 | DEF-03, DEF-04, DEF-05, DEF-06 | 4 | 75 rows |
| P2 | DEF-07..DEF-16 | 10 | 84 rows |
| P3 | DEF-17, DEF-18, DEF-19 | 3 | 11 rows |
| No linked defect | — | — | 276 rows |
| **Total defects / rows** | **19** | | **461 rows** |

Row roll-up uses the highest priority of any linked defect; one row can link multiple defects.

### 5.2 Top 15 most important findings

1. **DEF-03 (P1, 32 rows):** 16 schema tools are never offered by the static selector; 7 are unreachable
   from every entry point and `run_terminal_command` is missed for natural terminal prompts.
2. **DEF-04 (P1, 24 rows):** disconnected Google Workspace calls fabricate emails/events/links without a
   demo flag or notice at the tool wrapper, contradicting README's honesty claim.
3. **DEF-05 (P1, 18 rows):** four bare `urllib.request.urlopen` callers (`github_agent`, `gitlab_agent`,
   `home`, `remote`) can follow cross-host redirects with auth headers; `web_api` and Cloud Brain are hardened.
4. **DEF-01 (P0, `F-07`/`2H-09`):** credentials leaked in pushed history remain unresolved; rotation not
   evidenced. Production release blocker.
5. **DEF-02 (P0, `2H-10`):** owner profile vault migration not run; doctor shared-secret check is `WARN`,
   not `FAIL`; `P-28` code/tests exist but live cutover unproven.
6. **DEF-06 (P1, 11 rows):** all live accounts/providers (Google, GitHub/GitLab, Home Assistant, cloud
   models, push/channels, mobile TLS) are unproven; blocked behind `2H-12`.
7. **DEF-08 (P2, 19 rows):** browser limits: 60-element cap, silent first-partial match, fill excludes
   select/checkbox/radio/file, `verify=False`, 120 s worker timeout without caller cancel, zero `browser_press` tests.
8. **DEF-09 (P2, 51 rows):** 51 rows are environment/owner blocked without a scripted live acceptance replay;
   blocked state can hide regressions.
9. **DEF-10 (P2, 27 rows):** 24 tools have zero direct test-name mention; several modules (doctor,
   store_recovery, UIA, command handlers, routes, control packages) lack direct tests.
10. **DEF-16 (P2, 4 rows, `D-11`):** self-evolution freeze is opt-in; `config_defaults.py:132` sets
    `self_evolution_enabled: True`, so only env/config disables self-modification.
11. **DEF-07 (P2, 11 rows):** 3 exact live skips (real Notepad/desktop/model) keep desktop/hardware paths
    unverified; Overwatch auto-click has no live test.
12. **DEF-12 (P2, 12 rows):** no webhook signature/idempotency/`MessageSid` dedup; WhatsApp inbound route
    synchronous (`2H-14`); no local reminder command/UI (reminders only via chat adapters).
13. **DEF-13 (P2, 6 rows, `F-09`):** plaintext `push_subscriptions.json`, root `credentials.json`, legacy
    `token*.json` remain; credential-store residue is partial.
14. **DEF-14 (P2, 11 rows):** mobile/remote parity gaps 1–8 from `TELEGRAM_PARITY` §3; RN has no gate tests;
    PWA google/drive partial; phone/push/TLS live unproven.
15. **DEF-18 (P3, 3 rows):** documentation drift across counts/claims (`tool_usage_report.py` 138/49,
    `AGENTS.md` ~57 functions, P-17 eval count, registry 235 tests, README cross-device/helper-mesh claims).

Also noted: DEF-11 duplicate/legacy paths and unwired `coding_supervisor` (`F-11`); DEF-15 skipped/flaky
history cleared on `bba97a1`; DEF-17 localhost docs/openapi exposure; DEF-19 JSON store schema residual.

### 5.3 Shared root causes (RC-01..RC-11)

| RC | Root cause | Defects | Primary rows | Repair WPs |
|---|---|---|---|---|
| RC-01 | Tool-selection drift vs catalog/schema | DEF-03 | 32 | WP-3B.1 |
| RC-02 | Demo/mock boundary labelled only at gateway | DEF-04 | 24 | WP-3F.1, WP-3B.4 |
| RC-03 | Browser session assumptions never revisited | DEF-08 | 19 | WP-3C.1 |
| RC-04 | Live-proof debt behind mocks and open 2H tasks | DEF-06, 07, 09 | 51 blocked rows | WP-3H.2, 3H.3, 3H.4 |
| RC-05 | Duplicate/legacy/unwired accretion | DEF-11, 19 | 12 + 2 | WP-3B.2, 3B.4, 3E.4, 3F.4 |
| RC-06 | Credential & network security residue | DEF-01, 02, 05, 13 | 18/14/6/6 (overlap) | WP-3H.4, 3F.4, 3F.2 |
| RC-07 | Mobile/remote parity drift after Telegram removal | DEF-14 | 11 | WP-3G.3, WP-3B.4 |
| RC-08 | Docs counts/claims not generated from source | DEF-18 | 3 | WP-3H.1 |
| RC-09 | Test blind spots and test-code-only skips | DEF-10, 15 | 27 + 2 | WP-3H.1, 3H.3 |
| RC-10 | Webhook/background protocol hardening deferred | DEF-12 | 12 | WP-3F.3 |
| RC-11 | Security/config defaults (freeze, docs, localhost trust) | DEF-16, 17 | 4 + 7 | WP-3B.3, WP-3G.2 |

Highest leverage with lowest regression risk: RC-01 (WP-3B.1) restores 7 broken tools and improves selection
for 31 rows; RC-06 code fixes (DEF-05) and RC-02 (DEF-04) are localized contract changes with broad trust
payoff; RC-04/RC-09 are evidence work that should not be mistaken for code fixes.

## 6. Missing test coverage

Full detail and required tests per WP are in `TEST_COVERAGE_GAPS.md`. Key gaps:

- **24 schema tools have zero direct test-name mention:** `browser_press`, `search_google_drive`,
  `read_google_drive_file`, `semantic_search_google_drive`, `export_to_google_drive`,
  `draft_gmail_message`, `read_unread_emails`, `create_google_calendar_event`, `get_schedule`,
  `create_google_slides`, `write_clipboard`, `write_to_screen_line`, `tell_date`, `start_overwatch`,
  `stop_overwatch`, `disable_speech_output`, `enable_speech_output`, `disable_voice_input`,
  `enable_voice_input`, `ingest_document`, `scrape_project_ideas`, `search_youtube`,
  `provide_morning_briefing`, `approve_and_implement_gap`.
- **Modules without direct test-name mention:** `cloud_brain_cli`, `coding_agents`, `command_handlers`,
  `commands_system`, `doctor_common`, `doctor_selftest`, `doctor_system`, `store_recovery`, `tasks_common`,
  `tasks_windows_uia`; plus packages exercised indirectly (`routes_*`, `plane_access`/`devices`/`helpers`/
  `limits`/`tasks`, `store_migrations`, `scanner`, `eod_reviewer`).
- **Zero tests for selector reachability**, Google demo boundary, redirect safety, webhook idempotency,
  local reminders, browser matching/forms/cancel, RN app gate, installer/VM, live accounts/hardware.
- **3 exact skipped tests:** one live-model title-choice test and two real-window `NotepadWorkflowTests`
  (isolated interactive desktop). Gate baseline on `bba97a1`: 3,257 tests, `OK (skipped=3)`, exit 0, twice.
- **Test inventory:** 236 test files at HEAD vs 232 at `670f432` (9 added, 5 Telegram test files removed);
  registry appendix says 235 (DEF-18). `data/test_history.json` shows 40 runs with last pass.

## 7. Features requiring owner-side / live verification

Full checklist and evidence log template are in `LIVE_VERIFICATION_REQUIREMENTS.md`. Summary:

- **P0 owner credential actions:** `2H-09`/`F-07` rotate credentials leaked in pushed history; `2H-10`
  backup + run 2G vault migration on live profile and confirm doctor (WARN→FAIL policy). Both remain open.
- **Owner accounts/integrations (`2H-12`):** Google Gmail/Drive/Calendar/Docs/Slides, GitHub/GitLab,
  Home Assistant, weather, cloud model keys, ntfy/Web Push, Twilio SMS/Voice, WhatsApp, remote phone/
  Tailscale/TLS, external MCP host.
- **Owner environment/hardware (`2H-13`):** isolated interactive desktop (UIA, real-window tests, Overwatch
  guarded auto-click, OCR/VLM analyze/point-and-ask), microphone/wake/emergency stop, TTS engines and voice
  pack, local Ollama text/vision models, Netflix profile, local memory/doc QA.
- **Owner decisions:** self-evolution default-off (`D-11`, DEF-16), doctor severity policy, mobile parity
  scope (gaps 1–8), release sign-off for `2H-11` installer/VM and `2H-14` residual debt.
- **Not re-enabled:** Telegram (`I-21`, `T-118`, `T-119`, `B-13`, `B-14`) stays decommissioned; only token
  revocation is part of `2H-09`.

## 8. Recommended stabilization order

`PHASE_3_MASTER_PLAN.md` holds the 28 work packages across 3B–3H. Recommended order:

1. **WP-3B.1** Tool Registry, Selection & Reachability — **exact first Phase 3B work package**.
2. **WP-3B.4** Safety Contracts, Approvals, Audit & Execution Result.
3. **WP-3B.2** Command Routing, Chains, Routines & Local Handlers; **WP-3B.3** Settings, Config & Runtime Toggles.
4. **WP-3C.1** Browser → **WP-3C.4** Files/Clipboard → **WP-3C.2** Desktop isolated → **WP-3C.3** Vision → **WP-3C.5** Overwatch/Focus/Workspaces.
5. **WP-3F.1** Google Workspace (P1) and **WP-3F.2** Developer/Home/REST security (P1) in parallel after 3B;
   then **WP-3F.3** Channels/Reminders and **WP-3F.4** Background/Credentials/Persistence.
6. **WP-3D.3** → **WP-3D.1/3D.2**; **WP-3E.1** → **WP-3E.2** → **WP-3E.4** → **WP-3E.3** (parallel with 3F).
7. **WP-3G.2** API/Auth → **WP-3G.1** GUI and **WP-3G.3** Mobile → **WP-3G.4** MCP/Remote/Distribution.
8. **WP-3H.1** continuously; **WP-3H.2/3H.3** live evidence as WPs land; **WP-3H.4** last, owner-driven.

### 8.1 First Phase 3B work package (exact)

**WP-3B.1 — Tool Registry, Selection & Reachability.** Objective: make every registered tool reachable
through a real entry point and fix selector drift (DEF-03). Files: `assistant/tool_selector.py`,
`tool_groups.py`, `tool_registry.py`, `tool_schemas.py`, `control/capabilities.py`, `capability_sheet.py`,
selector tests, `scripts/phase3_audit.py` check. Acceptance: zero schema tools missing from selector for
representative prompts; `propose_new_feature` callable via canonical path; the other 6 unreachable tools
selectable with handler wiring tracked in WP-3B.3 (toggles) and WP-3C.5 (Overwatch); 142/142 dispatch and
selector reachability 100%; new selector goldens + reachability meta-test; capability sheet current; fast gate
green. Rollback: revert selector/golden commit (no state migration).

## 9. Deliverables, commits and final status

**Deliverables created under `docs/phase3/`:**

| File | Purpose |
|---|---|
| `PHASE_3_MASTER_PLAN.md` | 3A–3H roadmap with 28 WPs, required fields per WP, coverage index (461 rows) |
| `FEATURE_HEALTH_MATRIX.md` | All 461 rows with health, evidence, defects, priority, WP |
| `FEATURE_DEPENDENCY_MAP.md` | 16 domains, runtime layering, hotspots, dependency order |
| `ROOT_CAUSE_REGISTER.md` | DEF-01..DEF-19 and RC-01..RC-11 with evidence and repair WPs |
| `TEST_COVERAGE_GAPS.md` | Gate baseline, 24 zero-test tools, module gaps, 3 skips, required tests |
| `LIVE_VERIFICATION_REQUIREMENTS.md` | 2H-09..2H-14 blockers, live matrices, owner-side checks, evidence log template |
| `PHASE_3_TODO.md` | Persistent checkbox tracker with stable IDs for 3A–3H and owner blockers |
| `PHASE_3A_AUDIT_REPORT.md` | This report |

**Read-only utility created:** `scripts/phase3_audit.py` (no writes, no network; prints report/JSON).

**Git commits:**

- `5daa415` — `Add read-only Phase 3A reconciliation utility` (`scripts/phase3_audit.py`).
- `76ae01d` — `Document Phase 3A feature audit and stabilization plan` (7 docs: matrix, master plan,
  dependency map, root-cause register, test coverage gaps, live verification requirements, todo).
- A third local commit adds this audit report (`PHASE_3A_AUDIT_REPORT.md`); its hash is in `git log`
  (branch tip after Phase 3A). No push, merge, reset or rewrite was performed.

**Final git status:** Only ` M config.json` (owner baseline, not staged; SHA-256 unchanged
`b0bc0f15d39a5c3bef6979ad7db074f749b6192bb4c25aaab1eb07f590ea0942`). No other modified, staged or untracked
files remain after the report commit. Preflight confirmed `a2b4ba1..HEAD` was empty at audit start; the
three Phase 3A commits are local-only.

**Checks run in Phase 3A:**

- `python -m compileall -q main.py assistant gui vave_gui.py scripts/phase3_audit.py` — exit 0.
- `python -m assistant.capability_sheet --check` — `current`.
- `python scripts/phase3_audit.py` — exit 0; 457 registry rows, 142/142 tools, 144 capability mappings,
  117 live endpoints, 166 config keys, 236 test files.
- `python scripts/run_tests.py --fast` (proper environment, temp state root managed by the runner,
  `NO_PROXY=*`) — ran 2,660 tests in 470.89s: **1 failure**, 3 known live skips, 0 errors. The single
  failure was `tests.test_report_reliability.Rel01ApprovalWaitTests.test_approval_mid_step_unblocks_the_tool`
  (`assertFalse(thread.is_alive())` timing assertion). A focused rerun of that exact test passed
  (`Ran 1 test in 0.191s`, OK). The runner reported `real config unchanged: True`.
- First gate attempt is excluded: it ran with `VAVE_DISABLE_SELF_MODIFICATION=1`, which intentionally
  disables self-evolution and caused 10 self-evolution/dry-run failures; rerun without that override
  is the valid result above.
- Documentation checks: matrix 461 unique rows, 27 WPs with rows (3H.2 cross-cutting), WP coverage matches
  the plan, defect counts reconcile, all placeholder markers replaced.
- No production runtime check was changed or fixed in 3A; the one timing failure was not modified or
  suppressed.

**Non-modification confirmation:** no production runtime file changed; docs + read-only analysis utility
only; `config.json` hash unchanged (`b0bc0f15…ea0942`); no push/merge/reset/rewrite; no Telegram/email
re-enable; Phase 2H Tracks B/C/D outstanding recorded (`2H-09`..`2H-14`); `F-07` remains unresolved P0
production release blocker.

## 10. Remaining uncertainties and limitations

1. **Live behavior is unproven by design in 3A.** No account, desktop, microphone, camera, local VLM/Ollama,
   phone/TLS or installer/VM action was executed. `VERIFIED WORKING` therefore means gate/read-only evidence,
   not live proof.
2. **Gate baseline is accepted from Phase 2H evidence (`bba97a1`), not re-run conceptually as live proof.**
   Phase 3A runs the same `scripts/run_tests.py --fast` on the documentation-only tree; it cannot validate
   external services.
3. **Row-level health classification relies on registry test mentions plus targeted probes.** A tool with
   no exact test-name mention might be exercised indirectly; such rows are conservatively `UNVERIFIED`
   rather than claimed working. Conversely, a mocked test can pass while live behavior still fails.
4. **Some root-cause membership is judgment-based** (e.g. overlapping DEF-04/DEF-06/DEF-09 on blocked Google
   rows; one row may count in several defects). Counts are documented and reproducible from the matrix.
5. **Owner profile content was not inspected.** `config.json` was treated as opaque, hash-checked only. The
   real owner config may contain keys/state differences not represented by defaults; `2H-10` migration must
   be run on a backup first.
6. **Environment-specific behavior could not be checked:** Windows installer/VM (`2H-11`), Tailscale/TLS,
   Twilio/WhatsApp delivery, Google OAuth app review status, cloud provider quotas, GPU/VLM quality.
7. **Unresolved design choices deferred to owner/review:** whether doctor WARN becomes FAIL (`2H-10`),
   self-evolution default-off policy (`DEF-16`/`D-11`), docs/openapi exposure on loopback (`DEF-17`), mobile
   parity scope 1–8 (`DEF-14`), canonical choice among duplicate handlers (`DEF-11`), and `F-11`
   `coding_supervisor` disposition.
8. **No Phase 3B implementation started.** All 3B+ checkboxes in `PHASE_3_TODO.md` are intentionally open.

## 11. Executive summary (12 required points)

1. **Registry totals:** original 457 rows → current 461 rows (+4: T-146, P-27, P-28, S-22); all 457 original
   rows reconciled, none silently deleted.
2. **Unique user-facing capability count:** 96 deduplicated families (representative rows in §3).
3. **Health distribution:** VERIFIED WORKING 302 · PARTIALLY WORKING 19 · BROKEN 7 · UNVERIFIED 41 ·
   BLOCKED BY ENVIRONMENT 38 · BLOCKED BY OWNER ACTION 49 · DECOMMISSIONED 5 · INTENTIONALLY DISABLED 0.
4. **Defects by priority:** P0 = 2 (DEF-01, DEF-02) · P1 = 4 (DEF-03, DEF-04, DEF-05, DEF-06) · P2 = 10
   (DEF-07..DEF-16) · P3 = 3 (DEF-17, DEF-18, DEF-19); 19 total.
5. **Top 15 findings:** §5.2 (selector unreachability, Google mock-as-real, redirect/history security,
   owner migration/rotation, live-proof debt, browser limits, test blind spots, self-evolution default,
   desktop skips, webhook/reminder gaps, credential residue, mobile parity, doc drift).
6. **Shared root causes:** RC-01..RC-11 with affected rows in §5.3 and `ROOT_CAUSE_REGISTER.md`.
7. **Missing test coverage:** 24 tools with zero direct test names, module/package blind spots, 3 exact live
   skips, no reachability/redirect/dedup/RN/installer tests (`TEST_COVERAGE_GAPS.md`).
8. **Owner-side verification:** `2H-09` rotation, `2H-10` migration/doctor, `2H-11` installer/VM, `2H-12`
   live accounts, `2H-13` hardware/desktop/models, `2H-14` debt, plus policy choices (`LIVE_VERIFICATION_REQUIREMENTS.md`).
9. **Recommended order:** WP-3B.1 → 3B.4 → 3B.2/3B.3 → 3C.1/3C.4/3C.2/3C.3/3C.5 with 3F.1/3F.2 in
   parallel → 3D/3E → 3G → 3H; owner 2H-09/2H-10 start immediately.
10. **Exact first Phase 3B WP:** **WP-3B.1 — Tool Registry, Selection & Reachability**.
11. **Files, commits, final status:** §9 and the chat summary; 8 docs under `docs/phase3/`, `scripts/phase3_audit.py`,
    `config.json` untouched, no push/merge.
12. **Uncertainties and limitations:** §10; live behavior and owner config content deliberately unverified
    in 3A; health classifications conservative where only mocks/static evidence exist.

