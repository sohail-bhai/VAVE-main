# ADR-0003: Orchestration budget; canonical orchestrators — Accepted (Phase 2E as amended below)

> **Amendment (Phase 2E, implemented).** The Proposed text below is kept
> for provenance; where it differs from the "As implemented" section,
> the implemented section governs. Status moved to Accepted on the
> basis of WP2–WP4 evidence (budget contract, scoped entries,
> propagation) plus the WP5 `coding_supervisor` decision.

## As implemented (Phase 2E)
1. **One budget per root request** (`call_context.OrchestrationBudget`):
   depth, child tasks, concurrency, model calls, tool calls, retries,
   subprocesses, side effects, optional deadline — lock-guarded,
   shared by reference through `spawn_thread`; children can never reset
   it. 0 = unlimited; defaults sit ~2–3× above the largest legitimate
   chain. No token/cost counters (no provider reports reliable
   consumption; invented accounting would be fiction). Remote engines
   are bounded at the delegation boundary (one subprocess spend each);
   what an external process does internally cannot be metered here.
2. **Typed refusal, honest outcomes.** `BudgetExceeded` names the
   resource; every entry converts it to its own honest shape (agent
   "Stopped: …", sub-agent/swarm "Error: …", workflow/PM `ok:False`,
   executor failed task) — never a silent success, retry, or reset.
3. **Cycle rule.** Orchestrator kinds {agent, swarm, coding_workflow,
   project_manager, self_evolution, executor} cannot nest inside their
   own kind; depth bound (default 4) caps mixed nesting. Sub-agents are
   not cycle-restricted (parallel siblings are legitimate) but spend
   child+concurrency slots and their default toolset excludes all
   orchestrator tools.
4. **Canonical initiators retained, now nested strategies.** Executor
   (durable), agent_loop (interactive) and coding_workflow (project
   DAG) remain the roots; PM and swarm fan-outs stay reachable as
   tools but execute as budget-scoped children (swarm capped by
   `swarm_max_parallel`, DAG waves semaphore-bounded). Router creates
   the root budget per text command. Executor pool workers inherit
   context (budget/stack/taint) via per-step context copies.
5. **`coding_supervisor` (F-11): DEFER integration, keep the tested
   module unwired.** Evidence (re-verified at 2E WP5): zero production
   callers (`tests/test_coding_supervisor.py` + `scripts/pm_proof.py`
   only). Its unique value — disposable-copy sandbox verify, then
   plane-capability apply + auto-commit — overlaps
   `self_evolution.auto_implementer` more than `coding_workflow`, whose
   sub-agents write in place incrementally; wiring the supervisor as
   `coding_workflow`'s verify gate would require a transactional
   apply redesign (whole-plan copy → reviewed diff → apply), which is
   beyond a stabilization phase. **Revisit trigger:** `coding_workflow`
   gaining transactional apply, or a second independent need for
   sandbox-verify outside self-evolution. Until then F-11 stays open
   with this decision record — deferred explicitly, not silent limbo.
   The 16 passing supervisor tests keep the option exercisable.

## Context
Eight components can initiate tool execution (AS_IS §3). Sub-agents run
unrestricted toolsets (`swarm._allowed_tool_names(None)→None`), swarm
fan-out is unbounded (`swarm.py:353`), and no depth counter exists —
agent→workflow→sub-agent→workflow recursion is structurally possible
(F-04/F-05). `coding_supervisor.Workflow` duplicates verify-then-apply
with zero production callers (F-11).

## Decision (proposed)
1. `OrchestrationBudget{depth, fanout_used, loops_used}` in
   `call_context`, propagated via `spawn_thread`; exceed → typed denial.
2. Sub-agent default toolset excludes other orchestrators; roles opt in.
3. Canonical initiators: executor (durable), agent_loop (interactive),
   coding_workflow (project DAG). PM/swarm become strategies/steps
   within that frame (PM keeps lock+audit+engines; swarm keeps DAG form,
   capped; free fan-out capped by config `swarm_max_parallel`).
4. `coding_supervisor`: retire **or** re-wire as coding_workflow's
   sandbox-verify gate — decide at 2E with pm_proof evidence; no limbo.

## Alternatives considered
- **Per-orchestrator caps only (status quo)**: rejected — recursion
  multiplies caps invisibly.
- **Remove swarm/PM features**: rejected — inventory rule: no feature
  forgotten/removed; they stay reachable, depth-bounded.

## Consequences
2E touches call_context, swarm, coding_workflow, PM. Depth-2 denial test
is the acceptance gate.
