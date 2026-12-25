# Phase 3 Master Plan — Stabilization Roadmap

> **RC3 status (2026-12-26):** Phase 3B (`WP-3B.0A`, `WP-3B.0B`, `WP-3B.1`, `WP-3B.2`, `WP-3B.3`, `WP-3B.4`) is accepted and checkpointed on `feature/alina-core-stabilization-rc3`. See [PHASE_3B_ACCEPTANCE_REPORT.md](PHASE_3B_ACCEPTANCE_REPORT.md). `F-07` remains open. Next package: `WP-3C.1 — Browser & Web Access` (not started).

**Audit date:** 2026-12-23 · **Branch:** `deepai-code/stabilization-baseline` · **HEAD:** `a2b4ba1` · **Verified code candidate:** `bba97a1`

## 1. Scope and principles

Phase 3 stabilizes the capabilities already present in VAVE. It adds no product feature, removes no
capability and keeps Telegram/email decommissioning (ADR-0006) intact. Phase 2H Tracks B, C and D
(`2H-09`..`2H-14`) stay open; `F-07` remains an unresolved production release blocker.

Rules for every work package:

- Work starts from a clean feature branch/worktree; never touch `config.json` (`b0bc0f15…ea0942`).
- The repository gate `python scripts/run_tests.py --fast` must pass before each local commit.
- Behaviour is reported through the Phase 2C execution result contract (`P-27`): `handled` is not `effect`,
  and `REPORTED` is not `VERIFIED`.
- Any live test needs the owner's explicit authorization and must not disturb the active desktop.
- Each WP is committed in small logical commits; no push/merge/reset/rewrite.
- A WP closes only when its acceptance criteria and both automated and required live evidence are recorded
  in `PHASE_3_TODO.md` and the owning matrix rows are re-classified.

Proposed 3A–3H structure is retained. Evidence supports one structural change: **2H release blockers and
owner-gated security work are gathered in WP-3H.4** (and live verification is split into external 3H.2 and
hardware/desktop 3H.3), so no release gate is hidden inside a feature package. There are **28 work packages**
and every one of the 461 matrix rows maps to a WP (WP-3H.2 is cross-cutting and has no unique rows).

## 2. Work-package index and coverage

| WP | Title | Rows | Phase |
|---|---|---:|---|
| WP-3B.0A | Approval Lifecycle Verification and GUI State Consistency | 8 | 3B |
| WP-3B.0B | Credential-Bearing HTTP Redirect Hardening | 6 | 3B |
| WP-3B.1 | Tool Registry, Selection & Reachability | 2 | 3B |
| WP-3B.2 | Command Routing, Chains, Routines & Local Handlers | 17 | 3B |
| WP-3B.3 | Settings, Config & Runtime Toggles | 8 | 3B |
| WP-3B.4 | Safety Contracts, Approvals, Audit & Execution Result | 22 | 3B |
| WP-3C.1 | Browser & Web Access | 21 | 3C |
| WP-3C.2 | Desktop App, Window & Input Automation | 42 | 3C |
| WP-3C.3 | Screen Vision, OCR, Point-and-Ask & Walkthrough | 9 | 3C |
| WP-3C.4 | Local/Shared Files, Clipboard & Data Transforms | 28 | 3C |
| WP-3C.5 | Overwatch, Netflix/Focus & Workspaces | 11 | 3C |
| WP-3D.1 | Voice Input & Wake Word | 8 | 3D |
| WP-3D.2 | Speech Output & Voice Pack | 6 | 3D |
| WP-3D.3 | Conversation Core & Fast Path | 5 | 3D |
| WP-3E.1 | AI Model Providers, Routing, Cloud & Evaluation | 18 | 3E |
| WP-3E.2 | Memory, Documents & Folder Knowledge | 9 | 3E |
| WP-3E.3 | Coding Workflow, Swarm, Project Manager & Self-Evolution | 17 | 3E |
| WP-3E.4 | Task Control Plane & Orchestration | 19 | 3E |
| WP-3F.1 | Google Workspace Integrations | 36 | 3F |
| WP-3F.2 | Developer, Smart-Home & Generic REST Integrations | 29 | 3F |
| WP-3F.3 | Channels, Notifications, Briefs & Reminders | 25 | 3F |
| WP-3F.4 | Background Services, Credentials, Backup, Doctor & Persistence | 12 | 3F |
| WP-3G.1 | Desktop GUI | 22 | 3G |
| WP-3G.2 | Local API & Auth | 71 | 3G |
| WP-3G.3 | Mobile PWA & React Native Companion | 2 | 3G |
| WP-3G.4 | MCP, Remote Host, Distribution & Utilities | 9 | 3G |
| WP-3H.1 | Automated Test Coverage Closure | 10 | 3H |
| WP-3H.2 | Live External Verification | 0 (cross-cutting) | 3H |
| WP-3H.3 | Live Hardware, Desktop & Model Verification | 1 | 3H |
| WP-3H.4 | Release Gate, Installer, Credentials & Owner Migration | 2 | 3H |
| **Total** | | **461** | |

## 3. Work packages

Each package lists: objective; feature IDs covered; prerequisites; files likely affected; identified
defects; proposed engineering approach; regression risks; required automated tests; required manual/live
tests; acceptance criteria; rollback strategy; definition of done. Exact row details are in
`FEATURE_HEALTH_MATRIX.md`.

### Phase 3B — Core command routing and execution

#### WP-3B.0A — Approval Lifecycle Verification and GUI State Consistency (FIRST 3B PACKAGE)

- **Objective:** confirm in the running product the approval lifecycle already pinned by
  `tests/test_approvals.py::ConfirmationRacePhase2HTests`, and make the dashboard card reach the
  same terminal state as the broker. Closes the verification item R-23; **no broker race exists**
  (review finding R-04 rejected with evidence).
- **Feature IDs covered (8):** P-02, G-10, T-068, C-10, A-039, A-040, A-041, A-042.
- **Prerequisites:** none. Read `PHASE_3A1_CORRECTION_REPORT.md` §11.
- **Files likely affected:** GUI approvals modal and toast handler; `assistant/confirm.py` only if
  a terminal event must be emitted on timeout; new `tests/test_approval_gui_state.py`.
- **Identified defects:** none confirmed. R-23 (card lifetime after timeout) is unverified.
- **Proposed approach:** record the three existing race tests; observe the seven GUI cases
  (approve, decline, cancel, timeout, late answer, two pending, two concurrent answers) on an
  isolated desktop with a fake clock. Change code only if a card outlives its request: emit
  `EVENT_CONFIRM_RESOLVED` on timeout/cancel and close on it, with a deterministic test. No sleeps.
- **Required automated tests:** the existing 3 race tests plus any new event test; no timing sleeps.
- **Required manual/live tests:** the seven observations above, isolated desktop only.
- **Acceptance criteria:** all observations match; approval applied at most once; late answer
  cannot run an action; approval boundaries unchanged; gate green.
- **Rollback strategy:** revert the WP commit; event additions are additive.
- **Definition of done:** observations recorded, matrix rows re-checked, TODO updated, `--check`
  output attached.

#### WP-3B.0B — Credential-Bearing HTTP Redirect Hardening

- **Objective:** make all six credential-bearing HTTP callers use the existing checked redirect
  helper so a cross-host or scheme-changing redirect cannot carry a bearer token, Basic credential
  or PRIVATE-TOKEN. Closes the code part of DEF-05.
- **Feature IDs covered (6 integration surfaces):** I-18, I-19, I-20, I-22, I-23, I-33; tool rows
  T-055..T-066, T-030/T-052/T-071, A-008..A-016 as linked by DEF-05.
- **Prerequisites:** none. Independent of owner rotation (`2H-09`).
- **Files likely affected:** `assistant/github_agent.py`, `assistant/gitlab_agent.py`,
  `assistant/home.py`, `assistant/remote.py`, `assistant/channels/sms_twilio.py`,
  `assistant/channels/whatsapp.py`; reuse `assistant/web_api.py::_CheckedRedirectHandler` and
  `check_address`; new `tests/test_redirect_credentials.py`.
- **Identified defects:** DEF-05 (P1).
- **Proposed approach:** route each call through the shared opener instead of bare `urlopen`.
  Keep the helper's behaviour: check the redirect target, strip `authorization`, `private-token`
  and `x-api-key` on host or scheme change, refuse private/metadata targets unless explicitly
  allowed for an owner-configured local integration. Do not invent a second policy.
- **Required automated tests (synthetic credentials only):** 302/307 to another host strips the
  credential; same-host redirect keeps it; https -> http downgrade is refused or stripped; a
  configured local Home Assistant/Tailscale endpoint still works; metadata address is refused;
  each of the six callers has a focused test.
- **Required manual/live tests:** none; live provider calls stay in WP-3H.2.
- **Acceptance criteria:** no bare credential `urlopen` remains; all six callers tested with
  synthetic values; no legitimate owner-configured endpoint breaks silently; no credential appears
  in logs or fixtures; gate green.
- **Rollback strategy:** revert the WP commit; per-caller commits allowed if one provider needs a
  compatibility shim.
- **Definition of done:** tests committed, DEF-05 rows re-checked, TODO updated, `--check` output
  attached.

#### WP-3B.1 — Tool Registry, Selection & Reachability (after 3B.0A/0B)

- **Objective:** make every registered tool selectable and reachable through a real product entry point,
  make selector output predictable for prompts that currently drop tools, and close the selector part of
  DEF-03 so the 7 unreachable tools can be wired in this WP (`T-086`) or in their owning WPs (toggles in
  3B.3, Overwatch in 3C.5, and the reachable-through-wrapper tools in 3B.2/3C.2/3E.3/3F.1/3F.3).
- **Feature IDs covered (2):** T-000, T-086. Related unreachable rows owned by later WPs: T-038, T-039,
  T-043, T-044, T-136 (3B.3); T-045, T-116, T-130, T-137 (3F.1); T-126, T-128 (3C.5); T-082 (3B.2);
  T-078 (3C.2); T-087 (3F.3); T-110 (3E.3); T-144 (3C.2).
- **Prerequisites:** none beyond a green gate on `bba97a1`.
- **Files likely affected:** `assistant/tool_selector.py`, `assistant/tool_groups.py`,
  `assistant/tool_registry.py`, `assistant/tool_schemas.py`, `assistant/control/capabilities.py`,
  `assistant/capability_sheet.py`, selector tests and `scripts/phase3_audit.py` (read-only check).
- **Identified defects:** DEF-03 (P1), DEF-18 on T-000 (P3).
- **Proposed approach:** audit why the 16 tools are absent from the static selector (groups/catalog/keyword
  rules/allow-list); add the minimum catalog entries and routing keywords so `run terminal command …`
  reaches `run_terminal_command`, `start overwatch …` reaches `T-126`, speech/voice toggles reach
  `T-038/39/43/44`, and `open_website`, `move_mouse`, `update_setting`, `write_to_screen_line`,
  `provide_morning_briefing`, `scrape_project_ideas`, `sync/export/semantic Drive` are offered when
  relevant. Add a reachability assertion to the audit script and a selection golden table. Keep the tool
  count and schema stable; do not redesign selection.
- **Regression risks:** over-broad selector crowds the 12-tool cap; existing tests assert exact selected
  sets. Protect with explicit “must include / must not include” goldens rather than one fragile snapshot.
- **Required automated tests:** selector goldens for terminal/overwatch/toggle/Google prompts; reachability
  meta-test that every schema tool is selectable for a representative prompt or documented capability-only;
  capability-sheet `--check`; full fast gate.
- **Required manual/live tests:** CLI one-shot prompt `"run terminal command dir"` and `"start overwatch and
  click continue"` with live desktop only in 3H.3 (or isolated session).
- **Acceptance criteria:** zero schema tools missing from the selector for representative prompts;
  `propose_new_feature` (`T-086`) callable through its canonical path; the other 6 unreachable tools
  selectable and their handler wiring tracked in WP-3B.3 (4 toggles) and WP-3C.5 (Overwatch pair); audit
  reports 142/142 dispatch and selector reachability 100%; gate green.
- **Rollback strategy:** revert the selector/golden commit; no state/schema migration is involved.
- **Definition of done:** tests and goldens committed, matrix rows re-checked, `PHASE_3_TODO.md` checked,
  `scripts/phase3_audit.py` output attached to the WP record.

#### WP-3B.2 — Command Routing, Chains, Routines & Local Handlers

- **Objective:** keep fast-path local commands deterministic, resolve duplicate handlers to one canonical
  path, and document chain/routine routing without changing user-visible command names.
- **Feature IDs covered (17):** T-001, T-023, T-082, T-091, T-132, T-133, T-134, V-02, V-03, V-04, V-09,
  V-10, V-12, V-13, V-18, V-35, B-19.
- **Prerequisites:** WP-3B.1.
- **Files likely affected:** `assistant/commands_system.py`, `assistant/command_handlers.py`,
  `assistant/chains.py`, routines config handling, `assistant/notes.py`, `assistant/browser` open-url
  handler, tests for chains/routines/notes/battery/date/time.
- **Identified defects:** DEF-03 (T-082), DEF-11 (duplicate/legacy paths), DEF-10 (tool names without direct
  tests).
- **Proposed approach:** build a command-routing table test; add direct tests for note add/read/clear,
  date/time/battery, explain/failure-report, undo, status, shortcuts and chains; route `open_website` to
  its existing browser opener; deprecate (do not delete) legacy duplicate handlers with explicit precedence
  documented in `EXECUTION_PATHS`.
- **Regression risks:** fast-path regex order can shadow model routing; chain splitting on “and then” can
  over-split natural sentences.
- **Required automated tests:** table-driven routes for every V-02..V-35 local command; chain split/join
  and partial-failure tests; routine schedule/load tests; gate.
- **Required manual/live tests:** voice/text smoke on isolated profile for chains and routines (deferred to
  3H.3 for live audio).
- **Acceptance criteria:** each covered command has one canonical handler and a direct test; duplicate
  handler list documented; no regression in fast-path latency tests.
- **Rollback strategy:** revert commit; routines remain data-driven and backward compatible.
- **Definition of done:** route tests green, matrix rows updated, todo checked.

#### WP-3B.3 — Settings, Config & Runtime Toggles

- **Objective:** make runtime toggles reachable and safe, and put security-sensitive defaults on the safe
  side without touching the owner's `config.json`.
- **Feature IDs covered (8):** T-038, T-039, T-043, T-044, T-136, V-16, V-36, P-26.
- **Prerequisites:** WP-3B.1.
- **Files likely affected:** `assistant/system_tasks.py`, `assistant/config_defaults.py`,
  `assistant/settings_transfer.py`, `assistant/voice` toggle state, settings voice handler, tests.
- **Identified defects:** DEF-03 (4 toggles, T-136), DEF-16 (self-evolution default), DEF-10.
- **Proposed approach:** wire the four voice/speech toggles and `update_setting` to existing runtime state
  and persist only user-approved keys; add direct tests for each toggle. Decide and flag the self-evolution
  default-off change (`self_evolution_enabled: False`) as a config-default change that must be owner-reviewed;
  do not alter the owner config file. Keep `VAVE_DISABLE_SELF_MODIFICATION` behavior.
- **Regression risks:** toggling speech/mic changes global runtime state for other features; default flip
  could break tests that assume enabled. Must not migrate or rewrite owner config.
- **Required automated tests:** toggle on/off round-trips with mocked audio; config-default contract test;
  migration/settings-transfer tests; gate.
- **Required manual/live tests:** owner verifies mic/TTS toggles and setting changes on the live profile
  (3H.3/3H.4).
- **Acceptance criteria:** four toggles are selectable and tested; self-evolution default decision recorded
  and tested; owner config byte-identical.
- **Rollback strategy:** revert code commit; owner config never changed; default flip isolated in its own
  commit for easy revert.
- **Definition of done:** toggle tests green, default change reviewed, todo checked.

#### WP-3B.4 — Safety Contracts, Approvals, Audit & Execution Result

- **Objective:** extend the already-verified guard/approval/audit/result contracts to every handler that
  bypasses them, and confirm destructive actions cannot execute without the correct tier.
- **Feature IDs covered (22):** T-107, V-05, V-37, A-023, A-073, A-074, A-075, A-076, A-077, C-10, C-11,
  C-13, B-01, B-02, B-03, B-12, B-31, P-01, P-02, P-03, P-05, P-27.
- **Prerequisites:** WP-3B.1; may run in parallel with WP-3B.2/3B.3 after B.1.
- **Files likely affected:** `assistant/execution_result.py`, `guard.py`, approvals, audit ledger, event bus,
  interrupter, control API approval routes, CLI approval commands, tests.
- **Identified defects:** DEF-05 cross-cutting (terminal/network wrappers), DEF-10 (coverage), DEF-11
  (legacy paths bypassing contract).
- **Proposed approach:** inventory every tool wrapper and route that returns raw dicts/strings; normalise
  through `ActionResult`/`CommandOutcome` with explicit `handled`/`effect`/`verified`; add tests that
  destructive tools still require confirmation and that failures are reported as failures. Do not weaken
  tiers or approvals.
- **Regression risks:** response-shape changes can break GUI/voice consumers; coverage of existing 3,257
  tests is broad, so change in small batches with contract tests.
- **Required automated tests:** contract tests per wrapper category; guard tier/approval tests; audit
  ledger completeness; emergency stop tests; gate.
- **Required manual/live tests:** CLI approval/deny/dry-run on isolated profile; destructive action refusal
  check without hardware.
- **Acceptance criteria:** every destructive tool has a guard test; every covered path returns the
  canonical contract; audit record written for each approval; `P-27` gate still green.
- **Rollback strategy:** revert per-wrapper commits; contract types remain backward compatible via helpers.
- **Definition of done:** contract/tier tests green, matrix rows updated, todo checked.

### Phase 3C — Desktop automation and application control

#### WP-3C.1 — Browser & Web Access

- **Objective:** make the 14 browser tools and web-interact route reliable against real pages and remove
  silent fallbacks that hide wrong-element actions.
- **Feature IDs covered (21):** T-008, T-009, T-010, T-011, T-012, T-013, T-014, T-015, T-016, T-017, T-018,
  T-019, T-020, T-021, T-097, T-112, T-114, T-115, V-33, B-07, I-10.
- **Prerequisites:** WP-3B.1.
- **Files likely affected:** `assistant/browser/session.py`, `assistant/browser/actions.py`, browser worker
  thread, web search handlers, browser tests and new page fixtures.
- **Identified defects:** DEF-08 (P2), DEF-10 (T-014 zero tests), DEF-07 (live browser proof).
- **Proposed approach:** replace silent partial-match acceptance with explicit exact/unique match plus
  ambiguity result; parameterise `MAX_ELEMENTS` and surface truncation; extend `_fill_text` to `<select>`,
  checkbox/radio and file inputs with typed results; set TLS verification for non-local pages (keep
  explicit insecure mode only behind a flag); add caller cancellation/timeout control; add tests for
  `browser_press`, login heuristic and site memory. Re-run selection reachability check.
- **Regression risks:** stricter matching can break flows that relied on first-partial; page fixtures and
  unit mocks assert old snippet strings; `verify=False` change may break local test servers (allowlist
  loopback).
- **Required automated tests:** actions suite per tool (14); match ambiguity; fill types; element cap;
  timeout/cancel; `browser_press`; web-interact route; gate.
- **Required manual/live tests:** real Chromium session on a public page in 3H.2/3H.3 (owner-authorized,
  isolated profile).
- **Acceptance criteria:** every browser tool has a direct test and explicit failure result; no silent
  wrong-target click; timeout/cancel covered; live session passes documented script.
- **Rollback strategy:** revert action-layer commits independently; maintain old match behavior behind a
  test-visible compatibility flag only if needed.
- **Definition of done:** tests green, browser rows updated, live evidence recorded or explicitly tracked.

#### WP-3C.2 — Desktop App, Window & Input Automation

- **Objective:** verify and stabilize app launch/close, window, mouse/keyboard, volume/media and power
  automation on an isolated interactive desktop; keep guard tiers intact.
- **Feature IDs covered (42):** T-022, T-024, T-025, T-026, T-027, T-040, T-042, T-046, T-049, T-050, T-051,
  T-074, T-075, T-077, T-078, T-079, T-081, T-083, T-084, T-085, T-099, T-100, T-111, T-120, T-122, T-123,
  T-131, T-135, T-138, T-139, T-144, V-15, V-25, V-26, V-27, V-29, V-31, V-32, G-20, B-21, B-30, I-11.
- **Prerequisites:** WP-3B.1, WP-3B.4 (destructive tiers for shutdown/restart/close).
- **Files likely affected:** `assistant/tasks_windows.py`, `assistant/tasks_windows_uia.py`,
  `assistant/tasks_common.py`, app watcher, desktop ask thread, screen-write widget path, tests.
- **Identified defects:** DEF-03 (desktop/UIA tools dropped by selector), DEF-07 (real-window tests
  skipped), DEF-10 (`write_to_screen_line`), DEF-15 (live skips).
- **Proposed approach:** add deterministic UIA mock harness for click/type/scroll/drag/focus/window;
  test `move_mouse`, `write_to_screen_line`, `wait`, `watch_app_until_done`; convert skipped real-window
  tests into an opt-in isolated desktop gate (`scripts/run_desktop_gate.py`) with recorded evidence; keep
  destructive actions confirmation-gated.
- **Regression risks:** high for real input events; isolated desktop is mandatory. Do not change guard tiers.
- **Required automated tests:** per-tool unit tests for all 30 desktop T-rows with UIA/pyautogui mocks;
  window lifecycle; watcher timeout; gate.
- **Required manual/live tests:** isolated interactive Windows desktop run of open/click/type/window/
  screenshot/power-refusal; owner desktop not used.
- **Acceptance criteria:** all covered tools have direct tests; desktop gate run log attached; no unattended
  destructive action; zero skipped rows hidden.
- **Rollback strategy:** revert per-tool commits; keep desktop gate opt-in.
- **Definition of done:** automated + desktop-gate evidence, matrix/todo updated.

#### WP-3C.3 — Screen Vision, OCR, Point-and-Ask & Walkthrough

- **Objective:** separate OCR-only behavior from VLM-dependent behavior and make point-and-ask/walkthrough
  results explicit about what was actually read.
- **Feature IDs covered (9):** T-003, T-092, V-06, V-21, V-30, G-18, G-19, B-20, I-12.
- **Prerequisites:** WP-3C.2 (screen capture path).
- **Files likely affected:** `assistant/system_tasks.py` (read_screen/analyze_screen), OCR adapters,
  walkthrough teach loop, region-select/halo GUI widgets, tests.
- **Identified defects:** DEF-06/DEF-07 (VLM/Ollama absent), DEF-09 (OCR/VLM blocked), DEF-04 (mock
  boundary for analysis answers).
- **Proposed approach:** ensure OCR success is reported independently from VLM answer; when VLM model is
  missing return an explicit unavailable result rather than a simulated answer; test OCR fallback priority
  (RapidOCR → Tesseract); add unit tests for point-and-ask and walkthrough state machine with fake frames.
- **Regression risks:** GUI region-select/halo event wiring; fake-frame tests can diverge from real DPI.
- **Required automated tests:** OCR fixture images, VLM-unavailable contract, region capture, walkthrough
  loop with fake screens, gate.
- **Required manual/live tests:** live screenshot + OCR on isolated desktop; local Ollama VLM run in 3H.3.
- **Acceptance criteria:** unavailable model produces explicit failure; OCR works without VLM; screenshots
  and point-and-ask have documented live evidence or open 2H-13 blocker.
- **Rollback strategy:** revert vision adapter commits; OCR path has no persistent state.
- **Definition of done:** tests green, evidence recorded, todo checked.

#### WP-3C.4 — Local/Shared Files, Clipboard & Data Transforms

- **Objective:** confirm sandbox boundaries for files/shares and make clipboard/tabular transforms reliable.
- **Feature IDs covered (28):** T-002, T-029, T-031, T-035, T-047, T-048, T-070, T-073, T-088, T-089,
  T-094, T-121, T-142, T-143, V-20, V-23, A-064, A-065, A-066, A-067, A-068, A-069, A-070, A-071,
  A-072, C-12, B-16, P-11.
- **Prerequisites:** WP-3B.4 (path sandbox/guard).
- **Files likely affected:** `assistant/tasks_files.py`, `assistant/files_sandbox.py`, shared-folder
  utilities, clipboard history watcher, spreadsheet helpers, API file routes, tests.
- **Identified defects:** DEF-10 (`write_clipboard`, etc.), DEF-19 (JSON store schema for clipboard/history
  if retained), DEF-09 (shared folder network paths).
- **Proposed approach:** table-test resolve-or-refuse for path traversal/symlink/shared roots; direct
  tests for clipboard read/write/history; spreadsheet/zip round-trip fixtures; API route tests for
  A-064..A-072 including 403/404 paths.
- **Regression risks:** sandbox tightening can block legitimate owner paths; clipboard watcher thread
  lifecycle; Windows path semantics.
- **Required automated tests:** sandbox matrix, file read/write/analyse, zip/spreadsheet round-trip,
  clipboard worker, API file routes, gate.
- **Required manual/live tests:** owner-approved copy/paste and folder open on isolated profile.
- **Acceptance criteria:** every covered path has allow/deny test; no path escapes sandbox; clipboard
  history limited and redacted; docs match behavior.
- **Rollback strategy:** revert per-area commits; sandbox policy changes isolated.
- **Definition of done:** tests green, matrix/todo updated.

#### WP-3C.5 — Overwatch, Netflix/Focus & Workspaces

- **Objective:** restore Overwatch start/stop reachability, keep auto-click capability-only and guarded,
  and verify focus/workspace bundles.
- **Feature IDs covered (11):** T-125, T-126, T-127, T-128, T-145, T-146, V-17, V-19, V-24, V-28, B-22.
- **Prerequisites:** WP-3B.1 (start/stop selectable), WP-3C.2 (UIA), WP-3B.4 (capability/approval).
- **Files likely affected:** `assistant/overwatch/engine.py`, `assistant/focus_mode.py`, workspace open
  bundle, capability registry (`T-146`), Netflix profile helper, tests.
- **Identified defects:** DEF-03 (start/stop unselectable), DEF-07 (live UIA click), DEF-10 (zero tests).
- **Proposed approach:** selection keywords and explicit start/stop tests; ensure every auto-click path
  calls guard with `T-146` and records approval; add engine state-machine tests with fake screen
  recognizer; focus/workspace open tests; verify `open_workspace_path` (`T-145`) capability-only path.
- **Regression risks:** auto-click can act on the wrong window — require isolated desktop and
  foreground-window checks; avoid scope creep into new monitoring features.
- **Required automated tests:** engine start/stop/idempotency, guard requirement, focus toggle, workspace
  bundle launch with fake opener, Netflix helper; gate.
- **Required manual/live tests:** isolated desktop Overwatch run with explicit stop; live Netflix profile
  action owner-gated (3H.3).
- **Acceptance criteria:** no auto-click without capability + approval; start/stop reachable and tested;
  focus/workspace verified; live run recorded.
- **Rollback strategy:** revert engine/selection commits; Overwatch can stay feature-flag disabled if live
  test fails (do not delete capability).
- **Definition of done:** tests + isolated live evidence, todo checked.

### Phase 3D — Voice, text and conversational functionality

#### WP-3D.1 — Voice Input & Wake Word

- **Objective:** verify and harden the microphone → wake word → STT chain while keeping all hardware-level
  proof tracked under 3H.3.
- **Feature IDs covered (8):** C-04, C-18, S-16, B-10, B-11, I-07, I-08, I-09.
- **Prerequisites:** WP-3B.2 (command routing), WP-3D.3 (fast path).
- **Files likely affected:** voice loop startup, wake word worker, barge-in listener, STT provider adapters,
  emergency shortcut code, wakeword report script, tests.
- **Identified defects:** DEF-06/DEF-07 (mic/hardware), DEF-09, DEF-10 (module names absent from direct
  test list), DEF-14 (voice note parity).
- **Proposed approach:** unit-test provider fallback ordering (faster-whisper → SpeechRecognition) with
  fake audio; test wake word worker start/stop and emergency shortcut mapping; surface “microphone
  unavailable” as explicit result; document live microphone setup and required permissions.
- **Regression risks:** audio device contention; barge-in listener stopping speech unexpectedly; emergency
  shortcuts must remain global.
- **Required automated tests:** fake-stream STT fallback, wake worker lifecycle, barge-in gating, shortcut
  mapping, gate.
- **Required manual/live tests:** owner microphone wake/transcribe/emergency-stop session (3H.3).
- **Acceptance criteria:** hardware-independent logic tested; missing mic produces clear error; live
  microphone evidence recorded by owner or remains tracked under 2H-13.
- **Rollback strategy:** revert provider/loop commits; no persistent audio state.
- **Definition of done:** tests green, evidence/blocker recorded, todo checked.

#### WP-3D.2 — Speech Output & Voice Pack

- **Objective:** confirm TTS provider fallback and voice-pack build/install behavior, including explicit
  unavailable states and mute control.
- **Feature IDs covered (6):** S-09, B-08, I-04, I-05, I-06, M-06.
- **Prerequisites:** WP-3B.3 (speech toggle), WP-3D.1.
- **Files likely affected:** speech audio worker, Edge/Piper/pyttsx3 adapters, `scripts/build_voice_pack.py`,
  packaged voice-pack download path, tests.
- **Identified defects:** DEF-06 (network TTS/voice pack), DEF-07 (audio hardware), DEF-10 (B-08 absent
  from direct tests).
- **Proposed approach:** contract tests for provider order and fallback on failure; mute/cadence worker
  tests with fake player; voice-pack build produces deterministic manifest; verify no network call when
  muted/offline fallback available.
- **Regression risks:** interfering speech during wake/barge-in; package build paths on Windows.
- **Required automated tests:** TTS fallback chain, mute behavior, cadence queue, voice-pack manifest;
  gate.
- **Required manual/live tests:** hear output on owner machine for each available engine; network-offline
  fallback check (3H.3).
- **Acceptance criteria:** fallback and mute proven by tests; unavailable engine reported; live voice-pack
  install tracked by owner.
- **Rollback strategy:** revert adapter commits; voice pack is optional data.
- **Definition of done:** tests green, matrix/todo updated.

#### WP-3D.3 — Conversation Core & Fast Path

- **Objective:** confirm model chat fallback, deterministic text one-shot, continue/cancel and plain-text
  commands work with no regression to P-27 result reporting.
- **Feature IDs covered (5):** V-01, V-07, V-34, C-05, B-09.
- **Prerequisites:** WP-3B.1, WP-3B.2.
- **Files likely affected:** controller/task runner, `--text` CLI path, model fallback handler, cancel/continue
  state, tests.
- **Identified defects:** DEF-06 (model backend), DEF-09, DEF-07 (local model).
- **Proposed approach:** end-to-end controller tests with a fake model; ensure cancel/continue only applies
  to active tasks; confirm fast-path never claims an effect it did not perform; test `--text --no-speech`
  with fake providers.
- **Regression risks:** cancel state leaking between sessions; fallback answer shape changes.
- **Required automated tests:** controller conversation loop, cancel/continue, fast-path determinism,
  fallback contract, gate.
- **Required manual/live tests:** `vave --text "..." --no-speech` and model fallback with live Ollama/cloud
  key (3H.2/3H.3).
- **Acceptance criteria:** deterministic routes covered; cancel/continue proven; result honesty holds.
- **Rollback strategy:** revert controller commits; no schema changes.
- **Definition of done:** tests + evidence, todo checked.

### Phase 3E — AI agents, memory and orchestration

#### WP-3E.1 — AI Model Providers, Routing, Cloud & Evaluation

- **Objective:** make provider selection/fallback, cloud Brain, tier routing and eval/bench scripts
  observable and key-safe, with live provider proof in 3H.2.
- **Feature IDs covered (18):** V-08, C-09, C-16, S-05, S-06, S-07, S-10, S-11, S-13, B-06, B-27, I-01,
  I-02, I-03, I-31, P-15, P-17, P-22.
- **Prerequisites:** WP-3D.3; WP-3B.4 for error contracts.
- **Files likely affected:** model router/ledger (`P-22`), cloud_brain + redirect handler, circuit breaker,
  idle unload runner, Ollama directory management, eval/probe scripts, tests.
- **Identified defects:** DEF-06 (cloud keys/Ollama live), DEF-09, DEF-18 (P-17 “~20” vs 33 requests),
  DEF-10 (script coverage).
- **Proposed approach:** table-test tier/provider choice and circuit-breaker states; confirm cloud key
  handling never logs secrets; align usefulness eval count in docs; add deterministic tests for
  `--set-key` (masked) and probe scripts where feasible; keep exact routing policy unchanged unless
  proven wrong.
- **Regression risks:** routing changes alter many answers; avoid behavioural tuning here — focus on
  observability/tests and doc truth.
- **Required automated tests:** provider routing matrix, breaker open/half-open/closed, cloud Brain
  redirect safety, unload timing, eval smoke; gate.
- **Required manual/live tests:** Ollama model pull/chat, cloud provider key call, eval run (owner keys,
  3H.2).
- **Acceptance criteria:** provider failures explicit; redirect handling tested; eval count/doc aligned;
  live provider evidence recorded or blocked by owner.
- **Rollback strategy:** revert per-adapter commits; keep existing model config defaults.
- **Definition of done:** tests green, evidence tracked, todo checked.

#### WP-3E.2 — Memory, Documents & Folder Knowledge

- **Objective:** verify memory/fact/notes retrieval, document ingestion and folder knowledge indexing,
  separating retrieval success from LLM generation.
- **Feature IDs covered (9):** T-005, T-006, T-067, T-095, T-098, V-22, B-17, B-18, I-13.
- **Prerequisites:** WP-3B.2 (notes/memory local handlers).
- **Files likely affected:** fact/memory store, vector memory (ChromaDB), document ingestion pipeline,
  folder knowledge indexer/refresher, knowledge QA wrapper, tests.
- **Identified defects:** DEF-10 (`ingest_document` zero test names), DEF-09 (embeddings/local LLM), DEF-06
  (local model generation mocked), DEF-19 (JSON store versioning where applicable).
- **Proposed approach:** test retrieval with fixed embeddings; mock generation separately and assert
  “answer unavailable” when no LLM; test document ingest → retrieve round-trip on temp directory; test
  folder index incremental refresh; direct tests for remember/recall facts.
- **Regression risks:** vector index persistence format; ChromaDB availability in gate; deleting/rebuilding
  index could cost owner embeddings time — use temp dirs only.
- **Required automated tests:** memory/fact tests, ingest/retrieve, folder index refresh, QA unavailable
  contract, gate.
- **Required manual/live tests:** ingest a sample document and ask over it with live local LLM (3H.3).
- **Acceptance criteria:** covered paths tested on temp storage; retrieval is reported independently from
  generation; owner data untouched.
- **Rollback strategy:** revert commits; test-only index changes in temp state roots.
- **Definition of done:** tests green, matrix/todo updated.

#### WP-3E.3 — Coding Workflow, Swarm, Project Manager & Self-Evolution

- **Objective:** stabilize coding orchestration surfaces, keep self-evolution frozen/guarded until the
  owner decides, and test the approval/gap loop without live code writes.
- **Feature IDs covered (17):** T-004, T-028, T-037, T-055, T-068, T-069, T-076, T-096, T-101, T-102, T-103,
  T-106, T-108, T-110, T-124, S-12, B-32.
- **Prerequisites:** WP-3E.1 (model routing), WP-3B.4 (guard/approvals), WP-3B.3 (self-evolution default).
- **Files likely affected:** coding workflow/swarm modules, project_manager adapters, self_evolution and
  gap store, capability gap tools, EOD summary loop, tests.
- **Identified defects:** DEF-16 (freeze not default-off, `D-11`), DEF-11 (`coding_supervisor` unwired `F-11`,
  antigravity unavailable labels, `propose_new_feature` duplicate), DEF-10 (`approve_and_implement_gap`,
  `scrape_project_ideas` zero tests), DEF-06 (external coding CLIs).
- **Proposed approach:** dry-run/fake-adapter tests for workflows and swarm DAG; assert antigravity
  unavailable labels remain honest; assert self-evolution actions are blocked/frozen by default and
  require explicit approval; test gap record/list/approve gate without writing code; test EOD summary
  reads only.
- **Regression risks:** coding workflows spawn processes/CLIs; tests must not call live agents or touch
  git history. Freeze change is security-sensitive but small.
- **Required automated tests:** workflow/swarm state machines with fake agents, gap approval gate,
  self-evolution freeze, project-manager adapter states, CLI absence messages; gate.
- **Required manual/live tests:** owner reviews self-evolution freeze decision and coding CLI availability;
  live CLI runs only with owner approval (3H.2/3H.3).
- **Acceptance criteria:** no path can self-modify without approval and the freeze decision is explicit;
  unwired components documented with canonical replacement; covered rows tested.
- **Rollback strategy:** revert per-tool commits; self-evolution remains guarded even if WP is rolled back.
- **Definition of done:** tests + owner decision record, todo checked.

#### WP-3E.4 — Task Control Plane & Orchestration

- **Objective:** verify planner/executor/job leases/retry/cancel and control API/notifier, including
  duplicate, ambiguous-stop and journal/receipt handling.
- **Feature IDs covered (19):** A-089, A-090, A-091, A-092, A-093, A-094, A-095, A-096, A-097, A-098,
  A-099, B-24, B-25, P-06, P-07, P-08, P-09, P-21, P-23.
- **Prerequisites:** WP-3B.4 (result contract/guard), WP-3E.1 (planner model).
- **Files likely affected:** control store/migrations, planner, executor, task adapters, notifier,
  API control routes, journal/receipts, tests.
- **Identified defects:** DEF-11 (adapters/legacy), DEF-12 (notifier delivery), DEF-19 (store schema
  versioning for JSON side stores), DEF-10 (plane access/devices/helpers/limits/tasks test blind spots).
- **Proposed approach:** extend control-plane tests for lease expiry/renewal, retry/backoff, cancel during
  execution, ambiguous stop, duplicate task submission and receipt state; test planner guard rejects
  unsafe plans; test HTTP-agent adapter with local fake server only.
- **Regression risks:** SQLite migration must be additive with backup; task threads can leak if tests are
  not isolated. Use temp data roots.
- **Required automated tests:** control store migration up/down path, executor lifecycle, lease/retry/cancel,
  planner rejection, notifier retry, API control routes; gate.
- **Required manual/live tests:** isolated API task submit → cancel → receipt; live external HTTP agent
  only in 3H.2.
- **Acceptance criteria:** no duplicate execution after retry; cancel/stop explicit; journal shows true
  final state; migrations reversible; gate green.
- **Rollback strategy:** reversible additive migration + revert commit; never delete control store.
- **Definition of done:** tests green, migration evidence, todo checked.

### Phase 3F — External integrations and background services

#### WP-3F.1 — Google Workspace Integrations

- **Objective:** eliminate unlabeled mock-as-real Google responses, give every Workspace tool an explicit
  live/demo result, and keep owner-live tests gated.
- **Feature IDs covered (36):** T-032, T-033, T-034, T-041, T-045, T-053, T-090, T-093, T-109, T-113,
  T-116, T-117, T-129, T-130, T-137, V-14, A-100..A-115, I-14, I-15, I-16, I-17.
- **Prerequisites:** WP-3B.1 (Drive/calendar tools selectable), WP-3B.4 (result contract).
- **Files likely affected:** `assistant/workspace/gmail.py`, `calendar.py`, `docs_sheets.py`, `slides.py`,
  `drive.py`, `drive_indexer.py`, `tool_registry.py` wrappers, API `routes_workspace.py`, GUI demo label,
  docs/google, tests.
- **Identified defects:** DEF-04 (P1 mock presented as real), DEF-01/DEF-02 (vault/OAuth), DEF-06 (live),
  DEF-09, DEF-10 (9 Google tools with no direct test names), DEF-11 (legacy `calendar_sync`/`email_tasks`
  duplicates — canonical choice recorded in 3B.2), DEF-13 (legacy `token*.json`, root `credentials.json`).
- **Proposed approach:** define a single Workspace result shape with `live: bool`, `demo: bool`, `notice`
  and `status`; make every mock fallback set `demo: true` + clear notice at the source, not at the
  gateway; when demo mode is off and workspace is disconnected, return an explicit unavailable/needs-auth
  result instead of fabricated emails/events/links. Remove or gate demo fixtures behind explicit opt-in.
  Add direct tests for all Google tools and API routes including “disconnected → honest error”.
- **Regression risks:** tests that assert fake demo strings must be rewritten; GUI/API consumers must
  render new metadata; do not break live code paths for connected owners.
- **Required automated tests:** every T/API/V-14 Google path with disconnected/live/demo states; notice
  propagation; OAuth redirect/state; drive index; send/draft labelling; gate.
- **Required manual/live tests:** owner OAuth consent on a test account/isolated profile, read inbox, create
  doc/event, drive upload (3H.2, owner-authorized).
- **Acceptance criteria:** no tool or API returns fabricated data without `demo: true` and a user-visible
  notice; disconnected calls fail clearly; all covered rows have direct tests; live evidence recorded.
- **Rollback strategy:** revert wrapper/module commits; `live/demo` fields are additive but consumers must
  be updated together.
- **Definition of done:** tests green, live evidence/owner task status recorded, todo checked.

#### WP-3F.2 — Developer, Smart-Home & Generic REST Integrations

- **Objective:** harden developer/smart-home/REST HTTP clients (redirect safety, error contracts) and add
  tests without enabling live commands.
- **Feature IDs covered (29):** T-007, T-030, T-052, T-054, T-056..T-066, T-071, T-072, T-104, T-105,
  T-140, T-141, A-116, A-117, I-18, I-19, I-20, I-28, I-29, I-30.
- **Prerequisites:** WP-3B.4, WP-3E.1 (coding CLI/model abstraction).
- **Files likely affected:** `github_agent.py`, `gitlab_agent.py`, `home.py`, `web_api.py`, `remote.py`,
  weather fetch, OpenClaw/OpenCode/Antigravity adapters, tool wrappers, tests.
- **Identified defects:** DEF-05 (P1 bare redirect handling), DEF-06/DEF-09 (keys/devices/CLIs), DEF-10
  (`web_api_call` etc.), DEF-11 (`ask_openclaw` duplicate).
- **Proposed approach:** route all HTTP through the hardened opener with same-origin/host redirect policy
  and explicit refusal on cross-host auth redirects; add SSRF/redirect tests; test weather/client error
  paths with local fake servers; return explicit “CLI not installed” for external agents. Keep merge/push
  tools confirmation-gated and never run them live.
- **Regression risks:** redirect restriction may break legitimate API redirects; provide allowlist for
  known API hosts with header stripping.
- **Required automated tests:** redirect policy (same-host, cross-host, https→http), auth-header stripping,
  GitHub/GitLab/Home Assistant/REST request mocks, CLI-missing results, gate.
- **Required manual/live tests:** read-only GitHub/GitLab/Home Assistant calls and weather with owner keys
  in 3H.2; no live merge/push/device actuation without owner present.
- **Acceptance criteria:** zero bare `urlopen` with auth headers; proven refusal of cross-host redirects;
  all covered tools have direct tests; live read evidence recorded.
- **Rollback strategy:** revert client commits; redirect policy centralised in one helper for easy rollback.
- **Definition of done:** security tests green, matrix/todo updated.

#### WP-3F.3 — Channels, Notifications, Briefs & Reminders

- **Objective:** make inbound webhooks idempotent/authenticated and give reminders a local path, with
  Telegram remaining decommissioned.
- **Feature IDs covered (25):** T-036, T-080, T-087, T-118, T-119, V-11, A-008, A-009, A-010, A-012,
  A-013, A-014, A-015, A-016, B-13, B-14, B-15, B-26, I-21, I-22, I-23, I-24, I-25, I-26, I-32.
- **Prerequisites:** WP-3B.4 (guard/result), WP-3B.2 (routing for local reminders), WP-3G.2 (API auth).
- **Files likely affected:** `assistant/channels/base.py`, WhatsApp/Twilio adapters, `reminders.py`,
  `brief_push.py`, ntfy/Web Push modules, API channel routes, GUI brief/reminder surfaces, tests.
- **Identified defects:** DEF-12 (no `MessageSid`/idempotency/dedup; synchronous WhatsApp route `2H-14`;
  reminders only via chat channels), DEF-14 (reminders UI parity), DEF-15/09 (ntfy/Web Push live).
- **Proposed approach:** add request-signature validation where provider supports it, idempotency store
  keyed by provider message id, and dedup TTL; make WhatsApp route acknowledge fast and process async via
  control queue; add local reminder command + GUI list (not a new feature: exposes existing
  `reminders.py`), test `parse_when/add/due/fire`. Keep Telegram code paths decommissioned and untested
  live; document retained traceability rows T-118/T-119.
- **Regression risks:** signature/auth failures can reject real webhooks if secrets/config mismatch; async
  processing changes delivery timing. Use owner-configured secrets only at runtime, never in tests/docs.
- **Required automated tests:** signature valid/invalid, duplicate MessageSid, async ack, reminder parse/
  due/fire, brief push loop with fake transport, notification contract; gate.
- **Required manual/live tests:** owner-authorized Twilio/WhatsApp test message and ntfy/Web Push delivery
  (3H.2); no Telegram re-enable.
- **Acceptance criteria:** duplicate webhooks produce one action; unauthenticated requests rejected;
  reminders usable locally; brief push failure logged/retried; live test evidence or tracked owner task.
- **Rollback strategy:** revert adapter commits; idempotency store additive and disposable.
- **Definition of done:** tests green, live evidence recorded, todo checked.

#### WP-3F.4 — Background Services, Credentials, Backup, Doctor & Persistence

- **Objective:** close credential-storage residue, make doctor detect the F-09/2H-10 gap as a failure
  where appropriate, and verify background/recovery loops with temp state.
- **Feature IDs covered (12):** C-07, C-08, B-04, B-05, P-04, P-12, P-13, P-14, P-18, P-19, P-20, P-28.
- **Prerequisites:** WP-3B.4; owner authorization for any migration (2H-09/2H-10).
- **Files likely affected:** `vault.py`, `credential_migration.py`, doctor suite, crash/logging/health/
  reliability loops, backup/restore, paths/instance guard, tests.
- **Identified defects:** DEF-01/DEF-02 (owner secrets/rotation/migration), DEF-13 (plaintext
  `push_subscriptions.json`, root `credentials.json`, legacy `token*.json`), DEF-19 (JSON schema/version
  residual), DEF-10 (doctor/store_recovery test blind spots).
- **Proposed approach:** code-side: move push subscription material into a protected store or document
  file-permission mitigation; add schema version + migration helper to JSON stores where missing; make
  doctor report plaintext secret residue as explicit FAIL/WARN per owner decision (do not flip WARN to
  FAIL silently without owner agreement — record decision in WP). Test backup/restore round-trip, health
  sweep, reliability supervisor and recovery on temp roots. Provide owner-run migration script/checklist
  but do not run it on the owner profile from 3A.
- **Regression risks:** vault migration is data-affecting — must be backed up and reversible; doctor
  severity change alters CLI exit status, so keep behind agreed policy.
- **Required automated tests:** vault grants/scopes, migration dry-run/rollback on temp profile, JSON
  store version upgrade, backup/restore, doctor checks, health sweep, gate.
- **Required manual/live tests:** owner runs rotation (`F-07`), migration (`2H-10`), doctor on live profile
  (3H.4).
- **Acceptance criteria:** no new plaintext secret store; migration proven on temp copy; doctor output
  reflects real residue; backup restore verified; F-07 remains tracked until owner confirms rotation.
- **Rollback strategy:** backup before migration; revert code commit; vault rows additive; never delete
  owner secrets.
- **Definition of done:** tests green, owner runbook issued, todo checked with owner items open.

### Phase 3G — GUI, API and mobile functionality

#### WP-3G.1 — Desktop GUI

- **Objective:** verify every screen against its real API responses and P-27 result state, fix redaction/
  demo display, and keep GUI tests off live actions.
- **Feature IDs covered (22):** G-01..G-17, G-21, C-01, S-18, B-29, P-24.
- **Prerequisites:** WP-3G.2 (API contract), WP-3B.3 (settings), WP-3C.3 (G-18/G-19 owned there).
- **Files likely affected:** `gui/app.py`, pages/widgets, tray/overlay, store/redaction/ui_queue, launcher,
  pytest GUI tests.
- **Identified defects:** DEF-14 (digest/policy UI), DEF-04 (Google page demo state — fix at source in
  3F.1), DEF-10 (GUI modules with no direct test names), DEF-17 (API exposure does not affect GUI).
- **Proposed approach:** widget/page smoke tests with fake API; verify demo/live/handled/failed states;
  verify secrets redacted in activity/log drawers; test approval modal and toast undo actions; verify
  close-to-tray and first-run wizard on temp config. No pixel-level redesign.
- **Regression risks:** Tk event loop tests can hang — use headless/fake-root patterns; modifying shared
  widgets affects all pages.
- **Required automated tests:** page instantiation/smoke per G-row, API error rendering, redaction,
  approvals, toast/undo, gate.
- **Required manual/live tests:** owner visual check of GUI pages on live profile (3H.3); audit did not
  view the GUI.
- **Acceptance criteria:** each page renders live/demo/error states honestly; redaction test passes; no
  blocking UI thread; manual walkthrough recorded or owner task open.
- **Rollback strategy:** revert per-page commits; no data migration.
- **Definition of done:** tests green, matrix/todo updated.

#### WP-3G.2 — Local API & Auth

- **Objective:** confirm auth/pairing/localhost trust on every route and close documentation exposure
  hardening.
- **Feature IDs covered (71):** A-001..A-007, A-011, A-017..A-022, A-024..A-063, A-078..A-088, C-02,
  C-03, C-14, C-15, B-23, P-10.
- **Prerequisites:** WP-3B.4, WP-3E.4.
- **Files likely affected:** `assistant/api/*`, `routes_*`, auth/pairing middleware (`P-10`), web_api,
  console entry points, API tests.
- **Identified defects:** DEF-17 (P3 `/docs`, `/redoc`, `/openapi.json` in `OPEN_PATHS`; `/docs` prefix open;
  default localhost trust), DEF-14 (API support for mobile parity gaps), DEF-09 (remote/owner-blocked
  routes).
- **Proposed approach:** route-by-route auth matrix test (bearer/pairing/localhost-only) including OPTIONS/
  WebSocket; gate docs/openapi behind localhost only or config flag (do not break dev usage); confirm
  no route leaks secrets; verify rate/body limits. Add focused tests for routes currently only covered
  indirectly.
- **Regression risks:** auth tightening can break pairing/PWA/mobile clients; docs gating affects dev
  workflow — make configurable with secure default.
- **Required automated tests:** endpoint auth matrix across 117 live endpoints, WebSocket auth, pairing
  flow, docs exposure test, request validation; gate.
- **Required manual/live tests:** curl/PWA from second device via Tailscale with owner authorization (3H.2);
  local feature checks no network.
- **Acceptance criteria:** every endpoint has an auth expectation test; unauthenticated access denied
  except declared open paths; docs exposure decided; gate green.
- **Rollback strategy:** revert middleware/route commits; config flag restores prior docs behaviour.
- **Definition of done:** route matrix green, security decision recorded, todo checked.

#### WP-3G.3 — Mobile PWA & React Native Companion

- **Objective:** close the documented mobile parity gaps without changing the API contract, and establish
  the missing RN test/gate coverage.
- **Feature IDs covered (2):** M-01, M-02. Related API rows are owned by WP-3G.2/3F.3.
- **Prerequisites:** WP-3G.2, WP-3F.3, `TELEGRAM_PARITY` §3.
- **Files likely affected:** `mobile/` PWA assets, `mobile-app/` React Native sources, gateway route `/m`,
  mobile support endpoints, tests.
- **Identified defects:** DEF-14 (gaps 1–8: remote tap/scroll, photo vision, voice note, family/guest roles,
  reminders UI, gap approval mobile, RN kill verification, digest/policy UI; RN no gate tests; PWA
  google/drive partial), DEF-09 (live phone/push/TLS).
- **Proposed approach:** turn parity gaps into a checked list; add PWA static/JS tests and a minimal RN
  lint/typecheck or unit test hook in CI/gate where feasible; implement only the missing UI wiring to
  existing APIs; verify push subscription flow with mocked endpoints; document device/TLS requirements.
- **Regression risks:** PWA/RN changes affect remote access; do not broaden permissions or add guest roles
  beyond documented parity spec without owner review (scope is parity closure, not new feature).
- **Required automated tests:** PWA smoke/unit, API contract used by mobile, RN typecheck/unit if toolchain
  present, gate.
- **Required manual/live tests:** owner phone on LAN/Tailscale, push delivery, TLS (3H.2); kill/restart RN
  verification.
- **Acceptance criteria:** each of gaps 1–8 is either implemented+tested or explicitly re-scoped with owner;
  RN has a runnable check; live phone verification recorded.
- **Rollback strategy:** revert asset/app commits; keep `/m` mount unchanged.
- **Definition of done:** parity checklist closed or tracked, tests green, todo updated.

#### WP-3G.4 — MCP, Remote Host, Distribution & Utilities

- **Objective:** verify MCP stdio server, remote host startup, release/distribution utilities and remaining
  integration boundaries.
- **Feature IDs covered (9):** C-17, S-17, S-19, S-20, B-28, I-27, I-33, M-03, M-04.
- **Prerequisites:** WP-3G.2 (auth for remote), WP-3B.4.
- **Files likely affected:** `assistant/mcp_server.py`, MCP client utilities, remote host scripts, Tailscale
  install script, release notes script, remote-plane event follower, static showcase artifacts.
- **Identified defects:** DEF-09 (Tailscale/remote live), DEF-10 (MCP/remote script coverage), DEF-18
  (README helper-mesh claims).
- **Proposed approach:** protocol tests for MCP stdio tool list/call with fake host; remote-host config
  validation without starting tunnels; release-notes generation test; audit README claims and correct
  documentation drift in coordination with WP-3H.1.
- **Regression risks:** MCP stdio framing must not block; Tailscale script must not run during tests.
- **Required automated tests:** MCP initialize/list/call/error, remote host arg validation, release-notes
  script, event follower with fake source; gate.
- **Required manual/live tests:** external MCP host connection, Tailscale remote access with owner
  authorization (3H.2).
- **Acceptance criteria:** MCP protocol test green; remote setup is documented and opt-in; README matches
  implementation; live remote evidence recorded or owner task stays open.
- **Rollback strategy:** revert commits; remote features stay opt-in.
- **Definition of done:** tests green, doc drift fixed, todo checked.

### Phase 3H — End-to-end acceptance and reliability testing

#### WP-3H.1 — Automated Test Coverage Closure

- **Objective:** close the known automated blind spots and make docs/coverage claims generated or checked
  from source.
- **Feature IDs covered (10):** C-06, S-01, S-03, S-04, S-08, S-14, S-15, S-22, P-16, P-25.
- **Prerequisites:** runs throughout 3B–3G; final closure after all code WPs.
- **Files likely affected:** `tests/`, `scripts/run_tests.py`, coverage/report scripts, `scripts/phase3_audit.py`,
  docs generation, meta-coverage tests.
- **Identified defects:** DEF-10 (24 zero-mention tools, module blind spots), DEF-15 (skips/flaky history),
  DEF-18 (doc drift), plus DEF-03 reachability check.
- **Proposed approach:** add direct tests for all 24 zero-mention tools as their owning WPs land; add
  module-level import/behavior smoke where appropriate; make the audit script assert selector reachability,
  route/auth counts, config key count and test file count; generate doc counts from the script or fail a
  doc-drift test; record skip reasons in a machine-readable report.
- **Regression risks:** new tests may reveal real defects — fix in owning WP, not by weakening tests; avoid
  brittle snapshots.
- **Required automated tests:** coverage floor for every tool and route, drift test, `scripts/phase3_audit.py`
  regression test, gate.
- **Required manual/live tests:** none beyond review.
- **Acceptance criteria:** every active tool named by at least one behavior test; zero unexplained doc
  count drift; skips listed with reason/owner; audit script runs clean.
- **Rollback strategy:** revert individual test additions; never delete existing tests to pass.
- **Definition of done:** coverage report shows zero named blind spots, todo checked.

#### WP-3H.2 — Live External Verification (cross-cutting)

- **Objective:** execute owner-authorized read-only live acceptance for external integrations and remote
  clients, and record raw results without secrets.
- **Feature IDs covered:** no unique matrix rows; verifies blocked/unverified rows across WP-3F.1, 3F.2,
  3F.3, 3G.2, 3G.3, 3G.4, 3E.1, 3E.2, 3D.3 (see `LIVE_VERIFICATION_REQUIREMENTS.md`).
- **Prerequisites:** owning WPs implemented; owner provides credentials/accounts/public endpoint and explicit
  authorization.
- **Files likely affected:** `docs/phase3/LIVE_VERIFICATION_REQUIREMENTS.md` evidence log, verification
  scripts under `scripts/` if approved (read-only), temp state only.
- **Identified defects:** DEF-06, DEF-09, DEF-04 (disconnected/live transitions), DEF-14 (phone/TLS).
- **Proposed approach:** one checklist run per service: configure test credentials via env/vault (never in
  docs/logs), call read-only endpoints, capture sanitized status/latency/response classification; never
  send live email/messages or merge code without explicit owner instruction; stop on first unexpected
  side effect.
- **Regression risks:** live calls can affect real accounts — restrict to read-only; rate limits.
- **Required automated tests:** preflight `/health`, auth check, connection check with mocks only in gate;
  live calls are manual/opt-in scripts.
- **Required manual/live tests:** Gmail/Drive/Calendar/Docs read, GitHub/GitLab read, Home Assistant read,
  weather, Ollama/cloud model completion, ntfy/Web Push/Twilio/WhatsApp test if owner agrees, remote phone
  via Tailscale.
- **Acceptance criteria:** each checklist item has pass/fail/blocked evidence dated and sanitized; failures
  become defects; no secret values in repo.
- **Rollback strategy:** none needed (read-only); revoke test tokens after run if owner requests.
- **Definition of done:** `LIVE_VERIFICATION_REQUIREMENTS.md` evidence column filled for this cycle, owner
  sign-off recorded.

#### WP-3H.3 — Live Hardware, Desktop & Model Verification

- **Objective:** run the isolated interactive-desktop, microphone, camera/screen, local-model and GPU/CPU
  checks that the automated gate cannot perform.
- **Feature IDs covered (1):** S-02 (`scripts/run_desktop_gate.py`). Also verifies hardware/gated rows across
  3C.2, 3C.3, 3C.5, 3D.1, 3D.2, 3E.1, 3E.2, 3E.3.
- **Prerequisites:** WP-3H.1; owner-approved isolated desktop window; local models installed.
- **Files likely affected:** `scripts/run_desktop_gate.py`, evidence log in
  `LIVE_VERIFICATION_REQUIREMENTS.md`, no production code.
- **Identified defects:** DEF-07 (3 skipped live tests, UIA, VLM, mic, local model), DEF-03 (real entry
  reachability), DEF-15 (skip closure).
- **Proposed approach:** run desktop gate on an isolated desktop/session, not the owner's active desktop;
  install/pull local Ollama models per owner approval; run mic/TTS checks with owner present; capture
  sanitized pass/fail evidence; keep failing checks as open tasks.
- **Regression risks:** desktop automation can move the mouse/type — isolated session required; model
  downloads consume disk/network.
- **Required automated tests:** desktop gate itself; unit tests remain gate-safe.
- **Required manual/live tests:** Notepad real-window workflow, terminal open/command, browser page,
  Overwatch start/stop/auto-click guard, OCR/VLM analyze_screen, mic/wake/TTS, Ollama chat/vision, voice
  pack.
- **Acceptance criteria:** previously skipped 3 tests pass in isolated desktop or remain explicitly
  tracked with reason; hardware evidence recorded; no interference with owner desktop.
- **Rollback strategy:** stop processes/restore isolated profile; no production state modified.
- **Definition of done:** evidence log complete, 2H-13 status accurately updated, todo checked.

#### WP-3H.4 — Release Gate, Installer, Credentials & Owner Migration

- **Objective:** keep all Phase 2H Tracks B/C/D release blockers visible, provide owner runbooks for secret
  rotation/migration and installer/VM checks, and close them only on owner evidence.
- **Feature IDs covered (2):** S-21, M-05. Tracks `2H-09`..`2H-14`, `F-07`, `F-09`, `F-11`, `F-12`.
- **Prerequisites:** owner action; WP-3F.4 migration tooling; WP-3H.1 tests.
- **Files likely affected:** `docs/foundation/PHASE_2H_TODO.md` (status only), `docs/phase3/PHASE_3_TODO.md`,
  installer script, release checklist, no credential values.
- **Identified defects:** DEF-01 (F-07 rotation, `2H-09`), DEF-02 (migration/WARN→FAIL, `2H-10`), DEF-13
  (F-09 residue), installer/VM (`2H-11`), live accounts (`2H-12`), hardware/model (`2H-13`), debt (`2H-14`).
- **Proposed approach:** produce a release-blocker checklist requiring owner evidence for each 2H item;
  verify installer build and VM install on a clean environment; run migration on a backed-up copy first;
  confirm rotated tokens work; only then update status. Do not close any blocker from code/tests alone.
- **Regression risks:** installer/VM and credential changes are irreversible if mishandled — require
  backups; do not run from 3A.
- **Required automated tests:** full `scripts/run_tests.py --fast` plus slow gate per release; installer
  build script test where automatable.
- **Required manual/live tests:** owner rotates F-07 credentials; runs 2G migration on live profile;
  confirms doctor; installs on clean VM (`2H-11`); performs live account checks (`2H-12`); hardware/model
  (`2H-13`).
- **Acceptance criteria:** every blocker has an owner-evidenced status; F-07 closed only after rotation
  proof; installer/VM pass; final gate green; no outstanding P0 unrecorded.
- **Rollback strategy:** backup before migration/install; keep previous installer artefact; rotate again
  if leaked.
- **Definition of done:** release checklist signed by owner, all items either closed with evidence or
  explicitly open with owner/next action.

## 4. Recommended execution order (revised in Phase 3A.1)

1. **Owner actions `2H-09`/`2H-10`** start now and run in parallel. No code, P0.
2. **WP-3B.0A — Approval Lifecycle Verification** (first package): the broker race is already
   fixed and tested (R-04 rejected); verify the GUI card reaches the terminal state and change code
   only if it does not.
3. **WP-3B.0B — Credential Redirect Hardening** (DEF-05): small, local, security-relevant.
4. **WP-3B.1** — Tool Registry, Selection & Reachability (DEF-03). Reconciliation of the 13-name
   core set with the 12-tool cap is in scope; do not raise the cap blindly and do not make
   dangerous tools universally available.
5. **WP-3B.4** — Execution Integrity, Approvals and Result Contracts.
6. **WP-3B.3** — Self-Evolution Safeguards (incl. DEF-20 fail-closed change).
7. **WP-3B.2** — Routing, Chains and Duplicate Execution Paths (needs stable selection/contracts).
8. **WP-3C.1** (browser) and **WP-3F.1** (Google honesty, moved earlier) in parallel.
9. **WP-3F.2** (remaining redirect callers) → **WP-3F.3** → **WP-3F.4**.
10. **WP-3C.4** → **WP-3C.2** → **WP-3C.3** → **WP-3C.5**.
11. **WP-3D.3** → **WP-3D.1/3D.2**, and **WP-3E.1** → **WP-3E.2** → **WP-3E.4** → **WP-3E.3**.
12. **WP-3G.2** → **WP-3G.1** and **WP-3G.3** → **WP-3G.4**.
13. **WP-3H.1** continuously; **3H.2/3H.3** as owning WPs land; **3H.4** last and owner-driven.

WP-3B.0A and WP-3B.0B cover rows that other WPs also touch, so the index total stays 461; their
row counts overlap and are not additive.

Owner actions **2H-09** (`F-07` rotation) and **2H-10** (vault migration) remain unresolved P0
release blockers until the owner evidences them.

## 5. Cross-phase risk controls

- Never modify `config.json` in any WP; runtime overrides use config defaults/test fixtures only.
- Telegram/email decommissioned integration is not re-enabled; T-118/T-119 remain DECOMMISSIONED.
- Every code WP lands with its own tests; 3H does not backfill untested behaviour.
- No live destructive/push/send action is executed by an agent; owner executes or explicitly authorizes.
- Rollback is per-WP via revert commits; schema migrations are additive and backed up.
- Each WP closes with matrix row status updates and `PHASE_3_TODO.md` checkboxes; no status is upgraded
  from static analysis alone.

## 6. Extended ALINA Product Objectives Matrix (2026-12-25)

Preserves all 28 existing work packages, IDs, and historical decisions (including `F-07` open and voice tuning frozen). Classifications: **A** already implemented and working, **B** implemented but defective, **C** partially implemented, **D** existing but unverified, **E** genuinely new capability.

| Phase | Objective | Class | Owning WP | Notes |
| --- | --- | :---: | --- | --- |
| 3B | Natural command interpretation & conversation modes | A | WP-3B.1 / 3D.3 | Structural modes + compact prompt live from RC1 (`1de1563`) |
| 3B | Tool selection and reachability | B→A | WP-3B.1 | 16 static omissions & `schedule_meeting` mismatch fixed; `19/19` probes |
| 3B | Ambiguity handling & follow-up corrections | C | WP-3B.2 / 3D.3 | Ambiguous requests keep `mixed_floor`; structured follow-up pending |
| 3B | Multi-step execution, verification & truthful reporting | C | WP-3B.4 / 3C.2 | `P-27` contract exists; not all wrappers normalized |
| 3B | Failure recovery | C | WP-3B.4 | Retry/circuit-breaker present; wrapper consistency in 3B.4 |
| 3C | Active app awareness, screen understanding & OCR | D | WP-3C.3 | Modules exist; live desktop/OCR proof open |
| 3C | Visual execution verification & unexpected dialog recovery | C | WP-3C.2 / 3C.3 | Managed desktop checks partial; dialog recovery needs hardening |
| 3C | Multi-window context & browser/desktop reliability | B | WP-3C.1 / 3C.2 | `DEF-08` browser limits & real-window skips open |
| 3D | Wake-word reliability & speech interruption | C | WP-3D.1 / 3D.2 | Transcript gate + cancellation exist; acoustic wake/hardware open |
| 3D | Low-latency speech & natural spoken responses | D | WP-3D.2 | Voice tuning frozen; Kokoro integrated, Pocket TTS offline-only |
| 3D | Personality consistency & conversational corrections | C | WP-3D.3 | `assistant/personality.py` implemented; tone consistency partial |
| 3D | Follow-up conversations & mic/speaker coordination | D | WP-3D.1 / 3D.2 | Needs real-device microphone/speaker trials |
| 3E | Contextual intelligence, long-term memory & retrieval | A | WP-3E.2 | ChromaDB RAG + recall/forget unit-verified |
| 3E | Project-specific knowledge & personal preferences | C | WP-3E.2 | Folder knowledge & settings exist; provenance tracking partial |
| 3E | Task continuity across sessions | C | WP-3E.4 | Task resume exists; richer session continuity in 3E.4 |
| 3E | Memory correction/deletion & source provenance | C | WP-3E.2 | Forget/recall exist; source provenance partial |
| 3E | Coding assistance, project understanding & bounded autonomy | D | WP-3E.3 | Workflows/PM exist; live verification & `DEF-20` pending |
| 3E | Cloud intelligence preservation | A | WP-3E.1 | RC1 verified (Cloudflare/Z.AI/NVIDIA/Ollama, opt-in default off) |
| 3F | Context-aware reminders & notification prioritisation | C | WP-3F.3 | Reminder store partial (`DEF-12`); active-channel delivery open |
| 3F | User-approved proactive suggestions & focus-aware control | E | WP-3F.3 | Beyond current morning brief/focus mode |
| 3F | Calendar/task awareness & external integration reliability | B | WP-3F.1 / 3F.2 | `DEF-04` Google mock-as-real & `DEF-05` redirects open |
| 3F | Background monitoring within permissions | B | WP-3C.5 / 3F.4 | Overwatch route & `DEF-20` fail-open open |
| 3G | Desktop interface usability & live progress/provider visibility | C | WP-3G.1 | Dashboard + cloud card exist; live UX QA open |
| 3G | Mobile pairing, cross-device continuation & remote approvals | D | WP-3G.2 / 3G.3 | PWA verified offline; RN/phone/push live proof open (`DEF-14`) |
| 3H | Representative E2E workflows & capability evidence | D | WP-3H.2 / 3H.3 | 0 of 96 capability families at E4 |
| 3H | Long-running reliability, resource consumption & offline recovery | D | WP-3H.3 | Short probes pass; long soak unverified |
| 3H | Provider failure/exhaustion, privacy & security | A/B | WP-3H.2 / 3H.4 | Cloud failover verified synthetically; `F-07` (`DEF-01/02`) open |
| 3H | Real desktop/voice testing & personal daily-use evaluation | D | WP-3H.3 / 3H.4 | Owner-gated |

