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

## Phase 2D implementation status (2026-12-15, ADR-0002)

Implemented: §3 closed origin enum with deny-safe unknown handling (the
ambient `voice` fallback is deleted from `guard._evaluate_policy` and the
`call_context` default is now missing `""`); explicit safety blocks for
`mcp`, `sms`, `whatsapp`, `voice_call`, `overwatch` in config defaults;
`mcp` confirmations resolve plane-grant-or-immediate-deny (no 60 s broker
stall); `overwatch_auto_click` classified (`system.input.control`) and
the engine sets origin `overwatch`; `auto_confirm` semantics corrected to
conversational-only (the injected prompt no longer claims an exception —
guard/broker were always the decision). Deviations from §3 as proposed:
`executor` is not an origin (the executor passes the *task's* origin);
`voice_call` replaces the channels worker's old `voice` prefix for voice
calls; unknown-origin policy is an inline deny-safe block in guard, not a
config entry; an origin with an operator-written safety block in config
counts as known (config is operator-trusted input); the scheduler still
enters through `handle_text_command`'s explicit `voice` default — flagged
as a known limitation for 2E, because re-labelling it `routine` would
silently widen scheduled execution to unchecked destructive tools.
§4–§9 remain Proposed for 2E–2G.

Commits: census/design `342beda`, enforcement `dfca680`, MCP `795096f`,
overwatch `3fd8535`, auto_confirm `5655aaa`, security matrix `5926fa4`.
Evidence: `tests/test_origin_isolation.py` (46 tests) plus the full
suite gate; live-condition proof (real MCP host / UIA click) remains
D-13 debt and is not claimed.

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

Closed origin enum (2D census, code-read): `voice, desktop, mobile,
routine, mcp, sms, whatsapp, voice_call, overwatch`. `telegram` removed
in 2C.1 (no producer remains; a stale config block is inert). `executor`
is not an origin — the control executor passes the task's origin through.

Authority source per origin (who may set it, and why it is trusted):

| Origin | Set by | Principal / authority |
|---|---|---|
| `voice` | controller trusted entry (`handle_text_command` default param; `process_command` when unset) | local interactive user (mic or terminal) |
| `desktop` | GUI typed-command path (`handle_text_command(origin="desktop")`) | local GUI user |
| `mobile` | control executor (`_origin_of` default; `task.origin` is never client-set — verified: no API route reads an origin field) | paired device token (`api/auth.py`) |
| `mcp` | `mcp_server` per request (`set_origin("mcp")`) | host process holding the server config; RISKY gate + budget before any tool call |
| `sms` / `whatsapp` | channels worker (`<channel>:<sender>` prefix; sender verified by gateway config) | verified external sender identity |
| `voice_call` | channels worker `voice:` prefix (renamed from `voice` in 2D) | call-platform identity |
| `routine` | `command_routines.check_routines` replay | user-created routine definition in config |
| `overwatch` | overwatch engine thread (2D) | user's own click rules + kill switch + rate limiter |

Inheritance: coding workflows, swarm, self-evolution and project manager
set no origin of their own; `spawn_thread` copies contextvars, so they
run under the *caller's* origin and can never exceed it (WP6-tested).
Background services execute no tools; their confirm fallbacks now pass
missing origin `""` (deny-safe) instead of inventing `voice`/`desktop`.

Policy + confirmation channel per origin (config `safety` blocks):

| Origin | Safe | Sensitive | Destructive | Confirmation channel |
|---|---|---|---|---|
| `voice` | allow | allow | confirm (spoken) | spoken prompt, else stored approval |
| `desktop` | allow | allow | confirm | async broker + GUI card |
| `mobile` | allow | confirm | confirm | async broker → stored approval (phone/CLI/GUI) |
| `routine` | allow | allow | allow | none (user-created; replay gated by 2C effect rules) |
| `mcp` | allow | confirm | confirm | plane grant else **immediate deny** (no broker stall) |
| `sms`/`whatsapp`/`voice_call` | allow | confirm | confirm | async broker → stored approval |
| `overwatch` | allow | allow | deny (confirm flag set, unreachable) | none beyond kill switch + rate limiter; capability `system.input.control` |
| unknown/missing | allow | confirm | confirm | async broker; missing never inherits `voice` |

Taint behaviour is origin-independent: after an untrusted read, destructive
and outward-reaching tools ask via the broker (immediate deny for `mcp`)
under every origin. Hard-deny tools and the plane capability check run
before all origin policy, for every origin, without exception.

`auto_confirm` (F-08 resolution): a conversational flag for the model
loop only — it suppresses permission *questions in chat*. It never
touched guard policy, and the Phase 2D prompt text no longer claims an
exception. Semantic authority remains: hard-deny > plane capability
grants > origin tiers > confirm broker.

## 4. Orchestration budget (original proposal; see as-implemented note below)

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

**As implemented (Phase 2E, ADR-0003 Accepted).** The dataclass sketch
above was superseded during implementation review. The live budget
(`call_context.OrchestrationBudget`) carries: depth (default 4),
child tasks (64), concurrency (8), model calls (400), tool calls (600),
retries (12), subprocesses (32), side effects (120), and an optional
root deadline (disabled by default). Defaults sit ~2–3× above the
largest legitimate chain (interactive agent → workflow → sub-agents;
PM → workflow → sub-agents; self-evolution → PM → workflow →
sub-agents at exactly depth 4) so existing workflows are unaffected;
0 disables any single limit. Counters are lock-guarded and the budget
object is shared by reference through `spawn_thread`, so children
spend from — and can never reset — the root allowance; the ancestor
stack is context-scoped and the same orchestrator kind cannot nest
inside itself (cycle refusal). Spending points: `ai_brain` model calls,
`guard.call` tool calls + sensitive/destructive side effects, executor
and coding fix-loop retries, test-command and PM-delegation
subprocesses. Refusal is typed (`BudgetExceeded` naming the resource)
and each entry maps it to its honest outcome (stopped text / `Error:` /
`ok: False` / failed task). **Deliberately absent:** token/cost
counters — no provider in this codebase reports reliable consumption,
and invented accounting would be fiction. Remote/external agents are
bounded at the controlling boundary (one subprocess spend per
delegation); what an external process does internally cannot be
metered from here and is not claimed otherwise.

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
