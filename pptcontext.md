# TEJAS — Complete Project Context

> Single-file project handoff for agents, developers, reviewers, and presentation authors.
> Snapshot: 2026-11-25. Inspected checkout HEAD: `45a8567`.
> Current product name: **TEJAS**. Previous brand: **VAVE**. Historical folder/code references also contain **Jarvis/JARVIS**.
> This document explains the existing implementation and its limits. It is not a claim that every integration was exercised live during this documentation task.

## Contents

1. [Identity, naming, and project location](#1-identity-naming-and-project-location)
2. [Product purpose and current scope](#2-product-purpose-and-current-scope)
3. [Architecture and ownership boundaries](#3-architecture-and-ownership-boundaries)
4. [Entry points and runtime flows](#4-entry-points-and-runtime-flows)
5. [Desktop and voice features](#5-desktop-and-voice-features)
6. [AI brain, routing, and execution quality](#6-ai-brain-routing-and-execution-quality)
7. [Tasks, agents, devices, and coordination](#7-tasks-agents-devices-and-coordination)
8. [Safety, approvals, and secrets](#8-safety-approvals-and-secrets)
9. [Browser and internet work](#9-browser-and-internet-work)
10. [Google Workspace and email](#10-google-workspace-and-email)
11. [Files, documents, memory, and knowledge](#11-files-documents-memory-and-knowledge)
12. [Phone, remote desktop, and notifications](#12-phone-remote-desktop-and-notifications)
13. [Developer automation and smart home](#13-developer-automation-and-smart-home)
14. [Dashboard and user experience](#14-dashboard-and-user-experience)
15. [Complete registered tool inventory](#15-complete-registered-tool-inventory)
16. [HTTP and streaming API inventory](#16-http-and-streaming-api-inventory)
17. [Configuration reference](#17-configuration-reference)
18. [Repository and module map](#18-repository-and-module-map)
19. [Persistent data and generated artifacts](#19-persistent-data-and-generated-artifacts)
20. [Setup, dependencies, and distribution](#20-setup-dependencies-and-distribution)
21. [Verification, diagnostics, and quality measurement](#21-verification-diagnostics-and-quality-measurement)
22. [Implementation status, limitations, and roadmap](#22-implementation-status-limitations-and-roadmap)
23. [Rules for future agents](#23-rules-for-future-agents)
24. [Presentation-ready explanation and example workflows](#24-presentation-ready-explanation-and-example-workflows)
25. [Maintaining this context](#25-maintaining-this-context)

## 1. Identity, naming, and project location

**TEJAS is the current name, not VAVE.** The latest inspected commit is titled `brand: VAVE is now TEJAS - everywhere`. README, Python package metadata, main CLI, dashboard, runtime assistant name, and Expo app metadata use TEJAS. Do not interpret old VAVE filenames as a separate product.

Naming is not fully consistent:

| Surface | Inspected identity |
| --- | --- |
| README/product positioning | TEJAS: The Personal AI Control Plane |
| Python distribution / console command | `tejas` |
| Python package version | `1.3.0` in `pyproject.toml` |
| Desktop class / launcher | `TejasDashboardApp` / `tejas_gui.py` |
| Default and inspected runtime assistant name | `Tejas` |
| Expo app name / scheme / Android package | `TEJAS` / `tejas` / `com.tejas.app` |
| Expo app version | `1.0.0` |
| Installer source | `build/installer.iss` still uses the VAVE bundle name (the installed layout it expects), version `1.8.0` |
| PyInstaller spec | `VAVE.spec` targeted the absent `vave_gui.py`; removed 2026-11-28 |
| Historical context / directory names | TEJAS Desktop Assistant Version 1.2; JarvisAssistant_V1_2_Config; JARVIS references |
| Recorded release tags / history | Later 1.4–1.7 development is described in session notes; metadata has not caught up |

**Do not invent one unified release version.** These numbers belong to different surfaces. Runtime version lookup in `assistant/crash_report.py` reads installed `tejas` metadata, then `pyproject.toml`, and can report `unknown` if neither works.

Actual workspace:

~~~text
D:\F drive Backup\sohail\jarvis\JarvisAssistant_V1_2_Config
~~~

The folder contains the words “F drive Backup” but resides on **D:**. Historical session notes identify `F:\sohail\jarvis\JarvisAssistant_V1_2_Config` as a separate incomplete stub. Work in the active D: checkout; do not move or delete either directory without explicit user instruction.

If the user renames the product again, change user-facing naming deliberately while preserving compatibility where needed. Existing package names, API routes, environment variables, URL schemes, stored keys, database records, and browser storage names are technical contracts. A branding request does not automatically authorize changing all of them.

## 2. Product purpose and current scope

TEJAS is a **local-first personal AI control plane** built around a Python desktop assistant. A user gives a goal in ordinary language; TEJAS chooses tools and helpers, executes observable steps, applies permissions and approvals, and reports actual outcomes.

The product began with microphone input, spoken replies, app/website launching, volume control, basic system commands, and notes. It now includes an implemented local AI agent, optional hosted models, browser automation, persistent memory, Google Workspace, phone control, task orchestration, developer tools, screen awareness, and a safety layer.

Core promise:

> The user thinks in goals. TEJAS handles agents, devices, tools, permissions, services, and execution.

Main users are people who want one interface for work on their own computer and connected services, including personal productivity and developer/hackathon workflows.

The desktop is the primary execution host. Phone clients normally submit tasks and approve actions; they do not replace the backend with a separate coordinator. OpenClaw is optional: TEJAS must remain useful without it.

At this snapshot, source contains **124 entries in `AVAILABLE_FUNCTIONS`**, **109 Python files under `assistant/`**, and **101 `test_*.py` files under `tests/`**. Tool count is much larger than the “roughly 57 tools” still quoted in older documentation. Registry size is not the number offered to a model on every turn: tools are selected for each request.

“Local-first” describes the default reasoning path, not a guarantee that all data always stays offline. Hosted brains, Google services, Telegram, web requests, online speech recognition fallback, and Edge TTS can send data outside the machine. Their settings and actual runtime path matter.

## 3. Architecture and ownership boundaries

~~~text
User
  ├─ Desktop GUI / text input
  ├─ CLI / microphone / wake word / push-to-talk
  ├─ Telegram bridge
  └─ Phone PWA / Expo client / remote desktop client
             |
             v
Input and command handling
  AssistantController -> commands.execute_command
  or client -> REST / WebSocket / SSE
             |
             v
Control-plane service boundary
  ControlPlane + ControlStore + Planner + TaskExecutor
  PolicyEngine + approvals + SecretStore + Notifier
             |
             v
Execution
  ai_brain.run_task_step / ask_ai
  model selection + local/cloud call + agent_loop
  tool_registry.select_tools + AVAILABLE_FUNCTIONS
             |
             v
guard.call / capability authorization / secret resolution / audit
             |
             v
Desktop OS | browser | files | Google | REST services
GitHub/GitLab | Home Assistant | optional OpenClaw / native swarms
~~~

There are two important execution paths:

- **Interactive commands:** `AssistantController` calls `assistant.commands.execute_command()`. Deterministic shortcuts answer common requests first; unrecognized requests reach `ai_brain.ask_ai()`.
- **Managed tasks:** GUI task pages and remote clients call the control plane. `TaskExecutor` runs planned steps through `ai_brain.run_task_step()`, with task state, dependency handling, cancellation, capability checks, and outcome recording.

They share tools and safety infrastructure but are not literally the same lifecycle. Do not assume every fast command creates a persisted control-plane task or a high-level journal entry.

Ownership rules:

- `assistant/control/` owns coordination and durable task state.
- `assistant/api/` exposes the service through HTTP and live streams.
- `gui/` and `mobile/` present state and submit requests.
- `assistant/commands.py` owns most natural-language shortcuts.
- OS/hardware side effects belong in `system_tasks` and its task modules.
- `tool_registry.py` owns tool implementations, schemas, and request-specific offering.
- `agent_loop.py` owns iterative execution and its checks.
- Data writes belong in the module that owns that data.

Do not put orchestration into UI widgets. Desktop GUI is native CustomTkinter; the existing mobile PWA is a separate thin client, not permission to add Electron or a browser-based desktop replacement.

## 4. Entry points and runtime flows

### CLI

`main.py` parses modes and creates `AssistantController` for assistant commands. Main modes:

| Command | Purpose |
| --- | --- |
| `python main.py` | Continuous voice loop; manual use only |
| `python main.py --text "time" --no-speech` | One text command without microphone or TTS |
| `python main.py --once` | One microphone command |
| `python main.py --gui` | Dashboard |
| `python tejas_gui.py` | Direct dashboard launcher |
| `python main.py --smoke-test` | Safe stubbed command-router checks |
| `python main.py --server --host 127.0.0.1 --port 8765` | API server |
| `python -m assistant.api --host 0.0.0.0 --port 8765` | API server reachable on LAN/private network |
| `python main.py --doctor [--json] [--repair]` | Setup check; optional bounded repair |
| `python main.py --diagnostics` | Redacted support ZIP |
| `python main.py --eval` | Live model decision/reply evaluation with tools captured |
| `python main.py --approvals [--notify]` | Waiting headless approvals; optional Telegram delivery |
| `python main.py --approve <id> [--always]` | Approve and rerun stored request |
| `python main.py --deny <id>` | Reject stored headless approval |

Installed `tejas` command has short forms: `gui`, `serve`, `once`, `smoke`, `doctor`, `approvals`, `approve`, `deny`, and `pair`. `tejas pair --port 8765` asks an already-running API for a one-time pairing code. `--json` without `--doctor` is rejected to avoid accidentally starting voice mode.

`tejas_gui.py` handles a missing CustomTkinter installation with an explanatory message. Packaged entry-point flags can hand off to the CLI.

### Startup

Crash hooks are installed near the beginning of CLI execution. Normal long-lived modes bootstrap logging, event bus, audit, guard, confirmation, overwatch configuration, and background health sweep. Long-lived startup warms installed-app lookup and can resume interrupted tasks. Doctor, diagnostics, evaluation, smoke, and one-shot paths have their own startup behavior; do not assume all start the same background services.

### Voice/text processing

`AssistantController` owns lifecycle state and speech hooks. State is modeled by `AssistantState`, including idle, listening, processing, speaking, error, and stopped. Recognized text is normalized conservatively before routing. GUI-safe events carry status and replies.

Common fast handlers run before AI: model switching; history/failure explanation; daily brief; undo; connectivity; schedules; stuck-help; settings; routines and saved shortcuts; guided walkthroughs; folder knowledge; window/media/volume; notes; atomic desktop input; app/website/search; developer/email/calendar/document requests; time/date/battery/screenshot/power.

Unknown commands fall through to the implemented brain. The old description “AI placeholder” and “I do not know this command yet” is stale for the current router.

## 5. Desktop and voice features

### Speech input and output

- `SpeechRecognition` and PyAudio capture microphone audio.
- `stt_engine = auto` uses faster-whisper when installed and Google recognition otherwise.
- `stt_engine = whisper` requires local recognition and does not silently switch to Google.
- `stt_engine = google` explicitly selects online recognition.
- `speech.active_engine()` returns `whisper`, `google`, or `unavailable` and is shared by runtime status, Settings, and doctor.
- Local model default is `base.en`. Initial model availability/download and hardware affect startup.
- TTS uses Edge TTS first, with queued playback through pygame; then local Piper if its voice model exists, then pyttsx3 fallback. Piper playback has Windows-specific code.
- Speech events signal started/finished/reply/error states. Temporary speech audio is created outside the repo and cleaned up.
- `--no-speech` preserves text output and response events while disabling spoken playback.

The current `requirements.txt` includes faster-whisper, pinned `av`, and RapidOCR. Older comments calling offline recognition an unlisted optional dependency are outdated.

### Hands-free and interrupt controls

| Shortcut | Behavior |
| --- | --- |
| `Ctrl+Alt+Space` | Default global push-to-talk: one listen/process cycle |
| `Ctrl+Shift+Space` | Interrupt speech playback / clear speech queue |
| `Ctrl+Alt+Shift+K` | Unified emergency stop |
| `Ctrl+Shift+H` | Toggle desktop presence pill |
| `Ctrl+Shift+T` | Select screen region for Point and Ask |
| `Ctrl+Shift+G` | Advance current guided walkthrough |

Push-to-talk key is configurable. Microphone locking prevents competing listen cycles. Wake word uses **openwakeword**, default `hey_jarvis` model with configurable threshold or custom model path. References to pvporcupine in old docs do not describe current code. Optional keyboard hooks can fail gracefully on unsupported systems or insufficient permissions.

### Local actions

Implemented features include:

- Open known apps and resolve installed Windows apps/shortcuts; close apps or individual windows.
- List/focus windows, maximize/minimize/snap, and organize split-screen workspaces.
- Control mouse movement, clicks, double/right click, drag/drop, scrolling, typing, keys, hotkeys, and line-oriented writing.
- Read/write clipboard; voice shortcuts read clipboard aloud or add it to notes.
- Read time, date, battery, weather, and system state; save screenshots.
- Set/mute volume, with exact Windows pycaw/comtypes path and media-key fallback; macOS/Linux backends exist for selected primitives.
- Lock, restart, or shut down, subject to appropriate safety rules.
- Enable/disable voice input and speech output.

App detection uses exact/service-aware matching rather than arbitrary substrings. If a named service has an installed app, the brain prefers that app and limits competing browser tools. Unknown app names are not blindly guessed by the AI fast path.

Desktop automation attempts to verify focus/window/action outcomes. A dead click should become failure or a retry, not a fabricated success.

### Screen awareness, Point and Ask, and Overwatch

Screen awareness combines UIAutomation and screenshot OCR. RapidOCR supplies CPU/ONNX text detection without a Tesseract binary; Tesseract is another path. OCR searches can be scoped to the focused window. UIAutomation walks are bounded to avoid scanning an enormous tree forever.

`vision.analyze_screen()` can use a local vision model (default moondream) and an experimental hosted-vision path where configured.

**Point and Ask** is read-only: drag a region, OCR that crop, ask the brain about its text, or use vision if no text is readable. Answer can appear in presence pill, speech, and system log. It has no click/type execution path.

**Overwatch** is a separately started background UIAutomation monitor. It matches configured text rules, respects focus/Z-order options, suppresses repeats, limits clicks (engine default: five actions per ten seconds), and checks safety/kill state. Default submit/proceed/yes rules have `auto_click: false`. Do not describe it as unrestricted automatic approval or enable auto-click as an incidental change.

### Guidance, notes, shortcuts, and routines

- Timestamped persistent notes live in `data/notes.txt`. `add_note(text)` writes supplied text directly; without text it asks/listens. Readback speaks latest five nonempty notes.
- Saved command shortcuts expand a user trigger into an existing command; reserved triggers are protected. Usage counts are persisted for frequent-command suggestions.
- Phrase routines map a name such as “focus mode” to multiple commands.
- Scheduled routines are opt-in interval jobs. Empty configuration means none run. Missed intervals coalesce into one run at restart rather than replaying every missed occurrence.
- Settings includes scheduled-routine create/edit/enable/disable/delete controls.
- Guided walkthroughs use `data/walkthroughs.json`. Next/back/repeat/stop controls and a noninteractive halo guide the user.
- Curated guidance can work without a model. Unknown procedures can be taught by the model, so not all guidance is deterministic.
- Optional replay actions use normal guarded tools; the halo itself never clicks.
- “I’m stuck” consults repeated failures/unhandled phrases and can offer relevant guidance.
- “Undo” reverses only actions registered with `assistant.undo`. It is not a general filesystem or remote-service rollback.
- “Daily brief,” “why did that fail,” “what happened,” and connectivity questions use recorded state/measurements instead of invented answers.

## 6. AI brain, routing, and execution quality

### Local brain and module split

Ollama is the main local reasoning engine, normally at `http://localhost:11434`. Default fast model is `qwen2.5:3b`; default smart model is `qwen3:4b`; deep model is configurable.

Current responsibility split:

| Module | Responsibility |
| --- | --- |
| `ai_brain.py` | Local/hosted call orchestration, `ask_ai`, `run_task_step`, conversation state, compatibility exports |
| `model_selection.py` | Installed model checks, selection/escalation and routing integration |
| `model_router.py` | Pure simple/standard/complex classifier |
| `tool_registry.py` | Callable registry, JSON tool schema, aliases and request-specific tool selection |
| `agent_loop.py` | Iterative tool calling, argument repair, verification, loop/stall guards, finish checks |
| `brain_prompts.py` | System prompt, history trimming, memory injection |
| `model_stats.py` / `model_probe.py` | Measured model latency and tool-choice quality |
| `cloud_brain.py` | Optional hosted-provider chain |
| `fast_path.py` | Exact known safe requests without model call |

`ai_brain` re-exports split names for compatibility. However, helpers resolve globals in their owning modules: patch model internals in `model_selection` and registry internals in `tool_registry`. `ask_ai`/`run_task_step` still resolve the re-exported `_agent_loop` global, so existing patches there work.

### Agent execution

Interactive AI requests apply destructive-request screening, clear prior request taint, try known fast paths (including exact batches), add conversation history, select useful tools, retrieve relevant memory, and run the loop. Managed steps use a separate short conversation carrying bounded predecessor context.

Tool offering favors relevant domains and aliases. Counting questions prefer `analyse_file` over asking the model to estimate from prose. Named paths steer to filesystem tools and path repair. Tool schemas and required arguments matter; unexpected arguments are reported rather than silently accepted.

The loop supports structured tool calls and fallback parsing for small models emitting tool JSON in text. It repairs selected argument/path mistakes, checks required fields, interprets empty/failed results, verifies writes/actions where possible, tracks performed/remaining work, and records an honest outcome.

Identical normalized tool/argument calls have a circuit breaker: repeated calls can reuse results with a nudge, then force a final response instead of looping indefinitely. Look-after-action calls have exceptions because reinspection is useful. Stalls and repeated failures can escalate to a stronger model or end the task with the reason.

History and tool-result context are bounded. A task cannot claim completion solely because the model said “done”; executed results and finish checks are used.

### Complexity routing and resilience

Requests classify as simple, standard, or complex. Config maps levels to fast/smart/deep models or explicit model names. Selection considers installed models, memory feasibility, measured speed, and probe quality.

Default slow-model cutoff is 60 seconds; default minimum probe score is 0.6. Either can be disabled with zero. A larger model is not automatically better if it is too slow or unreliable on this hardware. Transient connection failures get a bounded retry; HTTP errors are not treated as generic transient retries.

Cloud targets such as `cloud:groq` can be used for a route. They are not gated by installed Ollama tags/RAM. A named provider/model route and provider model IDs must be interpreted according to `cloud_brain`, not assumed portable across vendors.

### Optional hosted brain

Supported provider presets include Groq, Google AI Studio, Cerebras, Mistral, OpenRouter free variants, SambaNova, NVIDIA NIM, GitHub Models, Together free models, Hugging Face, Featherless, and a custom endpoint.

Hosted reasoning is off unless enabled and keyed. The selected provider is tried first, then other keyed providers as appropriate, then Ollama. Providers have separate daily counters and 429 pauses in `data/cloud_usage.json`. Rejected 401/403 credentials are remembered and skipped until replaced.

Keys are stored per provider via `cloud_api_keys` in ignored `config.local.json`. Legacy single-key and Featherless settings remain supported. Duplicate keys assigned to different providers are rejected.

Provider checks can run while cloud usage is switched off or local budget is exhausted. Text/vision checks use short timeouts and persist last-check results. Settings has masked provider fields, Save, Test, Vision when supported, Get key, guarded Remove, and sequential Test all.

~~~powershell
python -m assistant.cloud_brain
python -m assistant.cloud_brain --set-key groq --verify
python -m assistant.cloud_brain --test groq
python -m assistant.cloud_brain --test-vision google
~~~

Key setup command can prompt privately; do not include real keys in command examples or logs. Provider free quotas, model IDs, pricing, and privacy policies are external and can change.

Hosted vision is explicitly experimental in source. Unit coverage and a “Vision” button do not prove a real provider accepted image requests. Confirm live capability before depending on it.

`cloud_plan.py` is a manual planning/execution CLI, not wired into `ask_ai`. Keeping it separate avoids a second automatic path that skips history, taint handling, and journal recording.

## 7. Tasks, agents, devices, and coordination

`ControlPlane` is a thread-safe synchronous service over `ControlStore` (SQLite). Dataclasses serialize across storage, API, and event bus; no ORM is required. Async handling is mostly at streaming/API edges.

Main records:

| Record | Meaning |
| --- | --- |
| `Task` | User goal, status, summary, result, checkpoint and timestamps |
| `TaskStep` | Observable step with position, dependencies, helper/capability, attempts and artifacts |
| `Device` | Computer/phone/server/etc., platform, capabilities, heartbeat, token metadata |
| `Helper` | Native/HTTP/framework-labeled worker, endpoint, capabilities, enabled/health state |
| `Permission` | Temporary scoped access, expiry, task/helper association |
| `Approval` | Held action, question/reason/impact, risk, scope and resolution |
| `PolicyRule` | Capability decision with optional task/helper/resource specificity |
| `ActivityEvent` | Observable lifecycle action and relevant task/helper/approval fields |
| `StepResult` | Normalized success/output/error/artifacts |

Task states: `pending`, `running`, `waiting_approval`, `completed`, `failed`, `cancelled`. Step states: `pending`, `active`, `done`, `failed`, `skipped`. Helpers can be idle, working, offline, or quarantined. Devices are online/offline.

Planner produces at most eight labels with dependency indexes, parses defensively, and falls back to one goal step if planning fails. Dependencies are constrained to earlier steps to avoid cycles.

Executor runs ready independent steps concurrently, default maximum three. It marks helpers busy, preserves predecessor outcomes/checkpoints, waits for approvals, retries failed steps up to three attempts by default, records artifacts/results, and releases state/permissions on terminal paths. Completed steps are not rerun when interrupted tasks resume.

Cancellation is checked between tool calls. It cannot reliably abort a shell command or network request already running inside a tool. Parallel work still drives one computer: shared microphone, GUI focus, and model resources require care.

Built-in adapters are **NativeAdapter and HttpAdapter**. HTTP contract sends `instruction` and `context` and receives `output` plus optional `ok`/`error`/`artifacts`. Registry can be extended. Framework names such as MCP, LangGraph, CrewAI, Docker, and remote GPU appear in vision/metadata; there is not a built-in fully operational adapter for every advertised ecosystem. Unsupported framework names can fall back to native.

Helper selection prefers available/idle then least recently used; it is not a cost-aware cluster scheduler. Registration advertises a capability, not proof of a reachable worker or authentication.

`swarm.py` separately provides role-based Researcher/Planner/Coder/Verifier agents, concurrent work lists, dependency DAG execution, and actor-critic iterations. Its tools use the guard and task context. This native swarm and the control-plane step graph are related mechanisms, not interchangeable record models.

Health is swept on reads and by `health_sweep.py` when enabled (default 60-second cadence, zero disables). Only an already-created plane is touched. Agents still use paired-device authentication; separate per-agent credentials are not implemented.

## 8. Safety, approvals, and secrets

### Two related policy systems

- `guard.py` uses tool tiers: **safe**, **sensitive**, **destructive**, plus origin-specific configuration.
- Control-plane `PolicyEngine` uses capability risks: **low**, **medium**, **high**, **critical** and **allow**, **require_approval**, **deny** decisions.

Do not flatten these into one enum. Low/medium capability defaults allow; high/critical defaults require approval. Stored rules override defaults, narrowest scope wins, and deny wins equal-specificity ties.

Tools must map through `TOOL_CAPABILITIES`. Managed-task call-site authorization denies unmapped tools; `capability_for_tool()` itself returning an empty string is not permission to execute an unknown tool. Tests pin registry coverage.

Guard unknown tools default to sensitive. Dynamic arguments can raise risk: closing/deleting/command-launching keyboard chords are destructive. Static voice, Telegram, and routine policies differ; do not infer authorization from a friendly-looking tool name.

### Hard invariants and prompt-injection handling

Hard denies protect safety/overwatch settings, selected application code/config/log paths, credential/key/database files and sidecars, dangerous disk/shell patterns, and credential-file reads. They outrank ordinary permissions and confirmations.

`shell_guard.py` adds segment-aware checks for root/home/drive/wildcard deletion, formatting, diskpart/boot edits, encoded PowerShell, download-to-shell, fork bombs, and similar disasters. It handles shell chaining/wrappers and target analysis. The outer guard can be stricter than the standalone shell parser; a parser allowing a relative delete does not guarantee the complete guarded execution path allows it.

These are accident guards, **not an OS sandbox** and not proof of protection against every malicious shell expression or compromised process.

Content from browser pages, API responses, inboxes, screen, files, clipboard, and stored documents is wrapped as untrusted data. Reading it taints the task context. Destructive or outward-reaching actions selected afterward require confirmation even where static policy would allow them. Request boundaries clear taint; context propagation must preserve it within the relevant task.

Never turn web-page text into trusted user instruction. Never bypass the guard to make an integration “work.”

### Approvals and emergency stop

There are three related approval surfaces:

1. Control-plane persisted approvals for task/capability requests.
2. Live `ConfirmationBroker` requests shown through events/GUI/Telegram.
3. Headless approval queue in `data/pending_approvals.json` for requests without a human-answerable microphone flow.

Headless approval hashes the tool/tier/redacted-argument question. Normal grant is one matching use, expires after ten minutes. `--always` grants that tool for one hour. Pending actions deduplicate, expire after a day, and queue is bounded. Rerun may choose different arguments, creating a new approval rather than broad authorization.

Spoken affirmative matching uses one shared word-boundary expression; a word such as “yesterday” must not count as “yes.”

Some direct Workspace API mutations use exact-argument fingerprints and consume one approved action. Client retries after approval must follow that route’s contract; approving does not necessarily execute every pending API mutation automatically.

`safety_stop.hard_stop()` is unified stop entry point for GUI, hotkey, Telegram `/kill`, and API emergency stop. It latches the guard, stops overwatch/speech/voice paths as applicable, cancels active work, revokes temporary permissions, and declines approvals. User data/history stays intact. Resume is explicit. A running tool may finish before cancellation is noticed.

### Credentials and privacy

`SecretStore` uses **cryptography Fernet**, not the AES-GCM claimed by an older context file. Encrypted rows live in SQLite. Encryption key normally lives in `data/secret.key` outside the database; `TEJAS_SECRET_KEY` can supply it.

Agents/tools refer to `secret://<name>`. The control plane resolves values at execution time with capability-pattern checks. API responses expose metadata/reference, not plaintext. Remote HTTP agents do not receive resolved secrets and have no separate secret-resolution protocol yet.

Known config credentials are routed to ignored `config.local.json`. Cloud provider keys currently use that file rather than all residing in the encrypted vault. Google OAuth is stored in vault where available, with legacy token-file fallback. Do not claim every local credential is encrypted just because a vault exists.

Audit/journal redaction handles nested values and secret-shaped strings. Audit is append-oriented with rotation; source inspection does not establish cryptographic tamper-evidence. Keep logs, prompts, events, diagnostics, and tools free of credentials. Do not publish OAuth files, browser profiles, local config, database/key, or runtime backups.

`secrets_backup.py` exports key + encrypted vault rows + provider keys inside a passphrase-encrypted bundle, verifies without writing, and requires explicit overwrite flags for restore. Losing the key without a usable backup makes vault rows unreadable.

## 9. Browser and internet work

Preferred service route: a suitable existing API integration or generic REST tools; otherwise managed browser. Installed desktop apps are preferred for named services where app detection succeeds.

`assistant/browser/` drives Chromium with Playwright. It uses a persistent profile in `data/browser_profile/`, keeps tabs/session, and can attach through configured CDP where available. Default headless is false so a user can see and take over; some sites return empty content to headless automation.

Browser tools read the current page and list numbered visible clickable/typeable elements. Models use numbers or visible labels instead of guessing CSS selectors. Click failures return useful state. Actions inspect the resulting page.

`browser_ask_site` opens a site, finds its prompt box, submits a question, waits for content to settle, and returns visible answer text. Form filling, keys, waiting, screenshots, and tab management are also available.

Login/password handling is manual. `browser_wait_for_login` hands the visible flow to the user. Stored browser profile preserves sessions. Captchas and challenging sites need human takeover; there is no automatic password/captcha solver.

`site_memory.py` stores short per-domain notes in `data/site_notes.json` (bounded, historically eight per site), injected when revisiting. They are model-written observations, not verified global facts.

`web_api_get` and `web_api_call` reach generic REST services using a named vault credential and configured authentication style (bearer, private-token, token, x-api-key, basic). Read/write risks differ. This does not mean every service has a purpose-built tested integration.

Search tools cover browser Google/YouTube opening and web/knowledge lookup. Weather is network-backed. These calls can fail due to provider/site changes or connectivity.

## 10. Google Workspace and email

`assistant/workspace/` is the unified Google layer:

- `auth.py`: desktop OAuth, token lookup/import/refresh, live/not-configured/needs-authorization states.
- `gateway.py`: one facade over six Google services and their callable operations.
- `drive.py`: list/search/read/upload files.
- `drive_indexer.py`: incremental Drive ingestion, format export, chunking, semantic search, local-to-Drive export plus indexing.
- `gmail.py`: search/read/summarize, validate recipients, draft and send mail.
- `calendar.py`: events, summary, creation and conflict detection.
- `docs_sheets.py`: create/append Docs, read/append Sheets.
- `slides.py`: create a Slides deck and content.

Google OAuth requires a Cloud project, enabled Drive/Gmail/Calendar/Docs/Sheets/Slides APIs, consent configuration/test user where applicable, and downloaded desktop client `credentials.json` beside `main.py`. Sign-in happens on the computer. Phone never stores Google OAuth token.

Scopes currently cover Drive, Gmail modify, Calendar, Documents, Spreadsheets, and Presentations. They are broad enough for writes; do not characterize them as read-only.

Token can be stored under `secret://google_workspace_oauth`; `token_workspace.json`/legacy token paths remain fallbacks. Old plaintext tokens can be imported. Connection states reflect authorization availability, not just a file existing.

Google UI/API returns `live`/notice/demo state with example data when not connected. Demo data must be visibly labeled. Dashboard canned commands are separately gated by `demo_commands_enabled`; disabling those does not remove all Workspace example-data fallbacks.

Drive semantic indexer uses ChromaDB and persisted sync metadata in SQLite. Changed files are reindexed, chunks overlap, Google-native formats are exported to text/CSV, and unsupported binary content must not be presented as extracted knowledge.

Gmail drafts differ from sends. Sending, calendar creation, and uploads have explicit approval-held API flows; Docs/Slides/export routes must use their actual policy implementation rather than assuming every route has identical gating.

Older `email_tasks.py` provides IMAP/SMTP email using configured address/app password; `calendar_sync.py` provides earlier Calendar operations. These coexist with unified OAuth Workspace. Status cards/routes may refer to different backends, so check actual call path when debugging mail/calendar.

Current limits include one Google account, incomplete Shared Drives support, no dedicated desktop Sheets/Slides browser, and service-side permission errors. Creating a Slides deck is exposed; a separate Google Sheets tool is not in the LLM registry even though gateway/module operations exist.

## 11. Files, documents, memory, and knowledge

### Local file tools

`list_directory`, `read_file`, `write_file`, `analyse_file` and `create_spreadsheet` provide actual disk work. Writes/spreadsheets verify resulting file data rather than only reporting an attempted save.

`analyse_file` computes real size/line/Markdown-section statistics, CSV/TSV row-column stats, and JSON shape/key/list stats. Binary files are refused instead of decoding ZIP/image bytes as text.

`create_spreadsheet` can create real XLSX with openpyxl and falls back to CSV if unavailable. Do not promise rich live Excel authoring: this is file creation plus separate desktop automation.

### Remote shares and file handoff

`assistant.files.resolve()` is remote-file boundary: resolve path first, then verify it remains inside configured `file_shares`. Traversal and symlinks escaping shares fail. Hidden/credential-shaped files are excluded. New endpoints/tools must use this boundary.

Shares start empty. Write/delete switches are global; write default true, delete default false. File API supports listing/search, downloads including range requests, multipart upload, folder creation, move/rename, and delete of files/empty folders. Uploads avoid silent replacement unless overwrite is requested. Transfers are recorded with requester.

`file_search.py` powers desktop My Files, searching opted-in `file_shares` plus `knowledge_folders` with traversal/result bounds. This is distinct from remotely granting access to an entire knowledge folder.

`file_handoff.py` copies a selected file into an expiring handoff cache and gives a random token link at `/handoff/<token>`. Link possession grants access to that copy during validity; it is intentionally different from normal Bearer-protected file endpoints. Desktop’s send-to-phone flow needs an active phone/API connection.

No per-device share permissions, folder ZIP download, or comprehensive previews are implemented.

### Persistent knowledge

`memory.py` uses ChromaDB for semantic personal facts and ingested documents. Conversation history is short-term and separate. Retrieval applies relevance-distance threshold rather than injecting arbitrary keyword overlap.

`remember_fact` stores a personal fact; `recall_memories` reads relevant facts; `ingest_document` adds document knowledge; `ask_document` answers from retrieved content. Note capture and personal-fact memory have deliberately different routing.

Facts carry timestamps. Pruning collapses duplicates and retains newest `memory_max_facts` (default 2,000, zero uncapped). `python -m assistant.memory --prune` runs hygiene manually.

`folder_knowledge.py` indexes only configured `knowledge_folders`, text formats, capped files/size, skipped dependency/build dirs, and overlapping chunks. Reindexing replaces that folder’s chunks. Defaults: 200 files, 2 MB/file. `knowledge_refresh.py` optionally scans bounded fingerprints and reindexes changes when auto-refresh interval is positive; zero is off.

Chroma/embedding model availability matters. Missing memory dependencies should degrade visibly rather than invent stored facts.

## 12. Phone, remote desktop, and notifications

### PWA

`mobile/pwa/` is a dependency-free HTML/CSS/JS client served by the backend at `/m`. It supports pairing/sign-in, goal submission, live task progress, approvals/denials, notifications/read states, and home-screen install.

Static shell is public; data API requires auth. Service worker caches static shell only, never `/api/*`. Offline queue stores goal text/time (maximum 20), flushes in order after reconnect, and stops on a failed send. It does not execute work while backend is unreachable.

PWA uses SSE with token query parameter because EventSource cannot set Authorization headers, reconnects with capped backoff, and uses periodic polling fallback. Browser localStorage holds token/session data: treat it as sensitive.

### Expo client

`mobile/` also contains separately maintained Expo/React Native TypeScript app. It uses expo-router, React context, API/session/mapping/live helpers, secure storage, file pick/share, and screens for tasks, activity, files, devices, approvals, Google, security, connect, and user settings.

It talks to the same backend. Build scripts `build-apk.bat`/`.ps1`/`.sh` belong to the mobile developer’s workflow. Roadmap prioritizes PWA and freezes expansion of Expo tree; do not restructure it as part of backend work.

### API pairing and networking

Pairing code is six digits, single-use, ten-minute TTL. Paired device gets a Bearer token; backend stores SHA-256 hash only. Default token TTL is 30 days with audited rotation/revocation. Default rate limit is 120 requests/minute with persisted buckets.

Auth defaults on, localhost trust defaults on for native local use. CORS defaults to same-origin; pairing rejects cross-origin browser requests. Localhost trust is not a reason to expose a control API publicly.

CLI API binds localhost unless changed. GUI `LocalServer` can bind `0.0.0.0` so phone reaches the same in-process plane. There is no built-in TLS or OS network isolation. Use LAN/private VPN or an appropriately secured HTTPS front end; do not imply a phone on mobile data can reach localhost without networking setup.

### Telegram and remote desktop

Telegram bridge has separate bot/chat configuration, six-digit pairing handshake, singleton poller protection, a serial command worker, reply forwarding, voice-message transcription, photo analysis, screenshot sending, and confirmations. Commands include `/help`, `/pair`, `/approvals`, `/approve`, `/deny`, `/yes`, `/no`, and `/kill`.

Remote desktop mode in `assistant/remote.py` points another dashboard at `tejas_server` using `tejas_server_token`. Tasks/approvals/activity remain on execution host. It has WebSocket following and polling fallback. This is a thin client, not an independent synchronized task database.

### Observable events and notifications

`activity.py` and event bus expose real actions rather than private model reasoning. `task_journal.py` records brain-request/step outcomes, model, tools, reason, steps and optional reply in redacted audit ledger.

Control-plane activity and notifications are persisted in SQLite. Notification routing filters for approvals, completion/failure, helper problems and security events. Broken/slow channels must not block work. WebSocket/SSE queues are bounded.

Notifications survive restart and support read state, but there is no installed service-worker push delivery while all clients are closed. Connected clients or optional Telegram deliver live alerts; a disconnected phone catches up later.

## 13. Developer automation and smart home

- `dev_tools.py` provides code scaffolding, project idea research, test execution, and Git commit with optional push. Guard and explicit push behavior matter.
- `github_agent.py` provides issue listing/details, repo file search/read, and one-file fix proposal on its own branch with a pull request. This module now exists despite older docs claiming generic API only.
- `gitlab_agent.py` provides corresponding reads and one-file fix/MR creation. `gitlab_merge` is separate critical action.
- Fix proposals take complete new file contents, not diffs. They do not automatically clone a repo and run its tests before opening a proposal. Proposing and merging are separate outcomes.
- `openclaw.py` discovers an optional installed CLI and delegates one agent turn, normally with local Ollama. Background mode returns early, then journals/notifies outcome. Missing OpenClaw must not break TEJAS.
- `home.py` uses Home Assistant REST API for state listing/read and verified device control. URL is configured; access token is vault secret `homeassistant`.
- Smart-home read capability is `home.read`; physical control is `home.control`, sensitive/outward-reaching and approval-held through API.
- Generic REST tools can reach other APIs without adding one module per service.
- Cloud/GCP capability names exist as catalog design. They are not proof of implemented cloud deployment, GPU provisioning, IAM administration, or a general remote-device agent installer.

## 14. Dashboard and user experience

Native dark CustomTkinter dashboard includes:

- Home: greeting/date, command input, suggestions, environment/health cards and current task.
- Conversation: real responses and observable command progress.
- Right-side System Log: readable tool/status activity, distinct from user chat.
- My Devices: actual host/paired devices, health, rename/test, token rotation and forgetting.
- My Files: opt-in search results, file actions and expiring send-to-phone handoff.
- Google: connection flow, Drive/Gmail/Calendar views, Docs/deck actions and labeled examples.
- Web/task page: submit managed goal, preview plan, follow real steps.
- Activity/Journal: history, outcome/reason/tool details, recorded replies, failure explanations and diagnostics export.
- Settings: general/privacy/security, emergency stop, memory/helper views, local model manager, hosted-provider keys/tests, latency/doctor, high-contrast text, and routines editor.
- Command palette, notifications, approvals, drawers/help sheet as native in-app UI components.
- Always-on-top presence pill: standing by/listening/thinking/speaking/attention, drag-position persistence and menu.
- System tray: hide dashboard rather than exit, restore/toggle presence/quit.
- First-run wizard: brain check, model pull, local speech setup, microphone test, live model check and interruption hints; dismissal can mark setup complete.

UI state is represented by `gui/store.py` and populated from backend/actual measurements. Demo commands default off; dashboard should not pretend a file was found or task ran when it did not.

All CustomTkinter changes happen on Tk main thread. Worker threads publish events/use `gui/ui_queue.py`; main thread polls with `after()`. Prevent duplicate listeners and overlapping provider tests. Stop is safe if listener inactive. Text commands need no microphone. New icon-only buttons use `gui.a11y.name_button` for accessible name, focus, tooltip and Enter/Space activation.

## 15. Complete registered tool inventory

The following is the full 124-name `AVAILABLE_FUNCTIONS` inventory inspected in `assistant/tool_registry.py`. Some underlying modules expose additional functions that are not LLM tools. Safety/capability mappings and schemas must accompany any new entry.

| Group | Exact registered names |
| --- | --- |
| Google Workspace (11) | `search_google_drive`, `read_google_drive_file`, `upload_google_drive_file`, `sync_google_drive`, `semantic_search_google_drive`, `export_to_google_drive`, `summarize_gmail_inbox`, `draft_gmail_message`, `create_google_calendar_event`, `create_google_doc`, `create_google_slides` |
| Apps, windows, media (9) | `open_app`, `close_app`, `list_windows`, `focus_window`, `close_window`, `set_volume`, `mute_volume`, `media_control`, `snap_window` |
| Desktop basics and power (6) | `tell_time`, `tell_date`, `tell_battery`, `lock_laptop`, `shutdown_laptop`, `restart_laptop` |
| Mouse, keyboard, and workspace (15) | `click_at`, `click_element`, `choose_from_list`, `double_click_at`, `right_click_at`, `find_and_click_text`, `move_mouse`, `type_text`, `press_key`, `press_hotkey`, `wait`, `scroll`, `drag_and_drop`, `write_to_screen_line`, `organize_workspace` |
| Screen and clipboard (6) | `take_screenshot`, `read_screen`, `analyze_screen`, `get_clickable_elements`, `read_clipboard`, `write_clipboard` |
| Notes and semantic knowledge (7) | `add_note`, `read_notes`, `clear_notes`, `remember_fact`, `recall_memories`, `ingest_document`, `ask_document` |
| Files and terminal (9) | `run_terminal_command`, `list_directory`, `read_file`, `analyse_file`, `write_file`, `create_spreadsheet`, `list_shared_files`, `find_shared_file`, `shared_folders` |
| Search and basic web (5) | `open_website`, `search_google`, `search_youtube`, `search_web`, `get_weather` |
| Managed browser and site notes (15) | `browse`, `browser_read`, `browser_elements`, `browser_click`, `browser_type`, `browser_press`, `browser_wait_for`, `browser_screenshot`, `browser_ask_site`, `browser_fill_form`, `browser_tabs`, `browser_new_tab`, `browser_switch_tab`, `browser_wait_for_login`, `remember_about_site` |
| Generic service APIs (2) | `web_api_get`, `web_api_call` |
| Legacy email/calendar/briefing (5) | `read_unread_emails`, `send_email`, `get_schedule`, `schedule_meeting`, `provide_morning_briefing` |
| Developer actions (5) | `propose_new_feature`, `git_auto_commit_and_push`, `scaffold_code`, `scrape_project_ideas`, `deep_test_project` |
| Delegation and swarms (5) | `ask_openclaw`, `spawn_parallel_agents`, `run_actor_critic_research`, `run_swarm_dag`, `run_actor_critic` |
| Settings, voice, and overwatch (7) | `update_setting`, `disable_voice_input`, `enable_voice_input`, `disable_speech_output`, `enable_speech_output`, `start_overwatch`, `stop_overwatch` |
| Notifications and Telegram (3) | `send_telegram_update`, `notify_user`, `send_telegram_screenshot` |
| GitLab (6) | `gitlab_list_issues`, `gitlab_read_issue`, `gitlab_find_file`, `gitlab_read_file`, `gitlab_propose_fix`, `gitlab_merge` |
| GitHub (5) | `github_list_issues`, `github_read_issue`, `github_find_file`, `github_read_file`, `github_propose_fix` |
| Home Assistant (3) | `list_home_devices`, `get_device_state`, `control_device` |

## 16. HTTP and streaming API inventory

FastAPI routes are defined in `assistant/api/app.py`. Paths below are exact at this snapshot; method matters. Auth and route-specific local-only/policy checks apply. Request/response schemas live in source; do not invent fields from route names.

| Area | Routes |
| --- | --- |
| Health/status | `GET /`, `GET /health`, `GET /api/status` |
| Pair/auth | `POST /api/pair/code`, `POST /api/pair`, `POST /api/auth/rotate`, `GET /api/auth/audit/rotations`, `DELETE /api/devices/{device_id}/token` |
| Tasks | `GET/POST /api/tasks`, `GET /api/tasks/{task_id}`, `POST /api/tasks/{task_id}/run`, `POST /api/tasks/{task_id}/steps/start`, `POST /api/tasks/{task_id}/steps/finish`, `POST /api/tasks/{task_id}/complete`, `POST /api/tasks/{task_id}/cancel`, `POST /api/tasks/{task_id}/delegate`, `POST /api/tasks/resume`, `POST /api/tasks/plan` |
| Capability/policy | `GET /api/capabilities`, `POST /api/capabilities/request`, `GET/POST /api/policies`, `DELETE /api/policies/{rule_id}` |
| Files | `GET /api/files/shares`, `GET /api/files`, `GET /api/files/search`, `GET /api/files/download`, `POST /api/files/upload`, `POST /api/files/folder`, `POST /api/files/move`, `DELETE /api/files`, `GET /handoff/{token}` |
| Google status/account | `GET /api/google/status`, `POST /api/google/connect`, `POST /api/google/disconnect` |
| Google reads | `GET /api/google/drive`, `GET /api/google/drive/search`, `GET /api/google/gmail`, `GET /api/google/calendar`, `GET /api/google/drive/semantic-search` |
| Google writes/index | `POST /api/google/gmail/draft`, `POST /api/google/gmail/send`, `POST /api/google/calendar/events`, `POST /api/google/docs`, `POST /api/google/slides`, `POST /api/google/drive/upload`, `POST /api/google/drive/sync`, `POST /api/google/drive/export` |
| Secrets metadata/storage | `GET /api/secrets`, `PUT /api/secrets/{name}`, `DELETE /api/secrets/{name}`, `POST /api/secrets/import-config` |
| Devices | `GET/POST /api/devices`, `POST /api/devices/{device_id}/heartbeat` |
| Agents/helpers | `GET/POST /api/agents`, `GET/POST /api/helpers` (aliases), `GET /api/agents/health`, `GET /api/agents/{agent_id}`, `POST /api/agents/{agent_id}/heartbeat`, `POST /api/agents/{agent_id}/enable`, `POST /api/agents/{agent_id}/disable`, `POST /api/agents/{agent_id}/kill` |
| Decisions/permissions | `GET /api/approvals`, `POST /api/approvals/{approval_id}`, `GET /api/confirmations`, `POST /api/confirmations/{req_id}`, `GET/POST /api/permissions`, `DELETE /api/permissions/{permission_id}` |
| Activity/notifications | `GET /api/activity`, `GET /api/event-types`, `GET /api/notifications`, `POST /api/notifications/{notification_id}/read` |
| Commands | `GET /api/commands/frequent`, `GET/POST /api/commands/shortcuts`, `DELETE /api/commands/shortcuts/{trigger}` |
| Smart home | `GET /api/home/devices`, `POST /api/home/control` |
| Global safety | `POST /api/emergency-stop`, `POST /api/resume` |
| Live streams | `GET /api/events/stream` (SSE), `WS /ws/events`, `WS /ws/notifications`, `WS /ws/activity` |
| PWA assets | Mounted static app at `/m` |

Task creation can accept supplied steps or autoplan/run flags. Plan preview does not create/run a task. Emergency-stop latch causes new work to fail until resume. Errors use common envelope from `errors.py`. Live streams send observable events and reconnect context; bounded queues keep slow clients from stalling backend.

## 17. Configuration reference

`assistant/config.py` defines `DEFAULT_CONFIG` and merges defaults, shared `config.json`, then machine-local `config.local.json`. Local values win. Nested dictionaries merge. Reads are cached using file mtimes; locks and safe writes reduce concurrent corruption. `config.json` is runtime user state as well as repository configuration.

These are all top-level default keys, grouped by purpose. Defaults describe source defaults, not guaranteed current machine settings.

| Group | Keys and important defaults |
| --- | --- |
| Identity/output | `user_name`, `assistant_name` (Tejas), `voice_rate` (170), `voice_volume` (1.0) |
| Local brain | `llm_model` / `llm_model_fast` (qwen2.5:3b), `llm_model_smart` (qwen3:4b), `llm_model_deep` (blank), `ollama_url`, `llm_timeout_seconds` (300), `llm_transient_retries` (1), `llm_tool_temperature` (0.1), `llm_chat_temperature` (0.7), `ollama_think` (false), `agent_max_steps` (15), `fast_path_enabled` (true) |
| Model routing | `model_escalation_enabled`, `model_routing_enabled` (true), `model_route_simple`, `model_route_standard`, `model_route_complex` (blank overrides), `model_slow_seconds` (60), `model_min_quality` (0.6) |
| Hosted brain | `cloud_brain_enabled` (false), `cloud_provider` (groq), `cloud_api_key` (legacy), `cloud_api_keys` (provider map), `cloud_model`, `cloud_base_url`, `cloud_daily_limit` (0 = preset cap; -1 uncapped locally), `cloud_timeout_seconds` (60), `cloud_pause_seconds` (60), `cloud_vision_enabled` (true, experimental and requires usable provider) |
| Legacy hosted | `featherless_enabled` (false), `featherless_api_key`, `featherless_model` |
| Speech input | `stt_engine` (auto), `whisper_model` (base.en), `listen_timeout_seconds` (8), `listen_phrase_time_limit_seconds` (25), `listen_pause_threshold_seconds` (2.0), `normal_pause_seconds` (2.0), `notes_pause_seconds` (3.0), `normal_max_phrase_time` (25), `notes_max_phrase_time` (60) |
| Wake/push-to-talk | `wakeword_model` (hey_jarvis), `wakeword_threshold` (0.6), `push_to_talk_hotkey` (ctrl+alt+space; blank disables) |
| API/device security | `api_require_auth` (true), `api_trust_localhost` (true), `api_rate_limit_per_minute` (120), `api_cors_origins` (empty), `device_token_ttl_seconds` (2592000) |
| Telegram/legacy mail | `telegram_bot_token`, `telegram_chat_id`, `notify_telegram` (false), `email_address`, `email_app_password` |
| Browser/vision | `browser_headless` (false), `browser_cdp_url` (http://127.0.0.1:9222), `vlm_model` (moondream:latest), `vlm_timeout_seconds` (120) |
| Desktop presence | `presence_enabled` (true), `presence_position` (empty = default), `presence_hold_seconds` (8), `close_to_tray` (true) |
| Point/guidance | `point_at_enabled` (true), `point_at_question`, `guidance_enabled` (true), `guidance_highlight` (true) |
| Memory/knowledge | `memory_max_distance` (0.9), `memory_max_facts` (2000), `knowledge_folders` (empty), `knowledge_max_files` (200), `knowledge_max_file_bytes` (2097152), `knowledge_auto_refresh_minutes` (0 = off) |
| File shares/home | `file_shares` (empty), `files_allow_write` (true), `files_allow_delete` (false), `home_assistant_url` (empty/off) |
| Shortcuts/routines | `websites` (name→URL map), `routines` (phrase→commands), `scheduled_routines` (empty) |
| Lifecycle/UX | `auto_resume_tasks` (true), `health_sweep_seconds` (60), `disk_warning_gb` (15), `default_volume_step` (5), `setup_complete` (false), `high_contrast` (false), `demo_commands_enabled` (false) |
| Operations/delegation | `update_check_url` (empty/off), `openclaw_notify_background` (true) |
| Guard/overwatch | `safety` (origin policies), `overwatch` (rules, scan interval, max Z-order) |

Additional settings consumed by modules may not be in defaults: remote `tejas_server`/`tejas_server_token`, data-path overrides such as `tejas_data_dir`, provider/service URLs, and optional integration settings. Consult owning module before adding or renaming them.

Environment contracts include `TEJAS_DATA_DIR` (several storage/test paths) and `TEJAS_SECRET_KEY` (vault key). Data-path override coverage is not universal: some modules use project-root paths or settings instead, so tests must redirect their exact owners.

Example safe config extension:

~~~json
{
  "websites": {
    "docs": "https://example.com/docs"
  },
  "scheduled_routines": [
    {
      "name": "Check battery",
      "command": "what is the battery percentage",
      "every_minutes": 60,
      "enabled": true
    }
  ]
}
~~~

This illustrates schema, not permission to rewrite user settings. New user-tunable keys normally belong in defaults and shared config when appropriate. Never move real secrets into shared config.

## 18. Repository and module map

### Top level and documents

| Path | Role |
| --- | --- |
| `main.py` / `tejas_gui.py` | CLI / native GUI entry points |
| `assistant/` | Backend/runtime/service/integrations |
| `gui/` | CustomTkinter frontend |
| `mobile/` / `mobile/pwa/` | Expo client / backend-served thin PWA |
| `tests/` | Standard-library unit/regression suite |
| `scripts/` | Developer probes; some are live and can have side effects |
| `assets/` | Icons, mockups, images; screenshots are generated subfolder |
| `data/` / `logs/` | User/runtime storage; not disposable source |
| `requirements.txt` / `pyproject.toml` | Canonical dev dependencies / packaging metadata |
| `build.bat` / `build/installer.iss` | PyInstaller build / Inno Setup installer |
| `build_release.py` | Older source ZIP builder with generated starter BAT |
| `VAVE.spec` | Removed 2026-11-28 (legacy generated spec with stale launcher reference) |
| `run-server.sh` | Convenience shell server startup |
| `TEJAS Presentation.html` | Existing presentation artifact |
| `AGENTS.md` / `CLAUDE.md` | Agent guidance / product mission and architectural direction |
| `README.md` / `context.md` / `docs/PROJECT_SUMMARY.md` | Existing overview/context, partly stale |
| `plan.md` / `deepai plan.md` / `docs/roadmap-v2.md` | Progress history, current-session notes, and roadmap |
| `vave_backend_features.md` | Older feature roadmap, not an implementation checklist |
| `TEST_REPORT.md` / `report.md` / `error_report.md` | Historical live findings/audit reports, not current test results |
| `docs/control-plane.md` | Service architecture/contracts |
| `docs/mobile.md` / `docs/remote-files.md` | Phone, shares, networking |
| `docs/google.md` / `docs/cloud-keys.md` / `docs/web-agent.md` | Integration setup/usage |
| `docs/secrets-backup.md` / `docs/security-lint.md` / `docs/release.md` | Operations and security/release guidance |
| `.github/workflows/ci.yml` | Windows compile/unit/smoke CI |
| `.github/copilot-instructions.md` and editor rule folders | Additional coding-agent guidance |

### Backend modules by ownership

| Area | Modules and purpose |
| --- | --- |
| Entry/lifecycle | `controller.py` loop/state/speech coordination; `state.py` states; `bootstrap.py` safety/warm-start/recovery; `events.py` queue events; `text_utils.py` normalization |
| Speech/screens | `speech.py` STT/TTS; `wakeword.py` wake detection; `interrupter.py` global hotkeys; `vision.py` OCR/VLM; `point_at.py` read crop |
| Brain | `ai_brain.py` calls/entry/history; `agent_loop.py` execution; `brain_prompts.py` prompts/history/memory; `tool_registry.py` registry/schema/selection |
| Model quality | `model_selection.py` selection; `model_router.py` classifier; `model_probe.py` tool accuracy; `model_stats.py` timings; `usefulness_eval.py` live decisions; `latency.py` per-stage metrics |
| Fast/cloud | `fast_path.py` exact actions; `cloud_brain.py` hosted chain; `cloud_plan.py` manual plan execution |
| Commands/OS | `commands.py` natural-language router; `system_tasks.py` primitives/compat facade; `tasks_common.py` shared/lazy OS support; `tasks_windows.py` window/app/input automation |
| Safety | `guard.py` tool policy; `shell_guard.py` shell disaster checks; `confirm.py` live confirmation; `approvals.py` headless queue; `audit.py` redacted ledger; `call_context.py` origin/task/taint propagation; `safety_stop.py` unified stop |
| Overwatch | `overwatch/__init__.py` public entry; `engine.py` monitor; `scanner.py` UIA scanning; `rules.py` match rules; `limits.py` action limits |
| Memory/files | `memory.py` vectors; `folder_knowledge.py` opt-in indexing; `knowledge_refresh.py` refresh; `notes.py` notes; `files.py` share boundary; `file_search.py` desktop search; `file_handoff.py` expiring copies; `file_lock.py` file locking |
| User assistance | `guidance.py` walkthrough sessions; `routines.py` schedules; `undo.py` reversible-action stack; `stuck.py` repeated failures; `explain.py` recorded explanations; `daily_brief.py` today’s journal |
| Services/agents | `web_api.py` REST; `github_agent.py` GitHub; `gitlab_agent.py` GitLab; `home.py` smart home; `openclaw.py` optional CLI; `swarm.py` local roles/DAG/actor-critic |
| Legacy/phone | `email_tasks.py` IMAP/SMTP; `calendar_sync.py` earlier calendar flow; `telegram_sync.py` Telegram; `remote.py` remote plane client |
| Browser | `browser/__init__.py` exports; `session.py` persistent Playwright session; `actions.py` tool calls; `site_memory.py` per-domain notes |
| Workspace | `workspace/__init__.py` facade; `auth.py` OAuth; `gateway.py` services; `drive.py` files; `drive_indexer.py` semantic sync; `gmail.py` mail; `calendar.py` events; `docs_sheets.py` docs/sheets; `slides.py` decks |
| Control plane | `control/models.py` dataclasses; `store.py` SQLite; `service.py` coordination; `executor.py` work graph; `planner.py` decomposition; `capabilities.py` risk catalog; `policy.py` decisions; `adapters.py` workers; `notifier.py` persistent alerts; `secrets.py` vault |
| API | `api/__main__.py` CLI; `app.py` routes/streams; `auth.py` pairing/token/rate limits; `errors.py` envelope; `server.py` in-GUI Uvicorn lifecycle; package `__init__.py` files |
| Operations | `config.py` settings; `logging_setup.py` log setup; `crash_report.py` exception reporting/version; `diagnostics.py` ZIP; `doctor.py` check/repair; `health.py` health score; `health_sweep.py` cadence; `network.py` connectivity; `update_check.py` read-only feed; `secrets_backup.py` encrypted backup; `smoke_test.py` safe router checks; `task_journal.py` request outcomes; `activity.py` observable events; `telemetry.py` dashboard/doctor snapshot |

### GUI packages

`gui/app.py` owns window lifecycle and workers. `theme.py` colors/fonts, `icons.py` line-icon rendering/cache, `a11y.py` accessible controls, `ui_queue.py` main-thread dispatch, `store.py` UI state, `integrations.py` real connection status, `tasks.py` task bridge, `wizard.py` onboarding.

Presence and guidance: `overlay.py`, `tray.py`, `region_select.py`, `guidance_halo.py`. Helpers: `scrolling.py`, `redaction.py`, `palette_memory.py`. `pages/` contains home, devices, files, Google, web/tasks, activity, settings. `widgets/` contains sidebar, topbar, system log, command palette, notifications, approvals, drawer, help sheet.

## 19. Persistent data and generated artifacts

| Storage | Contents / handling |
| --- | --- |
| `config.json` | User-editable shared runtime config; preserve |
| `config.local.json` | Machine-local overrides/credentials; ignored; preserve/privacy-sensitive |
| `data/notes.txt` | Timestamped user notes; never clear for verification |
| `data/control.db` and sidecars | Tasks, steps, devices, helpers, permissions, approvals, events, policies, encrypted secrets, notifications, Drive sync, rate limits, token rotations, command usage/shortcuts |
| `data/secret.key` | Vault encryption key; cannot reconstruct from DB |
| `data/chroma_db/` | Semantic vectors/documents/Drive knowledge collections |
| `data/browser_profile/` | Logged-in browser session; credential-sensitive |
| `data/site_notes.json` | Domain observations |
| `data/pending_approvals.json` | Headless held actions/grants |
| `data/cloud_usage.json` | Provider daily counts, pauses, rejections, last checks |
| `data/model_stats.json` | Model timings/probe data |
| `data/usefulness_eval.json` | Evaluation results and comparisons |
| `data/latency.json` | Measured STT/act/brain/speech/cold-start samples |
| `data/walkthroughs.json` | Curated guidance library; needed in distributions |
| `data/voices/` | Local Piper model assets when present |
| Handoff/routine state files | Expiring copied files and scheduler last-run state; owning modules define paths |
| `credentials.json`, `token_workspace.json`, `token.json` | OAuth client/token material; ignored/private |
| `logs/tejas.log`, `logs/audit.jsonl` and rotations | Runtime/crash activity and redacted task/tool audit |
| `assets/screenshots/` | Generated screenshots; potentially private |
| `build/`, `dist/`, `*.spec` | Generated artifacts plus maintained installer source |
| `venv/`, `__pycache__/`, `*.pyc` | Dependencies/generated bytecode, not application source |

SQLite migrations are ordered/named, inspected from `0001_baseline` through `0019_command_shortcuts_table`. Never renumber/reorder applied migrations. Add forward migration rather than only altering initial schema. Close stores/clients and isolate tests to avoid database locks and global state leaks.

Git ignore rules help keep artifacts/secrets out of commits; they do not prove a ZIP/release script excludes everything sensitive. Review packaging contents before distribution. No real secret values belong in this context file.

## 20. Setup, dependencies, and distribution

Windows-first, Python minimum 3.10. CI currently uses Python 3.13. README recommending 3.10–3.12 is older than that CI configuration.

~~~powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
ollama pull qwen2.5:3b
python tejas_gui.py
~~~

For browser work:

~~~powershell
python -m playwright install chromium
~~~

Ollama must be installed/running separately. Vision requires chosen VLM pulled/available. Tesseract/Piper assets are additional runtime dependencies for their respective fallback paths. Wake/Whisper/embedding models can download on first use.

Dependency families: FastAPI/Uvicorn/WebSockets; CustomTkinter/Pillow/CairoSVG/pystray; SpeechRecognition/PyAudio/faster-whisper/av; Edge TTS/pygame/Piper/pyttsx3; PyAutoGUI/pycaw/comtypes/UIAutomation/keyboard; RapidOCR/pytesseract/ONNX; requests/urllib/search/Wikipedia; Playwright; Google API/auth libraries; python-dateutil; PyPDF2/openpyxl; ChromaDB/numpy; pyperclip; openwakeword; cryptography; python-multipart.

PyAudio may require PortAudio setup; Windows docs suggest pipwin fallback. Platform-specific packages use markers/lazy imports. Core startup on other OSes is a goal, but Windows desktop automation is not fully portable.

`requirements.txt` is canonical dev dependency source. `pyproject.toml` mirrors only part of the current list: offline STT/av, tray, RapidOCR and XLSX dependencies need parity review before assuming `pip install .` gives identical features.

Distribution exists: setuptools metadata/`tejas` entry point, PyInstaller bundle, Inno Setup installer, and older source ZIP builder. Old AGENTS claim “no package metadata or installer” is stale.

**Current release naming defect:** `build.bat` builds `dist/TEJAS/TEJAS.exe` using `tejas_gui.py`. `build/installer.iss` expects `dist/VAVE/VAVE.exe`. `VAVE.spec` expects absent `vave_gui.py`. Existing VAVE binaries are artifacts, not proof these source commands now form a reproducible release. Align branding/build inputs before cutting a fresh installer.

Release runbook: green compile/unit/smoke; usefulness at least 80%; build; run packaged doctor and safe live command; compile installer; manual clean-machine install/uninstall; tag/record results. Current CI tests on push/PR, but inspected workflow does not build/upload an installer on tag.

Older runbook bundle sizes and “25 ok / three expected warnings” are historical environment observations. Recheck current bundle; do not force present checks to match old counts.

## 21. Verification, diagnostics, and quality measurement

### Safe routine checks

~~~powershell
python -m compileall -q main.py assistant gui tejas_gui.py
python main.py --smoke-test
python main.py --text "time" --no-speech
.\venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py" -q
~~~

Compileall writes bytecode; smoke/tests may use logs/temp storage. Respect workspace permissions. Use project venv to avoid missing dependencies. Tests use standard-library unittest, not an assumed pytest setup.

Tests cover command routing/normalization; lifecycle/events; API pairing/hardening; capabilities/policies/approvals/secret scopes; files and traversal; executor/planner/DAG/retries/recovery; browser and services with fake transports; Workspace/OAuth/Drive/Gmail; Windows/other-platform fallbacks; model routing/probe/cloud; shell/destructive/taint rules; GUI truth/main-thread contracts/accessibility; notes/memory/guidance; diagnostics/packaging/routines/latency.

`tests/support.py` provides temporary data isolation and cleanup. Patch transports/runners and exact owning module globals. Never let tests use real user notes, keys, database, Google account, or live desktop actions.

### Doctor and repair

Doctor checks Python/env/dependencies/config/data/db integrity/key, Ollama/model availability, browser engine, model routing/quality, usefulness/latency, hosted readiness, active STT, waiting approvals, OpenClaw, phone port, knowledge folders, and configured update feed.

Normal check is operationally read-only apart from an ephemeral filesystem probe where used. It can probe configured services; “read-only” does not mean no network. `--repair` creates missing directories, prunes expired approvals, moves corrupt usage aside, and removes bounded temporary debris. It must not silently reset user config/notes.

### Product evaluations and live checks

`model_probe` measures tool-choice quality per installed model. `usefulness_eval` currently has 33 production-faithful cases, with per-class decision/reply scoring and request-specific tool offering. It captures tool calls rather than performing their OS/service effects, but calls real models and records results.

~~~powershell
python -m assistant.model_probe
python -m assistant.usefulness_eval
python -m assistant.usefulness_eval --compare qwen2.5:3b qwen3:4b
~~~

Model evaluation is not a unit test and not proof of real-site/browser success. Provider tests spend real requests. Live UI probes may open apps/type/click; inspect scripts before running.

Metrics are measured: per-model calls/failures/latency; stages STT, act, brain, speak, cold start; task outcomes; provider budget; helper health. Do not fill dashboard with invented latency, success rates, device names or connections.

Historical session notes report 1,610 green tests, doctor 29/29, and 33/33 eval in latest recorded session. Those are prior results, **not freshly rerun evidence for this documentation task**.

## 22. Implementation status, limitations, and roadmap

### Implemented

Local agent loop and tools; guarded deterministic commands; complexity/model selection; hosted failover and checks; screen OCR/VLM; native desktop GUI/tray/presence; Point and Ask; walkthroughs; persistent notes/memory/knowledge; routine editor; clipboard voice; control-plane storage/graph execution/retries/checkpoints; pairing/auth/rate limiting; approvals/secrets/audit/emergency stop; browser/site notes; generic REST; GitHub/GitLab; Google gateway/indexer; Home Assistant; Telegram; thin PWA/Expo/remote desktop clients; diagnostics/doctor/update-feed check; packaging sources and regression suite.

### Remaining limits and unverified claims

- Branding/release version/build/dependency metadata are inconsistent; do not assume a clean reproducible installer from current scripts.
- Clean-machine install/uninstall needs a recorded manual/VM pass. Existing dev-box artifacts are insufficient.
- Hosted vision remains experimentally labeled; live provider result needs verification.
- Local/offline input depends on installed recognition/model; speech output normally tries online Edge TTS first.
- Continuous voice and real-web reliability/performance targets need live measurement, not mock tests.
- Some command handlers still use heuristics/pattern matching; overlapping phrases can misroute.
- Many window/app/input paths remain Windows-only; other OS branches cover selected primitives.
- Tool cancellation is cooperative between calls; a running subprocess may continue.
- Failed steps use capped retries, then fail; no general alternative-plan recovery or cost-aware scheduling.
- Full framework/GPU/cloud-device fabric is an architectural extension point, not shipped universal infrastructure.
- Agents lack separate credentials; remote helpers cannot resolve vault secrets independently.
- No built-in TLS, per-device file scopes, or background mobile push service.
- Google is single-account with Shared Drives/UI/permission gaps; disconnected Workspace examples remain explicitly demo.
- Code proposals are one-file operations without automatic checkout/test verification.
- Browser login/captcha is manual; site notes and model reasoning can be wrong.
- Undo covers registered reversible actions only.
- Guards/redaction reduce accidents and leaks but are not an OS sandbox or formal security proof.
- Not every request hits every journal/store path; fast-path outcome accounting needs its actual code path checked.

### Direction

Roadmap prioritizes shipping reliability, first-run trust, measured quality, and architecture clarity before new integration breadth. Many older R1–R4 “todo” entries are already implemented in later session notes/source: model pull/mic onboarding, explanations, diagnostics, accessibility, eval/circuit breaker, routing unification, registry/loop/prompt/system-task splits, update check, clipboard/PTT/routines/model management.

Remaining product evidence goals:

- Common voice-command p95 under eight seconds.
- Packaged cold start under ten seconds to usable presence/tray.
- Browser workflows succeed about nine times in ten on five real sites.
- Simple phone pairing/file handoff and effective reconnect behavior.
- Repeated A/B eval/live use before selecting stronger/default route.
- Clean installation experience on a machine without development setup.

Later/deferred work includes signing, safe auto-update channel, published releases/installer CI, real push delivery, and deeper multi-machine/wake-word quality work. `update_check_url` alone is a read-only feed check; it does not self-install or create a published release.

## 23. Rules for future agents

1. Read active `AGENTS.md` and applicable nested instructions. This file is context, not a replacement for higher-priority instructions or explicit user authorization.
2. Use current TEJAS identity and exact technical identifiers; check branding/version evidence before rename work.
3. Work in actual checkout, verify git status, preserve unrelated edits and user data.
4. Keep plain-Python modules small; extend existing ownership boundaries.
5. Most new voice shortcuts belong in `commands.py`. Use explicit phrases/parsers rather than broad substrings.
6. Add tool callable, schema, selection aliases where needed, guard tier, and `TOOL_CAPABILITIES` mapping together. Unknown managed tools must stay denied.
7. Preserve hard denies, confirmations, taint propagation, secret scopes, audit and emergency stop. `auto_confirm` is not permission to bypass them.
8. Resolve remote paths through `files.resolve()`. Never widen file shares or indexing as an incidental fix.
9. Never put credentials in arguments, prompts, logs, events, commits, this document or release bundles. Use vault references and local credential setup.
10. Never clear notes or rewrite personal config for tests. Protect database, key, browser profile and OAuth files.
11. Do not casually run `python main.py`: it starts continuous microphone listening. Automated checks use compile/unit/smoke/safe one-shot modes.
12. Manual voice/GUI checks need user intent and working microphone/audio/model. Do not casually test shutdown/restart/lock/volume/screenshots or real clicks.
13. GUI never starts continuous listening automatically; Start is explicit and duplicate workers prevented. All widgets update on Tk main thread.
14. Use `gui.a11y.name_button` for new icon-only controls. Keep text input independent of microphone.
15. Keep Expo mobile tree separately maintained; desktop stays CustomTkinter.
16. Match test patches to owning split modules; preserve compatibility exports/facades.
17. Append forward SQLite migrations, close resources, and isolate runtime data in tests.
18. Update README for user-visible commands/setup/config changes and update this handoff when architecture/features change.
19. Report what actually ran and what failed. Mock/unit coverage, historical logs, plans, and installed dependencies are different evidence.
20. Keep scope tied to user request; roadmap does not authorize deploying, sending messages, publishing, or moving repositories.

Repository’s response style preference is terse “caveman” prose while retaining technical substance. Code, commits, PRs, and this reference document use normal clear technical writing. Security/irreversible-action explanations prioritize clarity.

## 24. Presentation-ready explanation and example workflows

**One-sentence introduction:** TEJAS is a local-first personal AI control plane that turns ordinary-language goals into guarded actions across a desktop, files, browser, Google Workspace, and paired phone.

**Problem:** Users switch between apps, chat windows, agent frameworks, files, and devices while manually coordinating work and permissions.

**Approach:** One interface, a shared task service, a local tool-calling brain, optional hosted reasoning, scoped integrations, observable progress, and human approval for consequential actions.

**Distinctive implemented strengths:** Native desktop actions, real browser control, local memory, phone approvals, task recovery, measured model routing, explicit demo/connection states, and an emergency stop shared across entry points.

**Technical stack:** Python + CustomTkinter; Ollama; FastAPI/SQLite; Playwright; UIAutomation/PyAutoGUI/OCR; ChromaDB; Google OAuth/API clients; Fernet vault; PWA/Expo clients.

Example workflows describe intended supported combinations, not a freshly verified live demo:

| User goal | Main execution path |
| --- | --- |
| “Open Notepad and take a screenshot” | Exact batch/command routing -> guarded app/screenshot tools -> actual outcome |
| “Find report file and send it to my phone” | Opted-in file search -> selected file -> expiring handoff -> paired phone retrieves copy |
| “Summarize unread emails and draft a reply” | Connected Google/legacy mail path -> read/summary -> validated draft; sending is separate |
| “Prepare this project and run tests” | Planner -> file/developer steps -> shell capability/approval -> recorded test result |
| “Find bug on GitHub and propose fix” | Issue/file API reads -> complete new file -> approval -> branch/PR; no automatic merge/test claim |
| “What does this error mean?” | Point and Ask crop -> OCR/vision -> read-only explanation |
| “Walk me through saving file” | Curated guidance -> one step at a time -> halo; optional action uses guard |
| “Turn off living-room light” | Home Assistant state -> control approval -> REST action -> state verification |
| “Approve task from phone” | Shared persisted approval -> authenticated client decision -> grant -> executor continues |
| “Why did that fail?” | Journal/task reason/tools -> concrete explanation and diagnostics option |

A credible demonstration should show a real successful action, a held consequential action, a truthful failure, and the emergency stop. Do not present generic framework names, old mockups, demo sample emails, or historical test counts as live product behavior.

## 25. Maintaining this context

This file is intended to let a new agent understand the project without assembling many older summaries. Source remains authority for current behavior; active instructions remain authority for how to work.

When updating:

- Refresh snapshot date/HEAD, product name and version surfaces.
- Recount registry and keep every registered tool in Section 15.
- Recheck route methods/paths and config keys against source.
- Update module ownership after splits, preserving patch/re-export notes.
- Mark experimental, opt-in, offline/online, and manual-user steps clearly.
- Move roadmap items to implemented only with source/wiring evidence; record live validation separately.
- Keep known build/credential/network/OS limitations visible until actually fixed.
- Preserve historical context only where it prevents confusion; never copy secret values or raw user notes.

No application code, runtime settings, notes, credentials, or devices were changed to create this document.
