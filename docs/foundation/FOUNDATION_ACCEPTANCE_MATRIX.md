# Foundation Acceptance Matrix (Phase 2A/2B exit criteria)

Phase 2A/2B is complete when every row below is satisfied by the docs in
`docs/foundation/` plus the Phase 0/1 record they cite. Implementation
rows (2C–2G) are deferred by design — this matrix approves the *plan*,
not the code.

| # | Requirement (from brief) | Evidence | Status |
|---|---|---|---|
| 1 | As-is architecture: components, dependencies, entry points, module ownership | AS_IS_ARCHITECTURE §1–2 (mermaid + ownership table) | ✅ doc |
| 2 | Execution pathways: voice, text, LLM task, control task, API, MCP, Telegram, routine, learned replay, coding workflow, PM, swarm, self-evolution, browser form D-01…D-04, GUI | EXECUTION_PATHS P1–P15 (browser form via F-10/registry Partial; GUI via P2 desktop origin) | ✅ doc |
| 3 | Orchestration ownership & nesting/bounds | EXECUTION_PATHS §3 table; AS_IS §3 | ✅ doc |
| 4 | Result/error contracts as-is (bool/None/str/dict census of 144) | AS_IS §4 (AST method + counts); F-01 | ✅ measured |
| 5 | Canonical contracts proposed | FOUNDATION_CONTRACTS §1–9; ADR-0001 | ✅ Proposed |
| 6 | State/persistence: config layers, SQLite, JSON stores, Chroma, profile, vault, volatile data | STATE_AND_PERSISTENCE §1–5 | ✅ doc |
| 7 | Runtime lifecycle for all 32 services: owner, start, stop, failure | RUNTIME_LIFECYCLE table B-01…B-32 | ✅ doc |
| 8 | Threat model: assets, actors, boundaries, controls, residuals | THREAT_MODEL §1–5; residuals → F-02…F-09 | ✅ doc |
| 9 | Technical debt register with severity + evidence + completion criteria | TECHNICAL_DEBT F-01…F-12 (+ inherited D-01…D-15) | ✅ doc |
| 10 | Duplicates identified, canonical picks proposed (not executed) | AS_IS §6; TARGET §3; ADR-0003/0005 | ✅ Proposed |
| 11 | Target architecture & principles | TARGET_ARCHITECTURE §1–5 | ✅ Proposed |
| 12 | Dependency-ordered Phase 2C–2G backlog with exit criteria & rollback | PHASE_2_IMPLEMENTATION_PLAN | ✅ doc |
| 13 | ADRs for contested decisions | adr/0001–0005 (all Proposed) | ✅ doc |
| 14 | Baseline reproducibility (Phase 0 exit carried in) | docs/stabilization-baseline-2026-12-15.md (tag `phase0-baseline-2026-12-15`, 3,082 green, startup/latency recorded) | ✅ gate |
| 15 | Feature inventory completeness (Phase 1 exit carried in) | docs/feature-registry-2026-12-15.md (457 rows reconciled) | ✅ doc |
| 16 | No production code modified in 2A/2B; no status upgraded on mock evidence; D-13 carried openly | commit scope = docs/foundation/ + stability-plan pointer only | ✅ by construction (verify at commit) |
| 17 | Stop after report; implementation only on approval | final report to user; 2C not started | ⏳ at delivery |

## Phase 2C rows (implemented 2026-12-15; commits `2c4be75`…`de3f6a9`)

| # | Requirement | Evidence | Status |
|---|---|---|---|
| 18 | Canonical result contract (ADR-0001), status ≠ evidence | `assistant/execution_result.py`; `tests/test_execution_result.py` (26) | ✅ gate |
| 19 | Guard/agent-loop propagation; blocked vs approval vs cancelled distinct | `guard.call_result`, action sink, `ai_brain.run_task_step_result`; `tests/test_execution_result_guard.py` (14) | ✅ gate |
| 20 | Router: handled ≠ succeeded; quit/continue semantics preserved | `commands.execute_command_detailed`; `tests/test_command_outcomes.py` | ✅ gate |
| 21 | Dependent-chain stop policy; NOT_ATTEMPTED tail; dry-run never success | same; WP4 scenarios incl. cancelled-after-partial, uncertain stop | ✅ gate |
| 22 | Learned routines: effect-gated; historical audit; no silent deletion | `learned_routines.record(outcomes=)`; audit found no records on this machine; legacy re-earn fixture test | ✅ gate |
| 23 | Census reconciled to exactly 144 (mutually exclusive) | 111 str / 22 mixed / 8 none / 2 dict / 1 bool (3 manual resolutions named) | ✅ measured |
| 24 | Full gate + smoke at 2C HEAD | full `run_tests.py` 3,140 ran (3,082 baseline + 58 new): 1 environment-contained failure (`test_workspace_start…`, passes isolated+module-paired; Phase 0 classification standard); smoke 11/11 with freeze env | ✅ gate* |
| 25 | F-07 preflight triage (no values printed) | TECHNICAL_DEBT F-07 escalated: format-real Telegram token in pushed history (`afdae0f2` ∈ origin/main) → owner rotation; HEAD clean | ⚠️ owner action |

\* The one full-gate failure is the same class Phase 0 classified
"environment-contained": it passes in isolation and paired-module runs
on this machine; no 2C code path touches workspace-start beyond the
restored `_evaluate_policy` seam (byte-identical returns).

## Phase 2C.1 rows (Telegram decommissioned 2026-12-15; commits `06f7e73`, `90b9244`, `e99a7dc`, `7c19980`)

| # | Requirement | Evidence | Status |
|---|---|---|---|
| 26 | Dependency audit: every Telegram touchpoint classified | `TELEGRAM_PARITY.md` §1 (84 files / 764 hits pre-removal) | ✅ measured |
| 27 | Shared infra preserved (policy, approvals, remote exec, pairing, file handoff, emergency stop, vault, other channels) | channels refactor `06f7e73`; removals `90b9244`; suites green (see gate row) | ✅ gate |
| 28 | Parity matrix recorded; gaps not implemented | `TELEGRAM_PARITY.md` §2–§3 (8 recorded gaps) | ✅ docs |
| 29 | Config migration safety: old profiles load; legacy keys scrubbed | defaults shrink only; scrub lists retained; `test_config_contract` green | ✅ gate |
| 30 | Tests: telegram-only removed (documented), shared preserved/retargeted | `e99a7dc` message enumerates every deletion/retarget | ✅ gate |
| 31 | Counts reconciled | tools 142, capabilities 143, keys 150, endpoints 117, services 30 (`TELEGRAM_PARITY.md` §4) | ✅ measured |
| 32 | F-07 token still owed after decommission | TECHNICAL_DEBT F-07 update; ADR-0006 migration section | ⚠️ owner action |

## Phase 2D rows (implemented 2026-12-15; commits `342beda`, `dfca680`, `795096f`, `3fd8535`, `5655aaa`, `5926fa4`)

| # | Requirement | Evidence | Status |
|---|---|---|---|
| 33 | Closed origin enum; unknown/missing deny-safe; no voice inheritance | `call_context.KNOWN_ORIGINS` (default ""), guard inline deny-safe block, config blocks ×9; `test_origin_isolation` UnknownOrigin + ProducerCensus (source-scan) | ✅ gate |
| 34 | MCP explicit policy (F-02): enumeration ≠ permission; grant-or-immediate-deny | broker mcp branch; `McpOriginPolicyTests` incl. bus-attached no-stall bound | ✅ gate |
| 35 | Overwatch scoped authority (F-03): capability, origin, rules/limiter/kill scope | `system.input.control` (not model-offered); engine origin `overwatch`; `OverwatchScopeTests`. Live UIA click still D-13 — fixture evidence only | ✅ gate* |
| 36 | auto_confirm semantics honest (F-08): conversational only | agent_loop/ai_brain docs + prompt rewrite; `AutoConfirmSemanticsTests` (sms destructive still gated, hard-deny supremacy) | ✅ gate |
| 37 | Approvals: single-use under race, tool+tier binding, expiry after restart | `approvals._prune` tier-preservation fix (found by suite); `ApprovalBindingTests` | ✅ gate |
| 38 | Concurrency/inheritance/taint/kill-switch/API-spoof + positive controls | `ConcurrencyAndInheritanceTests`, `TaintAuthorityTests`, `KillSwitchRevocationTests`, `ApiOriginSpoofTests`, `AuthorizedOperationsTests` (API auth edges: `test_api_auth`) | ✅ gate |
| 39 | Full gate + smoke at 2D HEAD | 3,142 ran, OK (skipped=3), 725 s single-process; `--fast` 2,557 OK (skipped=3) 496 s; `--slow` subset green via full gate after one origin-token test fix; smoke 11/11 (freeze env) | ✅ gate |
| 40 | F-07 owner action unchanged (token rotation in pushed history) | TECHNICAL_DEBT F-07; no 2D change | ⚠️ owner action |

## Phase 2E rows (implemented 2026-12-16, isolated local development under owner §0C override; commits `19e7b83`…`ecbf3ce` + WP7)

| # | Requirement | Evidence | Status |
|---|---|---|---|
| 41 | Shared `OrchestrationBudget`: depth/children/concurrency/model/tool/retry/subprocess/side-effects/deadline; children inherit, never reset; typed refusal | `call_context.OrchestrationBudget`; `tests/test_orchestration_budget.py` contract tests (atomicity under threads, spawn inheritance, non-reset) | ✅ gate |
| 42 | Recursion controls: same-kind cycle refusal (direct + indirect), depth bound, legitimate deepest chain admitted | `orchestration_scope` cycle/depth; scenario tests (agent↔workflow indirect, self_evolution→PM→workflow→sub_agent at depth 4) | ✅ gate |
| 43 | Sub-agent default toolset excludes orchestrator tools; explicit toolsets unchanged | `swarm._allowed_tool_names(None)` minus `ORCHESTRATOR_TOOL_NAMES`; entry tests | ✅ gate |
| 44 | Swarm bounds: `spawn_parallel_agents` capped (`swarm_max_parallel`, default 4) with truncation stated in report; DAG waves semaphore-bounded (peak-concurrency test) | `swarm._swarm_max_parallel`; `SwarmCapTests`, DAG scenario | ✅ gate |
| 45 | Cancellation/deadline propagation: executor pool context copies (origin/taint/budget/stack), step deadline stop without retry, sub-agent + agent-loop deadline/cancel stops, subprocess timeout capped by deadline | `executor._run_graph` per-step `base_ctx.copy().run`; `BudgetPropagationTests`; deadline scenarios | ✅ gate |
| 46 | Honesty: budget exhaustion is each entry's honest outcome (never silent success/reset); PM engine substitution labelled `[engine unavailable]`/`[engine diverted]` (D-08); scheduler under `routine` origin with confirmation-gated defaults | WP3 wrappers; `test_project_manager` fallback tests; `test_origin_isolation` routine tests; GUI/main dispatch origin | ✅ gate |
| 47 | Consolidation decision (F-11): `coding_supervisor` DEFERRED with evidence + revisit trigger, not silent limbo; F-04/F-05 resolved | ADR-0003 amendment (Accepted); TECHNICAL_DEBT F-04/F-05 RESOLVED (2E), F-11 decision record; zero-production-caller grep re-verified | ✅ docs |
| 48 | Full gate + isolated smoke at 2E HEAD; real config fingerprint unchanged | run recorded in 2E final report (gate OK skipped=3; smoke 11/11 under isolated `VAVE_STATE_ROOT`) | ✅ gate |
| 49 | F-07 unchanged: rotation NOT confirmed; local dev only; no push | owner §0C override scope; TECHNICAL_DEBT F-07 | ⚠️ owner action |

## Phase 2G rows (credential consolidation, 2026-12-17/18; local engineering acceptance)

| # | Requirement | Evidence | Status |
|---|---|---|---|
| 50 | Scoped vault primitives: serialized key bootstrap, exclusive create, compare-and-insert, distinct missing/corrupt/denied errors | `assistant/control/secrets.py`, `store.py`; `tests/test_secrets.py`; `tests/test_phase2g_credentials.py` (`test_compare_insert_is_atomic_across_independent_connections`, `test_missing_key_does_not_replace_existing_vault`) | ✅ gate |
| 51 | Legacy config migration: explicit, conflict-preserving, recoverable; verified reference before source scrub; sanitized `.bak`/`.corrupt`/pre-import backups | `assistant/credential_migration.py`, `config.py`; `tests/test_phase2g_credentials.py` (12 migration tests), `test_config_contract` repair test | ✅ gate |
| 52 | Cloud cutover adapter: single key cleared only after map write; refs resolved scoped; provider identity preserved | `assistant/cloud_brain.py`; `tests/test_cloud_brain.py` (failed map write, scoped refs) | ✅ gate |
| 53 | Remaining consumers: mail, Git, Home Assistant, remote, channels, ntfy, push VAPID, agent-loop resolver signature | per-file scoped resolution; `tests/test_phase2g_credentials.py` consumer test; module suites green | ⚠️ partial (web-push subscription payloads remain file-based) |
| 54 | Google Workspace owns OAuth; no plaintext token write; verified-copy migration; disconnect blocks reuse | `assistant/workspace/auth.py`, `calendar_sync.py`; `tests/test_phase2g_credentials.py`, `test_workspace_auth`, `test_workspace_gateway` | ⚠️ partial (`credentials.json` remains legacy file) |
| 55 | Provider webhooks fail closed: Twilio signature, duplicate-form refusal, WhatsApp raw-body HMAC, disabled channels reject | `assistant/api/app.py`, channels; `tests/test_channels.py` | ✅ gate |
| 56 | Backup boundaries: ordinary archive excludes vault key/rows/browser profile/OAuth files/local config; encrypted bundle restores refs, not plaintext | `assistant/data_backup.py`, `secrets_backup.py`, `settings_transfer.py`; `tests/test_backup_publish.py`, `test_backup_restore_drill.py`, `test_secrets_backup.py`, `test_phase2g_credentials.py` BackupBoundaryTests | ✅ gate |
| 57 | Explicit migration intent on API: bare call previews with empty `moved`; apply only with `{"apply": true}` | `assistant/api/routes_agents.py`; `tests/test_api_route_surface.py`, `test_api*.py` | ✅ gate |
| 58 | Counts reconciled: 142 tools, 144 tool mappings (2 mapping-only), 52 catalog entries, 161 default config keys, 117 endpoints | re-measured AST/import census; `test_report_architecture`, `test_tool_schemas`, `test_api_route_surface` | ✅ measured |
| 59 | Queue concurrency guard: 100 simultaneous producers never exceed cap | `QueueCapacityTests` in `tests/test_phase2g_credentials.py` | ✅ gate |
| 60 | Focused gate + full suite + smoke on committed candidate; owner config unchanged | see `FOUNDATION_ACCEPTANCE_REPORT.md` | ✅ gate* |
| 61 | F-07 historical exposure | owner action only; not resolved by 2G | ⚠️ owner action |

\* Local Windows worktree, not a sealed disconnected VM; one full run on the
committed candidate. Open partial rows (L1, L3, L5, L6, L8, L9, L10, L11) are
recorded in `PHASE_2G_TODO.md` §8.

## Phase 2H Track A rows (local foundation closure, 2026-12-23; candidate `bba97a1`)

| # | Requirement | Evidence | Status |
|---|---|---|---|
| 62 | `2H-01` API/Notifier/Executor lifecycle shutdown & Windows SSE drain | `1b30325`; `ControlStore.on_close`, `TaskExecutor.shutdown`, `ShutdownSignal`, `lifespan="on"` in `tests/test_mobile_pwa.py` (no `SelectorEventLoop`/`gc.get_objects()` mask) | ✅ gate |
| 63 | `2H-02` Background thread exception & managed-thread teardown detection | `75b38bc`; `TEARDOWN_MARKERS` checks `"Exception in thread "` & `"Leftover managed threads:"`; `lifecycle.active_names()` + `atexit` check; `tests/test_test_runner.py` | ✅ gate |
| 64 | `2H-03` Secret/config census, drift checks & Home Assistant key alignment | `3e31741`; `openai_api_key`/`anthropic_api_key` retired, active `github_*`/`gitlab_*`/`homeassistant_token` defaults added, `home._token()`, `check_config_drift()` aligned with `doctor.repair()` | ✅ gate |
| 65 | `2H-04` Backup exclusions, hard-deny guard & EventBus redaction | `936163e`; `push_subscriptions.json`/`.vault`/`.bak`/`.corrupt` excluded from `data_backup`; `guard` read/write/exfil hard-denies expanded; `EventBus.emit` scrubs via `audit` + `secrets.redact_if_initialized` | ✅ gate |
| 66 | `2H-05` `cloud_brain` hardening & redirect POST-drain test hygiene | `55f9e9d`, `bba97a1`; `_number` bool rejection, scoped `legacy_active()`, orphaned `set_key` row deletion, `_CloudRedirectHandler` blocking downgrades/metadata/private redirects & stripping cross-origin `Authorization`; 25/25 redirect stress pass | ✅ gate |
| 67 | `2H-06` Confirmation resolve-vs-timeout atomicity & GUI modal queue/resync | `b11a2eb`; atomic `{queue, state, approved}` lock in `confirm.py`, `ApprovalModal.dismiss_remote`, FIFO `_approval_queue`, `_reconcile_pending_confirms()`; barrier + headless GUI tests | ✅ gate |
| 68 | `2H-07` Cross-phase grant scoping, auth race lock, vault shutdown & canary sweep | `29293d8`; `plane_access.check()` task-id isolation, `guard` `_NON_TASK_GRANT_ORIGINS` + explicit tier-deny supremacy, `workspace.auth` `_auth_generation` lock, `bootstrap.shutdown_runtime()` calls `secrets.reset_shared_store()`, `audit`/`ControlPlane.record` live vault redaction | ✅ gate |
| 69 | `2H-08` Desktop preservation, Notepad polling/`WM_CLOSE` & runner skip telemetry | `2d61e83`; `_ensure_com()` preserves thread desktop & closes `hdesk`, `open_app` checks `activate_window()` return, `WM_CLOSE` teardown, `_is_input_desktop()` honest skip, runner `-v` + `skipped_tests()` in output & `test_history.json` | ✅ gate* |
| 70 | Post-freeze Gate #1 regressions & Windows Proactor `WinError 10054` socket leak fix | `6fd5ff1` (9 Gate #1 fixes: `routes_events` logging, unbound modal calls, fake `.pid`, `-v` argv), `7d8268c` (`create_api_event_loop()` guarding `_call_connection_lost` on RST across `LocalServer`, `app.py`, `test_mobile_pwa.py`) | ✅ gate |
| 71 | Dual consecutive `--strict-warnings` full gate + compile/version/lock/smoke on `bba97a1` | Gate #1: `3257` tests in `653.469s`, `OK (skipped=3)`, exit `0`, `0` noise; Gate #2: `3257` tests in `663.403s`, `OK (skipped=3)`, exit `0`, `0` noise; `compileall`, `check_version.py` (`1.8.0`), `lock_requirements.py --check` (`44 packages`), isolated smoke `11/11` exit `0`; `config.json` SHA-256 unchanged (`b0bc0f15...ea0942`) | ✅ gate |
| 72 | Track B (`2H-09` `F-07`, `2H-10`), Track C (`2H-11` installer/VM, `2H-12`, `2H-13`), Track D (`2H-14`) | Explicitly deferred; `F-07` historical exposure remains owner-blocked P0 release blocker; live integrations/hardware/installer not executed | ⚠️ deferred / owner action |

\* All 3 skips in row 71 were enumerated verbatim by `scripts/run_tests.py`: `tests.test_netflix_playback.NetflixPlaybackTests.test_real_model_chooses_between_eligible_titles_after_navigation` (`run via the live desktop gate`) and both real-window `NotepadWorkflowTests` (`real-window Notepad test requires the interactive input desktop; current thread desktop is isolated`).

## Verification run for this documentation drop

- `python -m compileall -q main.py assistant gui vave_gui.py` — docs only,
  but run to keep the gate honest.
- Doc-consistency tests: `test_readme_sync`, `test_report_architecture`,
  `test_config_contract`, `test_tool_schemas` (targeted, fast).
- `python main.py --smoke-test` with `VAVE_DISABLE_SELF_MODIFICATION=1` under an isolated `VAVE_STATE_ROOT` (Phase 2E rule).
- Mechanical re-checks cited in findings were re-runnable greps/AST scans;
  scripts under `%TEMP%\vave-phase2-*` (kept out of the repo by design).
