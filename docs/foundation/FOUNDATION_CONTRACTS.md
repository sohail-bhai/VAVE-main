# Foundation Contracts (Phase 2B — Proposed)

Normative shapes for Phase 2C–2G. Status of every contract: **Proposed**
until its implementation package lands with gate evidence. Field names are
proposed; semantics are the commitment being approved.

## Phase 2C implementation status (2026-12-15, commits `2c4be75`…`de3f6a9`)

Implemented: §1 `ActionResult` (named thus, not ToolResult) in
`assistant/execution_result.py` with status × verification axes and legacy
adapters (`from_legacy`/`from_exception`/`from_agent_outcome`); §2
`CommandOutcome` in the same module. `guard.call` keeps its raw-return
contract (compat); `guard.call_result` is the typed door and every
`guard.call` outcome mirrors into the `call_context` action sink.
`ai_brain.run_task_step_result` wraps the legacy brain API;
`run_task_step` unchanged. Router: `execute_command_detailed` +
wrapper preserving the bool (continue) contract — False only on quit.
Dependent chains stop at the first non-success effect; learned routines
require recordable (succeeded + evidence) outcomes. Deviations from the
proposals below: executor still consumes legacy string/dict returns via
the tested adapter (no flag-day); a brain `completed` reported as text
is SUCCEEDED/REPORTED, not VERIFIED (desktop-step verification exists
only inside `agent_loop`'s own dict dialect, mapped by
`from_agent_outcome`). §3–§9 remain Proposed for 2D–2G.

Migration coverage (honest): tools migrate by returning `ActionResult`
or by callers using `call_result`; today the guard sink + adaptive
normalisation cover all guard-routed calls (brain/agent/swarm/executor
tools), while handlers calling implementations directly report
"handled, evidence none" — visible as such, never upgraded.

## 1. ToolResult (replaces bool/None/str returns at the guard boundary)

```python
@dataclass(frozen=True)
class ToolResult:
    status: Literal["ok", "error", "denied"]   # denied = guard/confirm/authorizer refused BEFORE running
    summary: str        # one line, safe for speech/UI (no secrets, ≤200 chars — audit.redact rules)
    detail: str = ""    # model-facing detail; secrets already resolved-or-redacted per broker rules
    effects: tuple[str, ...] = ()  # machine-readable effect tags: "file.written", "app.launched", "message.sent"
```

Rules:
- `guard.call` normalises legacy returns during migration: `None`→ok
  (only for the 8 known side-effect tools, logged), `str`→ok+summary,
  `dict`→ok+summary from `report`/`output` key else JSON detail,
  exception→error. Normalisation is in guard, once — tools migrate
  incrementally behind it, no big-bang rewrite (144 tools).
- `denied` is distinct from `error`: models/UI must not retry denied
  calls as if they crashed. Current string prefixes ("Refused:",
  "Denied by safety guard:") become structured.
- Executor records `effects` into the step journal; learned routines
  and chains consume `status`, never `summary` text.

## 2. CommandOutcome (deterministic router)

```python
@dataclass(frozen=True)
class CommandOutcome:
    handled: bool        # router matched something
    ok: bool             # every matched handler's effect succeeded
    replies: tuple[str, ...]
```

- `execute_command` returns `CommandOutcome`; `ok=all(...)` now means
  *effects*, fixing F-01 at the source. Legacy bool callers adapt via
  `.handled` explicitly (grep-audited), never implicitly.
- `learned_routines.record` requires `ok=True` (effect), closing the
  poisoned-learning path.

## 3. Origin policy completeness

- Closed origin enum: `voice, desktop, mobile, routine, mcp, (+ channel names sms/whatsapp; `telegram` removed in 2C.1),
  executor, overwatch`.
- Each origin **must** have: policy block (allow/confirm per tier),
  confirmation channel (`spoken | gui | async | plane | none-deny`),
  taint behaviour.
- Unknown origin → **deny-safe default** (confirm destructive+sensitive,
  allow safe only) — *not* voice. `mcp` gets an explicit block mirroring
  mobile + immediate-deny confirmation (no 60 s stall, F-08).
- `overwatch_auto_click` becomes a classified tool (capability
  `desktop.click`exists-style mapping, tier sensitive, origin
  `overwatch`, confirm-channel `none-deny` beyond kill switch +
  rate limiter) or is replaced by a real registered tool (F-03).

## 4. Orchestration budget

```python
@dataclass
class OrchestrationBudget:
    depth: int = 0            # orchestrator nesting level
    fanout_used: int = 0      # cumulative spawned sub-agents this root task
    loops_used: int = 0       # PM/workflow cycles
```
- Carried in `call_context`, propagated by `spawn_thread` (B-31 exists).
- Defaults (config): depth ≤2, fanout ≤ config `swarm_max_parallel` (new,
  default 8), loops ≤ existing caps. Exceeding → `ToolResult.denied`
  with reason `orchestration budget exhausted`.
- Sub-agent default toolset **excludes** orchestration tools
  (`run_coding_workflow`, `manage_coding_project`, `spawn_parallel_agents`,
  `run_swarm_dag`); roles opt in explicitly. `run_sub_agent(tools=None)`
  stops meaning "unrestricted" (F-04).

## 5. Service lifecycle

- Every B-row service: `register_thread(name, thread, stop)` at start,
  `unregister` on stop — or a one-line exemption comment in
  RUNTIME_LIFECYCLE with reason (one-shot threads B-24/B-29/B-30 exempt).
- Queues: explicit `maxsize` + drop policy per queue
  (`drop-oldest | drop-newest | block-with-timeout`), stated in the
  owning module docstring. Speech queues drop-oldest (stale speech is
  worthless); command queues drop-newest-with-caller-told (channels queue, ex-telegram),
  precedent kept).
- `shutdown_all` join budget stays 5 s/service; services that cannot
  stop cooperatively (browser worker D-04) document abandon-as-policy
  and gain a cancel token in 2F (F-10 overlap).

## 6. State store contract

- Writes: tmp+`os.replace` (existing majority pattern) **and** a
  `"schema": N` stamp on JSON stores; reads: `store_recovery.read_json`
  quarantine semantics kept; mismatch → migrate-or-quarantine with a
  logged, user-visible note (never silent default-overwrite).
- Config saves take the shared `filelock` (pattern proven in approvals/
  routines) to close the cross-process race (F-09).
- SQLite: `PRAGMA user_version` migration ladder for control.db.

## 7. Event contract

- EventBus types stay the closed 16 (`events.py:8-24`) plus proposed
  `tool_result` (status+effeects tags, no payload secrets) and
  `budget_exhausted`. Payloads pass `audit.redact` rules at emit.
- Correlation: executor task/step ids already exist; agent-loop and
  swarm emissions gain `root_id` (budget's identity) so GUI/phone can
  group one user action's cascade. Mobile polling (0.5–2 s) tolerates
  this unchanged; WS/SSE payloads are additive-only.

## 8. Error taxonomy (cross-cutting)

`denied` (policy/confirm/budget — do not retry) · `error` (tool raised —
retryable by model judgement) · `unavailable` (dependency missing:
engine CLI, model, credential — doctor-actionable, D-08 class) ·
`cancelled` (kill switch/user stop). MCP `_error` strings map onto
these; API `error_body(code,…)` already structured — align messages.

## 9. Credential contract

- Vault is the only at-rest store for secrets: `secret://name` refs in
  config; `secrets.put(..., allowed_capabilities=...)` mandatory at
  write; resolution capability-scoped at use (exists).
- Legacy files (`token.json`, `token_workspace.json`, plaintext keys)
  migrate read-once → vault → advise/log deletion; doctor check fails
  while plaintext remains. Requires explicit user-data approval (F-07).
