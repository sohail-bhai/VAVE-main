# Target Architecture (Phase 2B — proposal, no code changed)

Principles first, then canonical decisions. Every decision maps to a
finding (TECHNICAL_DEBT F-##) and an ADR in `adr/`. Nothing here is
implemented; Phase 2C does not start without approval.

## 1. Principles

1. **One door, typed results.** Every model-initiated tool call passes
   `guard.call` and returns a `ToolResult` — never bare bool/str/None.
   The agent loop's outcome model already exists; it becomes the shared
   contract instead of a local dialect. (F-01, ADR-0001)
2. **"Handled" is not an outcome.** Routing (did we match?) and effect
   (did it work?) are separate fields. Chains, learned routines, and
   UI status consume *effect*; only the router consumes *handled*.
3. **Origins are explicit and deny-safe.** A new execution origin must
   declare its policy block and confirmation channel, or it gets the
   most restrictive default — never voice's. (F-02, ADR-0002)
4. **Orchestration is a budgeted resource.** Depth, fan-out, and loop
   counts draw from one counter propagated through `call_context`;
   exceeding budget is a typed denial, not a hang. (F-04/F-05, ADR-0003)
5. **Every service registers its lifecycle.** Thread + stop hook in the
   existing `reliability/lifecycle` registry, or a documented exemption.
   Bounded queues everywhere with a stated drop policy. (F-06, ADR-0004)
6. **Credentials live in the vault.** Config holds `secret://` refs;
   legacy plaintext stores migrate once, doctor-verified. (F-07, ADR-0005)
7. **Reuse proven mechanisms.** Claims/leases, filelock approvals,
   verify-then-publish backup, tmp+replace stores, MCP budget-before-run,
   executor authorizer, routines filelock — kept as-is. The target adds
   contracts *around* them, it does not replace them.
8. **Docs and registry stay law.** Feature statuses change only with
   gate evidence; ADRs record each contested pick with its loser named.

## 2. Canonical contracts (detail in FOUNDATION_CONTRACTS.md)

| Contract | Canonical shape | Replaces |
|---|---|---|
| Tool result | `ToolResult{status: ok/error/denied, summary, detail, effects[]}` | bool/None/str soup (144 tools; 8 None-only, 1 bool, 36 mixed) |
| Command outcome | `CommandOutcome{handled, ok, replies[]}` | `True`=handled (commands layer) |
| Step outcome | executor `StepStatus` + outcome text (existing) | actor-critic string heuristics |
| Origin policy | closed enum + per-origin block; unknown → deny-safe | voice fallback |
| Orchestration budget | `OrchestrationBudget{depth, fanout, loops}` in call_context | per-loop ad-hoc caps |
| Service lifecycle | register-or-exempt + bounded queue + drop policy | 6/32 registration |
| Store writes | tmp+replace + schema version + quarantine (existing recovery) | versionless JSON |
| Confirmation | broker unchanged; MCP gets plane-approval channel | 60 s stall (F-08) |

## 3. Component decisions (duplicate resolution — proposals)

| Area | Canonical | Retired/deprecated | Rationale |
|---|---|---|---|
| Orchestration (project work) | `coding_workflow` (bounded DAG, dep-gating, semaphore) | `coding_supervisor.Workflow` unwired → retire into coding_workflow's verify stage, or wire as its sandbox gate | coding_workflow is tooled, tested, bounded; supervisor duplicates verify-then-apply with no caller (F-11) |
| Orchestration (parallel research) | `swarm.run_swarm_dag` (topological waves) | `spawn_parallel_agents` free fan-out → capped wrapper or removed | DAG form has dependency semantics; free fan-out is the unbounded risk (F-05) |
| Orchestration (external engines) | `project_manager` (single-flight, audits, dry-run) | — (keep; fix D-08 silent `agy` absence → explicit engine-unavailable result) | Only orchestrator with lock + audit + engine dispatch |
| Self-change | `self_evolution` (frozen) | `propose_new_feature`→plan.md deprecated (F-12) | gated, queryable, frozen-write store wins |
| Google auth | `workspace/auth.py` single stack → vault-migrated tokens | `calendar_sync.py` legacy root-token read → migration shim then delete | one credential path (F-07) |
| Brain loop | `agent_loop` outcomes promoted to shared contract | swarm `_swarm_failed` string matching | typed beats textual (F-01) |

## 4. Orchestration ownership in target

Exactly three orchestrators may *initiate* tool execution, each behind
the budget contract: **executor** (durable tasks, plane-managed),
**agent_loop** (interactive brain tasks), and **coding_workflow**
(project DAGs). PM/swarm become *strategies inside* coding_workflow or
executor steps, not free-standing tool-level entry points — or remain
tools but draw depth from the shared budget and cannot recursively
spawn orchestrators past depth 1 (sub-agent toolsets exclude
orchestration tools by default; opt-in per role). This kills the
recursion class (F-04) without removing any feature: every current
capability remains reachable, just depth-bounded.

*Status (Phase 2E): implemented in the "remain tools but depth-bounded"
form — PM and swarm entry points are budget-scoped children under the
router/executor root (ADR-0003 Accepted). `coding_supervisor` remains
unwired by explicit deferral (F-11, revisit trigger recorded there).*

## 5. What does not change

Safety layer files (`guard/confirm/audit/overwatch`) keep their roles;
hard-deny invariants stay non-overridable; `files.resolve()` stays the
only path door; GUI stays CustomTkinter main-thread via EventBus;
no new frameworks. Phase 2C–2G sequence and gates:
`PHASE_2_IMPLEMENTATION_PLAN.md`.
