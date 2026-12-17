# Runtime Lifecycle (Phase 2A)

Bootstrap: `assistant/bootstrap.py:bootstrap_safety()` — idempotent flag,
configures logging/audit/guard/confirm/overwatch, optionally starts
health_sweep + reliability supervisor (both sleep before first run),
registers `atexit → shutdown_runtime()`, records startup duration against
`startup_budget`. `warm_start()` warms the Start-menu index off-thread
(~1.7 s first-use cost kept off first paint). `resume_interrupted_tasks()`
is called only by long-lived entry points (voice/GUI), gated by
`auto_resume_tasks` (default True); one-shot modes must not call it.

Shutdown registry: `assistant/reliability/lifecycle.py` — `ManagedThread`
(name, thread, optional stop hook); `shutdown_all()` stops in reverse
registration order, joins ≤5 s each, prunes dead entries. **Only 6 of 32
services register** (grep-verified): health_sweep, overwatch,
reliability_supervisor, speech_output, channel workers (×2; formerly telegram), wakeword.
Everything else relies on ad-hoc stop functions or process exit. F-06.

Measured startup (Phase 0 baseline, warm, noise-identical before/after
fixes): config load ~54–58 ms, controller construct ~187 ms, GUI app
~267–272 ms; smoke RSS ~56 MB. Method: `scripts/bench_cold_start.py`,
`scripts/latency_bench.py` (see baseline doc for caveats).

## Service table (registry §6, B-01…B-32)

| ID | Service | Started by | Thread | Registered? | Stop mechanism | Failure behaviour |
|---|---|---|---|---|---|---|
| B-01 | EventBus | bootstrap | queue (2000) | n/a (infra) | process exit | emit never blocks callers long; full→drop semantics in `emit` |
| B-02 | Audit ledger | bootstrap | caller thread | n/a | rotation | redact-on-write; failures logged |
| B-03 | Guard+Confirm | bootstrap configure | caller threads | n/a | `guard.is_killed()` kill switch | deny-safe defaults |
| B-04 | Health sweep | bootstrap (sleep-first) | daemon loop | **yes** | `stop()` hook | exceptions swallowed; plane untouched if absent |
| B-05 | Reliability supervisor | bootstrap (sleep-first) | daemon loop | **yes** | `stop()` hook | lightweight checks only; full probes via `vave doctor` |
| B-06 | Circuit breaker | on demand (speech/cloud) | none (state) | n/a | n/a | opens after threshold (`reliability_failure_threshold`) |
| B-07 | Browser worker | lazy, first browser tool | `_BrowserThread` | no | `close()` (session.py:226) | 120 s timeout → thread **abandoned**, context relaunched (D-04) |
| B-08 | Speech workers | lazy import in speech.py | 2 threads (audio+cadence) | output **yes** | `stop_speech_thread` | queue unbounded ×2 (enum) |
| B-09 | Controller runner | `main.py` voice mode | task thread | no | `stop()` sets `_running=False`, cancels active task (controller.py:205) | wakeword/telegram/idle/clipboard stopped manually — subset only |
| B-10 | Wakeword worker | controller start (config-gated) | daemon loop | **yes** | `stop_wakeword_engine` | quiet-disable on model/mic failure |
| B-11 | Barge-in listener | speaking sessions | thread | no | `stop()` (barge_in.py:116) | mic-energy gated |
| B-12 | Interrupter/safety stop | bootstrap-adjacent | poll | no | kill switch flag | checked by guard/PM before actions |
| B-13 | Chat channel workers (commands + reminders) | API `main()` + controller background start | 2 threads | **yes ×2** | `stop_workers()` sets the workers-stop event | ex-Telegram workers, decommissioned 2C.1; queue/gate/firing preserved in `channels/base.py` | bounded command queue; role-gated |
| B-14 | Telegram reminder worker | — | — | — | — | **Removed as a Telegram service (2C.1)**; reminder firing lives in the B-13 channels reminder worker |
| B-15 | Daily brief push | `main.py:424`, `gui/app.py:255` | loop tick 30 s class | no | `stop()` (brief_push.py:162) | needs ntfy topic (Telegram leg removed 2C.1) (Unstable) |
| B-16 | Clipboard watcher | config-gated start | loop | no | class `stop()` sets `_stop_event` (:164) | in-memory only |
| B-17 | Knowledge refresh | mode entry | loop | no | `stop()` (knowledge_refresh.py:212) | folder index only |
| B-18 | Folder knowledge indexer | on demand | background thread | no | none found — process-lifetime | embeddings/LLM conditions (Unstable) |
| B-19 | Scheduled routines | `main.py:423` dispatch=controller; GUI ui_queue | loop 30 s | no | `stop()` (routines.py:200) | filelock prevents double-run |
| B-20 | Walkthrough teach | GUI | loop | no | `stop()` (walkthrough_teach.py:111) | GUI conditions (Unstable) |
| B-21 | App watcher (per watch) | API lifespan (shared plane) | thread/watch | no | `stop_all()` in lifespan shutdown (app.py:183) | window polling |
| B-22 | Overwatch engine | tool `start_overwatch` (configure at bootstrap) | loop | **yes** | `stop()` (engine.py:61) | UIA optional import; auto-click via guard (F-03) |
| B-23 | API server | `api/server.py` | uvicorn thread | no | lifespan yield-end + uvicorn shutdown | TLS variant `api/tls.py` |
| B-24 | API auto-resume | lifespan | one-shot daemon thread | no | n/a (finishes) | failures debug-logged |
| B-25 | Executor task threads | `submit()` | thread/task + lease renew | no | CancelToken per task; plane `close()` | claims survive process death; resume ≤2 attempts |
| B-26 | Notifier delivery | `create_app` default | loop | no | `close()` (notifier.py:183) | channels: WebPush/ntfy; held-back → digest pull |
| B-27 | Idle unload | mode entry | runner thread | no | `stop()` sets event (idle_unload.py:129) | unloads Ollama after idle minutes |
| B-28 | Remote event follower | `vave_server` set | follow thread | no | `close()` (remote.py:260) | needs reachable host (Unstable) |
| B-29 | Warm-start warmer | long-lived entries | one-shot thread | no | n/a | never raises |
| B-30 | Desktop execution ask | on demand | ask thread | no | owner joins | foreground-window context |
| B-31 | call_context spawn threads | any orchestrator | wrapper threads | no | owner joins/cancels | propagates origin/taint/grants |
| B-32 | Self-evolution EOD | on demand (tools/GUI/`/eod`) | none | n/a | n/a | Experimental; implementer frozen |

## Lifecycle gaps (evidence for F-06)

1. **Registration coverage 6/32.** `shutdown_all()` (atexit) cannot stop
   brief_push, routines, knowledge_refresh, clipboard, idle_unload,
   barge_in, browser worker, executor threads, notifier, app watchers.
   `controller.stop()` covers a *different* subset (wakeword, channel workers,
   idle, clipboard) — two partial mechanisms, neither complete.
2. **Unbounded queues**: speech ×2, channels command queue (capped), browser
   session, control notifier, `gui/ui_queue` (all `queue.Queue()` no
   maxsize, mechanical enum). Bounded exemplars: confirm per-request
   `maxsize=1`, EventBus 2000, SSE 100/200.
3. **Thread abandonment**: browser worker timeout leaves the thread to
   die with the process slice (D-04) — the only service with this policy;
   everywhere else stop is cooperative (events/flags).
4. **No startup ordering contract**: bootstrap starts best-effort services
   in try/except blocks; mode entry points (main/GUI/API) each start
   their own subsets — a service missing from one entry point is a
   silent behavioural difference between voice/GUI/API modes (e.g.
   routines dispatch differs: controller vs ui_queue).

## Phase 2F addendum (register-or-exempt, ADR-0004)

Implemented after the table above (table rows B-xx keep their Phase 2A
classification; this section is the current state):

- `lifecycle.start_thread(name, thread, stop)` reserves the name and starts
  atomically under the registry lock; a failed start releases the slot, a
  live duplicate raises `RuntimeError`, and `_closing` rejects starts during
  `shutdown_all`. Stops unregister only their own thread identity, so a
  stuck worker stays visible as `degraded` and blocks duplicates instead of
  being silently dropped. `lifecycle.serialized` serializes concurrent
  start/stop entry points (bootstrap, API server, overwatch).
- Registered now (in addition to B-04/B-05/B-10/B-13/B-22): brief_push,
  routines, knowledge_refresh, health_sweep (already), clipboard_history,
  idle_unload, barge_in, browser worker (per session; cleanup runs on the
  worker thread), executor task threads (per task; lease-renewal worker is
  joined on completion), notifier delivery, app watches (self-unregister on
  natural finish), API server (uvicorn thread, lifespan on,
  `timeout_graceful_shutdown=3`), remote event follower (joins on close),
  walkthrough_teach, speech_output and wakeword (atomic start; previously
  registered after start, wakeword without a lock).
- Exempt by design: one-shot threads (auto-resume B-24, warm-start B-29,
  spawn wrappers B-31), scoped `ThreadPoolExecutor` blocks, per-connection
  asyncio tasks (SSE receive race cancelled on disconnect), GUI-owned voice
  listener (stop token owned by the dashboard; process-lifetime), tray icon
  thread (GUI process-lifetime).
- Queues bounded: channels 20 (refuses with `None` so the caller tells the
  user), speech 64 (saturation notified, not enqueued), GUI UI 1024 (drop +
  warning; callbacks are disposable telemetry, never durable work),
  browser worker 32, notifier bounded with close-drain semantics.
  Approvals, tasks and completions stay DB-backed, never queue-backed.
- Shutdown order (`bootstrap.shutdown_runtime`): cancel pending
  confirmations, `shutdown_all` (reverse registration, stop hooks, joins),
  then reset executor/control-plane singletons only when no worker remains.
  Emergency stop (guard kill switch / plane stop) is unchanged and distinct.
- Orchestration roots (WP0): `OrchestrationBudget.from_config` falls back to
  `DEFAULT_CONFIG` limits on any invalid/nonpositive value, so a failed
  config lookup can no longer produce an unlimited root; background task
  submission inherits the parent budget+stack via `inherit_budget`, and
  durable resume re-roots a fresh bounded budget. `bounded_timeout` honours
  the active deadline at cloud/subprocess boundaries.
- Config writes take one strict OS lock (`config._write_lock`) across
  read-modify-write and nested `save_config`; the raw `filelock.hold` stays
  non-reentrant because other callers/tests rely on detecting a holder.
  Doctor repair nests through `_write_lock`, not the raw lock.
