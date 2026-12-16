# Phase 2 Implementation Plan (2C–2G) — NOT STARTED

Written under feature freeze. **No package below begins without explicit
user approval.** Sequencing is dependency-ordered; each package ends at
the same gate: `compileall` + smoke (`VAVE_DISABLE_SELF_MODIFICATION=1`)
+ targeted tests + `scripts/run_tests.py --fast` before commit.
Context carried forward: branch `deepai-code/stabilization-baseline`,
freeze env var note, one-writer rule for shared components
(`tool_registry.py`, `tool_groups.py`, `commands.py`, `config_defaults.py`,
`guard.py`, `control/capabilities.py`, `self_evolution/`).

## 2C — Result contracts (foundation for everything else)

- **Scope:** `ToolResult` + guard normalisation (§1 contracts doc);
  `CommandOutcome` in router, `ok`=effects; learned_routines consumes
  effect-ok. Migrate the 8 None-only + 1 bool tools first.
- **Files:** `guard.py`, `commands.py`, `learned_routines.py`,
  `agent_loop.py` (adopt shared type), touched tool modules incrementally.
- **Depends on:** nothing. **Unblocks:** 2D denial semantics, 2E budgets.
- **Exit:** F-01 closed — test proves failed-effect chain not learned;
  fast suite green; registry status notes updated, no reclassification
  without evidence.
- **Rollback:** normalisation layer is additive; revert keeps old returns.

## 2D — Origin & capability tightening

- **Scope:** closed origin enum + deny-safe unknown-origin default;
  explicit `mcp` policy block (mobile-mirror + immediate plane-approval
  channel, kills 60 s stall); classify `overwatch_auto_click` (or replace
  with registered tool); `available`/`unavailable` error kind for missing
  engines (D-08: PM engine check returns typed unavailable).
- **Files:** `guard.py`, `config_defaults.py`, `confirm.py`,
  `mcp_server.py`, `overwatch/engine.py`, `project_manager/manager.py`.
- **Depends on:** 2C (denied vs error distinction).
- **Exit:** F-02, F-03, F-08 closed; contract tests: unknown origin,
  mcp-sensitive confirm latency «60 s, overwatch classification pinned.
- **Status:** implemented 2026-12-15 (`342beda`…`5926fa4`, docs WP7).
  Deviations recorded in contracts §3/ADR-0002. The plan's D-08
  typed-unavailable item was not in the 2D brief scope; carried to 2E.
- **Risk note:** tightening unknown-origin default can break any
  forgotten origin — enum must be grep-complete over `set_origin` sites
  first (mechanical list in 2A evidence; re-run at 2D start).

## 2E — Orchestration bounds & canonical pick

- **Status (2026-12-16): IMPLEMENTED (WP0–WP7) under the owner's §0C
  override for isolated local development.** Commits `19e7b83`…(2E HEAD).
  WP0: runner `VAVE_STATE_ROOT` isolation + config fingerprint (F-13),
  nonce-echo voice confirmation (F-14), learned-routine replay
  re-verified. WP1: ownership census + before-graph. WP2: shared
  `OrchestrationBudget` contract + guard/ai_brain spending. WP3:
  budget-scoped entries, cycle rule, sub-agent toolset exclusion, swarm
  caps. WP4: executor pool context propagation, deadline/cancel
  propagation, retry/subprocess budgets. WP5: ADR-0003 Accepted;
  `coding_supervisor` explicitly DEFERRED (F-11 stays open with revisit
  trigger — transactional apply in `coding_workflow`). WP6: D-08 engine
  fallback labelled; scheduler dispatched as `routine` with
  confirmation-gated sensitive/destructive defaults. WP7: §11 scenario
  tests + this documentation set + full gate. **F-04, F-05 resolved;
  F-11 deferred by recorded decision; F-07 unchanged (owner action).**
  Registry statuses unchanged by 2E (no live-proof claims); phase stops
  here — no automatic 2F.

- **Scope:** `OrchestrationBudget` in call_context + spawn propagation;
  swarm fan-out cap (config `swarm_max_parallel`, semaphore);
  sub-agent default toolset excludes orchestration tools; ADR-0003
  decision executed: coding_supervisor wired-as-sandbox-gate **or**
  retired (F-11); PM/swarm repositioned per TARGET §4.
- **Files:** `call_context.py`, `swarm.py`, `coding_workflow.py`,
  `project_manager/`, `coding_supervisor.py` (per ADR), configs.
- **Depends on:** 2C (budget denial = ToolResult.denied), 2D (origins).
- **Exit:** F-04, F-05, F-11 closed; depth-2 recursion test denies;
  oversized swarm list bounded; pm_proof/supervisor tests green or
  module retired with registry note.

## 2F — Lifecycle & state hardening

- **Scope:** register-or-exempt all B-01…B-32; bound the 5 unbounded
  queues with stated drop policies; config save filelock; JSON schema
  stamps + control.db `user_version` ladder; browser worker cancel
  token (F-10 partial: cancel + read-back verify for fill_form).
- **Files:** lifecycle consumers per service, `config.py`, stores,
  `browser/session.py`, `browser_fill_form` impl.
- **Depends on:** 2C–2E (avoid churn overlap in shared files).
- **Exit:** F-06, F-09, F-10 closed (live-site proof remains D-13);
  shutdown test joins every registered thread; migration tests with
  old-format fixtures.

## 2G — Credential consolidation & live-proof burn-down

- **Scope:** vault migration for config keys + Google tokens
  (read-once shim, doctor check), `calendar_sync` legacy path removal
  after shim window; then operator-approved live sessions for D-13
  items (phone pairing, mic/GPU speech, idle
  desktop) — each flips registry rows Unstable→Verified only with
  recorded evidence.
- **Files:** `control/secrets.py` consumers, `workspace/auth.py`,
  `calendar_sync.py`, `config.py` refs, doctor checks.
- **Depends on:** user approval for user-data migration (separate gate).
- **Exit:** F-07 closed (doctor clean on a migrated profile); D-13
  items evidenced or explicitly carried forward with owner+date.

## Cross-cutting rules for 2C–2G

- Freeze stays on (`VAVE_DISABLE_SELF_MODIFICATION=1` for all gate runs;
  the implementer itself is re-enabled only by the Phase 2 exit decision).
- No test weakened to pass; bound changes (like Phase 0's cap 10→12)
  require the same total-evidence treatment in the commit/PR text.
- README updated when commands/config keys change (repo rule);
  registry rows updated per package with `file:symbol` evidence.
- First push of the branch (still unpushed) should happen before 2C so
  GitHub CI (incl. Ubuntu xplat) observes the frozen baseline — needs
  explicit user go-ahead (push is forbidden without asking).
