# AGENTS.md

Guidance for future agents working in this repository.

## Project Scope

This is `VAVE Desktop Assistant - Version 1.2`, a Python desktop assistant. It listens through the microphone, routes recognized voice commands, speaks responses with text-to-speech, and performs local desktop actions such as opening apps/websites, changing volume, taking screenshots, reading battery state, and managing notes.

VAVE is evolving into a personal AI control plane: the user states a goal in
plain language, and VAVE coordinates AI helpers, devices, Google Workspace,
files and the web behind the scenes.

The local AI brain is implemented, not a placeholder. `assistant/ai_brain.py`
runs an Ollama-backed agent loop with tool calling over 142 registered LLM
functions (144 capability mappings in `TOOL_CAPABILITIES`). Screen awareness,
persistent vector memory, wake word, phone
bridging and the safety layer (guard, confirm, audit, overwatch) all exist.

Coordination lives behind a service boundary (`assistant/control/` and
`assistant/api.py`) so the desktop app and the separately built mobile client
share one source of truth. Do not put coordination logic in the UI.

Primary user-facing capabilities:

- Voice input and spoken output.
- CustomTkinter dashboard launched with `python vave_gui.py` or `python main.py --gui`.
- Config-based personalization through `config.json`.
- App launching for common local apps.
- Website opening and Google/YouTube search.
- Time, date, battery, screenshot, lock, shutdown, and restart commands.
- Exact Windows volume control through `pycaw`, with keyboard media-key fallback.
- Simple persistent notes stored in `data/notes.txt`.

## Repository Map

- `main.py`: application entry point. Creates `AssistantController` and starts it.
- `vave_gui.py`: CustomTkinter dashboard launcher. Shows a clear install message if `customtkinter` is missing.
- `gui/`: first desktop dashboard package. GUI widgets poll `EventBus` on the main thread and must not call CustomTkinter from worker threads.
- `gui/app.py`: dashboard window, worker-thread orchestration, event polling, text command handling, smoke-test button, and voice start/stop controls.
- `gui/theme.py`: shared dashboard colors and fonts.
- `gui/a11y.py`: accessibility helpers for icon-only controls - a name shown on hover/focus, Tab focus, Enter/Space activation. Route every new icon-only button through `a11y.name_button`.
- `gui/widgets/`: reusable dashboard panels.
- `assistant/controller.py`: reusable assistant loop for CLI now and a future GUI later. Manages assistant state, listening, command normalization, command dispatch, and event emission.
- `assistant/state.py`: central `AssistantState` enum for lifecycle states such as idle, listening, processing, speaking, error, and stopped.
- `assistant/events.py`: queue-based event bus and event objects for future GUI-safe polling.
- `assistant/text_utils.py`: conservative recognized-text normalization helpers.
- `assistant/commands.py`: central natural-language command router. This is where most new voice commands should be added.
- `assistant/speech.py`: speech recognition and text-to-speech setup. Keeps `speak()` and `listen()` available while lazily initializing microphone/TTS dependencies. `active_engine()` is the single answer to "where does the audio go" (`whisper`, `google`, `unavailable`); the listen status line, the settings card and `doctor.check_speech_engine()` all read it, because `stt_engine = auto` becomes Google when faster-whisper is missing and that must never be silent.
- `assistant/smoke_test.py`: safe command-router smoke checks with browser, app, note, screenshot, volume, and destructive system side effects stubbed.
- `assistant/system_tasks.py`: OS and hardware actions (time/date/battery, screenshot, volume, lock, shutdown, restart, files, clipboard, terminal, notifications) and the compat façade for the task modules: it re-exports everything from `tasks_common`/`tasks_windows`, and all patches on `assistant.system_tasks.*` still work because cross-module calls resolve through this namespace.
- `assistant/tasks_common.py`: shared OS primitives - lazy GUI imports, `get_os`, `_have_tool`, `_run_capture`, `_osascript`, `_ensure_com`.
- `assistant/tasks_windows.py`: desktop window and input automation - app launching, window find/focus, clickable-element scans, clicks, typing, snapping.
- `assistant/filelock.py`: the only cross-process file lock. `hold()` waits and raises on timeout; `locked()` is the best-effort advisory form the JSON stores use (it writes anyway rather than dropping a change). `assistant/file_lock.py` was folded into this module.
- `assistant/reliability/instance.py`: `InstanceLock`, the launcher-facing API over `instance_guard`. It is an adapter only - there is one lock file per role, `.vave-<role>.lock`.
- `assistant/instance_guard.py`: one long-lived VAVE per entry point per data folder, held by the OS. `acquire("gui"|"server"|"voice")` reports a live other PID, takes over a stale lock, and `VAVE_ALLOW_MULTI=1` allows a deliberate second copy. Never make it a hard dependency of a short-lived mode.
- `assistant/startup_budget.py`: records the safety bootstrap's duration to `data/startup.json`; the doctor compares it with a 3-second budget.
- `assistant/receipts.py`: durable undo. `assistant/undo.py` holds callables for this process; a receipt is the form that survives a restart - the file's previous text, recorded before notes add or clear, applied by `undo_last` and consumed once. Only actions with a real inverse get one.
- `assistant/model_ledger.py`: one JSONL line per model attempt with the model, the reason it was asked (`routed`, `named`, `fallback:<why>`, `escalation`, `last_resort`), source, time and outcome. The doctor warns when half of the last day fell back, which is the signal for a wrong routing table rather than a slow model.
- `assistant/mcp_server.py`: VAVE's tools over MCP (stdio JSON-RPC), so Claude Desktop or Cursor can call them. `tools/list` comes from `tool_schemas.LLM_TOOLS`, every call goes through `guard.call`, high/critical capabilities are refused unless `--allow-risky`. See `docs/mcp.md`.
- `assistant/capability_sheet.py`: generates `docs/capabilities.md` from the capability catalog and the tool map (`--write`, `--check`); the doctor warns when the committed sheet drifts, and an unmapped capability prints as `unmapped` instead of vanishing.
- `assistant/data_backup.py`: zips the whole data folder (`python -m assistant.data_backup`), snapshotting live SQLite through the backup API and keeping the newest five archives.
- `scripts/lock_requirements.py`: writes/checks `requirements.lock` from the installed environment.
- `scripts/land.sh <branch> [--dry-run]`: fast-forwards `main` to a branch in whichever worktree holds `main`, then pushes. Plain `git branch -f main` fails when another worktree has `main` checked out, so this script does the merge there instead. It refuses a diverged branch: a real merge is a decision, not a script.
- `scripts/test_history_report.py`: every `data/test_history.json` across the worktrees of this repository, merged and newest last, `--failed` prints each failing id with the tail of its traceback, and `--flaky` names the tests that passed in some runs and failed in others. Read-only. Each checkout records only its own runs, so this is the one place a flake spanning two checkouts shows up. `.github/workflows/strict.yml` runs the full gate with `--strict-warnings` once a week, so a leaked socket cannot stay forgiven forever. Each checkout records its own runs, so this is the only place a flake spanning two checkouts shows up. `.github/workflows/strict.yml` runs the full gate with `--strict-warnings` once a week, so a leaked socket cannot stay forgiven forever.
- `scripts/coverage_report.py`: stdlib `trace` line coverage of `assistant/` into `data/coverage.json` (`--fast` skips the slow modules). Named modules carry a per-module `FLOORS` promise; the script exits non-zero when one is missed or its file is gone, and the doctor warns.
- `scripts/tool_usage_report.py`: read-only counts of which tools the audit ledger shows being called, which schema tools never are, and which recorded names the schema no longer offers - the input to shrinking the tool surface.
- `scripts/wakeword_report.py`: detection and false-accept rate from `data/wakeword.jsonl`, so `wakeword_threshold` is chosen from a number instead of a guess.
- `assistant/config.py`: config defaults, JSON loading/merging, and setting updates.
- `assistant/notes.py`: note capture, readback, and clearing.
- `assistant/model_probe.py`: seven unambiguous tool-choice cases per installed model; stores the pass rate (`model_min_quality`), which routing and the doctor read.
- `assistant/update_check.py`: read-only update check against a configured `latest.json` feed; off ("unconfigured") unless `update_check_url` is set. The doctor surfaces it; VAVE never self-installs.
- `assistant/usefulness_eval.py`: 40 production-faithful cases with per-class scoring; tools offered through `select_tools` and the destructive guard run first. `--compare` runs the A/B (roadmap R3.5). The doctor gates releases at 80%.
- `assistant/cloud_brain.py`: the one hosted brain behind one OpenAI-compatible call, across every free tier that has a key. `--test` and `--test-vision` are the only live checks; vision is experimental and has not been called against a real provider in this build (Groq, Google AI Studio, Cerebras, Mistral, OpenRouter `:free`, SambaNova, NVIDIA NIM, GitHub Models, Together `-Free`, Hugging Face, Featherless for existing keys, custom endpoint). `chain()` decides the order - picked provider first, then each other keyed provider; per-provider budget and 429 pause live in `data/cloud_usage.json`, so a spent or paused provider is skipped instead of ending the day, and `cloud:<model>` is a route target. Off unless keyed and switched on; always falls back to Ollama. Keys are per provider in `cloud_api_keys` (`set_key`/`stored_keys`); legacy `featherless_*` settings are read only while `cloud_brain_enabled` is off. `test_provider(name)`/`--test <provider>` send one real request to that one provider, ignoring the switch and the local budget, so a key can be checked before it is used; `test_vision(name)`/`--test-vision <provider>` do the same with a generated picture for the vision model, and the Settings row has both buttons plus Test all (sequential, one check in flight). A check has a 15s timeout and its result is stored (`last_check`, in `data/cloud_usage.json`, survives restarts); a 401/403 on a real call marks the key rejected (`rejection`), so `_ready` skips that provider until `set_key` replaces it. `--set-key <provider> [key] [--verify] [--remove]` stores or clears one key, and refuses a key already saved for another provider (`duplicate_of`). Cloud keys travel inside `assistant/secrets_backup.py` bundles. Signup steps per provider: `docs/cloud-keys.md`.
- `assistant/approvals.py`: headless approval broker. A confirmation no person can answer is stored in `data/pending_approvals.json` instead of lost; `--approvals`, `--approve <id>` (re-runs the stored request), `--approve <id> --always` (that tool for an hour) and `--deny <id>` answer it; `--approvals --notify` sends the list to Telegram. Grant = hash of the tool/tier/redacted-args message, one use 10 minutes, or one tool for an hour. Settings → Security shows the same queue ("Waiting for your answer") with Approve & run / Allow 1 hour / Deny, and the Actions Waiting count includes it. `load_error()` separates "nothing waiting" from "the file could not be read"; the doctor and the card both report the latter.
- `assistant/shell_guard.py`: blocklist in front of `run_terminal_command` for unambiguous disasters (root/home/drive deletes, formatting, diskpart, boot edits, encoded PowerShell, download-to-shell, fork bombs). Commands are split on `&&`, `||`, `;` and newline, wrappers such as `sudo` are stripped, and rules are anchored per segment, so a harmless first half cannot hide the second and a word that merely appears in an argument is not a command. Recursive deletes are judged by target: absolute/root/home/wildcard refused, relative paths allowed. A guard against accidents, not a sandbox; refusals are returned as text.
- `assistant/fast_path.py`: exact, safe desktop requests (`open notepad`, screenshot, battery) answered without a model call; every call still goes through `guard.call`. The app name must be in `KNOWN_APPS` or configured in `websites` - anything else goes to the model instead of becoming a guessed `open_app`. `fast_path_enabled` turns it off.
- `assistant/cloud_plan.py`: manual tool only (`python -m assistant.cloud_plan "goal"`). The cloud explains a short JSON plan once, this machine executes the steps through the guard. Unknown tools are dropped; any refusal stops the plan. Deliberately not called from `ask_ai`: doing so was a second execution path that skipped history, taint clearing and the task journal.
- `assistant/telemetry.py`: one snapshot (measured model latency, free-provider readiness and today's counts, waiting approvals) for the dashboard's cloud card and the doctor.
- `assistant/model_router.py`: pure complexity classifier (`simple`/`standard`/`complex`) behind model routing; `ai_brain.select_model` maps a level to an installed model and `next_stronger_model` escalates a stalled task one tier.
- `assistant/tool_registry.py`: the tool implementations, `AVAILABLE_FUNCTIONS`, the `LLM_TOOLS` schema, and `select_tools` with its keyword groups and semantic aliases. Split out of ai_brain (R4.1); ai_brain re-exports everything, so patches on `assistant.ai_brain._has_installed_desktop_app`-style internals must target this module (same rule as `model_selection`).
- `assistant/agent_loop.py`: `_agent_loop` plus its helpers - step splitting, argument repair, result verification, stall/circuit-breaker guards, finish checks. Split out of ai_brain (R4.2); `ask_ai`/`run_task_step` resolve it as a global, so patches on `assistant.ai_brain._agent_loop` still work.
- `assistant/brain_prompts.py`: `get_system_prompt`, the history budget (`trim_history`), and `_memory_message`. The `conversation_history` state stays in ai_brain.
- `assistant/ai_brain.py`: the model call (`query_local_llm_chat`, `chat_with_fallback`), voice entry `ask_ai()`, control-plane entry `run_task_step()`, and the `conversation_history` state. Down to ~600 lines from 4,133 after the R4 splits; re-exports the split modules' names.
- `assistant/control/`: the control plane. `models.py` (data model; a `Task` carries the `origin` that asked), `store.py` (SQLite), `service.py` (`ControlPlane` coordination logic), `executor.py` (`TaskExecutor`, which runs task steps through `ai_brain.run_task_step`; each step runs under the task's origin, defaulting to `mobile` for API work, and a task resumed more than twice fails instead of re-running an interrupted step forever), `capabilities.py` (namespaced capability catalog with risk levels), `policy.py` (`PolicyEngine`: allow, ask or deny), `adapters.py` (`NativeAdapter`, `HttpAdapter`, `AdapterRegistry`), `planner.py` (goal to steps), `notifier.py` (what reaches the phone, and how), `secrets.py` (encrypted credentials, resolved only inside the plane).
- `assistant/api/`: HTTP + WebSocket boundary over the control plane. `app.py` (routes), `auth.py` (device pairing, tokens, rate limiting), `errors.py` (one error envelope). Run with `python -m assistant.api`.
- `mobile/`: the separately built Expo/React Native client (another developer's tree; do not restructure it).
- `mobile/pwa/`: the dependency-free PWA the API serves at `/m` (`index.html`, `styles.css`, `app.js`, `manifest.webmanifest`, `sw.js`, icons). Pages are public; every data call carries the device Bearer token, and SSE uses a single-use `?ticket=` from `POST /api/events/ticket` (30 seconds, stream path only) because EventSource cannot set headers and a device token in a URL reaches history and proxy logs. `api_sse_query_token` (default off) keeps `?token=` for an older client. `sw.js` caches the shell only, never `/api/*`. See `docs/mobile.md`.
- `assistant/memory.py`: persistent vector memory backed by ChromaDB; `prune_memories()` collapses duplicates and keeps the newest `memory_max_facts` (2,000), with `python -m assistant.memory --prune` on demand. Facts carry an `added` timestamp.
- `assistant/swarm.py`: parallel sub-agents and actor-critic research.
- `assistant/coding_workflow.py`: distributes coding work across named agents (`planner`, `coder`, `test_writer`, `fixer`, `reviewer`) in dependency waves, runs the real test command, reviews the evidence, fixes failures, and journals lessons in `data/coding_lessons.jsonl`. Tool entry points: `run_coding_workflow`, `list_coding_agents`, `coding_workflow_stats`.
- `assistant/integrations/`: guarded process adapters for Antigravity, OpenCode, and OpenClaw. Windows command shims are unwrapped to their underlying executable; never reintroduce a `cmd.exe` fallback for model-provided arguments.
- `assistant/project_manager/`: Vision Spec synthesis, bounded multi-engine delegation, real test execution, fail-closed critique, and emergency-stop-aware iteration.
- `assistant/self_evolution/`: persistent capability-gap review and explicit approval workflow. Implementation requires atomic `approved -> implementing` transition; pending gaps must never execute directly.
- `assistant/reliability/`: health models, circuit breakers, singleton process locks, deterministic thread lifecycle, background supervisor, and `vave doctor` diagnostics. Doctor is read-only unless `--repair-safe` is explicit.
- `assistant/browser/`: a real Chromium driven through Playwright. `session.py` (one persistent window, numbered elements), `actions.py` (the tools the model calls). See `docs/web-agent.md`.
- `assistant/files.py`: the folders in `file_shares` reachable from a paired phone. Every path is resolved before it is checked, so `..` and symlinks out of a share are refused. See `docs/remote-files.md`.
- `assistant/web_api.py`: `web_api_get` and `web_api_call` reach any service with a REST API, resolving a named credential from the secret store. Prefer this over a per-service module.
- `assistant/site_memory.py`: per-domain notes in `data/site_notes.json`, handed back when that domain is opened again.
- `assistant/gitlab_agent.py`: GitLab over its API - issues, files, a fix on its own branch, a merge request, and merging as a separate critical step.
- `assistant/home.py`: Home Assistant over its REST API - device states and verified control actions. Reads are `home.read`, acting is `home.control` (sensitive, approval-held, REACHES_OUTWARD). Token lives in the secret store as `homeassistant`; base URL is `home_assistant_url`.
- `assistant/task_journal.py`: every high-level request/outcome in the redacted audit ledger (`record_task_attempt`, `get_weekly_failure_summary`, `recent_entries` for the GUI Journal view).
- `assistant/health_sweep.py`: daemon thread calling `plane.sweep()` on `health_sweep_seconds` cadence; only touches an existing plane; started from `bootstrap_safety()`.
- `assistant/secrets_backup.py`: passphrase-encrypted export/verify/restore of `secret.key` + encrypted vault rows (`python -m assistant.secrets_backup ...`). See `docs/secrets-backup.md`.
- `gui/tasks.py`: the desktop Web page hands what you type to the control plane and follows the real steps.
- `assistant/vision.py`, `assistant/dev_tools.py`, `assistant/calendar_sync.py`, `assistant/email_tasks.py`, `assistant/wakeword.py`, `assistant/interrupter.py`: screen OCR, developer automation, Google Calendar, mail, wake word, global interrupt hotkey. (Telegram sync was decommissioned per ADR-0006; remote channels live under `assistant/channels/`.)
- `assistant/guard.py`, `assistant/confirm.py`, `assistant/audit.py`, `assistant/overwatch/`: the safety layer. Preserve these.
- `docs/control-plane.md`: control plane architecture, endpoints and limitations.
- `config.json`: user-editable runtime config.
- `data/notes.txt`: user notes data file.
- `requirements.txt`: Python dependencies.
- `README.md`: user-facing setup and command examples.
- `.gitignore`: ignores local env, Python caches, `.env`, and generated screenshot PNGs.

Ignore these during code understanding unless a task specifically targets them:

- `venv/`: checked-in virtual environment; dependency code, not application source.
- `__pycache__/` and `*.pyc`: generated Python bytecode.
- `assets/screenshots/*.png`: generated screenshots from runtime use.

## Runtime Flow

1. `main.py` parses CLI mode flags.
2. Normal mode creates `AssistantController` and calls `run_forever()`.
3. `--text` calls `handle_text_command()` once without microphone input.
4. `--once` calls `run_once()` for one microphone command.
5. `--smoke-test` runs safe command-router checks with side effects stubbed.
6. `--gui` imports the GUI lazily and launches the CustomTkinter dashboard.
7. `AssistantController.run_forever()` sets the assistant to idle, greets the user, and starts the loop.
8. The controller calls `listen()` with configured timeout, phrase-time, and pause settings.
9. The controller normalizes recognized command text with `normalize_command_text()`.
10. If speech recognition returns a non-empty command string, `execute_command(command)` handles it.
11. `execute_command()` routes in this order:
   - stop/exit/goodbye words
   - settings commands
   - volume commands
   - configured website open commands
   - YouTube search
   - Google search
   - built-in app/system commands
   - notes commands
   - AI placeholder commands
   - fallback "I do not know this command yet."

Command text is lowercased and stripped in `listen()`, so command matching assumes lowercase input.

## Configuration

`assistant/config.py` owns defaults and merges them with `config.json`. Keep new user-tunable settings in both `DEFAULT_CONFIG` and `config.json` when appropriate.

Important settings:

- `user_name`, `assistant_name`
- `voice_rate`, `voice_volume`
- `default_volume_step`
- `listen_timeout_seconds`, `listen_phrase_time_limit_seconds`, `listen_pause_threshold_seconds`
- `normal_pause_seconds`, `notes_pause_seconds`
- `normal_max_phrase_time`, `notes_max_phrase_time`
- `websites`
- `safety.<origin>`: one policy block per origin - `voice`, `desktop` (a command typed into the dashboard), `mobile` (work ordered through the API or the phone; steps run with this origin so a remote client never inherits voice's `allow_sensitive`), `telegram`, `routine`. Settings -> Security shows each origin's tier read-only (`_render_origins_card`). An origin with no block of its own falls back to the `voice` policy, so an older `config.json` keeps the safe answer instead of denying everything.
- `VAVE_DATA_DIR` (environment) wins over the optional `vave_data_dir` setting for every runtime store. The test suite relies on it; modules that write under `data/` must read it first.

The `websites` object supports config-driven additions. To add another site command without code changes, add an entry such as:

```json
"websites": {
    "docs": "https://example.com/docs"
}
```

Then saying `open docs` will route through `open_website()`.

## Adding Commands

Add most new command behavior in `assistant/commands.py`.

Recommended pattern:

1. Add a small helper function if the command has parsing or multiple aliases.
2. Call that helper early in `execute_command()` if it should take precedence.
3. Keep hardware/OS side effects in `assistant/system_tasks.py`.
4. Keep data persistence in the owning module, such as `assistant/notes.py` or `assistant/config.py`.
5. Always respond through `speak()` for user-visible outcomes.

Be careful with broad substring checks. For example, `elif "time" in command` can match unexpected phrases. Prefer explicit phrases or a helper when adding commands that may overlap with existing words.

## OS and Hardware Notes

The app is designed primarily for Windows, though `system_tasks.py` contains macOS and Linux branches for some actions.

Windows-specific behavior:

- Exact volume uses `pycaw` and `comtypes`.
- App launch commands use names such as `start chrome`, `notepad`, `calc`, `code`, `explorer`, and `start cmd`.
- Lock uses `ctypes.windll.user32.LockWorkStation()`.
- Shutdown/restart use `shutdown /s /t 5` and `shutdown /r /t 5`.

Risky actions already ask for spoken confirmation in `assistant/commands.py` before shutdown, restart, and clearing notes. Preserve confirmation behavior for destructive or disruptive commands.

Avoid running the full assistant casually in automation because normal mode starts the continuous voice loop, and `listen()` requires microphone access and internet access for Google speech recognition.

## Data and Generated Files

`data/notes.txt` is user data. Do not overwrite or clear it unless the task explicitly asks for that behavior.

Screenshots are saved to `assets/screenshots/`, which may not exist until runtime. That folder is generated by `take_screenshot()`.

`config.json` is user-editable state. Changes to names or assistant settings may be made by voice commands through `update_setting()`, so treat it as runtime state as well as project config.

## Dependencies and Setup

Use the README setup flow:

```bash
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

Dependencies include:

- `SpeechRecognition`
- `standard-aifc`
- `pyttsx3`
- `pyautogui`
- `pyscreeze`
- `pillow`
- `psutil`
- `PyAudio`
- `pycaw`
- `comtypes`
- `customtkinter`

PyAudio can be difficult to install on Windows. The README suggests `pipwin install pyaudio` if normal installation fails.

Ollama models must be kept off the system drive (C:); any other drive (D:, E:, F:, ...) is fine. The point is to keep multi-GB model files off the small system drive, not to mandate one letter. The environment variable `OLLAMA_MODELS` points at the folder (currently `E:\ollama\models`). Unset is not allowed: Ollama then falls back to its profile folder on C:.

## Verification

There are small standard-library tests under `tests/`, plus a safe smoke-test CLI mode.

`python scripts/run_tests.py --fast` runs everything except the modules that open windows, bind ports, launch Chromium or call a model (a few minutes); `--slow` runs only those, so CI runs the two halves as two jobs that start together, and the split comes from `SLOW_PREFIXES` in the runner rather than a second list of names. Plain
`python scripts/run_tests.py` is the full set (about ten minutes measured on this machine) and the one that gates a release. A machine-wide lock (`vave-test-run.lock` in the temp folder, `VAVE_TEST_RUN_LOCK` to move it) stops two runs from closing each other's real windows; `--strict-warnings` turns an unclosed file or socket into a failure.
Both reuse the project `venv` automatically when a global Python was used by
mistake, record each run in `data/test_history.json` (the doctor reports a test
that failed before and passes now), and note any file a run added to the real
`data/` folder.

The runner reports two kinds of data leak at the end of a run: a file a test *added* to the real `data/` folder, and a store it *rewrote*. The second kind hid the phone chat log and the reminder store for weeks, because a name-only check never sees a write to a file that was already there.

Two gate rules that keep a green run honest: a failure listed in
`data/test_quarantine.json` (reason and date required) is run and printed but
does not fail the gate, and the doctor reports expired or stale entries; a
leaked thread, socket or Tcl object ("Exception ignored in", `Tcl_AsyncDelete`,
`ResourceWarning: unclosed`) fails the gate unless `--allow-teardown-noise` is
passed. `data/coverage.json` keeps a 30-run history and the doctor warns on a
drop of more than a point, or when the percentage came from a failing run.
`tests/test_chaos_recovery.py` spawns real processes to prove a claim race has
one winner and a crash resumes without repeating a finished step.

Agent API: `/api/agents/{id}/token` mints a per-agent credential (hash stored,
returned once) and the middleware allows it only the capability catalog, its
own heartbeat, a capability request and submitting a task; `request_capability`
takes the asker from the token, never from the body.

Low-risk syntax check:

```bash
python -m compileall -q main.py assistant gui vave_gui.py
```

Safe command-router smoke check:

```bash
python main.py --smoke-test
```

GUI launch for manual testing only:

```bash
python vave_gui.py
```

Do not run `python main.py` automatically during agent verification. It starts the continuous voice listening loop and can keep running or wait on microphone/TTS resources. For automated testing, use `compileall`, `--smoke-test`, or one-shot `--text "..." --no-speech` commands unless the user explicitly asks for a different runtime check.

Manual runtime check for the user:

```bash
python main.py
```

Manual runtime checks require a working microphone, speakers/TTS engine, and internet access for Google speech recognition. Give the user instructions instead of launching the assistant yourself. System commands can affect the local machine, so avoid casually testing shutdown, restart, lock, volume, and screenshot behavior without user intent.

## Current Limitations and Future Scope

Known limits in Version 1.2:

- No package metadata or installer.
- Command parsing is mostly substring matching, so overlapping phrases can misroute.
- `notes.py` assumes `data/` exists.
- Speech recognition depends on Google's online recognition service.
- Much of `system_tasks.py` is Windows-first. Volume and lock now have macOS
  and Linux backends, but window automation and some app-launch paths are still
  Windows-only. Platform-specific imports must stay lazy so the app still
  starts everywhere.
- The API authenticates remote clients with paired device tokens that expire
  (30-day default) and rotate through an audited endpoint; rate limits are
  persisted in SQLite. Agents mint their own expiring credential
  (`POST /api/agents/{id}/token`, `agent_token_ttl_seconds`), and notifications
  reach a connected client, Telegram or the opt-in Web Push channel. See
  `docs/control-plane.md` for the full list of known gaps.
- Control plane steps run through `ai_brain.run_task_step()` and can be
  interrupted between tool calls by a cancel token.
- A running step is interrupted between tool calls, not inside one. A shell
  command already running finishes first.
- A new tool must be added to `TOOL_CAPABILITIES` in `capabilities.py` with
  the right risk tier. Unmapped tools are denied inside tasks (deny by
  default); `tests/test_report_security.py` pins full coverage, so add the
  mapping or the suite fails.
- Browser work needs `pip install playwright && python -m playwright install
  chromium`. Some sites serve an empty page to a headless browser, so
  `browser_headless` defaults to false.
- `gitlab_propose_fix` sends the whole file, never a diff, and never merges.
- Adding a service usually needs no code: store a credential and use
  `web_api_get`/`web_api_call`. Write a module only when the flow needs exact
  operations, as the GitLab fix flow does.
- VAVE never types a password. A login wall is handed to the user through
  `browser_wait_for_login`.
- File access is opt-in per folder and resolved-then-checked. Never add a path
  that skips `files.resolve()`; that function is the boundary.
- A step is retried three times by default; after that the task fails.
- Interrupted tasks are resumed once at startup: `main.py` and the GUI call
  `assistant/bootstrap.resume_interrupted_tasks()`, which wraps
  `executor.resume_interrupted()`. `POST /api/tasks/resume` still exists for
  resuming on demand.
- Notifications reach a connected client, Telegram or the opt-in Web Push
  channel (`web_push_enabled`, obeying the same quiet policy); notification
  history is in memory only.
- Never put a credential in a tool argument, a log or an event message. Store
  it with `plane.secrets.put()` and pass `secret://<name>`; the control plane
  resolves it when the tool runs. `data/secret.key` is not in the database and
  is not recoverable if lost.
- Agent and device health is swept on read, and also by the background
  `assistant/health_sweep.py` daemon (started from `bootstrap_safety()` on the
  `health_sweep_seconds` cadence; 0 disables it). An agent can hold its own
  credential (`POST /api/agents/{id}/token`), which expires after
  `agent_token_ttl_seconds` and can be inspected with
  `GET /api/agents/{id}/token`; without one it calls through a paired device.

Likely future work:

- Give `system_tasks.py` real cross-platform implementations.
- Make command routing more structured to reduce accidental matches.
- Add safer abstractions around app launching and destructive system commands.

## GUI Development Rules

- Use `python vave_gui.py` for manual GUI work.
- Do not start microphone listening automatically from the GUI; the user must click Start Listening.
- GUI updates must happen on the CustomTkinter main thread. Worker threads should emit events through `EventBus`, then the app should poll with `after()`.
- Prevent duplicate listener threads. Start should be disabled while voice listening is active.
- Stop should be safe when the listener is inactive.
- Text command input should not require the microphone.
- Smoke Test in the GUI must use the safe existing smoke-test path and avoid real browser/app/volume/screenshot/destructive side effects.
- Keep GUI files modular under `gui/`; do not collapse everything into `main.py`.
- Do not add web frameworks, Electron, Node, or browser-based UI layers.

## Working With Another Agent In This Repo

More than one agent session can work this tree at the same time. The rules that
keep a merge cheap:

- One branch per concern (`refine/<topic>`, `fix/<topic>`); never commit another
  session's in-progress files - stage paths explicitly, not `git commit -a`.
- Prefer adding a new module or a new function over editing a file another
  session is likely to be inside; if you must touch a shared file, keep the diff
  to the lines your change needs.
- Write the reason in the commit body. The other session reads commit messages
  (not your chat) when it decides whose version of an overlapping change wins.
- Run `python scripts/run_tests.py --fast` before every commit; it records the
  run in `data/test_history.json`, which is where the doctor looks for flakes.

## Agent Working Rules

- Keep changes small and consistent with the existing plain-Python module style.
- Prefer `rg` for searching, and exclude `venv/`, `__pycache__/`, and generated screenshot files.
- Do not edit dependency files under `venv/`.
- Do not clear `data/notes.txt` or rewrite `config.json` unless the task requires it.
- Preserve confirmation prompts for destructive or disruptive actions.
- Do not run `python main.py` automatically; provide manual runtime instructions instead.
- Use `python -m compileall -q main.py assistant gui vave_gui.py` and `python main.py --smoke-test` for safe automated checks.
- Use `python main.py --text "time" --no-speech` for one-shot command checks.
- For GUI work, use `python vave_gui.py` manually and keep all widget updates on the main thread through EventBus polling.
- Use available Codex planning, implementation, review, and critique features when they help quality without expanding scope.
- Use `assistant.controller.AssistantController` as the integration point for assistant loops.
- Use `assistant.commands.execute_command()` as the main integration point for new voice command behavior.
- Keep platform-specific behavior isolated in `assistant/system_tasks.py`.
- A module that writes under `data/` must resolve the folder through `assistant.paths.data_dir()` (pinned module attribute for tests, resolver for real use). A fixed `os.path.join(os.path.dirname(__file__), "..", "data", ...)` ignores `VAVE_DATA_DIR` and a configured profile, and lets a test write the user's real stores. `tests/test_data_dir_guard.py` fails when a module does that.
- Update `README.md` when user-facing commands, setup steps, or config keys change.

<!-- caveman-begin -->
Respond terse like smart caveman. All technical substance stay. Only fluff die.

Rules:
- Drop: articles (a/an/the), filler (just/really/basically), pleasantries, hedging
- Fragments OK. Short synonyms. Technical terms exact. Code unchanged.
- Pattern: [thing] [action] [reason]. [next step].
- Not: "Sure! I'd be happy to help you with that."
- Yes: "Bug in auth middleware. Fix:"

Switch level: /caveman lite|full|ultra|wenyan-lite|wenyan-full|wenyan-ultra
Stop: "stop caveman" or "normal mode"

Auto-Clarity: drop caveman for security warnings, irreversible actions, user confused. Resume after.

Boundaries: code/commits/PRs written normal.
<!-- caveman-end -->
