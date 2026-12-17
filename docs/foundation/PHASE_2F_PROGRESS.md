# Phase 2F progress checkpoint (resumable)

Last updated: 2026-12-15 (Phase 2F implementation). Not authoritative; the
foundation docs are. F-07 stays open. Phase 2G not started.

- Branch: `deepai-code/stabilization-baseline`, starting HEAD `4dcd15e`.
- Worktree: `.deepai-code/worktrees/.../t3-dc591636` (the `t3-0776ffaf` thread
  worktree is a different branch; do not commit there).
- Personal `config.json` SHA-256 (verified byte-identical before/after every
  gate): `b0bc0f15d39a5c3bef6979ad7db074f749b6192bb4c25aaab1eb07f590ea0942`.
  Never commit `config.json`; it is owner state, not defaults.
- Interpreter: main checkout `venv/Scripts/python.exe` (system python lacks
  project deps). Runner: `scripts/run_tests.py` (sets isolated
  `VAVE_STATE_ROOT`). Do not set `VAVE_DISABLE_SELF_MODIFICATION` on full runs.

## Recovered Codex state (uncommitted when found)

35 files modified + untracked `tests/test_phase2f_runtime.py`. Verified good:
bounded `from_config` fallbacks, background budget inheritance
(`inherit_budget`), executor lease-worker join, approval-wait cancellation,
browser worker context/cleanup, notifier bounded queue, API lifespan
`finally` notifier close, config `_write_lock`, lifecycle `start_thread` /
`serialized` / degraded-on-stuck.

## Corrections added on recovery

- `filelock.hold` re-entrant per thread: nested `locked()`+`save_config()`
  (doctor repair) deadlocked 10s into `TimeoutError` and kept unknown keys.
- Channel `_enqueue_command` keeps the qsize cap check (fixtures replace the
  queue object); `gui/ui_queue.post` drops+logs on saturation instead of
  raising into worker threads.
- Wakeword/speech migrated to atomic `lifecycle.start_thread` (speech and
  wakeword previously registered after start; wakeword had no start lock).
  Stops unregister only their own thread identity.
- App-watch workers self-unregister on natural finish (registry no longer
  reports dead watches as failed workers); remote `close()` joins+unregisters.
- `LocalServer.stop()` safe before any start (`_resource`/unstarted thread).
- Tests pinned, not weakened: `TestGuardHardDeny` allow-all policy fixture
  (was ambient-config dependent); wakeword lazy tests stop the engine in
  setUp/tearDown instead of dropping the thread reference.

## Work packages

- WP0 Phase 2E closure: done (fixes above; roots create bounded budgets via
  `orchestration_scope`/`from_config`; durable resume re-roots bounded).
- WP1 census: `RUNTIME_LIFECYCLE.md` resource matrix.
- WP2 lifecycle ownership: done via `lifecycle.start_thread` register-or-exempt.
- WP3 startup/shutdown: `bootstrap.shutdown_runtime` (cancel confirmations,
  `shutdown_all`, reset plane/executor only when nothing remains).
- WP4 queues: channel 20, speech 64, UI 1024, browser 32, notifier bounded;
  pools are scoped `with` executors. Overflow refuses, never silent-drops
  durable work (approvals/tasks are DB-backed, not queue-backed).
- WP5 persistent state: `_write_lock` + atomic write + verify-then-publish
  backup retained; failed publish preserves primary+backup (pinned in
  `tests/test_phase2f_runtime.py`).
- WP6/F-15: loopback HTTP+WS cycles with stop-during-connection pinned in
  `test_phase2f_runtime`; production server uses lifespan on +
  `timeout_graceful_shutdown=3`. Full-gate exit code is the verdict.
- WP7 health: lifecycle snapshot distinguishes running/stopping/failed/
  degraded/not_started; doctor reports dead registered workers honestly.

## Gates

- Fast runs during recovery exposed: queue-cap regression (fixed),
  ambient-config guard test (pinned), doctor nested-lock failure (fixed via
  `_write_lock`; raw `filelock.hold` re-entrancy was tried and reverted -
  holder-detection tests require non-reentrancy), unclosed `ControlStore`
  in `test_channels` fixtures (closed in tearDown).
- Final gates at `d04953c`: compileall exit 0; smoke 11/11 exit 0
  (`VAVE_DISABLE_SELF_MODIFICATION=1`); full `scripts/run_tests.py` twice —
  3,195 tests OK (skipped=3), exit 0 both runs (706s, 683s), zero teardown
  noise, zero `WinError 10054`, real config unchanged (runner-reported and
  SHA-256 re-verified).
- Soak: 120 register/start/stop cycles of a managed worker — threads 1→1,
  established sockets 0→0, managed registry 0→0, RSS 23.2→23.2 MB
  post-warm-up. Synthetic lifecycle-only evidence; not a production soak.

## Next action

Phase 2F complete at `d04953c` (+docs close-out). Phase 2G not started;
F-07 remains open.
