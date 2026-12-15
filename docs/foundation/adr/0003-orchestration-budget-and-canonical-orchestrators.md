# ADR-0003: Orchestration budget; three canonical orchestrators — Proposed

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
