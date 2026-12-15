# VAVE — As-Is Architecture (Phase 2A)

> **Telegram decommissioned (Phase 2C.1, ADR-0006):** the Telegram rows,
> diagram nodes and counts below describe the freeze snapshot and are
> retained as history. Current state: no `assistant/telegram_*` modules,
> 142 tools, 143 capabilities, 150 config keys, 30 operational services.
> The chat-channel queue/gate/reminder firing now lives in
> `assistant/channels/base.py`; see `docs/foundation/TELEGRAM_PARITY.md`.

Status: **audit, no code changed.** Baseline: `deepai-code/stabilization-baseline`
at commit `0697630` (Phase 0 fixes `670f432`, baseline `41593ec`, registry
`0697630`). Feature inventory: `docs/feature-registry-2026-12-15.md` (457 rows).
Measured baseline (tests/startup/latency): `docs/stabilization-baseline-2026-12-15.md`.

Every claim below cites `file:symbol` or a registry ID. Where evidence was
mechanical (AST/grep), the method is named. Nothing here is classified from
existence alone — statuses are inherited from the Phase 1 registry, which
required gate-exercised behaviour for "Verified".

## 1. Component map

```mermaid
flowchart TB
    subgraph entry["Entry points (processes)"]
        voice["main.py voice loop<br/>controller.Controller"]
        gui["vave_gui.py / gui/app.py<br/>CustomTkinter dashboard"]
        api["assistant/api/server.py<br/>FastAPI + uvicorn"]
        mcp["assistant/mcp_server.py<br/>MCP stdio server"]
        cli["main.py --text/--once/--approvals<br/>scripts/*"]
    end
    subgraph core["Conversation core (in-process, per entry point)"]
        commands["assistant/commands.py<br/>execute_command / execute_single_command<br/>deterministic router + chains"]
        brain["assistant/ai_brain.py run_task_step<br/>+ assistant/agent_loop.py _agent_loop"]
        tools["144 tools<br/>assistant/tool_registry.py AVAILABLE_FUNCTIONS"]
        guard["assistant/guard.py guard.call<br/>tiers, hard-deny, taint, plane grants"]
        confirm["assistant/confirm.py ConfirmationBroker<br/>voice ask / async 60 s / stored approvals"]
    end
    subgraph plane["Control plane (assistant/control/, assistant/api/)"]
        service["service.py ControlPlane<br/>tasks, steps, capabilities, secrets"]
        store["store.py SQLite WAL control.db<br/>claims, leases, devices, agents"]
        executor["executor.py Executor<br/>submit threads, authorizer, resume"]
        planner["planner.py LLM step planner"]
        notifier["notifier.py delivery loop<br/>Telegram / WebPush / ntfy"]
    end
    subgraph orch["Orchestrators (alternative execution owners)"]
        cw["coding_workflow.py<br/>planner DAG, Semaphore ≤ config (3)"]
        swarm["swarm.py<br/>spawn_parallel_agents (unbounded),<br/>run_swarm_dag, actor-critic, run_sub_agent"]
        pm["project_manager/manager.py<br/>ProjectManager, _MANAGER_LOCK, ≤10 loops"]
        sup["coding_supervisor.py Workflow<br/>sandbox-verify→approve→apply (UNWIRED)"]
        sevo["self_evolution/auto_implementer.py<br/>gap→edit→test→commit (frozen)"]
    end
    subgraph state["State (paths.data_root() unless noted)"]
        cfg["config.json + config.local.json<br/>assistant/config.py mtime cache"]
        jsons["~20 JSON stores, tmp+os.replace<br/>approvals, routines, push subs, …"]
        chroma["chroma_db/ (memory.py PersistentClient)"]
        prof["browser_profile/ (persistent context)"]
        vault["secret.key + secrets table in control.db"]
        gtok["token_workspace.json / token.json<br/>credentials.json (PROJECT ROOT)"]
    end
    tg["Telegram long-poll<br/>telegram_sync + telegram_worker"]
    rn["Mobile PWA /m + React Native<br/>mobile/ (poll 0.5–2 s + WS)"]

    voice --> commands & brain
    gui --> commands & brain
    api --> plane
    mcp --> tools
    cli --> commands
    tg --> commands
    rn --> api
    brain --> tools
    commands --> tools
    tools --> guard --> confirm
    plane --> tools
    cw & swarm & pm & sup & sevo --> tools
    orch_note["All orchestrators re-enter the same<br/>tool implementations, usually via guard.call"]
    state -.read/write.- core & plane & orch
```

## 2. Module ownership (what actually owns what)

| Concern | Owner (file:symbol) | Notes |
|---|---|---|
| Voice loop | `assistant/controller.py:Controller.run_forever/run_once`; started by `main.py` | Wake-word resume after each turn; `stop()` stops wakeword/telegram/idle/clipboard manually (subset of services). |
| Deterministic routing | `assistant/commands.py:execute_command`, `execute_single_command` (~30 `return True` = "handled") | Result of the handler is discarded; see EXECUTION_PATHS §2 and finding F-01. |
| LLM task loop | `assistant/ai_brain.py:run_task_step` → `assistant/agent_loop.py:_agent_loop` | Outcome strings `completed/failed/error/repeated_call_stopped/out_of_steps` (`agent_loop.py:559,943,984`); `agent_max_steps` default 15 here, 12 in the `agent_loop.py:126` signature default. |
| Tool registry | `assistant/tool_registry.py:AVAILABLE_FUNCTIONS` (144), `select_tools()` cap 12, `assistant/tool_groups.py:MAX_TOOLS_PER_CALL=12` | Lazy `__import__` for heavy orchestrators (registry:209 area). |
| Safety gate | `assistant/guard.py:647` — `call()` (:404), `_evaluate_policy` (:230), `_is_hard_denied` (:173), taint forcing (:260), plane-grant outrank (:297 `_plane_grant_allows`) | Hard-deny beats everything incl. confirmation. Unknown origin falls back to **voice** policy (:236-242). Unknown tool tier = `UNCLASSIFIED_TIER="sensitive"` (:41,:93-101). |
| Confirmation | `assistant/confirm.py:ConfirmationBroker` (294 lines) | voice = spoken ask or store+toast; async channels wait `WAIT_SECONDS=60` then store in `data/pending_approvals.json`; shared `AFFIRMATIVE_RE`. |
| Control plane | `assistant/control/service.py`, `store.py`, `executor.py`, `planner.py`, `capabilities.py`, `secrets.py` | Executor authorizer denies unmapped tools (`executor.py:653`); grants flow via `request_capability` with in-turn wait (`_wait_for_approvals`). |
| HTTP API | `assistant/api/app.py:create_app` (:145), middleware `authenticate_and_limit` (:278); routes split `routes_*.py` (117 endpoints, registry §3) | Paired-device bearer tokens (hash-only storage, `api/auth.py`), HMAC agent signatures with replay window, one-time SSE tickets, CORS default-off opt-in (`api_cors_origins`), rate limit 120/min/device. |
| MCP | `assistant/mcp_server.py:call_tool` (:111) | Allowlist+budget first, RISKY refused unless server started `--allow-risky`, origin `mcp`, same `guard.call`. |
| Telegram | `assistant/telegram_sync.py:_command_worker` (:325), `telegram_worker.py` — **removed 2C.1; see ADR-0006** | Per-chat role gate; `execute_command(command, auto_confirm=True)` (:345); origin `telegram` or `channel:chat`. |
| Browser | `assistant/browser/session.py:_BrowserThread` (120 s timeout, thread abandoned → relaunch, registry D-04), persistent profile `data_root()/browser_profile` (:28,:207) | Playwright timeout 20 s; `MAX_ELEMENTS=60`. |
| Coding orchestration | `coding_workflow.py` (Semaphore from `coding_max_parallel_agents`, default 3, :628-631), `swarm.py:spawn_parallel_agents` (:353, **unbounded threads**), `project_manager/manager.py` (single-flight `_MANAGER_LOCK`, `_MAX_MANAGER_LOOPS=10`, stop = guard kill switch via `_stop_requested` :25), `coding_supervisor.py:Workflow` (sandbox-verify, **no production caller** — tests + `scripts/pm_proof.py` only) | Ownership is contested: 4+ orchestrators can each drive the same tools. See EXECUTION_PATHS §3, F-04/F-05. |
| Self-modification | `assistant/self_evolution/auto_implementer.py:self_modification_disabled()` | Frozen by default in stabilization (`self_evolution_enabled=True` default, env `VAVE_DISABLE_SELF_MODIFICATION` wins). No scheduler exists — registry B-32 corrected: on-demand via tools/GUI only. |
| Events | `assistant/events.py:EventBus` (91 lines, `queue.Queue(maxsize=2000)`, 16 event types :8-24) | GUI consumes via `gui/ui_queue.py` poll-drain (100/poll, **unbounded** queue). |

## 3. Execution ownership — the central as-is fact

There is **no single orchestrator**. At least eight distinct components can
initiate tool execution, each with its own loop, bounds, and result contract
(full traces in `EXECUTION_PATHS.md`):

1. `commands.execute_command` (deterministic router; bool "handled")
2. `ai_brain.run_task_step` / `agent_loop._agent_loop` (model loop; outcome strings)
3. `control.executor` + `control.planner` (durable tasks; authorizer grants)
4. `coding_workflow.run_workflow` (DAG; semaphore-bounded)
5. `swarm.spawn_parallel_agents` / `run_swarm_dag` / actor-critic (unbounded threads; `run_sub_agent` loop, `max_steps=15`)
6. `project_manager.ProjectManager.run_managed_project` (engine dispatch: antigravity `agy` CLI / opencode / vave_swarm / openclaw subprocesses)
7. `self_evolution.auto_implementer` (gap→edit→test→commit; frozen)
8. `coding_supervisor.Workflow` (sandbox-verify→approve→apply; **unwired**)

Orchestrators nest freely: every one of them is itself a tool in
`AVAILABLE_FUNCTIONS`, and `swarm.run_sub_agent` executes any tool
(`_allowed_tool_names(None) → None` = unrestricted, `swarm.py:71-77`)
through `guard.call` with the **ambient origin** inherited from the spawning
thread (`swarm.py:126-138`). No global orchestration-depth counter exists
(searched `call_context.py`, `agent_loop.py`: only `guard.dry_run_active()`).
Bounds are per-loop only: agent steps ≤15, PM loops ≤10 (single-flight lock),
coding_workflow parallelism ≤ config, swarm parallelism **unbounded**.

## 4. Result contracts (as-is)

Measured by AST scan of all 144 registry implementations
(`vave-phase2-resultshapes.json`, method recorded in TECHNICAL_DEBT F-01):

- ~106 return string-shaped values (f-strings, `str(...)`, `json.dumps` text).
- 8 return `None` only: `set_volume, mute_volume, lock_laptop, shutdown_laptop, restart_laptop, add_note, read_notes, clear_notes` — success is signalled only by *not raising* (plus any speech side-effect).
- 1 pure-bool: `remember_fact`.
- 2 dict-literal: `run_swarm_dag`, `run_actor_critic` — immediately `str()`-ified by callers.
- 36 return ≥3 distinct return-kind shapes (mixed).

The deterministic router compounds this: `execute_single_command` discards
handler results and returns `True` for "handled" (`commands.py` ~30 sites);
`execute_command` computes `ok=all(results)` and feeds
`learned_routines.record` ("successful chain", `learned_routines.py:58`,
threshold 3). **Handled ≠ succeeded** is therefore baked into learned-routine
replay. The agent loop already has a real outcome model
(`completed/failed/error/repeated_call_stopped/out_of_steps`) that nothing
else reuses. Canonical proposal: `FOUNDATION_CONTRACTS.md` §1, ADR-0001.

## 5. Trust boundaries (summary; full model in `THREAT_MODEL.md`)

- **guard** is the single door for model-initiated tools on the voice,
  desktop, MCP, swarm, and executor paths (executor adds capability grants
  *before* guard). Hard-deny invariants (safety-setting edits, protected-path
  mutation/read, destructive/exfil shell patterns) cannot be overridden by
  confirmation or plane grants.
- **Taint forcing**: after reading web/screen content (`agent_tools.py:448
  mark_tainted`), destructive or `REACHES_OUTWARD` tools
  (`guard.py:70-79`, 23 names) require confirmation even if policy allows.
- **Origin fallback hazard**: origins `voice/desktop/mobile/routine` (telegram removed in 2C.1)
  have policy blocks (`config_defaults.py:426+`); **`mcp` has none** and
  inherits voice's `allow_sensitive=True` (`guard.py:236-242`). MCP mitigates
  with its own RISKY refusal, but sensitive-tier tools auto-allow for an MCP
  client. Any future origin silently inherits voice permissiveness. F-02.
- **Pseudo-tool**: overwatch auto-click calls `guard.call(_do_click,
  _tool_name="overwatch_auto_click", ...)` (`overwatch/engine.py:134`) — the
  name exists nowhere in `TOOL_CAPABILITIES` or the tier registry, so it
  rides `UNCLASSIFIED_TIER="sensitive"` + whatever ambient origin the engine
  thread inherited. F-03.

## 6. Duplication register (canonical picks are proposals in TARGET_ARCHITECTURE)

| Area | Duplicates (evidence) | Registry |
|---|---|---|
| Orchestration | coding_workflow / swarm / project_manager / coding_supervisor (unwired) / self_evolution implementer | §10, F-04 |
| Feature requests | `propose_new_feature` → `docs/plan.md` vs `record_capability_gap` → self-evolution store | D-06, T-086/T-096 |
| Google auth | `calendar_sync.py` legacy `token.json` vs `workspace/auth.py` `token_workspace.json` (prefers its own, falls back to legacy) | F-07 |
| Config escape hatches | `config.local.json` overlay + env overrides (`VAVE_DATA_DIR`, `VAVE_STATE_ROOT`, …) + secrets vault `secret://` | §12 |
| Wake-up paths | wake word / push-to-talk / hotkey / chat channels / GUI / API / MCP / routines — 8 entry tempos, one `execute_command` (except plane/MCP) | §2–§5 |

## 7. What is genuinely reused already (keep)

These mechanisms are sound and the target design builds on them rather than
replacing them: task claims with leases (`store.py:400 claim_task` atomic
SQL, `executor.py` renew at ⅓ lease), cross-process approvals
(`approvals.py` `filelock.hold` :63, `consume_grant` :328), verify-then-publish
backup (`data_backup.py:_publish` :74, restore integrity :228), tmp+`os.replace`
JSON stores with `store_recovery.read_json` quarantine, MCP budget-before-run
(`mcp_server.py:111`), executor deny-by-default authorizer, routines
filelock-across-due-check (`routines.py` `run_due`), coding_workflow
semaphore + failed-dependency skip.

## 8. Explicit non-goals of this audit

No feature was removed, merged, or reclassified by this document. Statuses
stay as the Phase 1 registry set them (Verified 301 / Unstable 105 /
Partial 2 / Broken 0 / Unverified 34 / Duplicate 9 / Experimental 6 of 457).
Live-condition proof debt (registry D-13: model/VLM, Google,
Twilio/WhatsApp/HA, microphone/GPU speech, phone, idle desktop) remains
unproducible under repo rules in these phases and is carried as such — a
mocked test passing was never treated as stability evidence.
