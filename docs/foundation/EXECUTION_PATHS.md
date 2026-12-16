# Execution Paths (Phase 2A)

Each pathway: **trigger → entry → routing/ownership → guard/confirm →
execution → result contract → state written → failure behaviour**.
Evidence cites `file:symbol`. Statuses inherit the Phase 1 registry
(`docs/feature-registry-2026-12-15.md`).

## 1. Pathway index

| # | Pathway | Trigger | Owner | Result contract |
|---|---|---|---|---|
| P1 | Voice interaction | microphone / wake word | `controller.Controller.run_once` | spoken reply; bool handled internally |
| P2 | Typed text command | GUI box, `--text`, routines dispatch | `commands.execute_command` | `True`=handled (see F-01) |
| P3 | LLM agent task (brain) | unmatched text / explicit task | `ai_brain.run_task_step` → `agent_loop._agent_loop` | outcome strings |
| P4 | Control-plane task | API/GUI task create+run | `control.executor` (+`planner`) | StepStatus/TaskStatus enums, journal |
| P5 | API tool/task call | paired device HTTP/WS | `api/app.py` middleware → plane/executor | HTTP JSON; SSE events |
| P6 | MCP tool call | external MCP client (stdio) | `mcp_server.call_tool` | MCP content shape `{"content":[{"type":"text",…}]}` |
| P7 | Chat channel command (SMS/WhatsApp/voice) | chat message (role-gated) | `channels/base.py` command worker (ex-Telegram queue, moved 2C.1 `06f7e73`) | reply text to chat; `chat_memory` |
| P8 | Scheduled routine | interval elapsed | `routines.run_due` → injected dispatch | dispatch return ignored; state timestamp |
| P9 | Learned-routine replay | chain seen ≥3× "handled" | `learned_routines.record` → replay | chain result bool |
| P10 | Coding workflow | tool `run_coding_workflow` | `coding_workflow.run_workflow` | `{ok, report}` dict → text report |
| P11 | Project manager | tool `manage_coding_project` | `project_manager.ProjectManager` | JSON dumps of result dict |
| P12 | Swarm / sub-agents | tools `spawn_parallel_agents`, `run_swarm_dag`, actor-critic | `swarm.run_sub_agent` per node | outcome **string**, `str(result)[:2000]` per call |
| P13 | Self-modification | tool `approve_and_implement_gap` | `self_evolution/auto_implementer.py` | text report; **frozen** (Phase 0) |
| P14 | Overwatch auto-click | screen rule match | `overwatch/engine.py:_do_click` via `guard.call` | log + `EVENT_OVERWATCH_ACTION` |
| P15 | Coding supervisor | *(none — unwired)* | `coding_supervisor.Workflow` | journal events; tests/`scripts/pm_proof.py` only |

## 2. Step traces

### P1/P2 — Voice & typed commands (deterministic router)
1. Trigger: `controller.run_once` (mic + wakeword) or `handle_text_command(text, origin)` (`controller.py:188`); GUI passes origin `desktop`, routines pass their dispatch.
2. `commands.parse_command` / fast-path first; deterministic handlers in
   `execute_single_command` (split across `commands.py`, `command_handlers.py`,
   `commands_desktop.py`, `commands_system.py`, `command_routines.py`,
   `command_shortcuts.py`).
3. Many handlers call tools directly (in-process), **not** via `guard.call` —
   the router is trusted because the text came from a local human/channel
   already role-gated at its edge; destructive handlers nonetheless call
   `confirm_action` (shared `AFFIRMATIVE_RE`, `confirm.py:22`).
4. Compound chains: `command_chain.split_chain` → sequential
   `execute_single_command`; Netflix profile guard (`netflix_task.profile_command_match`)
   prevents stranded fragments (Phase 0 fix).
5. Result: `ok=all(results)` where each result is "handled" (F-01);
   `learned_routines.record` fires on handled-chains.
6. Failure: handler exceptions logged; chain continues/stops per handler;
   speech side-effects often carry the real outcome to the user.

### P3 — LLM agent task
1. `ai_brain.run_task_step`: destructive-request guard + authorize thread;
   tool selection `tool_registry.select_tools()` (cap 12, desktop ordering
   rebuilt Phase 0; prompt-gated specifics).
2. `agent_loop._agent_loop`: model↔tool loop, `agent_max_steps` (15);
   repeated-call detection → `repeated_call_stopped`; budget exhaustion →
   `out_of_steps` (:984); failure → `failed` (:943).
3. Each tool call: prepare/authorizer hook (executor path) or direct
   `guard.call`; result `str()`-ified into model context.
4. State: chat memory, audit ledger (`audit.py` redact), EventBus emits.

### P4 — Control-plane task (the only durable orchestrator)
1. `planner.plan(goal)` (`planner.py:88`): LLM plan with single-step/
   deterministic shortcuts; dependencies backward-only.
2. `executor.submit(task_id)` (once-guard under RLock, thread started under
   lock — `executor.py:131`); `resume_interrupted()` with
   `MAX_RESUME_ATTEMPTS=2`, unsafe-step marking (no silent re-run of a step
   interrupted mid-effect).
3. Per step: `_call_runner` injects `authorize=self._authorizer(...)` and
   `resolve_secrets=plane.secrets.resolve` into adapters (`executor.py:638`);
   legacy adapters without cancellation fall back via `TypeError`.
4. Authorizer (`executor.py:653`): unmapped tool → **deny**; granted
   capability → allow; `waiting` → block in-turn up to approval timeout
   (`_wait_for_approvals`); plane grant then outranks guard tiers
   (`guard._plane_grant_allows`) but never hard-deny.
5. Claims: `store.claim_task` atomic SQL + lease, renew at ⅓
   (`store.py:400,411,417`); owner `pid:uuid12`.
6. Result: `TaskStatus` pending/running/waiting_approval/completed/failed/
   cancelled (`models.py:29-39`), `StepStatus` (:42), journal events
   `TASK_*`/`STEP_*` (:102-106); step outcomes trimmed into next-step context
   (`MAX_CONTEXT_CHARS`, `executor._context`).

### P5 — API
Middleware `authenticate_and_limit` (`api/app.py:278`): bearer device token
(hash-only), optional HMAC agent signature (timestamp+body, replay window;
mandatory when a request names an agent), per-device token bucket
(120/min default, store-backed, `MAX_IDENTITIES=1000`), one-time SSE tickets,
CORS off unless `api_cors_origins` set. Lifespan: auto-resume thread
(daemon, unregistered), `app_watcher.stop_all()` on shutdown.

### P6 — MCP
`call_tool` (`mcp_server.py:111`): allowlist+budget **before** work; RISKY
(capability risk HIGH/CRITICAL set) refused unless server launched
`--allow-risky` (operator-at-launch decision, not per-call); origin `mcp`
(Phase 2D: mobile-mirror block — safe runs, sensitive/destructive need a
plane/stored grant, else immediate deny; enumeration grants nothing);
taint cleared before/after; `guard.call`. Result stringified via `_as_text`.

### P7 — Chat channels (ex-Telegram)
Role per sender (`channels.peers_for` over `channel_peers`; owner-only
execution, family/guest get words); queue capped
(`MAX_QUEUED_COMMANDS`, caller told on overflow — `channels/base.py`);
worker sets the closed-enum origin per message (sms/whatsapp; voice-call
prefix → `voice_call`, unprefixed → deny-safe), chat memory context, then
`execute_command(command, auto_confirm=True)`. Confirmations: async broker
only — GUI card in-session, stored approval (app/PWA/CLI) after the 60 s
timeout. (Telegram's inline-button forwarding was removed in 2C.1.)

### P8 — Routines
`routines.run_due`: `filelock.locked(_state_path())` held across due-check +
dispatch + state write (GUI and CLI processes cannot double-run);
state committed **after** dispatch returns (crash mid-command retries —
deliberate). Dispatch injected (`main.py:423 controller.handle_text_command`;
GUI posts via `ui_queue`). Missed intervals run once (no backfill storm).

### P10 — Coding workflow
Planner LLM → file-task DAG (`coding_agents.py` role prompts are pure data);
workers under `threading.Semaphore(max(1, coding_max_parallel_agents=3))`;
failed dependency → dependent skipped with reason; test commands run as
bounded subprocesses (`run_test_command`, runner allow-list).
each task via `run_sub_agent(..., tools=coding_tools(),
prepare_call=_prepare_project_call(project_path))` — restricted to
read/write/list, anchored inside the project root (escape raises before
the tool runs). Optional
`git_auto_commit_and_push(push=False)` when `commit=True` and `ok` and not dry-run.

### P11 — Project manager
`manage_coding_project(goal, project_path, max_loops=3)` → `ProjectManager`
(single-flight `_MANAGER_LOCK`; `is_manager_busy()`), loops ≤
`_MAX_MANAGER_LOOPS=10`; stop only via guard kill switch (`_stop_requested`
reads `guard.is_killed()` — no PM-specific stop setter exists).
Delegate engines: `antigravity`/`agy` (subprocess CLI, **default**),
`opencode`, `vave_swarm`, `openclaw`; dry-run mode returns before mutation.
Audit records via `_audit_project` (origin-tagged).

### P12 — Swarm / sub-agents
`spawn_parallel_agents(task_list)` (`swarm.py:353`): parses JSON/literal
list from model output, spawns **one thread per element, no cap**, joins all (F-05; capped in 2E WP3).
`run_sub_agent` (max_steps=15): unrestricted tools unless caller passes
`tools` (`_allowed_tool_names`, :71); executes via
`guard.coerce_args` + `guard.call`, `str(result)[:2000]`;
failure detected by string heuristics (`_swarm_failed`: exact strings /
`Error:` prefix). DAG variant orders waves topologically (`topological_levels` :161).
Origin is ambient (inherited thread context) — a voice-originated swarm's
sub-agents act with voice policy.

### P13 — Self-modification (frozen)
`approve_and_implement_gap` → `auto_implementer`: gap file
(`data/capability_gaps.json`, `gaps.py:84`) → edit → tests → commit.
`self_modification_disabled()` checked at the single choke point; env
`VAVE_DISABLE_SELF_MODIFICATION` wins over `self_evolution_enabled`
(default True). Freeze implemented Phase 0, launched unset in committed
`config.json` (runtime state) — operators set the env var.

### P14 — Overwatch auto-click
RateLimiter (5/10 s) + 5 s per-rule click dedupe + kill-switch check, then
`guard.call(_do_click, _tool_name="overwatch_auto_click")` under explicit
origin `overwatch` (Phase 2D, F-03). Classified: capability
`system.input.control` (deliberately not model-offered), tier `sensitive`
(UNCLASSIFIED fallback, pinned by test), scoped safety block (safe+
sensitive allowed behind rules/limiter/kill switch; destructive denied).
Live UIA behaviour remains D-13 debt.

## 3. Orchestration ownership & nesting bounds

| Orchestrator | Max steps/loops | Parallelism bound | Nesting guard | Cancellation |
|---|---|---|---|---|
| agent_loop (P3) | 12 steps (param) | sequential | none | `should_continue` between turns/tools |
| executor (P4) | plan steps × attempts | pool ≤ `max_parallel`/task, 1 task thread | authorizer grants; checkpoint resume cap | CancelToken between calls/attempts |
| coding_workflow (P10) | `max_cycles=3`, `max_fixes=2` | Semaphore ≤3 (config) | sub-agents confined (tools+paths) | dep-failure skip; `_stop` n/a |
| ProjectManager (P11) | ≤10 loops | single-flight lock | `_MANAGER_LOCK` | kill switch only |
| swarm (P12) | 15/sub-agent | **none** | none | join-all; kill switch in guard |
| self_evolution (P13) | gap pipeline | 1 gap/call | freeze flag | n/a while frozen |
| coding_supervisor (P15) | 4-stage plan | sandbox copy | approval before apply | `threading.Event` (:253) |

**Recursion is structurally possible**: P3/P10/P12 sub-agents can invoke
`run_coding_workflow`, `manage_coding_project`, or `spawn_parallel_agents`
themselves (all are unrestricted registry tools; PM lock stops only
PM-inside-PM). The only global brakes are guard tiers/confirmations and
model behaviour. This is finding F-04 (P1) — see TARGET_ARCHITECTURE §4.

### 3a. Ownership census (2E WP1, verified against code 2026-12-16)

| Component | Request owner | Plan | Execute | Children | Retries | Cancel | Approve | Complete | Persist |
|---|---|---|---|---|---|---|---|---|---|
| Router (`commands`, via controller) | voice/desktop/routine caller | deterministic handlers | handlers via `guard.call` | learned-routine replay (effect-gated, 2C) | none (single pass; chain stops per 2C) | `Cancelled` between chained steps | guard tiers | `CommandOutcome` consumed by latency bench/CLI | config routines via tools |
| `ai_brain.ask_ai` | user utterance | — (delegates) | `fast_path` or `_agent_loop` | — | model fallback chain (`chat_with_fallback`) | propagates `Cancelled` | guard (in loop) | spoken final text (REPORTED) | `conversation_history` (memory) |
| `agent_loop._agent_loop` | `ask_ai` / executor runner | model itself (+step split) | tools via `guard.call` | **any registry tool, incl. orchestrators (F-04 vector)** | none explicit (model-driven, ≤12 steps) | `should_continue` callback | guard per tool call | model final text | action sink → router effect record (2C) |
| `Planner` (control) | task goal | LLM → steps (≤MAX_STEPS) | — | — | one-shot fallback to single step | n/a (pure) | n/a | plan returned | steps in control store (executor) |
| `TaskExecutor` | control-plane task row | Planner | runner per step (`guard`-mediated tools) | step pool threads (no contextvar propagation as of WP1) | `max_attempts` w/ effects-guard (ambiguous ⇒ stop) | `CancelToken` per task + approvals wait | plane approvals (`_wait_for_approvals`) | graph done ⇒ `complete_task`; step fail ⇒ `fail_task` | store steps/checkpoint/attempts |
| `swarm.run_sub_agent` | parent orchestrator | model itself | tools via `guard.call` (unrestricted iff `tools=None`) | **any registry tool (F-04 vector)** | none (≤15 steps) | guard kill only, per tool call | guard tiers | final text / "max steps" string | event bus status only |
| `swarm.spawn_parallel_agents` / `run_swarm_dag` | model/tool caller | caller-supplied list/DAG | sub-agents | **unbounded threads (F-05)** | none | join-all (kill via guard only) | guard tiers per sub-agent | all joined; DAG ok = all nodes ok | none |
| `swarm.run_actor_critic` | tool caller | critic loop ≤3 | sub-agents sequentially | sub-agents | critic cycles ≤3 | guard kill only | guard tiers | APPROVED verdict string | none |
| `coding_workflow.run_workflow` | tool/PM caller | `plan_work` LLM → DAG | sub-agents (confined tools+paths) | wave workers ≤Semaphore(3) | cycles ≤3 + fixes ≤2 (failed+dependents only) | dep-failure skip; no external stop | guard tiers (write=sensitive) | report ok = tasks+tests pass | stats/lessons files |
| `ProjectManager` | `manage_coding_project` tool | manager loop ≤10 | engine per task (antigravity/opencode/openclaw subprocess, else `run_workflow`) | engine tasks sequential | critique cycles within loop cap | kill switch only (`_stop_requested`) | guard tiers; PM audit | per-task status; engine result recorded as-is (D-08: silent engine fallback, WP6) | `_audit_project` records; task list in memory |
| `self_evolution` | gap store / approve call | gap → edit plan | isolated worktree edits + test gate subprocess | none (no workflow/sub-agent invocation found) | `implement_all_approved_gaps` loops ≤3 | freeze choke pre-entry | human approve-gap step | preview/apply record | worktree + gap store |
| `coding_supervisor.Workflow` | **no production caller** (tests, `scripts/pm_proof.py`) | fixed 4-stage | sandbox copy verify → plane-capability apply → git commit | none | none | `threading.Event` | control-plane capability (`CAPABILITY`) | journal status dict | journal in memory |
| Scheduler (`routines.run_due`) | config `scheduled_routines` (opt-in) | — | dispatch → GUI queue / main-loop lambda → `handle_text_command(origin="routine")` (2E WP6; was voice/desktop default) | router children | none (next interval) | kill switch in guard | routine block: safe runs, sensitive/destructive ask (unanswered ask does not run) | state timestamp after dispatch | `_state_path` timestamps (filelock) |
| External engines (`integrations/*`) | PM delegation | engine-internal | subprocess CLI (`safe_cli_command`, timeout, cwd) | engine-internal | none | timeout only | engine-internal (outside guard) | `{ok, output/error}` dict to PM | engine-internal |

### 3b. Invocation graph — BEFORE (2E WP1 census)

```text
voice/desktop ─ controller.handle_text_command(origin) ─ router ─ guard.call ─ tools
                     │                                  └─ ask_ai ─ _agent_loop ─ guard.call ─ tools ──┐
channels ────────────┘ (queue, origin per channel)                                                      │
routines (timer) ── dispatch ──► handle_text_command [origin defaults to VOICE] ──► router (as above)  │
API/plane tasks ─ TaskExecutor ─ pool.map (NO contextvar copy) ─ runner ─ _agent_loop/run_task_step ──┘
MCP ─ guard.call direct (origin mcp)
RECURSION VECTORS (unrestricted toolsets):
  _agent_loop tools ─► run_coding_workflow / manage_coding_project / spawn_parallel_agents / run_swarm_dag
  sub_agent tools (tools=None) ─► same set ─► sub_agent ─► … (bounded only by per-loop max_steps × levels)
  PM ─► delegate ─► run_workflow ─► sub_agents (confined) ; PM ─► engine subprocess (D-08 silent fallback)
LEGITIMATE NESTING: agent→swarm(1 level, confined by caller tools) · agent→workflow→sub_agents(confined)
  PM→workflow→sub_agents · executor→agent_loop(1 level) · swarm DAG waves (siblings, not nested)
```

AFTER (2E WP2–WP6 landed): every owner above enters `orchestration_scope`
under ONE root budget created at the router/executor root and shared by
reference through `spawn_thread` (executor pool workers get per-step
context copies). Same-kind orchestrator nesting is a typed cycle refusal;
mixed nesting is depth-bounded (default 4); sub-agent default toolset
excludes orchestrator tools; swarm fan-out capped
(`swarm_max_parallel`) with truncation stated in the report; scheduler
dispatched as `routine`; PM engine substitution labelled in result text
(D-08). Exhaustion surfaces as each entry's honest outcome — never a
silent reset (see ADR-0003 amendment).

## 4. Confirmation behaviour by channel (one broker, different tempos)

| Origin | Broker behaviour (`confirm.py`) | Timeout |
|---|---|---|
| voice (interactive) | spoken ask; shared `AFFIRMATIVE_RE` | listen window |
| voice (non-interactive) | stored grant? → run once; else store + toast (`--approve <id>`, `vave://` URI actions) | immediate False after storing |
| desktop/mobile | async: GUI card / phone; unanswered → stored approval | 60 s |
| sms/whatsapp/voice_call | async broker; answer stored approval in app/PWA/CLI | 60 s → stored |
| mcp | plane/stored grant, else **immediate deny** (no listener to ask; Phase 2D) | none |
| routine | no confirmation (user-created routines replay under effect rules, 2C) | — |
| executor tasks | plane approval record; step stays in-turn (`_wait_for_approvals`) | `approval_timeout` (config) |

Stored grants are consumed exactly once, matched on
`(message, tool, tier)` (`approvals.consume_grant`), and a grant approves
the *question*, not a capability — tiers re-evaluate next time.
