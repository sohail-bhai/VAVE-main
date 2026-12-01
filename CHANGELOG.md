# Changelog

All notable changes to VAVE are recorded here.

## [1.8.0] — 2026-11-30

### Added
- **Project Manager supervisor** (`assistant/coding_supervisor.py`): sandbox-first coding workflow with approval-gated apply, path-escape refusal, and cooperative cancellation.
- **Direct Ollama coding worker** (`OllamaRunner`): fast complete-file proposals without an agent framework. OpenClaw delegation is now opt-in via `--openclaw`, using isolated `agent exec` (no shared session).
- **Phone pairing** verified end-to-end: pairing code → device token → authenticated API requests.
- **Web Push delivery**: `pywebpush` + `py_vapid` installed; VAPID key generation works.
- **Aggregated health endpoint** (`GET /api/health`): read-only doctor checks for monitoring and the PWA.
- **Model-storage policy**: accepts any non-system drive (not pinned to `F:`).
- **Eval re-baseline**: 40 cases, all passing.

### Fixed
- **`Tcl_AsyncDelete` crash**: GC now runs in the main thread after Tk teardown; orphaned Tcl objects are never finalized by a worker thread.
- **Config isolation in tests**: `VaveTestCase` redirects `CONFIG_FILE` to the test temp dir; no more flaky `PermissionError` on the real `config.json`.
- **`--doctor` model_storage check**: accepts any non-system drive (was pinned to `F:`).
- **CI**: installs `requirements.lock` (not ranged `requirements.txt`); fixes for GUI errors when Ollama is unreachable on fresh runners.
- **`implement …` routing**: voice command routes through `guard.call(run_coding_workflow)` instead of model fallback.
- **`safe_cli_command` path unwrap**: preserves caller's 8.3 path form.
- **Config validator**: empty-default numeric lists survive validation; `deep_merge` uses `copy.deepcopy` to avoid aliasing.
- **Lock tests**: mock `InstanceLock` alongside `instance_guard` (two-lock system from the origin/sohail merge).

### Changed
- **OpenClaw delegation** uses `agent exec --isolated --local-model-lean --thinking off` (was `agent --local` with shared session). No gateway lock contention, no ambient config, lean tool surface.
- **`pm_proof --live`** defaults to `OllamaRunner` (direct Ollama); `--live --openclaw` for the OpenClaw path.
- **Model for coding proposals**: `llm_model` (fast tier) — structured marker output, not reasoning.
- **Dead imports cleaned**: 14 unused imports removed from `ai_brain.py`.
- **`conversation_history`** is now protected by a threading lock.
- **Silent `except` blocks** now log at debug level instead of swallowing silently.
- **Global git credential helper**: `helper-selector` (bundled with DeepAI Code) neutralized to fix push hangs.

### Security
- **No credentials in committed files**: VAPID private key is in `config.local.json` (gitignored); public key is runtime-generated.
- **CORS policy** restricts origins; CSRF middleware blocks cross-origin side effects on pairing paths.
- **Rate limiting** is per-device-token with a token bucket.

## [1.7.0] — 2026-11-24

### Added
- VAVE brand rename (user-facing surfaces only; internal identifiers unchanged).
- Per-user installer (`PrivilegesRequired=lowest`): installs to `%LOCALAPPDATA%\Programs`, no UAC.
- Writable-profile resolution: dev checkout keeps state beside exe; installed copy uses `%LOCALAPPDATA%\TEJAS`.
- Config version enforcement (`c10d1f3`).
- Stability plan (`docs/stability-plan.md`): Section 5 Project Manager.
- OpenClaw bridge fix, bytecode fix, paths fixes.

### Fixed
- Doctor checks, smoke tests, and release runbook (6/6).
- Config first-run handling.
- Branch merge (`173360d`) with 14 conflict resolutions.

## [1.6.0] — 2026-11-18

### Added
- Quiet-phone invariant: nothing speaks first; pushes route through `notify_policy.decide()`; features default off.
- Phone/messaging features (Telegram, WhatsApp, SMS, voice) with guard/confirm/audit layers.
- Readiness audit and backlog cleanups.
- Quality gate (`assistant/quality.py`).
- Reminders, chat memory, and notification policy.
