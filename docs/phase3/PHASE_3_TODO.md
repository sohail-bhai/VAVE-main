# Phase 3 TODO — Persistent Tracker

**Audit date:** 2026-12-23 · **Branch:** `deepai-code/stabilization-baseline` · **HEAD at Phase 3A start:** `a2b4ba1` · **Code candidate:** `bba97a1`

This is the durable checklist for Phase 3. It survives context compaction and agent handover. Tick a box
only when the evidence named in the same item exists. Never tick an owner-only item from static analysis
or a mock test. Keep stable IDs (`T-`, `A-`, `DEF-`, `RC-`, `WP-`, `2H-`) when editing.

## 0. Control rules (always true)

- [ ] Working directory is an explicit feature worktree; `git rev-parse --show-toplevel` matches it.
- [ ] Branch is a feature branch from `deepai-code/stabilization-baseline` (not main checkout).
- [ ] `config.json` is never staged/modified/committed; SHA-256 equals `b0bc0f15d39a5c3bef6979ad7db074f749b6192bb4c25aaab1eb07f590ea0942`.
- [ ] No `git add .` / `git add -A`; only explicit file paths.
- [ ] No push, merge, reset or history rewrite unless the owner explicitly asks.
- [ ] Telegram and decommissioned email remain disabled (`T-118`, `T-119`, `I-21`, `B-13`, `B-14`).
- [ ] No secret value appears in docs, logs, commits or chat.
- [ ] `python scripts/run_tests.py --fast` exits 0 before each local commit.

## 1. Phase 3A — Audit and planning (complete)

- [x] 3A-01 Preflight: worktree path, branch `deepai-code/stabilization-baseline`, HEAD `a2b4ba1`, only ` M config.json`, Phase 2H commits present.
- [x] 3A-02 Confirm `config.json` hash unchanged (`b0bc0f15…ea0942`) and no unpushed commits (`a2b4ba1..HEAD` empty at preflight).
- [x] 3A-03 Read foundation docs: architecture, registry, ADRs/technical debt, acceptance matrix/report, Phase 2H TODO.
- [x] 3A-04 Add read-only `scripts/phase3_audit.py` and run it (registry/tools/routes/config/tests reconciliation).
- [x] 3A-05 Verify registry 457 rows and source counts (142 tools = 142 dispatch; 144 capability mappings; 52 catalog entries; tiers 17/60/65; 10 groups cap 12; 117 live endpoints; 166 config keys; 236 test files; 139 assistant modules; 11 GUI pages / 11 widgets; 24 scripts).
- [x] 3A-06 Investigate DEF-03 selector/reachability (`select_tools` probes; 16 never offered; 7 unreachable).
- [x] 3A-07 Investigate DEF-04 Google mock-as-real behavior on disconnected workspace.
- [x] 3A-08 Inspect redirect handling (DEF-05), browser limits (DEF-08), dedup/reminders (DEF-12), defaults (DEF-16/17), drift (DEF-18).
- [x] 3A-09 Build `FEATURE_HEALTH_MATRIX.md` for all 461 rows (457 registry + T-146, P-27, P-28, S-22).
- [x] 3A-10 Write `PHASE_3_MASTER_PLAN.md` (28 WPs, 3A–3H).
- [x] 3A-11 Write `FEATURE_DEPENDENCY_MAP.md`.
- [x] 3A-12 Write `ROOT_CAUSE_REGISTER.md` (DEF-01..19, RC-01..11).
- [x] 3A-13 Write `TEST_COVERAGE_GAPS.md`.
- [x] 3A-14 Write `LIVE_VERIFICATION_REQUIREMENTS.md`.
- [x] 3A-15 Write `PHASE_3_TODO.md` (this file).
- [x] 3A-16 Write `PHASE_3A_AUDIT_REPORT.md`.
- [x] 3A-17 Verify no production runtime file changed; docs + read-only script only.
- [x] 3A-18 Run `python scripts/run_tests.py --fast` (record exit status; fix nothing unrelated).
- [x] 3A-19 Commit audit docs + read-only utility locally in logical commits (see audit report).
- [x] 3A-20 Stop before Phase 3B; awaiting review.

## 1a. Phase 3A.1 - Audit correction and evidence hardening (complete)

- [x] 3A1-01 Verify worktree, branch, HEAD `5ab6358`, only ` M config.json`, config hash unchanged.
- [x] 3A1-02 Reconcile the review findings; record 22 decisions with source evidence (`PHASE_3A_REVIEW_RESOLUTION.md`).
- [x] 3A1-03 Reassess all 302 VERIFIED WORKING rows; add E0-E4, Scope and Remaining verification.
- [x] 3A1-04 Downgrade 130 unsupported rows (128 UNVERIFIED, 2 PARTIALLY WORKING); recalculate totals.
- [x] 3A1-05 Write `CAPABILITY_HEALTH_MATRIX.md` (96 families, worst-first, 0 end-to-end verified).
- [x] 3A1-06 Add DEF-20 (fail-open); reject the approval race with test evidence; correct DEF-05/08/10/12/15/18.
- [x] 3A1-07 Harden `scripts/phase3_audit.py` with `--check`; add focused tests.
- [x] 3A1-08 Revise roadmap: add WP-3B.0A and WP-3B.0B, reorder 3B, move Google honesty earlier.
- [x] 3A1-09 Run `--check` and the fast gate; commit audit corrections locally.

## 2. Owner / release blockers (Phase 2H Tracks B–D; NOT closed)

- [ ] 2H-09 (P0, `DEF-01`, `F-07`) Owner rotates Telegram/email/cloud credentials leaked in pushed history; confirm old values revoked. **Unresolved production release blocker.**
- [ ] 2H-10 (P0, `DEF-02`) Owner backs up profile and runs 2G vault migration on live profile; agrees WARN→FAIL policy for `check_shared_config_secrets()`.
- [ ] 2H-11 Installer build + clean-VM install/smoke/uninstall verification (`M-05`).
- [ ] 2H-12 Owner-authorized live accounts verification (WP-3H.2 checklist).
- [ ] 2H-13 Owner-authorized live hardware/desktop/model verification (WP-3H.3 checklist).
- [ ] 2H-14 Remaining technical debt accepted/closed (webhook robustness, WhatsApp sync route, background items).
- [ ] F-09 residual credential-store residue closed (`DEF-13`, `DEF-19`).
- [x] F-11 `coding_supervisor` unwired decision/canonical replacement recorded (`DEF-11`). *(Kept as isolated sandbox harness; `coding_workflow.py` is canonical — see `docs/phase3/WP3E3_CODING_SWARM_ACCEPTANCE.md`.)*
- [ ] F-12 Phase 2H pending item reviewed and recorded.

## 3. Phase 3B — Core command routing and execution

### WP-3B.0A - Approval Lifecycle Verification and GUI State Consistency (FIRST)
- [x] 3B.0A-01 Record the three passing `ConfirmationRacePhase2HTests` (timeout, late resolve, concurrent).
- [x] 3B.0A-02 Observe GUI: immediate approve and decline.
- [x] 3B.0A-03 Observe GUI: cancel while pending.
- [x] 3B.0A-04 Observe GUI: timeout, and answer after timeout (clear refusal, no second action).
- [x] 3B.0A-05 Observe GUI: two pending approvals and two concurrent answers.
- [x] 3B.0A-06 Timeout now emits `EVENT_CONFIRM_EXPIRED`. Cancellation retains denial. See `test_timeout_and_cancel_dismiss_card_on_next_poll` and the broker race tests.
- [x] 3B.0A-07 Owner review and RC2 checkpoint (`5dbce90`). [Current checks](../ALINA_REPORT.md) and [Phase 3B acceptance](PHASE_3B_ACCEPTANCE_REPORT.md).

### WP-3B.0B - Credential-Bearing HTTP Redirect Hardening
- [x] 3B.0B-01 Routed all six documented callers (`github_agent.py`, `gitlab_agent.py`, `home.py`, `remote.py`, `channels/sms_twilio.py`, `channels/whatsapp.py`) plus additional caller `control/agent_auth.py::_post_json` through `web_api.open_checked()` (`_CheckedRedirectHandler` with `block_downgrade=True`, `reject_cross_origin_credentials=True`, effective-port check, `allowed_hosts`, bounded loops, fail-closed URL parse, and `unredirected_hdrs` stripping).
- [x] 3B.0B-02 Added `tests/test_redirect_credentials.py` with synthetic credentials and loopback server coverage (cross-origin refuse, port change, `https -> http` downgrade, metadata refusal even with `allow_private=True`, same-origin keep, malformed URL fail-closed, `unredirected_hdrs` strip, `allowed_hosts`, redirect loop bound, and error redaction).
- [x] 3B.0B-03 Confirmed via repo-wide `urlopen(` scan that no credential-bearing bare `urlopen` remains.
- [x] 3B.0B-03b Full isolated non-input desktop strict-warnings gate passed: `3,375` tests, `OK (skipped=3)`, `634.960s`, exit `0`, `real config unchanged: True`.
- [x] 3B.0B-04 Committed and pushed in RC2 (`5dbce90`); reconciled in [Phase 3B acceptance](PHASE_3B_ACCEPTANCE_REPORT.md).


### WP-3B.1 — Tool Registry, Selection & Reachability
- [x] 3B.1-01 Freeze baseline: captured selector output for all 19 terminal/overwatch/toggle/Google/desktop probes (`1/19` passing before fix).
- [x] 3B.1-02 Identified all 16 tools absent from static selector (`disable_speech_output`, `disable_voice_input`, `enable_speech_output`, `enable_voice_input`, `export_to_google_drive`, `move_mouse`, `open_website`, `propose_new_feature`, `provide_morning_briefing`, `scrape_project_ideas`, `semantic_search_google_drive`, `start_overwatch`, `stop_overwatch`, `sync_google_drive`, `update_setting`, `write_to_screen_line`) plus `schedule_meeting` schema/impl mismatch (`time_str` vs `start_time_str`).
- [x] 3B.1-03 Added minimal catalog/keyword routing for `run_terminal_command`, `start_overwatch`, `stop_overwatch`.
- [x] 3B.1-04 Routed the four speech/voice toggles (`T-038/39/43/44`) ahead of generic mute/volume aliases.
- [x] 3B.1-05 Routed `open_website`, `move_mouse`, `update_setting`, `write_to_screen_line`, `provide_morning_briefing`, `scrape_project_ideas`, Drive sync/export/semantic to selection.
- [x] 3B.1-06 Routed `propose_new_feature` (`T-086`) alongside `record_capability_gap`/`list_capability_gaps`.
- [x] 3B.1-07 Added selector goldens: must-include / must-not-include (`tests/test_wp3b1_reachability.py`).
- [x] 3B.1-08 Added reachability & signature-parity meta-tests (`142/142` static coverage, `0` signature mismatches).
- [x] 3B.1-09 Integrated `check_tool_reachability()` (duplicates, schema/dispatch parity, static selector coverage, signature mismatches) into `scripts/phase3_audit.py --check`.
- [x] 3B.1-10 Re-ran probes: `PROBE_SCORE=19/19` (including `"run terminal command dir"`, `"open a terminal and run python --version"`, `"start overwatch and click continue"`).
- [x] 3B.1-11 Reconciled matrix classifications honestly (no false operational upgrades from static reachability alone) and verified `capability_sheet --check` (`current`) + `phase3_audit.py --check` (`CHECK OK`).
- [x] 3B.1-12 Committed and pushed in RC2 (`5dbce90`); reconciled in [Phase 3B acceptance](PHASE_3_ACCEPTANCE_REPORT.md).

### WP-3B.2 — Command Routing, Chains, Routines & Local Handlers
- [x] 3B.2-01 Built `V-02`..`V-35` local command route table and canonical-vs-legacy map in `docs/phase3/WP3B2_ROUTING_AND_DUPLICATES.md`.
- [x] 3B.2-02 Verified notes add/read/clear, battery/date/time, smoke (`11/11`), and `test_command_routing` / `test_wp3b2_routing_chains_routines`.
- [x] 3B.2-03 Verified explain/failure report/undo/status/shortcuts; added `MAX_SHORTCUT_DEPTH=3`, chain dispatch (`execute_command_detailed`), and `_QuitRoutine` propagation in `assistant/command_shortcuts.py`.
- [x] 3B.2-04 Fixed `open_website` ordering before `handle_app_command` in `assistant/commands.py` and added `_open_url_safely()` truthful `webbrowser.open()` error/False handling across `open_website`, `google_search`, and `youtube_search`.
- [x] 3B.2-05 Hardened `command_chain.py::split_chain()` (preserves self-corrections and leading negation+pronoun clauses); prevented pronoun app-launch/close hijacks (`handle_app_command`) and local search hijacks (`google_search`).
- [x] 3B.2-06 Audited scheduled & phrase routines (`routines.py`, `command_routines.py`); added mid-routine cancellation recording `ActionStatus.CANCELLED`; prevented restricted/remote/unset origins from escalating into `origin="routine"` (RC3 fix, `test_restricted_origin_cannot_escalate_to_routine_origin`); wrapped 5 previously unguarded routes (`take_screenshot`, `lock_laptop`, `git_auto_commit_and_push`, `deep_test_project`, `scrape_project_ideas`) in `guard.call()`. Owner custom `safety.routine` documented (config untouched).
- [x] 3B.2-07 Recorded canonical vs legacy duplicates (`calendar_sync`, `email_tasks`, `ask_openclaw`, `propose_new_feature`, `open_website`, unwired `coding_supervisor` `F-11`) in `docs/phase3/WP3B2_ROUTING_AND_DUPLICATES.md` without deleting callers (`DEF-11`).
- [x] 3B.2-08 Consolidated in RC3 checkpoint (`feature/alina-core-stabilization-rc3`); see [PHASE_3B_ACCEPTANCE_REPORT.md](PHASE_3B_ACCEPTANCE_REPORT.md).

### WP-3B.3 — Settings, Config & Runtime Toggles
- [x] 3B.3-01 Hardened and tested `disable_speech_output` (`T-038`) and `enable_speech_output` (`T-043`) (idempotent, persistence-truthful, cancels active/queued speech, `speech.speak()` checks saved `speech_enabled` too; text callback preserved).
- [x] 3B.3-02 Hardened and tested `disable_voice_input` (`T-039`) and `enable_voice_input` (`T-044`) (idempotent, persistence-truthful, stops `barge_in`/wake word on disable, passive unmute on enable; all 4 mic/speech combinations tested).
- [x] 3B.3-03 Expanded `guard._is_hard_denied("update_setting", ...)` for self-evolution, cloud/privacy, API/TLS/TTL, remote, file-share, wake-phrase, and credential keys; hardened `_handle_voice_speech_control` NL routing (20/20 probes: interrupt vs temp vs persistent vs status vs negation/explanation); strict type rejection in `config.update_setting()`.
- [x] 3B.3-04 Fixed **`DEF-20`** fail-closed `self_modification_disabled()` (missing config, corrupt JSON, backup fallback, `local.config` errors, omitted key, non-bool, read exceptions all fail closed; `VAVE_DISABLE_SELF_MODIFICATION=1` always wins). Isolated **`DEF-16`** proposal saved at `docs/phase3/DEF16_PROPOSED_DEFAULT.patch` (`config_defaults.py` left untouched pending owner decision; owner `config.json` untouched).
- [x] 3B.3-05 Hardened `settings_transfer` to exclude non-transferable authority/privacy/cloud/API/self-evolution keys and apply imports atomically under `_write_lock()`. Added `tests/test_wp3b3_config_controls.py` (`13/13 OK`) and `docs/phase3/WP3B3_CONFIGURATION_MAP.md`.
- [x] 3B.3-06 Owner decisions applied: `DEF-16` (`self_evolution_enabled = False` default in `config_defaults.py`, owner `config.json` untouched; `test_self_evolution.py` and `test_dry_run.py` explicitly opt into `VAVE_DISABLE_SELF_MODIFICATION=0` where testing enabled paths) and Owner Decision 2 (immediate local `voice`/`desktop` mute & disable without confirmation in `guard._evaluate_policy`, keeping `DESTRUCTIVE_TOOLS` intact for remote/untrusted/tainted origins).

### WP-3B.4 — Safety Contracts, Approvals, Audit & Execution Result
- [x] 3B.4-01 Audited `execution_result.py` (`P-27`) and `guard.py` callers: identified missing failure/cancelled/approval/timeout string prefixes (incl. `"I couldn't save..."`), unmapped dict/agent statuses, `TimeoutError`/`TimeoutExpired` mapping to `FAILED` instead of `UNCERTAIN`, and unredacted secrets in `_summary_of()`, `from_exception()`, and `guard` audit error strings.
- [x] 3B.4-02 Normalised `assistant/execution_result.py` (no competing abstractions, zero new enum values/fields) and `assistant/guard.py` audit error redaction so all 9 existing `ActionStatus` semantics map cleanly and redact secrets.
- [x] 3B.4-03 Preserved `DESTRUCTIVE_TOOLS` tiers and verified remote/untrusted/tainted origins still require confirmation or deny on mute/disable tools (`tests/test_wp3b4_execution_contracts.py`).
- [x] 3B.4-04 Verified dry-run, approval-required, cancellation, timeout-as-uncertain, partial-chain, and policy-block outcomes (`tests/test_wp3b4_execution_contracts.py` `8/8 OK`, `tests/test_dry_run.py` `21/21 OK`).
- [x] 3B.4-05 Verified secret redaction in `ActionResult` summaries/exceptions and `guard` audit error logs.
- [x] 3B.4-06 Existing `P-27` tests (`test_execution_result`, `test_execution_result_guard`, `test_command_outcomes`, `test_safety_hardening`, `test_origin_isolation`) pass unchanged.
- [x] 3B.4-07 Consolidated in RC3 checkpoint (`feature/alina-core-stabilization-rc3`); see [PHASE_3B_ACCEPTANCE_REPORT.md](PHASE_3B_ACCEPTANCE_REPORT.md).

## 4. Phase 3C — Desktop automation and application control

### WP-3C.1 — Browser & Web Access
- [x] 3C.1-01 Replace silent first-partial match with explicit exact/unique/ambiguous result (`AmbiguousElementError`, `StaleElementError`, `TargetNotActionableError`, visible text & context matching, empty-target refusal).
- [x] 3C.1-02 Parameterise/expose `MAX_ELEMENTS` truncation (`MAX_SCAN_ELEMENTS=400`, optional `query`/`offset`/`limit`, pagination hints, page-scoped cache).
- [x] 3C.1-03 Extend `_fill_text`/`_fill_control` for select/checkbox/radio/date/number/safe file inputs with typed results, validation, sensitive-field refusal, partial failure reporting (`PartialFormError`), and no auto-submit.
- [x] 3C.1-04 Enforce explicit `ignore_https_errors=False` and `_validate_browser_url()` blocking `file:`/`javascript:`/`data:`/`vbscript:` and metadata hosts/IPs (loopback allowed for local fixtures).
- [x] 3C.1-05 Add caller cancel/deadline polling in `_BrowserThread.call()`, `wait_for_content`, `wait_until_signed_in`, and remove `force=True`/JS click fallback.
- [x] 3C.1-06 Add direct tests for all 14 browser tools including `browser_press` (`T-014`) in `tests/test_wp3c1_browser_reliability.py`.
- [x] 3C.1-07 Hardened `looks_like_login()` (false-positive fix) and `SiteMemory` (domain isolation, secret rejection, advisory framing) (`T-097`).
- [x] 3C.1-08 Tested web-interact `V-33` (`test_workflow_execution_fixes`), `search_web`/`search_google`/`search_youtube` (`T-112/114/115` with honest open-failure reporting), and browser worker `B-07`.
- [x] 3C.1-08b Cross-system addendum (`DEF-21`..`DEF-25`, `3C` cancel-before-Enter, `3D` `browser_ask_site` honesty) fixed and covered by `tests/test_cross_system_addendum.py`; deferred findings `DEF-26`..`DEF-29` registered in `ROOT_CAUSE_REGISTER.md` for `WP-3E.1`/`WP-3E.4`.
- [ ] 3C.1-09 Record public-page live Chromium evidence in Phase 3H.2/3H.3 (owner-authorized isolated profile). Local isolated Chromium fixtures verified (`10/10` probes + `WP3C1_BROWSER_ACCEPTANCE.md`).
- [x] 3C.1-10 Checkpointed in dedicated branch `feature/alina-browser-stabilization-wp3c1` (explicit logical commits, clean-worktree strict gate).

### WP-3C.2 — Desktop App, Window & Input Automation (42 rows)
- [x] 3C.2-01 Reused existing deterministic UIA/pyautogui fixture harness + `scripts/run_desktop_gate.py --skip-live` (`5/5` targets, `37/37` tests PASS).
- [x] 3C.2-02 Direct tests for click/double/right/type/drag/scroll/press/hotkey/focus/window tools (`tests/test_wp3c2_desktop_reliability.py`, `12/12 OK`), modifier & `mouseUp` cleanup, clipboard restore, cancellable `wait()`, and focus verification.
- [x] 3C.2-03 Direct tests for `open_app`/`close_app` (existing window reuse, launch failure reporting, short-name refusal, cancellation inside wait loop, `_LAST_OPENED_APP` set only on confirmation) and `test_app_watcher`.
- [x] 3C.2-04 Direct tests for `mute_volume` (`T-079`) + existing `media_control`/volume suites (`test_media_and_window`).
- [x] 3C.2-05 Direct tests for `move_mouse` (`T-078`), `write_to_screen_line` (`T-144`, `G-20`: line>=1 validation, `ValuePattern` read-back, `check_input()` on fallback), `wait` (`T-138`), and `watch_app_until_done`.
- [x] 3C.2-06 Destructive power actions (`shutdown_laptop`, `restart_laptop`) pinned in `DESTRUCTIVE_TOOLS` and confirmation-gated.
- [x] 3C.2-07 Existing opt-in isolated desktop gate verified (`scripts/run_desktop_gate.py --skip-live` exit `0`).
- [ ] 3C.2-08 Owner-authorized live interactive desktop gate (`python scripts/run_desktop_gate.py` without `--skip-live`) remains pending Phase 3H.3 (never run on owner desktop unapproved).
- [x] 3C.2-09 WP-3C.2 pushed as `feature/alina-desktop-stabilization-wp3c2` @ `6298c93`; follow-up defects `DEF-30`..`DEF-34` fixed in subsequent commit.

### WP-3C.3 — Screen Vision, OCR, Point-and-Ask & Walkthrough
- [x] 3C.3-01 Separated blank-capture/OCR/VLM failures in `vision.py` (`_is_blank_image`, scoped `_grab(within, all_monitors=False)`, RGBA→RGB conversion, context-managed `Image.open`, expired-deadline check, `"Error:"` prefix) and `read_screen` invalid-line error (`T-003`, `T-092`).
- [x] 3C.3-02 Verified explicit unavailable result when Ollama VLM missing (`test_wp3c3_vision_ocr_walkthrough`).
- [x] 3C.3-03 Verified OCR fallback RapidOCR → Tesseract (mocked; no `tesseract.exe`), cache TTL, and measured real RapidOCR synthetic benchmark (8/10 CER=0.000) (`I-12`).
- [x] 3C.3-04 Existing walkthrough/teach loop tests verified plus app-closed guard (`V-06`, `B-20`).
- [x] 3C.3-05 Hardened `point_at.py` and `vision.analyze_screen` (invalid bbox handling + untrusted visual-data prompt framing + cloud `privacy_sensitive=True` check) and verified region-select/halo/point-and-ask suites (`G-18`, `G-19`, `V-21`).
- [ ] 3C.3-06 Live OCR/VLM evidence in isolated desktop remains pending Phase 3H.3.
- [x] 3C.3-07 Checkpoint WP-3C.3 committed & verified for `feature/alina-vision-stabilization-wp3c3`.

### WP-3C.4 — Local/Shared Files, Clipboard & Data Transforms (28 rows)
- [x] 3C.4-01 Sandbox allow/deny matrix and atomic writes (`P-11`, `T-029/047/048/070/073/088/089/121/142/143`): atomic temp+fsync+replace, ambiguity refusal, reserved device names, self-move prevention.
- [x] 3C.4-02 Direct tests for `write_clipboard` (`T-142`, closes `DEF-10` gap), `read_clipboard` (`T-088`), clipboard history (`T-094`, `V-20`, `B-16`) with non-text format detection and secret filtering.
- [x] 3C.4-03 Analyse file, atomic verified zip (`testzip()`) and spreadsheet round-trip tests (`T-002/029/035`).
- [x] 3C.4-04 API file routes A-064..A-072 verified via `tests.test_api` + `tests.test_api_route_surface`.
- [x] 3C.4-05 Downloads inbox handler (`V-23`) verified via `tests.test_downloads_inbox`.
- [x] 3C.4-06 WP-3C.4 JSON store schema check not applicable (`DEF-19` remains scoped to `WP-3F.4`).
- [x] 3C.4-07 Checkpoint WP-3C.4 committed & verified for `feature/alina-files-stabilization-wp3c4` (descending from `7dc254b`).

### WP-3C.5 — Overwatch, Netflix/Focus & Workspaces (11 rows)
- [x] 3C.5-01 Selector reachability verified for `start_overwatch`/`stop_overwatch` (`T-126/128`, `test_wp3b1_reachability`).
- [x] 3C.5-02 Engine state-machine, pause/resume, backoff, dedup bounding and resource benchmark verified (`B-22`, `shutdown_ms=0.63`, `peak=46.3 KB`).
- [x] 3C.5-03 Verified `overwatch_auto_click` (`T-146`) stays capability-only with `origin="overwatch"`, kill-switch, offscreen/disabled, pre-dispatch dedup and `ToolDenied` release guards.
- [x] 3C.5-04 Focus mode tests incl. repeated enable/disable, `NaN`/`inf`/negative rejection, corrupt-state recovery (`T-125/127`, `V-19`).
- [x] 3C.5-05 Workspace launch/split tests incl. `open_app` return-value failure check, missing path, dedup, `skip_completed` retry and cancellation (`T-145`, `V-17/24`).
- [x] 3C.5-06 Netflix helper tests incl. login wall, ambiguous profile and missing controls (`V-28`).
- [ ] 3C.5-07 Isolated interactive-desktop start/stop + guarded live UIA click & Netflix playback evidence remains pending Phase 3H.3.
- [ ] 3C.5-08 WP-3C.5 stays uncommitted pending owner review / RC4 authorization.

## 5. Phase 3D — Voice, text and conversational functionality

### WP-3D.1 — Voice Input & Wake Word
- [x] 3D.1-01 Fake-stream STT provider fallback tests (`I-07/08`).
- [x] 3D.1-02 Wake word worker start/stop lifecycle (`B-10`, `I-09`, `S-16`).
- [x] 3D.1-03 Barge-in gating tests (`B-11`).
- [x] 3D.1-04 Emergency shortcut mapping (`C-18`).
- [x] 3D.1-05 Voice loop (`C-04`) tests with fake audio; explicit missing-mic result.
- [ ] 3D.1-06 Owner live mic/wake transcript evidence (3H.3).
- [ ] 3D.1-07 Gate green; commit; matrix/todo updated. *(Gate green `3,576/3,576`, `OK (skipped=3)` — awaiting owner commit authorization; see `docs/phase3/WP3D1_VOICE_INPUT_ACCEPTANCE.md`.)*

### WP-3D.2 — Speech Output & Voice Pack
- [x] 3D.2-01 TTS provider fallback chain tests (`I-04/05/06`).
- [x] 3D.2-02 Mute/cadence worker tests (`B-08`).
- [x] 3D.2-03 Voice-pack build manifest tests (`S-09`, `M-06`).
- [ ] 3D.2-04 Owner audible output/offline fallback evidence (3H.3).
- [ ] 3D.2-05 Gate green; commit; matrix/todo updated. *(Gate green `3,604/3,604`, `OK (skipped=3)` — awaiting owner commit authorization; see `docs/phase3/WP3D2_SPEECH_OUTPUT_ACCEPTANCE.md`.)*

### WP-3D.3 — Conversation Core & Fast Path
- [x] 3D.3-01 Controller loop + cancel/continue tests (`V-01/07`, `B-09`).
- [x] 3D.3-02 `--text --no-speech` fast path tests (`C-05`, `V-34`).
- [x] 3D.3-03 Result honesty assertions (no claimed effect without execution).
- [ ] 3D.3-04 Live model fallback evidence (3H.2/3H.3).
- [ ] 3D.3-05 Gate green; commit; matrix/todo updated. *(Gate green `3,553/3,553`, `OK (skipped=3)` — awaiting owner commit authorization; see `docs/phase3/WP3D3_CONVERSATION_ACCEPTANCE.md`.)*

## 6. Phase 3E — AI agents, memory and orchestration

### WP-3E.1 — AI Model Providers, Routing, Cloud & Evaluation
- [x] 3E.1-01 Provider tier routing matrix tests (`P-22`, `V-08`). *(Covered by `tests/test_cloud_acceptance.py`, `tests/test_model_routing.py`, and `tests/test_wp3e1_intelligence.py`; privacy-safe `explain_route()` added; raw prompt prefix logging removed.)*
- [x] 3E.1-02 Circuit breaker state tests (`B-06`). *(Single-flight `HALF_OPEN` probe gating + `BaseException` release added in `assistant/reliability/circuit_breaker.py`; tested in `tests/test_wp3e1_intelligence.py`.)*
- [x] 3E.1-03 Cloud Brain key masking/redirect tests (`C-16`, `I-03`). *(Plus `DEF-26` cloud plan integrity, `DEF-27` fail-closed privacy/defense-in-depth, `DEF-28` atomic Neuron reservation/settlement, Z.AI `1301` content-policy handling, bounded fallback cap `6`.)*
- [x] 3E.1-04 Idle model unload tests (`B-27`); Ollama directory mgmt tests (`I-31`). *(Loopback proxy bypass added to `model_selection.installed_models()` and `idle_unload.py`; tests in `tests/test_wp3e1_intelligence.py`.)*
- [x] 3E.1-05 Eval/bench/probe script smoke (`C-09`, `S-05..S-07`, `S-10`, `S-11`, `S-13`, `P-17`). *(Added `assistant/intelligence_eval.py` 100-case dataset separating routing / mocked / dry-run modes, plus AST parse smoke across all 8 scripts.)*
- [x] 3E.1-06 Fix P-17 doc count drift ("~20" vs 40; prior TODO stated 33) (`DEF-18`). *(Updated `FEATURE_HEALTH_MATRIX.md` + `ROOT_CAUSE_REGISTER.md`; added `--dry-run` plans to `usefulness_eval.py` and `cloud_setup.py --benchmark`.)*
- [ ] 3E.1-07 Live Ollama/cloud completion evidence (3H.2).
- [ ] 3E.1-08 Gate green; commit; matrix/todo updated. *(Committed on `feature/alina-intelligence-routing-wp3e1`; clean-worktree gate verified — see `docs/phase3/WP3E1_INTELLIGENCE_ACCEPTANCE.md`.)*

### WP-3E.2 — Memory, Documents & Folder Knowledge
- [x] 3E.2-01 Memory/fact/notes tests (`T-095/098`, `T-001/091`). *(Hardened secret/guess rejection, dedupe, superseding, provenance, session isolation, cache invalidation on delete; `tests/test_wp3e2_memory_knowledge.py` + existing suites green.)*
- [x] 3E.2-02 Document ingest → retrieve round-trip on temp dir (`T-067/005`). *(Collision-free `doc_id`, chunk shrink pruning, format/size/NUL checks, secret redaction, `list_documents`/`delete_document`, source attribution, untrusted framing, deterministic fallback without LLM.)*
- [x] 3E.2-03 Folder knowledge incremental refresh tests (`T-006`, `B-18`, `V-22`). *(Canonical `.resolve()` keys, NUL-byte skip, `status` ok/partial/failed, deleted-file chunk skip, `delete_indexed_file`/`delete_indexed_folder`, untrusted framing.)*
- [x] 3E.2-04 Knowledge auto-refresh loop (`B-17`). *(Signature uncommitted on `errors`/`failed` reports so partial/failed passes retry next tick.)*
- [x] 3E.2-05 QA unavailable-without-LLM contract; retrieval vs generation separated. *(Zero-match `_memory_message()` omits prompt injection; `ask_document()` degrades honestly with deterministic excerpts.)*
- [ ] 3E.2-06 Live doc QA with local LLM (3H.3).
- [x] 3E.2-07 Gate green; commit; matrix/todo updated. *(Committed locally `f4ab05a..cce4645` on `work/alina-overnight-intelligence-integration`; see `docs/phase3/WP3E2_MEMORY_KNOWLEDGE_ACCEPTANCE.md`.)*

### WP-3E.3 — Coding Workflow, Swarm, Project Manager & Self-Evolution
- [x] 3E.3-01 Workflow/swarm state-machine tests with fake agents (`T-101/102/103/106`, `T-028`, `T-037`). *(Added `T-028` stats & path-traversal tests in `tests/test_wp3e3_coding_self_evolution.py`.)*
- [x] 3E.3-02 Gap record/list/approve gate tests (`T-068/096/004`); no live code writes. *(Fixed missing f-string in `approve_and_implement_gap_tool` status message.)*
- [x] 3E.3-03 Self-evolution freeze assertions (`DEF-16`, `T-004`, `B-32`). *(Verified fail-closed default.)*
- [x] 3E.3-04 Project-manager adapter states incl. antigravity unavailable labels (`T-076`, `T-069`, `I-28..I-30`, `T-104/105`).
- [x] 3E.3-05 Selection/reachability for `scrape_project_ideas` (`T-110`) and `propose_new_feature` canonical path. *(`T-086` delegates to `record_capability_gap` with redaction & dedupe.)*
- [x] 3E.3-06 Record `F-11` `coding_supervisor` decision. *(See `docs/phase3/WP3E3_CODING_SWARM_ACCEPTANCE.md`.)*
- [x] 3E.3-07 Gate green; commit; matrix/todo updated. *(Commits `d5d07eb`, `9117e88`, plus WP-3E.3 completion commit.)*

### WP-3E.4 — Task Control Plane & Orchestration
- [x] 3E.4-01 Control store migration up/rollback tests on temp DB (`P-06`). *(Verified via `tests/test_store_migrations.py`.)*
- [x] 3E.4-02 Executor lease/retry/cancel/ambiguous-stop tests (`P-08`, `B-25`). *(Added remote HTTP timeout ambiguous-stop, lease takeover/lost-renew, mid-workflow cancel in `tests/test_wp3e4_control_orchestration.py`.)*
- [x] 3E.4-03 Planner guard rejection tests (`P-07`). *(Bool dep rejection, skipped-entry index remapping, prose bracket skipping, `<=3B` auto mode.)*
- [x] 3E.4-04 Task adapters + journal/receipts tests (`P-09`, `P-21`, `P-23`). *(Strict `StepResult.of`, `HttpAdapter` status propagation, journal/receipt suites green.)*
- [x] 3E.4-05 Control API A-089..A-099 + notifier loop (`B-26`) tests. *(`A-096`/`A-097` upgraded to E3 TestClient; notifier event-id dedupe + honest `delivery_stats`.)*
- [x] 3E.4-06 Isolated API submit→cancel→receipt run. *(Verified late `finish_step(failed=False)` rejected 409, honest `TASK_CANCELLED` event timeline.)*
- [x] 3E.4-07 Gate green; commit; matrix/todo updated. *(Commits `284c4e0`, `6744d93`, plus WP-3E.4 completion commit; see `docs/phase3/WP3E4_CONTROL_ACCEPTANCE.md`.)*

## 7. Phase 3F — External integrations and background services

### WP-3F.1 — Google Workspace Integrations (P1)
- [x] 3F.1-01 Define single Workspace result shape `live`/`demo`/`notice`/`status`. *(Added `assistant/workspace/result.py` + `WorkspaceList`.)*
- [x] 3F.1-02 Make mock fallback set `demo: true` + notice at source (Gmail, Calendar, Docs/Sheets, Slides, Drive). *(Also updated `drive_indexer.py`, `gateway.py`, `routes_workspace.py`.)*
- [x] 3F.1-03 Disconnected workspace returns explicit needs-auth/unavailable, not fake mail/events/links. *(Verified default-off returns `not_configured`/`needs_auth`/`auth_expired`.)*
- [x] 3F.1-04 Gate demo fixtures behind explicit opt-in; verify `demo_commands_enabled` default. *(Default verified `False` in `config_defaults.py`.)*
- [x] 3F.1-05 Direct tests for 24 rows incl. 9 zero-test Google tools (`T-045/053/090/093/113/116`, `T-032/034/041`, `T-129` etc.). *(Added `tests/test_wp3f1_google_workspace.py` and updated 5 existing suites to opt into demo explicitly.)*
- [x] 3F.1-06 Selection reachability for Drive tools. *(Probed and logged read/summarize selector gaps in `WP3F1_GOOGLE_WORKSPACE_ACCEPTANCE.md` for morning audit.)*
- [ ] 3F.1-07 Owner OAuth/read-only live evidence (3H.2); never send live email without explicit owner ask.
- [x] 3F.1-08 Gate green; commit; matrix/todo updated. *(See `docs/phase3/WP3F1_GOOGLE_WORKSPACE_ACCEPTANCE.md`.)*

### WP-3F.2 — Developer, Smart-Home & Generic REST (P1)
- [x] 3F.2-01 Central hardened HTTP opener with cross-host auth redirect refusal. *(Added verified `ssl.create_default_context()`, `read_bounded()`, `check_cancelled()`, `bounded_timeout()`, and error redaction in `assistant/web_api.py`.)*
- [x] 3F.2-02 Apply to `github_agent`, `gitlab_agent`, `home`, `remote` (`DEF-05`). *(All four use `open_checked()`, `read_bounded()`, `Cancelled` propagation, `uncertain` on mutating timeout, and sanitized errors.)*
- [x] 3F.2-03 Redirect policy tests (same-host, cross-host, https→http header stripping). *(`tests/test_redirect_credentials.py` + `tests/test_wp3f2_integrations.py` loopback fixtures.)*
- [x] 3F.2-04 GitHub/GitLab/Home Assistant/REST tool tests with local fake servers. *(`tests/test_wp3f2_integrations.py`.)*
- [x] 3F.2-05 Weather/error path tests (`T-054`). *(`assistant/system_tasks.py::get_weather()` hardened; deterministic fixture suite in `tests/test_wp3f2_integrations.py`.)*
- [x] 3F.2-06 CLI-missing explicit results for OpenClaw/OpenCode/Antigravity. *(Explicit `not_installed`/`needs_auth`/`unsupported`/`empty_output`/`cancelled`/`timeout+uncertain` statuses + stderr secret redaction.)*
- [ ] 3F.2-07 Owner read-only live evidence; no live merge/push/actuation without owner (3H.2).
- [x] 3F.2-08 Gate green; commit; matrix/todo updated. *(Acceptance: `docs/phase3/WP3F2_INTEGRATIONS_ACCEPTANCE.md`.)*

### WP-3F.3 — Channels, Notifications, Briefs & Reminders
- [x] 3F.3-01 Webhook signature validation where provider supports it. *(Verified Twilio HMAC-SHA1 and Meta `X-Hub-Signature-256` fail-closed tests.)*
- [x] 3F.3-02 Idempotency store keyed by message id/`MessageSid` with dedup TTL. *(Re-audited & fixed in `DEF-66`: processing failures release claim for retry; outbound send failures keep claim to avoid duplicate side effects.)*
- [x] 3F.3-03 Async WhatsApp inbound ack + queue (`2H-14`). *(Re-audited & fixed in `DEF-66`: `on_error` claim release, overflow release, `inbound_stats()`. Known limitation: in-memory queue remains volatile on hard crash after HTTP `200` ack.)*
- [x] 3F.3-04 Reminder parse/add/due/fire tests; add local reminder command + GUI list (no new feature beyond exposing `reminders.py`). *(Re-audited & fixed in `DEF-61..64`: honest write errors, UUID IDs, `chat_id`-scoped `fire()`, future-schema protection, deterministic `handle_reminder_command()`, `NotificationsModal` Reminders list/Cancel, delivery-gated `fire()`.)*
- [x] 3F.3-05 Brief push loop + ntfy/Web Push fake-transport tests; `T-087` briefing tests. *(Re-audited & fixed in `DEF-65`/`DEF-67`: implemented `NtfyChannel.target()`/`_publish()` via `web_api.open_checked()`, locked `maybe_push()`, `web_push` honest write errors, `Notifier` counts `False` as failed.)*
- [x] 3F.3-06 Confirm Telegram rows remain decommissioned (`T-118/119`, `B-13/14`, `I-21`). *(Pinned by regression test.)*
- [ ] 3F.3-07 Owner-authorized live notification test (3H.2).
- [x] 3F.3-08 Gate green; commit; matrix/todo updated. *(Re-verified: `docs/phase3/WP3F3_CHANNELS_ACCEPTANCE.md`.)*

### WP-3F.4 — Background Services, Credentials, Backup, Doctor & Persistence
- [x] 3F.4-01 Push subscription storage hardening/decision (`DEF-13`). *(VAPID private key vaulted; `BlockedAddress` dropped; `schema_version: 1`.)*
- [x] 3F.4-02 JSON store schema version + migration helper where missing (`DEF-19`). *(`store_recovery.read_versioned_json` / `write_versioned_json` with forward-skew warning; wired into `reminders`, `web_push`, `brief_push`.)*
- [x] 3F.4-03 Backup/restore round-trip tests (`P-14`). *(`test_backup_publish`, `test_backup_restore_drill`, `test_secrets_backup` green.)*
- [x] 3F.4-04 Health sweep + reliability supervisor tests (`B-04/05`). *(`test_health_sweep`, `test_reliability_runtime` green.)*
- [x] 3F.4-05 Doctor checks tests incl. shared-secret WARN/FAIL policy (`P-12`); do not flip severity silently. *(Pinned in `test_wp3f4_security_persistence.py`.)*
- [x] 3F.4-06 Migration dry-run/rollback on temp profile (`P-28`); issue owner runbook. *(Runbook in `WP3F4_SECURITY_PERSISTENCE_ACCEPTANCE.md`.)*
- [ ] 3F.4-07 Owner executes 2H-09 rotation and 2H-10 migration (owner-only; stays open until evidence).
- [x] 3F.4-08 Gate green; commit; matrix/todo updated. *(Acceptance: `docs/phase3/WP3F4_SECURITY_PERSISTENCE_ACCEPTANCE.md`.)*

## 8. Phase 3G — GUI, API and mobile functionality

### WP-3G.1 — Desktop GUI
- [x] 3G.1-01 Page smoke tests for G-01..G-17, G-21 (headless suites verified green).
- [x] 3G.1-02 Live/demo/error state rendering incl. Google demo state from 3F.1 (headless contracts verified).
- [x] 3G.1-03 Redaction tests in activity/log drawers (`G-21` — `gui/redaction.py` unified with `assistant.secret_redaction`).
- [x] 3G.1-04 Approval modal, toast/undo, tray, first-run wizard tests (existing headless suites green).
- [ ] 3G.1-05 Owner visual walkthrough on live profile (3H.3).
- [x] 3G.1-06 Gate green; commit; matrix/todo updated (see `WP3G_ACCEPTANCE.md`).

### WP-3G.2 — Local API & Auth
- [x] 3G.2-01 Route-by-route auth expectation matrix (117 live endpoints + WS pinned in `test_api_route_surface.py`).
- [x] 3G.2-02 Pairing/token auth tests (`P-10`, `C-14` — `test_api_auth.py` green).
- [x] 3G.2-03 Decide `/docs`, `/redoc`, `/openapi.json` exposure and localhost trust (`DEF-17` — loopback/auth-gated + `api_docs_enabled`).
- [x] 3G.2-04 Validation/body-limit/secret-leak tests; direct route tests (`test_api_hardening.py` green).
- [ ] 3G.2-05 Owner second-device/Tailscale auth evidence (3H.2).
- [x] 3G.2-06 Gate green; commit; matrix/todo updated.

### WP-3G.3 — Mobile PWA & React Native Companion
- [x] 3G.3-01 Turn `TELEGRAM_PARITY` §3 gaps 1–8 into checklist (`DEF-14`, see `WP3G_ACCEPTANCE.md`).
- [x] 3G.3-02 PWA smoke/unit tests; google/drive screen completeness (`test_mobile_pwa.py` 8/8 OK).
- [ ] 3G.3-03 RN typecheck/unit or gate hook; kill/restart verification plan (requires Node/Android toolchain).
- [ ] 3G.3-04 Reminders/gap-approval/digest/policy UI wiring to existing APIs (owner UX backlog).
- [ ] 3G.3-05 Owner phone/TLS/push evidence (3H.2).
- [x] 3G.3-06 Gate green; commit; matrix/todo updated.

### WP-3G.4 — MCP, Remote Host, Distribution & Utilities
- [x] 3G.4-01 MCP stdio initialize/list/call/error tests (`C-17`, `I-27` — green).
- [x] 3G.4-02 Remote-host arg validation / startup config tests (`S-19`, `S-20`, `B-28`, `I-33` — green).
- [x] 3G.4-03 Release-notes script test (`S-17` — green).
- [x] 3G.4-04 Audit/correct README helper-mesh and cross-device claims (`DEF-18`).
- [ ] 3G.4-05 Owner external MCP host + Tailscale evidence (3H.2).
- [x] 3G.4-06 Gate green; commit; matrix/todo updated.

## 9. Phase 3H — End-to-end acceptance and reliability testing

### WP-3H.1 — Automated Test Coverage Closure
- [x] 3H.1-01 Every one of 24 zero-mention tools named by a behavior test (`tell_date` & `approve_and_implement_gap` closed; 0 remaining).
- [x] 3H.1-02 Module blind spots covered or justified (doctor, store_recovery, routes, control packages verified; UIA live stays in 3H.3).
- [x] 3H.1-03 `scripts/phase3_audit.py` regression test and reachability/route/config assertions.
- [x] 3H.1-04 Doc-drift test or generated counts for test files/tools/eval counts (`DEF-18` fixed across `AGENTS.md`, `README.md`, `tool_usage_report.py`).
- [x] 3H.1-05 Skip/flaky reporting machine-readable (`DEF-15` — `scripts/run_tests.py --json-report`).
- [x] 3H.1-06 Gate green; commit; matrix/todo updated (see `WP3H1_ACCEPTANCE.md`).

### WP-3H.2 — Live External Verification (owner-authorized)
- [ ] 3H.2-01 Google read-only live checks (Gmail/Drive/Calendar/Docs/Slides) recorded.
- [ ] 3H.2-02 Cloud model + Ollama live checks recorded.
- [ ] 3H.2-03 GitHub/GitLab/Home Assistant/weather read-only checks recorded.
- [ ] 3H.2-04 ntfy/Web Push/Twilio/WhatsApp notifications checked with owner test setup.
- [ ] 3H.2-05 Remote phone/Tailscale/TLS and external MCP checks recorded.
- [ ] 3H.2-06 Update `LIVE_VERIFICATION_REQUIREMENTS.md` evidence log; sanitize outputs.

### WP-3H.3 — Live Hardware, Desktop & Model Verification
- [ ] 3H.3-01 Isolated desktop gate (`scripts/run_desktop_gate.py`) pass/skip evidence.
- [ ] 3H.3-02 UIA/click/type/window/power-refusal evidence on isolated desktop.
- [ ] 3H.3-03 Overwatch start/stop/guarded-click evidence.
- [ ] 3H.3-04 OCR/VLM/point-and-ask evidence.
- [ ] 3H.3-05 Mic/wake/emergency-stop/TTS/voice-pack evidence.
- [ ] 3H.3-06 Local Ollama text/vision + memory QA evidence.
- [ ] 3H.3-07 Update evidence log; reclassify matrix rows only with evidence.

### WP-3H.4 — Release Gate, Installer, Credentials & Owner Migration
- [ ] 3H.4-01 Collect owner evidence for `2H-09` F-07 rotation.
- [ ] 3H.4-02 Collect owner evidence for `2H-10` migration + doctor confirmation.
- [ ] 3H.4-03 `2H-11` installer build + clean-VM install/smoke/uninstall.
- [ ] 3H.4-04 `2H-12` live accounts checklist referenced.
- [ ] 3H.4-05 `2H-13` hardware/model checklist referenced.
- [ ] 3H.4-06 `2H-14` residual debt accepted/tracked.
- [ ] 3H.4-07 Full fast + slow gate green on release candidate.
- [ ] 3H.4-08 `config.json` hash unchanged; final git status clean except owner config.
- [ ] 3H.4-09 Owner sign-off on release blockers; do not close any blocker without evidence.

## 10. Progress checkpoints (update after each session)

| Date | Session | Completed | Next step | Blocker |
|---|---|---|---|---|
| 2026-12-23 | Phase 3A audit | All 8 docs + `scripts/phase3_audit.py`; committed locally | Review Phase 3A; approve start of WP-3B.1 | Owner 2H-09/2H-10 remain open; live verification prohibited in 3A |
