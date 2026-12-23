# Technical Debt Register (Phase 2A)

Severity: **P0** blocks trust in the baseline · **P1** wrong outcomes or
unsafe defaults reachable today · **P2** bounded harm / operational pain ·
**P3** watch items. Every finding cites evidence (`file:symbol`) and the
Phase 1 registry ID it inherits. "Completion" is the test/gate that proves
the fix — mock-only proof does not count for live-condition items (D-13).

| ID | Sev | Finding | Evidence | Registry | Completion criteria |
|---|---|---|---|---|---|
| F-01 | **RESOLVED (2C)** | **Handled ≠ succeeded.** `execute_single_command` discards handler results (~30 `return True`); `execute_command` treats handled-chains as success and `learned_routines` learns from them (threshold 3). Failed effects can be taught as successful routines. | `commands.py` (now `execute_command_detailed`/`CommandOutcome`); `learned_routines.record(..., outcomes=)` effect gate; commits `8236fbd`, `21cd803` | §2 rows; D-15 family | Done: handled/effect/should_continue separated; dependent chains stop at first non-success effect (rest NOT_ATTEMPTED); failed/cancelled/blocked/dry-run/uncertain/evidence-free chains never counted (tests: `test_command_outcomes`). Historical audit: no `learned_routines.json` in worktree/state-root/main checkout; legacy entries kept, must re-earn (fixture-tested). |
| F-02 | **RESOLVED (2D)** | **Origin fallback to voice.** Origins without a policy block inherit voice (`allow_sensitive=True`). `mcp` has no block; any future origin inherits silently. Comment rationale ("person at machine") doesn't hold for stdio clients. | `guard.py:236-242`; `config_defaults.py:426+` (no mcp block) | §3 MCP rows | Done (`dfca680`, `795096f`): voice fallback deleted; unknown/missing origins deny-safe inline; explicit blocks for mcp/sms/whatsapp/voice_call/overwatch; `call_context` default missing; contract tests in `test_origin_isolation.py` (unknown ≠ voice, MCP grant-or-deny, enumeration ≠ permission). |
| F-03 | **RESOLVED (2D)** | **Unclassified pseudo-tool.** `overwatch_auto_click` is in no capability map/tier registry; rides sensitive-fallback + ambient origin. | `overwatch/engine.py:134`; `guard.py:41,93-101` | B-22 | Done (`3fd8535`): capability `system.input.control` (not model-offered), sensitive tier pinned, engine sets origin `overwatch` (scoped block, destructive denied), stray `name=` kwarg removed (every click previously TypeError'd). Live UIA remains D-13/Unverified (B-22 status unchanged). |
| F-04 | **RESOLVED (2E)** | **No orchestration depth budget.** Sub-agents run unrestricted (`_allowed_tool_names(None)→None`); agent→workflow→sub-agent→workflow recursion structurally possible. Only per-loop caps + PM single-flight lock exist. | `swarm.py:71-77`; `coding_workflow.py:647` (no tools arg); no depth counter in `call_context.py` | §10 orchestration | Done (`fa0aa67`…`7b03d8e`, ADR-0003 Accepted): `OrchestrationBudget` in `call_context` (depth/children/concurrency/model/tool/retry/subprocess/side-effects/deadline), shared by reference via `spawn_thread`; same-kind cycle refusal; sub-agent default toolset excludes orchestrator tools; every entry converts `BudgetExceeded` to its honest outcome. Tests: `test_orchestration_budget` (contract + entries + scenarios), executor propagation in `test_executor`. |
| F-05 | **RESOLVED (2E)** | **Unbounded swarm fan-out.** `spawn_parallel_agents` creates one thread per model-supplied list item, no cap, joins all. Contrast coding_workflow Semaphore(≤3 default). | `swarm.py:353-383`; `coding_workflow.py:628-631` | T-rows swarm | Done (`bde46ec`): `swarm_max_parallel` (default 4) caps `spawn_parallel_agents` with an explicit truncation note in the report; DAG waves semaphore-bounded; oversized-list and peak-concurrency tests in `test_orchestration_budget`. |
| F-06 | P2 | **RESOLVED (Phase 2F, `02c7d0a`+`d04953c`).**  **Lifecycle registration 6/32.** atexit `shutdown_all` misses most services; `controller.stop()` covers a different subset; 5 unbounded queues (speech×2, telegram, browser, notifier, gui ui_queue). | grep `register_thread` = health_sweep, overwatch, supervisor, speech_output, telegram×2, wakeword; `gui/ui_queue.py:24` | §6 B-rows | Every B-row registers with stop hook or documents exemption; queues bounded w/ drop policy; shutdown test joins all. (ADR-0004) |
| F-07 | **P0 owner-action (escalated in 2C preflight)** | **Credential exposure confirmed in Git history.** One Telegram bot token (format-real, len 46, hash-classified without printing) was committed to tracked `config.json` from `afdae0f2` (2026-09-05) and is an ancestor of `origin/main` (already pushed). Four `email_app_password` values in tracked `config.json` history (unknown-format, suspect). Current HEAD `config.json`: all sensitive keys absent; main checkout now vault-ref. Test-fixture values elsewhere are fixtures. No values were printed during triage. | git log -p classification (key+len+hash only); `git merge-base --is-ancestor afdae0f2 origin/main` = true | §7 I-rows, §12 | **Owner:** revoke/rotate the Telegram bot token (BotFather) and treat the email passwords as exposed; decide history rewrite (not done autonomously). No push of new work until owner authorizes. Local-disk plaintext (main `config.local.json` VAPID private key, root OAuth tokens — all untracked/gitignored) migrates under 2G. | **Update (2C.1):** the Telegram feature is decommissioned (ADR-0006) — integration code deleted — but the leaked token lives in pushed history, so **rotation is still required**; decommissioning does not un-expire it.
| F-08 | **RESOLVED (2D)** | **Confirm-channel warts.** `auto_confirm=True` flag on the chat-channel path (ex-Telegram; relies on origin policy downstream — still true after 2C.1 moved the worker to `channels/base.py`); MCP confirm-tier calls stall 60 s in async broker with no listener. | `channels/base.py` `_command_worker`; `confirm.py` `_ask_async_channel` | §2/§1 rows | Done (`dfca680`, `5655aaa`): MCP confirm = plane/stored grant or immediate deny (no stall, bus-attached test). auto_confirm verified conversational-only (never reaches guard/confirm); prompt text no longer claims an exception; semantics documented. Flag name retained deliberately for call-site compatibility — meaning, not name, was the hazard. |
| F-09 | P3 | **Config write race + no version stamps.** Reads mtime-coherent; saves unlocked last-writer-wins across processes; JSON stores/SQLite carry no schema version (recovery = quarantine+defaults). | `config.py:323,391`; STATE §4 | §12 | Cross-process save lock (filelock pattern exists elsewhere); version field + migration hook per store. |
| F-10 | P2 | **browser_fill_form partial** (carried from registry): text-only inputs, silent first-label match, no read-back verify, no caller cancel (120 s worker timeout abandons thread). | registry §1 row + D-01..D-04; `browser/session.py` timeout | Partial ×1 of 2 | Read-back verification + cancel token; live-site proof stays D-13 debt. |
| F-15 | P3 | **RESOLVED (Phase 2F).** Owners were test fixtures that never closed their `ControlStore`/TestClient (`tests/test_channels.py`, tracemalloc-identified) plus the API lifespan not closing its owned notifier on error paths; server now started with lifespan on and `timeout_graceful_shutdown=3`. Evidence: two consecutive full gates at `d04953c` — 3,195 tests OK (skipped=3), runner exit 0 both times, zero teardown-noise lines, zero `WinError 10054`, real config unchanged. | **Leaked socket in API-test fixtures (teardown noise).** Full gate at 2E HEAD: 3,186 tests OK (skipped=3) and real config unchanged, but runner exits 1 on teardown noise — 1 unclosed `_ProactorSocketTransport` line (full) / 2 lines incl. an unclosed `<string>:4` socket (slow half). WP0/2C.1/2D gate logs show 0 teardown lines; all tests pass in subsets without reproducing. No 2E change creates asyncio transports (threads/subprocess only) — most consistent reading: a pre-existing uvicorn/API-fixture client socket leaks and is now GC-collected mid-run (+37 tests shifted timing). Historical class: same symptom recorded 2026-11-27 (`docs/live-qa-2026-11-27.md`). | gate logs `vave-2e-final-gate*.log`, `vave-2e-slow.log`; `scripts/run_tests.py:509,653-659` | §11 gate | Fix the owning fixture to close its client transport/socket (identify via tracemalloc under runner env); gate must exit 0 without `--allow-teardown-noise`. Until then gates report both results honestly. |
| F-11 | P3 (open, decision recorded 2E WP5) | **Unwired orchestrator.** `coding_supervisor.Workflow` (sandbox-verify→approve→apply) has no production caller — tests + `scripts/pm_proof.py` only. Dead-or-duplicate with coding_workflow/PM. | grep re-verified 2E WP5: zero production callers | §10 | **DECISION (ADR-0003 amendment): DEFER integration.** Keep the tested module unwired; its sandbox-verify overlaps `self_evolution.auto_implementer` more than `coding_workflow` (which writes in place incrementally — wiring needs a transactional-apply redesign, out of stabilization scope). **Revisit trigger:** coding_workflow gains transactional apply, or a second sandbox-verify need appears. F-11 closes only when wired or retired at that trigger. |
| F-12 | P3 | **Duplicate feature-request stores.** `propose_new_feature`→`docs/plan.md` vs `record_capability_gap`→gaps store. | registry T-086/T-096 | D-06 | Canonical = record_capability_gap (Phase 1 pick); other deprecated with pointer. Docs-only + deprecation test. |
| F-13 | P2 | **Gate could write the real config.json.** Plain-TestCase API suites had no CONFIG_FILE redirect; endpoints calling `update_setting` canonicalized user settings once (observed 2026-12-16 16:31). | scripts/run_tests.py; tests/test_config_isolation.py | — | **RESOLVED (2E WP0):** runner isolates the child under a temporary `VAVE_STATE_ROOT`, fingerprints the real `config.json`/`config.local.json` before/after and fails the gate on any change; subprocess regression test pins the redirect. Verified byte-identical through the full gate. |
| F-14 | P2 | **Ambient speech could authorize sensitive voice actions.** An interactive voice confirmation accepted any affirmative from the listen window — room audio (television, another person) counted as consent for sensitive/destructive tiers. | assistant/confirm.py `_ask_voice`; tests/test_origin_isolation.py VoiceConfirmationTests | THREAT_MODEL R1 | **RESOLVED (2E WP0):** sensitive/destructive voice asks now require echoing a one-time nonce spoken with the question; safe-tier asks unchanged. |

## Inherited Phase 1 defects (unchanged, still open)

D-01…D-04 (browser_fill_form, → F-10) · D-05…D-15 as registered,
notably D-08 (antigravity availability-gated silently — PM default engine
may no-op on machines without `agy`), D-13 live-proof debt (model/VLM,
Google, Telegram/Twilio/WhatsApp/HA, mic/GPU speech, phone, idle
desktop). Phase 0 defects fixed at `670f432` (pyflakes logger, 4 silent
handlers, tool cap, Netflix guard) are **closed** and not re-listed.

## Explicitly not debt

- 8 `None`-only tools (volume/lock/notes) — counted in F-01's contract
  work, but individually harmless: success = no exception + speech.
- Clipboard history volatility — intentional.
- `coding_supervisor` sandbox pattern itself — sound design, unwired (F-11).

## Phase 2G status (local engineering acceptance; release still blocked)

- F-07 storage architecture: **partially resolved (2G)**. New managed config
  edits stage scoped encrypted rows and publish references only; legacy
  migration keeps conflicts/backups/retired residue and recovers interrupted
  writes; repair uses the same verified path; config backups (`.bak`, `.corrupt`,
  pre-import) are sanitized; Google has one token owner with no plaintext
  fallback; webhooks fail closed; ordinary `data_backup` archives exclude the
  vault key, vault rows, browser profile, OAuth files and `config.local.json`
  (credentials recover only from the encrypted `secrets_backup` bundle).
  Remaining: Google `credentials.json` client secret and legacy token files,
  web-push subscription payload storage, legacy/historical archives and logs,
  and owner review/cleanup of real plaintext residue.
- F-07 historical exposure: **unresolved** owner-controlled release blocker.
- F-09: cross-process write lock and schema versions are present; partial
  resolution stands. F-11 deferral and D-13 live-proof debt are unchanged.
  No feature status upgrades were made. See `FOUNDATION_ACCEPTANCE_REPORT.md`.

## Phase 2H Track A status (2026-12-23; candidate `bba97a1`)

- Local foundation blockers `2H-01` through `2H-08` (plus post-freeze fixes
  `6fd5ff1`, `7d8268c`, `bba97a1`) are **closed and verified** by two
  consecutive `--strict-warnings` full regression gates on `bba97a1` (`3,257`
  tests, `OK (skipped=3)`, exit `0` both times, `0` teardown/thread/resource
  warnings; owner `config.json` SHA-256 unchanged).
- Closed in Track A: API/Notifier/Executor/SSE shutdown ordering and Windows
  CPython 3.13 `ProactorEventLoop` `WinError 10054` socket-close/detach guard
  (`create_api_event_loop()`); runner `"Exception in thread "` / managed-thread
  detection and skip telemetry; `DEFAULT_CONFIG`/`SECRET_KEYS`/`homeassistant_token`
  and `check_config_drift()` alignment; `push_subscriptions.json`/`.vault`/`.bak`
  backup exclusions, `guard` hard-denies, and `EventBus`/`audit`/`ControlPlane.record`
  live vault redaction; `cloud_brain` scoped `legacy_active()`, bool rejection,
  redirect guard, and orphaned key cleanup; `ConfirmationBroker` atomic
  resolve-vs-timeout locking and GUI modal queue/overflow resync; `plane_access`
  task-bound grant isolation, `guard` non-task origin restriction + tier-deny
  supremacy, `workspace.auth` refresh-vs-disconnect generation lock, and
  `bootstrap.shutdown_runtime()` closing `_shared_store`; `tasks_common` desktop
  preservation, `tasks_apps` activation verification, and `WM_CLOSE` teardown.
- **Unchanged / deferred:** `F-07` historical exposure remains an **unresolved**
  owner-controlled P0 production release blocker (`2H-09`). Owner live profile
  migration and `WARN`→`FAIL` doctor gate (`2H-10`), packed installer / clean-VM
  cold restore (`2H-11`), live external accounts/hardware (`2H-12`, `2H-13`),
  `F-09`, `F-10`, `F-11` deferral, `F-12`, and `D-13` live-proof debt (`2H-14`)
  remain open. See `FOUNDATION_ACCEPTANCE_REPORT.md` §9.
