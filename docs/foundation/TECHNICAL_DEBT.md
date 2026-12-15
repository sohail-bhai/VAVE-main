# Technical Debt Register (Phase 2A)

Severity: **P0** blocks trust in the baseline · **P1** wrong outcomes or
unsafe defaults reachable today · **P2** bounded harm / operational pain ·
**P3** watch items. Every finding cites evidence (`file:symbol`) and the
Phase 1 registry ID it inherits. "Completion" is the test/gate that proves
the fix — mock-only proof does not count for live-condition items (D-13).

| ID | Sev | Finding | Evidence | Registry | Completion criteria |
|---|---|---|---|---|---|
| F-01 | **RESOLVED (2C)** | **Handled ≠ succeeded.** `execute_single_command` discards handler results (~30 `return True`); `execute_command` treats handled-chains as success and `learned_routines` learns from them (threshold 3). Failed effects can be taught as successful routines. | `commands.py` (now `execute_command_detailed`/`CommandOutcome`); `learned_routines.record(..., outcomes=)` effect gate; commits `8236fbd`, `21cd803` | §2 rows; D-15 family | Done: handled/effect/should_continue separated; dependent chains stop at first non-success effect (rest NOT_ATTEMPTED); failed/cancelled/blocked/dry-run/uncertain/evidence-free chains never counted (tests: `test_command_outcomes`). Historical audit: no `learned_routines.json` in worktree/state-root/main checkout; legacy entries kept, must re-earn (fixture-tested). |
| F-02 | P1 | **Origin fallback to voice.** Origins without a policy block inherit voice (`allow_sensitive=True`). `mcp` has no block; any future origin inherits silently. Comment rationale ("person at machine") doesn't hold for stdio clients. | `guard.py:236-242`; `config_defaults.py:426+` (no mcp block) | §3 MCP rows | Explicit block per origin (deny-safe default for new origins); contract test: unknown origin ≠ voice allowances. |
| F-03 | P2 | **Unclassified pseudo-tool.** `overwatch_auto_click` is in no capability map/tier registry; rides sensitive-fallback + ambient origin. | `overwatch/engine.py:134`; `guard.py:41,93-101` | B-22 | Pseudo-tool classified (capability + tier + explicit origin) or auto-click re-routed through a real tool; test pins classification. |
| F-04 | P1 | **No orchestration depth budget.** Sub-agents run unrestricted (`_allowed_tool_names(None)→None`); agent→workflow→sub-agent→workflow recursion structurally possible. Only per-loop caps + PM single-flight lock exist. | `swarm.py:71-77`; `coding_workflow.py:647` (no tools arg); no depth counter in `call_context.py` | §10 orchestration | Depth/budget counter in call context propagated via spawn_thread; exceeding = typed denial; tests for depth-2 denial. (ADR-0003) |
| F-05 | P2 | **Unbounded swarm fan-out.** `spawn_parallel_agents` creates one thread per model-supplied list item, no cap, joins all. Contrast coding_workflow Semaphore(≤3 default). | `swarm.py:353-383`; `coding_workflow.py:628-631` | T-rows swarm | Cap (config, default small) + semaphore; test with oversized list proves bound. |
| F-06 | P2 | **Lifecycle registration 6/32.** atexit `shutdown_all` misses most services; `controller.stop()` covers a different subset; 5 unbounded queues (speech×2, telegram, browser, notifier, gui ui_queue). | grep `register_thread` = health_sweep, overwatch, supervisor, speech_output, telegram×2, wakeword; `gui/ui_queue.py:24` | §6 B-rows | Every B-row registers with stop hook or documents exemption; queues bounded w/ drop policy; shutdown test joins all. (ADR-0004) |
| F-07 | **P0 owner-action (escalated in 2C preflight)** | **Credential exposure confirmed in Git history.** One Telegram bot token (format-real, len 46, hash-classified without printing) was committed to tracked `config.json` from `afdae0f2` (2026-09-05) and is an ancestor of `origin/main` (already pushed). Four `email_app_password` values in tracked `config.json` history (unknown-format, suspect). Current HEAD `config.json`: all sensitive keys absent; main checkout now vault-ref. Test-fixture values elsewhere are fixtures. No values were printed during triage. | git log -p classification (key+len+hash only); `git merge-base --is-ancestor afdae0f2 origin/main` = true | §7 I-rows, §12 | **Owner:** revoke/rotate the Telegram bot token (BotFather) and treat the email passwords as exposed; decide history rewrite (not done autonomously). No push of new work until owner authorizes. Local-disk plaintext (main `config.local.json` VAPID private key, root OAuth tokens — all untracked/gitignored) migrates under 2G. | **Update (2C.1):** the Telegram feature is decommissioned (ADR-0006) — integration code deleted — but the leaked token lives in pushed history, so **rotation is still required**; decommissioning does not un-expire it.
| F-08 | P3 | **Confirm-channel warts.** `auto_confirm=True` flag on the chat-channel path (ex-Telegram; relies on origin policy downstream — still true after 2C.1 moved the worker to `channels/base.py`); MCP confirm-tier calls stall 60 s in async broker with no listener. | `channels/base.py` `_command_worker`; `confirm.py` `_ask_async_channel` | §2/§1 rows | MCP gets immediate deny-or-plane-approval (2D); rename/retire the auto_confirm flag when channels next change. |
| F-09 | P3 | **Config write race + no version stamps.** Reads mtime-coherent; saves unlocked last-writer-wins across processes; JSON stores/SQLite carry no schema version (recovery = quarantine+defaults). | `config.py:323,391`; STATE §4 | §12 | Cross-process save lock (filelock pattern exists elsewhere); version field + migration hook per store. |
| F-10 | P2 | **browser_fill_form partial** (carried from registry): text-only inputs, silent first-label match, no read-back verify, no caller cancel (120 s worker timeout abandons thread). | registry §1 row + D-01..D-04; `browser/session.py` timeout | Partial ×1 of 2 | Read-back verification + cancel token; live-site proof stays D-13 debt. |
| F-11 | P3 | **Unwired orchestrator.** `coding_supervisor.Workflow` (sandbox-verify→approve→apply) has no production caller — tests + `scripts/pm_proof.py` only. Dead-or-duplicate with coding_workflow/PM. | grep: only tests/scripts reference it | §10 | ADR decides wire-or-retire; either a tool wraps it with tests, or module removed with registry note. No silent limbo. |
| F-12 | P3 | **Duplicate feature-request stores.** `propose_new_feature`→`docs/plan.md` vs `record_capability_gap`→gaps store. | registry T-086/T-096 | D-06 | Canonical = record_capability_gap (Phase 1 pick); other deprecated with pointer. Docs-only + deprecation test. |

## Inherited Phase 1 defects (unchanged, still open)

D-01…D-04 (browser_fill_form, → F-10) · D-05…D-15 as registered,
notably D-08 (antigravity availability-gated silently — PM default engine
may no-op on machines without `agy`), D-13 live-proof debt (model/VLM,
Google, Telegram/Twilio/WhatsApp/HA, mic/GPU speech, phone, idle
desktop). Phase 0 defects fixed at `670f432` (pyflakes logger, 4 silent
handlers, tool cap, Netflix guard) are **closed** and not re-listed.

## Explicitly not debt

- 8 `None`-only tools (volume/lock/notes) — counted in F-01's contract
  work, but individually harmless: success = no exception + speech.
- Clipboard history volatility — intentional.
- `coding_supervisor` sandbox pattern itself — sound design, unwired (F-11).
