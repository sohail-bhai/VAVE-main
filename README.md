# ALINA personal AI assistant

> **Built by Builders, For Builders.**

**Project showcase:** [Explore ALINA](https://sohail-bhai.github.io/VAVE-main/).
Responsive overview, features/workflow, and Windows setup pages live in the
repository's [`showcase/`](showcase/README.md) folder. Preview a repository checkout with
`python build_release.py --output-dir showcase/downloads`, then
`python -m http.server 4173 --bind 127.0.0.1 --directory showcase`.
Open `http://127.0.0.1:4173`. The site includes an explicitly illustrative
walkthrough and a clean source download; Python, Ollama, and models install
separately. GitHub Pages publishing is prepared in
`.github/workflows/showcase.yml`. Create an app source release with
`python build_release.py` (output: `dist/releases/`). The source ZIP contains
the desktop app and PWA; website sources remain in the repository.

<div align="center">

[![Python](https://img.shields.io/badge/Python-3.10%2B-blue.svg?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Control Plane](https://img.shields.io/badge/Architecture-Control%20Plane-indigo.svg?style=for-the-badge)](https://github.com/sohail-bhai/vave)
[![Zero-Trust](https://img.shields.io/badge/Security-Zero--Trust%20Gate-emerald.svg?style=for-the-badge)](https://github.com/sohail-bhai/vave)
[![Local LLM](https://img.shields.io/badge/AI-Ollama%20%7C%20Local%20First-orange.svg?style=for-the-badge&logo=ollama&logoColor=white)](https://ollama.ai)
[![Framework Agnostic](https://img.shields.io/badge/Ecosystem-Framework%20Agnostic-cyan.svg?style=for-the-badge)](https://github.com/sohail-bhai/vave)

<p align="center">
  <b>The Unified Operating Layer for AI Helpers, Multi-Device Execution, Google Workspace, and Autonomous Web Workflows.</b>
</p>

> *"The user thinks in goals. ALINA handles agents, devices, tools, permissions, services, and execution."*

[Official Docs](docs/PROJECT_SUMMARY.md) • [Jarvis Autonomy Roadmap](docs/jarvis-autonomy-roadmap.md) • [Explore Architecture](#-system-architecture) • [Key Capabilities](#-core-capabilities) • [Live Demo Workflow](#-the-3-minute-demo-workflow) • [Zero-Trust Security](#-zero-trust-safety--human-in-the-loop) • [Quickstart](#-quickstart-guide)

---

![ALINA dashboard design concept](assets/jarvis_dashboard_mockup.jpg)

</div>

---

## Using Alina

Run `python vave_gui.py` in your existing environment. The launcher name, profile, API headers and pairing links remain compatible. The dashboard starts with voice capture off. Select **Settings → General → Voice, personality and listening** for the following options.

- Choose `conversation_style` from friend, focus, professional, mentor, engineer and quiet. `humour_enabled` permits occasional humour. “Alina, let's focus”, “keep it short”, “be professional”, “teach me this”, “stop joking for a while” and “go quiet” last up to 30 minutes in that local channel. “Talk normally” clears temporary changes.
- `voice_engine` defaults to system and prefers a female voice if available. Piper uses the existing local pack. Kokoro needs the [optional environment and models](docs/ALINA_REPORT.md#optional-voice-setup). Choose `kokoro_voice` before previewing. Edge needs both explicit selection and `online_speech_allowed`, off by default. Edge sends spoken text to an online service. Speech recognition has its own setting. Choose `stt_engine=whisper` for offline-only input with a cached model. Auto can use Google.
- `require_wake_phrase` filters transcripts while listening. Use “Hey Alina” or “Alina” plus a request. Set `follow_up_seconds` from 0 to 60. This filter is separate from the optional `wakeword_model` acoustic detector. `microphone_index=-1` selects the default device. `microphone_muted` blocks input. Unmuting permits a manual start. `barge_in_enabled` controls voice interruption.
- “Stop speaking” cancels queued speech. Ctrl+Shift+Space interrupts playback. “Mute microphone”, “unmute microphone”, “disable speech output” and “enable speech output” use existing authorization checks. When muted, use the dashboard or type the command.

See the [engineering report](docs/ALINA_REPORT.md) for limitations, evidence and the release checklist.

## 🎯 Vision & Executive Summary

Most existing AI tools force users to act as **infrastructure managers**: switching between isolated chat windows, pasting API keys, managing Python environments, running separate agent frameworks, and manually synchronizing files across computers, phones, and Google Drive.

**ALINA fundamentally flips this paradigm.**

ALINA is not merely a voice chatbot, a script runner, or an OpenClaw frontend. It is a **Personal AI Control Plane**—a single, elegant, and secure command interface that translates high-level human intent into coordinated, multi-agent execution across every machine, service, and data source you own.

```
                  ┌─────────────────────────────────────────────────┐
                  │                 USER (High-Level Intent)        │
                  │   "Prepare my Hackwave project and run tests"    │
                  └────────────────────────┬────────────────────────┘
                                           │
                                           ▼
                  ┌─────────────────────────────────────────────────┐
                  │           ⚡ ALINA AI CONTROL CORE             │
                  │   • Intent Resolution  • Task Decomposition    │
                  │   • Shared Semantic RAG • Zero-Trust Gate       │
                  └──────┬─────────────────┬─────────────────┬──────┘
                         │                 │                 │
                         ▼                 ▼                 ▼
             ┌──────────────────────┐ ┌───────────────┐ ┌──────────────────────┐
             │   AI HELPER MESH     │ │ DEVICE FABRIC │ │ SERVICES & ECOSYSTEM │
             │ Native • OpenClaw    │ │ Desktop / PC  │ │ Google Workspace     │
             │ LangGraph • CrewAI   │ │ Cloud GPU     │ │ Drive, Gmail, Docs   │
             │ MCP Agent Protocols  │ │ Mobile / Phone│ │ Autonomous Web / OS  │
             └──────────────────────┘ └───────────────┘ └──────────────────────┘
```

---

## 🏛️ System Architecture

ALINA is architected as a modular, resilient, and framework-agnostic control fabric:

<div align="center">

![ALINA technical architecture concept](assets/jarvis_architecture_diagram.jpg)

</div>

### Architectural Layers

| Layer | Component | Description |
| :--- | :--- | :--- |
| **1. Goal Ingestion** | **Omni-Channel Interface** | Accepts human goals via natural voice (`faster-whisper` + `pyttsx3`), desktop GUI (`customtkinter`), the paired mobile app / PWA, or CLI. |
| **2. Control Core** | **Brain & Intent Engine** | Powered by local LLMs (Ollama `qwen2.5`) with multi-step recursive reasoning, dynamic tool selection, and short/long-term ChromaDB vector memory. |
| **3. Safety & Policy** | **Zero-Trust Guard (`guard.py`)** | Strict interception boundary evaluating every tool call against permission tiers (`safe`, `sensitive`, `destructive`). Emits append-only redacted audit logs. |
| **4. Helper Network** | **Adapter-Based Registry** | Coordinates native sub-agents, HTTP helper endpoints, MCP stdio tools, and guarded CLI adapters (`OpenClaw`, `OpenCode`, `Antigravity`). *(Custom LangGraph/CrewAI wrappers require user-supplied HTTP/MCP adapters.)* |
| **5. Device Fabric** | **Host & Paired Clients** | Runs on the local desktop with authenticated API access for paired mobile/PWA clients and registered HTTP helpers. *(Live multi-machine routing is unverified in offline builds.)* |
| **6. Workspace Layer** | **Google Ecosystem Engine** | First-class OAuth 2.0 integration with Google Drive (semantic search), Gmail (draft/summary), Calendar, and Docs/Sheets. |
| **7. Physical Layer** | **Overwatch & Vision Engine** | Real-time UIAutomation & PyAutoGUI scanning with rate-limited autonomous background screen inspection and auto-approval rules. |

---

## 🚀 Core Capabilities

### 1. 🤖 Adapter-Based AI Helper Registry
ALINA decouples the core control plane from external agent tools through a unified **AI Helper Registry**:
- **Capability-Based Registration**: Register native workers, external HTTP endpoints, or MCP-backed tools with declared capabilities and scoped bearer tokens.
- **Guarded CLI Integrations**: Launches supported coding CLIs (`OpenClaw`, `OpenCode`, `Antigravity`) through argv-only process adapters with explicit approval gates and bounded timeouts.
- **Structured Multi-Agent Coding Workflows**: Runs planner/coder/test-writer/fixer/reviewer waves with shared execution budgets and honest test-result reporting. *(See `docs/phase3/FEATURE_HEALTH_MATRIX.md` for verified vs. deferred live integrations.)*

### 2. 🛡️ Zero-Trust Safety & Human-in-the-Loop
Autonomous agents should never have blanket access to your life or filesystem.
- **Task-Scoped Micro-Permissions**: Temporary grants (e.g., Read + Write limited to `project/` for 30 minutes).
- **Interactive Approval Modals**: Destructive or consequential actions (file modifications, code commits, database operations, emails, terminal execution) pause execution until approved via GUI card, the mobile app / PWA, or a Windows toast. A run with nobody at the keyboard stores the question and announces it as a Windows toast with **Approve** and **Deny** buttons (`assistant/uri_actions.py` registers the `vave://` link they open, which is exactly `main.py --approve`/`--deny` for that one question). The link carries that question's one-time nonce, so an id guessed - or read out of a screenshot - answers nothing, and every answer is written to the audit ledger with where it came from. Focus Mode silences the notice, never the question - except for a destructive or sensitive one, which breaks through.
- **Hardware Emergency Kill-Switch**: Instantly freeze all active tasks and revoke all temporary credentials at any moment with **`Ctrl+Alt+Shift+K`**.
- **Tamper-Evident Audit Stream**: Every action is redacted of secrets and logged in real-time to an append-only audit ledger (`logs/audit.jsonl`).

<div align="center">

![Human approval design concept](assets/jarvis_approval_flow.jpg)

</div>

### 3. 👁️ Autonomous Overwatch Engine
Built for intense multi-tasking workflows (e.g. hackathons, CI builds, software compilation):
- **Background Screen Monitor**: Continuously monitors designated active windows (e.g., IDE build popups, terminal confirmations) without stealing mouse focus.
- **Intelligent Auto-Approval**: Evaluates screen state against configured policy rules to automatically acknowledge non-critical progress prompts (e.g., clicking *"Proceed"*, *"Submit"*, *"Yes"*).
- **Z-Order Aware & Rate-Limited**: Strictly limits action velocity to prevent runaway clicks and verifies window hierarchy in real-time.

### 4. 🌐 Unified Google Workspace & Cross-Device Fabric
- **Natural Language Workspace Actions**: *"Find my Hackwave presentation and turn the research notes into a Google Doc."*
- **Scoped File Access**: Searches configured local shared folders (`file_shares`) and indexed Google Drive files with account isolation and explicit live/demo/unavailable reporting.
- **Context-Preserving Remote Sync**: Tasks, approvals and chat/remote state stay in sync between the desktop and your paired phone (mobile app / PWA) without losing state.

### 5. 📜 The "System Log": Observable, Non-Opaque AI
Say goodbye to cryptic terminal outputs and dangerous hallucinated hidden reasoning:
- The signature right-side **System Log** renders real-world, observable actions in clean, plain English:
  ```text
  [12:34:01] [INFO]   Looking through your local files for "Hackwave presentation"...
  [12:34:03] [INFO]   Found 3 matching project documents.
  [12:34:04] [INFO]   Searching connected Google Drive for supplementary slides...
  [12:34:06] [TOOL]   Activating Web Research Helper for latest market data...
  [12:34:10] [WARN]   ALINA needs your approval: Ready to commit 14 modified files.
  ```

### 6. 🎨 Minimalist Control Dashboard
A completely redesigned, true dark-mode CustomTkinter interface inspired by premium tools like ChatGPT and Linear.
- **Dynamic Conversational UI**: Starts as an ultra-minimal void. Upon interaction, morphs into an auto-scrolling chat window with clean right/left aligned message bubbles.
- **Native In-App Overlays**: Popups like Notifications, Command Palettes, and Approval Modals render natively as floating frames inside the app, avoiding cluttered OS windows.
- **Live System Log Dual-View**: Your natural conversation stays centered in the chat view, while ALINA's internal background thoughts and actions stream independently into the right-hand System Log.
- **Devices Management**: Inspect paired device health, view token expiry status, and rotate credentials on the fly.

### 7. 🔐 Capability-Scoped Secrets & Token Lifecycle
- **Zero Raw Secrets in Tools**: Credentials never leak into prompt history or tool arguments; references like `secret://<name>` resolve dynamically within the control plane.
- **Capability Scoping**: Restricts credential resolution to matching tool capabilities (e.g. `google.*` or `email.*`). Unauthorized secret usage is caught and denied by the safety guard.
- **Device Token Expiry & Rotation**: 30-day token TTLs with dedicated rotation endpoint (`POST /api/auth/rotate`) and automatic revocation.

### 8. 📡 Real-Time Streaming & Persistent Alerts
- **Dual Stream Transports**: Full two-way WebSocket channels (`/ws/activity`, `/ws/events`, `/ws/notifications`) alongside lightweight HTTP Server-Sent Events (`GET /api/events/stream`).
- **Persistent SQLite Notifications**: Alerts survive restarts and track read/unread states via `GET /api/notifications` and `POST /api/notifications/{id}/read`.

### 9. 📁 Bi-Directional Drive Semantic Indexer & Verified Gmail
- **ChromaDB Drive Indexer**: Incremental document ingestion with overlapping chunking and semantic vector search (`sync_google_drive`, `semantic_search_google_drive`).
- **Multi-Format Parsing**: Automatic export handling for Docs (`text/plain`), Sheets (`text/csv`), Slides (`text/plain`), and binary fallback.
- **Direct Workspace Export**: Instant local-to-Drive export and vector indexing (`export_to_google_drive`).
- **Verified Communication Guard**: RFC email syntax validation, safe drafting (`draft_gmail_message`), zero-trust send approvals, and capability-scoped credential protection (`google.gmail.*`).

### 10. 🔥 Desktop Presence
- **Always-on-top pill**: a small always-on-top window (`gui/overlay.py`) shows what ALINA is doing - standing by, listening, thinking, speaking, or needing attention - while the dashboard is behind other windows.
- **Tray residency**: the window's X hides the dashboard and its desktop overlays. The system tray menu brings the dashboard back, toggles the pill, or quits.
- **Shortcuts**: `Ctrl+Shift+H` shows or hides the pill; the pill itself is draggable (its position is remembered) with a right-click menu for open, hide and quit.
- **Controls where you are**: the Quick-Ask pill carries three buttons - **Mic** (one press = one listen-and-answer, same as push-to-talk), **25m** (25 minutes of Focus Mode, or back to normal), and **Snap** (move the orb to a corner). The tray menu has the same three, so the orb can be behind everything and still be reachable.
- **Speak over a reply to stop it**: after a spoken command, acoustic barge-in checks for sustained voice activity during the reply. Dashboard launch and typed replies leave the microphone off. Use the mic button, Start Listening, or push-to-talk to speak a command. `Ctrl+Shift+Space` also interrupts speech.
- **Settings**: `presence_enabled`, `presence_position`, `presence_hold_seconds`, `close_to_tray`, and for barge-in `barge_in_enabled`, `barge_in_threshold`, `barge_in_confirm_chunks`, `barge_in_cooldown` in `config.json`. Set `presence_enabled` to `false` for the old close-and-exit behaviour.

### 11. 🎯 Point and Ask
- **Point to a control**: say or type “point to Send”. The orb glides beside the visible button or label and draws an arrow to it. The arrow stays until you click or press a key on the dashboard (“okay” also works), with `point_hold_ms` as the backstop for walking away; “cancel pointing” clears it at once. Icon-only buttons that OCR cannot read are found by their accessible name instead.
- **`/point` anything**: type “/point Send” and whatever follows is taken as the label to point at, with no phrasing to remember.
- **Point it out, or do it**: for a how-to that names an app ALINA can open itself (“how do i open notepad”, “point to how i can open netflix”), ALINA asks once - “point it out” moves the orb to the app's label, “do it” opens it through the normal guard-checked path, and “never mind” drops the question. A longer sentence is offered on its leading app (“open netflix and watch a movie” asks about Netflix); “do it” then re-runs the whole request through the normal route, so nothing after it is dropped. Anything that is not opening a known app - “how do i send this email”, “how do i save as PDF”, “how do i watch a movie on netflix” - is not offered and keeps its existing guidance/model route.
- **Click what was pointed at**: while the arrow is visible, say “click it”. ALINA checks that the original window and control still match before clicking. Dismissing the arrow clears the target.
- **When a label is missing**: the answer names the nearby labels it can see (“I can see ‘Save’ and ‘Save all’”) so `/point` with one of those is the next step, instead of only “not found” - and “/point 1” points at the first of them, which is easier to say than a label that was just mis-heard.
- **Not only apps**: “how do i take a screenshot” is offered too, and says plainly that there is nothing on screen to point at; “do it” still runs it. The same offer covers what ALINA does with no button to point at - the volume, the lock screen, playback, a window, shutdown/restart - so “do it” is still the whole answer.
- **Said, not only drawn**: a point is written to the System Log, spoken, and raised as the Windows system alert that Narrator and NVDA listen for (`assistant/announce.py`), because an arrow is no answer for someone who cannot see it.
- **One question at a time**: while an approval is waiting, a point question is not asked, and “do it” answers the approval rather than the pointer (`assistant/questions.py`).
- **Drag, don't describe**: press `Ctrl+Shift+T`, drag a box around anything on screen (an error, a form, a chart, a paragraph) and ALINA answers about that box only.
- **Reads, never acts**: the region's text goes through RapidOCR (Tesseract fallback) and the local brain (`assistant/point_at.py`); a region with no text goes to the local vision model (`moondream`). There is no click or type path in this feature at all.
- **Answer lands in the pill**: spoken, written to the system log, and shown on the presence pill.
- **Settings**: `point_at_enabled`, `point_at_question`, `point_hold_ms` (the backstop, default 5200), `point_hold_until_dismissed` (arrow waits for a click or key, default on), `point_announce_spoken`, `point_announce_events` in `config.json`. The Ctrl+/ sheet lists the phrases.

### 12. 🧭 Guided Walkthroughs
- **Curated, not generated**: "walk me through saving a file" reads a fixed step list from `data/walkthroughs.json` (`assistant/guidance.py`). Because nothing is planned at run time, the steps are the same every time and work with no model running.
- **One step at a time**: say "next", "back", "repeat" or "stop guidance", or press `Ctrl+Shift+G` to advance. Each step is spoken and written to the System Log.
- **Points at the control**: when a step names a button, the OCR/UIA search finds it and a ring is drawn around it on screen (`gui/guidance_halo.py`). The halo never takes focus and never clicks.
- **Safe replay**: deterministic steps (`open_app`, a keyboard shortcut) can run through the normal tools, so they pass the same Guard policy and confirmation gate as any other action. A denied step says so and leaves the action to the user.
- **A near miss is a question, not a start**: an entry matches only when most of the words in its title or alias appear in the request. “open notepad” no longer matches “Save a file in Notepad” (it used to start it and open Notepad with it); a plausible-but-unclear match is named once - “I have a walkthrough called ‘Save a file in Notepad’. Say ‘start it’ or ‘no’.” - and nothing runs until it is chosen.
- **Resume where you stopped**: every step is written to `data/guidance_state.json`, so saying “resume” after stopping or quitting picks the procedure back up at that step, and the dashboard's home page shows where you stopped with a **Resume** button.
- **Teach your own by demonstration**: “/teach Send an invoice”, then each step in order, then “/teach done”. Replay looks up named controls in their recorded app and window. Unnamed clicks and old steps saved as coordinates are shown as manual steps.
- **Clicks are taught too**: while a recording runs, each left click is noted with its spot and the accessible name of the control under it (“Click ‘Send’”), and replays through the same Guard a model-chosen click uses - so a denied click stays denied. Turn it off with `teach_record_clicks`.
- **Add your own**: append an entry to `data/walkthroughs.json` with a title, aliases and steps. Settings: `guidance_enabled`, `guidance_highlight`, `guidance_hold_ms` (how long the ring stays; it also clears when you change page).

### 13. 📚 Folder Knowledge (opt-in)
- **Nothing indexed by default**: list a folder in `knowledge_folders` in `config.json`, then say "index my knowledge folders". Text formats only, with a 200-file and 2 MB-per-file cap (`knowledge_max_files`, `knowledge_max_file_bytes`).
- **Bounded and revisitable**: dependency and build directories are skipped, and re-indexing replaces the folder's chunks rather than duplicating them. Ask "what folders do you know" for the current list.
- **Ask your own files**: use `ask my files <question>` (or the `ask_my_files` tool). The answer is one short sentence copied from the indexed text, plus up to three passages with the file path and line number. It never searches a folder outside `knowledge_folders`, and answers `not found` instead of inventing one.

### 14. Workspaces and Downloads Inbox
- **Start a workspace**: add `workspaces` in `config.json`, then use `start work`. Every step goes through the safety guard; one failed step says why and the others still run. Settings has a Workspaces card to add and delete them.
- Example entry: `{"work": {"app": "code", "folder": "D:/project", "notes": "data/notes.txt", "tabs": ["https://example.com"]}}`, where every key is optional.
- **Downloads inbox**: use `preview my downloads` to see the suggested folder and name for each file in Downloads, or `sort my downloads` to preview and then move after you confirm. Targets must sit inside `file_shares`; set `downloads_inbox_folders` to choose a folder per kind (images, documents, archives, audio, video, installers, other). A name clash gets a numbered name, never an overwrite, and `undo` moves the file back.

### 14b. Text/Remote Mode, Try It, Undo Toast and Daily Brief Push
- **Text/Remote mode**: with no default microphone the dashboard shows `Text/Remote mode — no microphone configured.` on every page, and the Voice button explains instead of starting a listen that cannot work. Typed commands and the API stay fully available. `vave doctor` skips the microphone check when voice is off (`speech_enabled` and `wake_word_enabled` both false) instead of failing the machine.
- **Try it**: a new profile shows a Home card with four real commands (time, screenshot, battery, daily brief). It hides after three recorded commands or when you click Hide (`try_it_dismissed`).
- **Undo toast**: every action that registers an undo (or writes a durable receipt) shows a short toast with an Undo button, wherever you are in the dashboard.
- **Daily brief to the phone**: say `send me the daily brief` to send it now, or set `daily_brief_push_enabled` to true with `daily_brief_push_hour` (0–23, default 18) to send it once a day. It uses ntfy when push is enabled.
- **Learned routines**: after you run the same two-step chain three times, ALINA offers to save it. Say `save this routine` to add it to `routines` (or `do not save this routine` to stop the offer).

### 15. 🧪 Demo Content
- **Off by default**: the dashboard starts with an empty system log, no notifications, and a "No task running" card. My Devices lists only this computer (its real hostname) until a phone is actually paired, and My Files stays empty until you search a name - it only looks in folders you added to `file_shares` or `knowledge_folders`. Early hackathon demo replies ("found your presentation", canned email summaries) are gated behind `demo_commands_enabled` in `config.json`; with it off, every command reaches the real assistant.
- **Paired devices are yours to manage**: each paired card shows its token lifetime, with Rotate (new token) and Forget (delete the device and its token, so it must pair again). This computer itself cannot be forgotten.
- **Why**: a canned success looks exactly like a real one. Nothing claims work that did not happen unless you explicitly turn the demo on.

### 15. 🩺 Checkup & Plan Preview
- **`vave doctor`** (or `python main.py --doctor`, or Settings → Doctor) runs read-only checks: Python version, virtualenv, `config.json` validity, the data folder, control-database integrity, the credential key, Ollama plus whether the model named in `config.json` is pulled, the Chromium browser work needs, whether port 8765 is free, and that configured knowledge folders exist. It starts nothing and changes nothing; the only write is a temp probe file that is deleted immediately. It also folds in the deeper checkup (model routing, usefulness score, journal health, test quarantine, capability sheet, web push) as one `ecosystem` line, so the exit code and the checkup a person reads cannot disagree about the same machine. Ollama being stopped is a warning in both: exact desktop requests and the cloud brain still work without it.
- **Preview plan**: the Web page's **Preview plan** button asks the planner what steps a task would take and shows them in the progress card without creating or running anything. The same thing is available as `POST /api/tasks/plan`.
- **Why**: most setup problems are one missing piece. A checkup that names the missing piece beats a failed run that only says something went wrong.

### 16. 🧰 Maintenance & Recovery
- **One instance per launcher.** The dashboard, standalone API server, and continuous voice loop each take a lock in `data/.vave-<name>.lock`. The lock covers both the direct and CLI launch paths. One-shot commands and pairing can run while the assistant is open. Stale locks are taken over at startup, and `VAVE_ALLOW_MULTI=1` allows a deliberate second copy.
- **Whole-data backup.** `python -m assistant.data_backup` zips everything under `data/` (journal, tasks, approvals, memory, notes) into `data/backups/data-<stamp>.zip`, keeping the newest five. Every SQLite store is copied through SQLite's own backup API, so a write in progress cannot produce a torn copy; a store that cannot be snapshotted fails the whole backup and names the store. It includes the encrypted vault and `secret.key`: treat the archive like this machine. `--out`, `--keep` and `--list` are available. `--restore ARCHIVE --into NEWFOLDER` unpacks an archive into a folder that does not exist yet, after checking the zip, the manifest, paths, and each database's integrity.
- **Exact dependency versions.** `requirements.lock` pins what this machine actually ran, generated by `python scripts/lock_requirements.py`; `--check` fails once the lock no longer matches `requirements.txt`.
- **Coverage baseline.** `python scripts/coverage_report.py --fast` runs the quick suite under the standard-library `trace` module and writes per-module line coverage to `data/coverage.json`, printing the ten files with the most unrun lines. Named modules (`FLOORS` in the script: notes, the audit ledger, the task journal, receipts, files, the control service) have a per-module floor; falling under one makes the script exit non-zero, and the doctor warns, because one tree-wide percentage hides the module that stopped being tested. A floor whose file was renamed is reported too.
- **Project Manager proof.** `python scripts/pm_proof.py` runs one small coding workflow in a disposable repository and shows cancellation, failed checks, and a blocked approval; `--live` uses the local model directly (fast, no framework overhead) and `--live --openclaw` delegates to the optional OpenClaw worker for harder jobs.
- **Startup budget.** The safety bootstrap is timed on every long-lived start and the doctor reports it against a 3-second budget, so a slow import becomes a number rather than a feeling.
- **Both approval queues in one list.** `python main.py --approvals` now shows stored headless questions and control-plane task approvals together; only the headless ones can be answered from the terminal (or from their toast buttons), and the task ones say to use Settings → Security or the phone.
- **Windows packaging.** `build.bat --installer` builds the bundle used by Inno Setup; the base bundle excludes offline Whisper (faster-whisper, ctranslate2, av, tokenizers) and Piper speech. `python scripts\build_voice_pack.py` zips those as the optional `dist\VAVE-Voice-Pack.zip`; extract its `voice_pack` folder beside `VAVE.exe` to enable them. [Release runbook](docs/release.md)

---

## ⏱️ The 3-Minute Demo Workflow

Experience how ALINA turns a high-level goal into reality:

```mermaid
sequenceDiagram
    autonumber
    actor User as 👤 User
    participant J as ⚡ ALINA Control Core
    participant W as 🤖 AI Helpers (Coder/Researcher)
    participant D as 💻 Device & Google Workspace
    participant S as 🛡️ Zero-Trust Gate

    User->>J: "Continue my Hackwave project and run the build"
    Note over J: Decomposes Goal into Tasks & Checks Permissions
    J->>W: Assign Task: Retrieve files & Analyze dependencies
    W->>D: Search Local Drive & Google Drive
    D-->>W: Returns Hackwave files & API specs
    W->>D: Execute Test Suite & Build Verification
    D-->>W: Tests Passed (14 files ready to commit)
    W->>S: Request Approval for Git Commit & Remote Push
    S->>User: ⚠️ Interactive Approval Dialog (What, Why, Diff)
    User->>S: Click [Approve & Execute]
    S->>D: Git Commit & Push Changes
    J-->>User: "✓ Hackwave project updated and verified!"
```

---

## 🕹️ Comparison: Why ALINA Wins

| Capability | Traditional Chatbots | Single-Agent Tools | OpenClaw Alone | ⚡ ALINA Control Plane |
| :--- | :---: | :---: | :---: | :---: |
| **Paradigm** | Question / Answer | Single Task Execution | Gateway / Node Transport | **Goal-Oriented Control Plane** |
| **Framework Independence** | ❌ None | ❌ Framework Locked | ❌ Custom Protocol | **✅ Adapter-Based (Native / HTTP / MCP / CLI)** |
| **Multi-Device File & Execution** | ❌ No | ❌ Host Only | ⚠️ Manual SSH/Transfer | **✅ Host API + Paired Mobile / PWA** |
| **Google Workspace Native** | ❌ No | ⚠️ Partial Plugins | ❌ No | **✅ Full Workspace OAuth Fabric** |
| **Human-in-the-Loop Safety** | ❌ No | ⚠️ Basic Prompts | ❌ Host Level | **✅ Zero-Trust Gate + Hard Kill-Switch** |
| **Autonomous UI Overwatch** | ❌ No | ❌ No | ❌ No | **✅ Real-Time Screen Auto-Action** |
| **Observable Activity UI** | ❌ Terminal Logs | ❌ Opaque CoT | ❌ CLI Output | **✅ Plain-English System Log** |

---

## ⚡ Quickstart Guide

### Prerequisites
- **OS**: Windows 10/11 (or macOS / Linux with core feature set)
- **Python**: 3.10 to 3.12 recommended
- **Local AI Engine**: [Ollama](https://ollama.ai) with at least one configured model, e.g. `ollama pull qwen2.5:7b`

### 1. Installation

```bash
# Clone the repository
git clone https://github.com/sohail-bhai/VAVE-main.git
cd VAVE-main

# Create and activate a clean virtual environment
python -m venv venv
venv\Scripts\activate      # On Windows
# source venv/bin/activate # On Linux/macOS

# Install dependencies
pip install -r requirements.txt
```

Or install ALINA itself as a package (same dependencies, plus the `vave`
command). Development still happens from the repo; the install is for
running:
```bash
pip install .
vave smoke                 # 11/11 safe checks, no microphone needed
vave gui                   # dashboard
vave serve --host 0.0.0.0  # API server for the phone
vave once                  # one microphone command
vave pair --port 8765      # pairing code from a running server
vave doctor                # read-only checkup of this machine
```
Every `vave <word>` above also works as `python main.py --<flag>`. Note:
an installed copy reads its config next to the installed package, so keep
day-to-day use in the repo checkout.

### 2. Configuration (`config.json`)
Personalize names, models, and safety levels directly in `config.json`:

The phone (mobile app / PWA push) is a **quiet companion**: by default it
never messages you on its own. Everything it would have pushed is held back
in the digest that the daily brief and the app pull. Pushes are opt-in and
text-only (never audio, never calls):

| Key | Default | Meaning |
|-----|---------|---------|
| `notify_phone_policy` | `"off"` | `off` = nothing automatic, `urgent` = approvals and security events only, `all` = everything. (Pre-2C.1 profiles used `notify_telegram_policy`; it is still honored.) |
| `notify_quiet_hours` | `""` | Hours when no push may arrive except security events, e.g. `"08:30-17:00"`. |

- **Other channels** (`assistant/channels/`, all opt-in and silent until
  someone in that chat writes first): WhatsApp Cloud API
  (`whatsapp_*` settings, webhook `/api/webhooks/whatsapp`), Twilio SMS
  (`twilio_*`, `/api/webhooks/sms`, signature-checked), and incoming Twilio
  voice calls (`voice_calls_enabled`, `/api/webhooks/voice`) - ALINA answers,
  takes one spoken instruction and speaks the reply; it never dials out.
  Senders get roles from `channel_peers`; unknown senders are guests.
  Owner commands run on the channels' single queue; reminders asked for in
  a chat fire back to that chat.
- **Web Push to the PWA** (`web_push_enabled`): the phone subscribes only
  when the server has it on, and pushes obey the same quiet policy. Delivery needs `pip install pywebpush py_vapid`.

**Self-testing brain:** `python -m assistant.quality` runs one usefulness
eval and records it in `data/quality_log.json`, flagging a pass-rate drop
with `REGRESSION` (exit code 2). It calls a model - run it when you choose.

**One-click demo:** `demo.bat` runs the smoke test, a text command, and
opens the dashboard.

```json
{
  "user_name": "Sohail",
  "assistant_name": "Alina",
  "llm_model": "qwen2.5:7b",
  "llm_model_fast": "qwen2.5:7b",
  "llm_model_smart": "qwen2.5:14b",
  "llm_model_deep": "deepseek-r1:14b",
  "wake_word_enabled": true,
  "safety": {
    "voice": { "confirm_destructive": true },
  },
  "overwatch": {
    "max_z_order": 3,
    "scan_interval": 1.0,
    "rules": [
      { "target_text": "submit", "auto_click": true, "pattern": "exact" },
      { "target_text": "proceed", "auto_click": true, "pattern": "exact" }
    ]
  }
}
```

Every caller origin carries its own block under `safety` (`voice`,
`desktop`, `mobile`, `routine`, `mcp`, `sms`, `whatsapp`, `voice_call`,
`overwatch`). An origin with no block gets deny-safe limits — safe tools
run, sensitive and destructive steps ask — never another origin's
allowances (Phase 2D, ADR-0002).

Model storage is machine-specific. In **Settings → AI Helpers → Local Ollama
Model Directory**, choose an existing folder and click **Save & Apply**. ALINA
stores this override in ignored `config.local.json`, applies `OLLAMA_MODELS` to
its process and Windows user environment, and asks you to restart Ollama. This
lets a desktop use `F:\ollama\models` while a laptop uses a different drive
without creating Git conflicts or moving model data automatically.

### 3. Launching ALINA

#### 🖥️ Launch the Modern Desktop Control Dashboard
```bash
python vave_gui.py
```

On Windows, install the development desktop shortcut from the ALINA virtual
environment. Pass the checkout that holds your existing settings and data.

```powershell
python scripts/main_shortcut.py --install "D:\path\to\your ALINA checkout"
```

The **ALINA** shortcut launches the current committed local `main`. It keeps each
build separate from your working branches and reuses your existing settings,
notes, and logs through `VAVE_STATE_ROOT`. Quit ALINA from its tray menu and reopen
the shortcut after a merge to load the new build. Use `--check` in place of
`--install` to see the selected commit without opening the app.
*Access the ultra-minimalist, dark-mode ChatGPT-style interface with native in-app overlays, a dynamic conversational chat layout, Live System Log, and single-click task approvals.*

Run the Windows desktop release gate with Ollama running locally and the selected model installed.

```powershell
.\venv\Scripts\python.exe scripts/run_desktop_gate.py --model qwen2.5:3b
```

The gate checks window identity and navigation with isolated native controls, replays Netflix phrases against changing screen fixtures, and asks the local model to choose among visible movies. It uses a test catalog account fixture.

#### 🎙️ Launch in Continuous Headless / Voice Mode
```bash
python main.py
```

#### 🌐 Launch the Control Plane API & WebSocket Server
Exposes the control plane over HTTP and WebSockets for multi-device sync (desktop, mobile, cloud):
```bash
./run-server.sh                 # Localhost only
./run-server.sh --host 0.0.0.0  # Reachable from mobile/network
./run-server.sh --pair          # Print a pairing code for a phone
```
`run-server.sh` uses the interpreter in `./venv`, where the dependencies are
installed. Calling `python -m assistant.api` from a shell that has not run
`source venv/bin/activate` fails with `No module named 'fastapi'`.
- **Interactive Swagger Documentation**: `http://127.0.0.1:8765/docs`
- **Real-Time Streams**: `ws://127.0.0.1:8765/ws/activity` (everything),
  `/ws/events` (filterable by type and task), `/ws/notifications` (only what needs you).
- **Execute Goals via API** — tasks are not just tracked, they are worked. Each
  step runs through the same tools and safety guard as the voice loop:
  ```bash
  curl -X POST http://localhost:8765/api/tasks \
       -H 'Content-Type: application/json' \
       -d '{"goal": "Summarize my notes and check battery", "autoplan": true, "run": true}'
  ```
  `autoplan` lets ALINA break the goal into steps; independent steps run at
  the same time, and a running step can be stopped mid-flight.
- Full API data model and endpoint reference: [`docs/control-plane.md`](docs/control-plane.md).

#### 🔐 Pairing a Device
Reaching the port is not the same as being allowed to use it. Remote clients
pair once and then carry their own revocable token:
```bash
curl -X POST localhost:8765/api/pair/code        # on this computer
curl -X POST http://<computer>:8765/api/pair \
     -H 'Content-Type: application/json' \
     -d '{"code": "418302", "name": "My phone", "kind": "phone"}'
```
Only the SHA-256 hash of a token is stored, and `DELETE /api/devices/{id}/token`
revokes one device without disturbing the others.

#### 📱 Phone to Desktop Agent Work
Run ALINA on the desktop or server that owns the model, browser, files and OS tools:
```bash
python main.py --server --host 0.0.0.0 --port 8765
```
The server prints an address such as `192.168.1.20:8765`. Enter that in the
phone app, then mint a one-time pairing code on the desktop:
```bash
python -m assistant.api --pair --port 8765
```
After pairing, the phone command box posts goals to `/api/tasks` with
`autoplan=true` and `run=true`. Work executes on the desktop/server through
`TaskExecutor` and `assistant.ai_brain.run_task_step()`, while the phone follows
progress through `/ws/events` and answers approvals through `/api/approvals`.

A remote agent is trusted the way a device is. Register it with
`allow_private_endpoint` only when it is on your own network, and give it a
`signing_secret` in its metadata: every call it sends is then signed
(`X-VAVE-Signature` over the timestamp and the body, inside a five-minute
replay window) and the receiving side checks it through
`assistant.control.agent_auth` - the `require_agent_signature` setting makes
signed calls mandatory instead of optional. What a delegated agent needs from
the vault travels as one-time grants (`X-VAVE-Grants`) that it redeems at
`POST /api/secrets/redeem`; the values themselves never go on the wire.

#### 📱 Mobile PWA (No Install Toolchain)
The API also serves a lightweight phone client at `/m` — open
`http://<computer>:8765/m` on the same Wi-Fi, sign in with a token or a
pairing code, and submit goals, answer approvals, and read notifications from
a home-screen-installable app. Files live in `mobile/pwa/` (plain HTML/CSS/JS,
no build). The service worker caches only the shell, never API data. The
separately built native app lives alongside in `mobile/`. See
[`docs/mobile.md`](docs/mobile.md).

On desktop or the phone web app, try `summarize Meeting Notes.md and save the summary`.
Use a filename or a path in a shared folder. ALINA reads UTF-8 `.txt`, `.md`, or
`.csv` files up to 16 KB and uses the local Ollama model. It saves a new
`Meeting Notes - summary.md` beside the source and reports the path after
reading the result back. On the phone, tap **Preview**, then **Run task**.
Answer any file permission requests in **Approvals**. Offline goals are saved
on the phone for review when you reconnect.

Click **Stop task** on the dashboard, or enter `stop this task` through an active
input channel. ALINA stops before sending its next action and keeps earlier
activity in the journal.

If you leave Netflix partway through a profile or playback request, ALINA
pauses the desktop actions. You can ask it for other work, including a file
summary, while it waits. The floating orb names each step as it starts
(`Opening Netflix`, `Looking for the 'Sohail' profile`) and says when it
paused. Say `continue` - or press **Resume** on the paused card in Activity -
and ALINA brings the saved Netflix window forward itself; a window that closed
or a tab that moved on is reported with what to do instead, and nothing is
clicked. If more than one Netflix task is paused, say
`continue Netflix for <profile>`. The Activity page shows what each paused
task needs (the window, the tab, or the profile), how long is left, and offers
**Cancel paused task**, or say `cancel the paused Netflix task`. A cancelled
task stays cancelled. Paused tasks are kept for 30 minutes in the current ALINA
session, and one that expires says so in Activity instead of vanishing.

#### 📁 Your Files, From Anywhere
Share folders with your phone and reach them from a train:
```json
"file_shares": ["~/Documents", "~/Pictures"]
```
```bash
curl -H "Authorization: Bearer $TOKEN" localhost:8765/api/files
curl -H "Authorization: Bearer $TOKEN" \
     "localhost:8765/api/files/download?path=reports/q3.txt" -o q3.txt
```
Only the folders you list are reachable, every path is resolved before it is
checked, and each transfer is written to the timeline with the device that
asked. See [`docs/remote-files.md`](docs/remote-files.md).

A file can also go out as a handoff link: one unguessable token, one copy, one
download by default (`max_downloads` raises that when the link is made), and a
day to use it. Serving the file spends the token - the link dies with its
first download. `python main.py --revoke-handoff <token-or-link>` kills one
before its time, for the link that went to the wrong chat.

#### 🗣️ Personal Voice Shortcuts
Teach ALINA your own shorthand once, and it survives restarts:
```
"When I say coffee mode, do open youtube."
"Delete shortcut coffee mode."
"List my shortcuts."
```
A trigger may not shadow a built-in command ("what time is it" stays the
clock), and shortcuts may not point at other shortcuts, so nothing can loop.
Shortcuts and the most-used command patterns are also reachable over REST:
`GET /api/commands/frequent`, `GET|POST|DELETE /api/commands/shortcuts`.

#### 🏠 Smart Home (Home Assistant)
Point ALINA at Home Assistant and speak plainly — "turn off the bedroom
light", "dim the kitchen to 40", "set the living room to 24 degrees":
```json
"home_assistant_url": "http://homeassistant.local:8123"
```
Store a long-lived access token as the `homeassistant` secret (scoped
`home.*`). Reads are safe; every control action re-reads the device to
report what actually happened, and switching things is a sensitive,
approval-held capability (`home.control`) over `GET /api/home/devices` and
`POST /api/home/control`.

#### 🧑‍💻 Coding Workflow (Distributed Agents)
Ask for code in plain language and ALINA runs a small engineering team instead
of a single model:
1. **Planner** turns the goal into a file-level plan with dependencies.
2. **Coder** / **TestWriter** agents execute independent tasks in waves.
3. **Test runner** runs the real test command and records the true output.
4. **Reviewer** checks the evidence against the goal.
5. **Fixer** iterates on real failures, then the tests run again.

Say *"implement login for the Flask app"*, ask *"list coding agents"* for the
roster, or *"coding workflow stats"* for history. Incomplete runs leave a
redacted lesson in `data/coding_lessons.jsonl`, which the next planner reads:
```json
"coding_max_parallel_agents": 3,
"coding_test_timeout_seconds": 300,
"coding_test_command": ""
```
`coding_test_command` overrides auto-detection (npm, cargo, go, pytest,
unittest). Test commands run shell-free and must use one of those supported
runners; shell chaining and redirection are refused. Because the workflow
changes project files, it runs under the high-risk `coding.write` capability
and voice/model invocation requires destructive-tier confirmation.

##### Orchestration budget

Every root request (voice/text command, planned task) shares one budget
across everything it spawns — sub-agents, swarm fan-out, coding workflows,
project-manager delegations — so nesting cannot multiply limits. Defaults
sit ~2–3× above the largest legitimate chain; `0` disables a limit:
```json
"orchestration_max_depth": 4,
"orchestration_max_child_tasks": 64,
"orchestration_max_concurrent": 8,
"orchestration_max_model_calls": 400,
"orchestration_max_tool_calls": 600,
"orchestration_max_retries": 12,
"orchestration_max_subprocesses": 32,
"orchestration_max_side_effects": 120,
"orchestration_deadline_seconds": 0,
"swarm_max_parallel": 4
```
An orchestrator cannot nest inside itself, and sub-agents cannot invoke
other orchestrators. Exhaustion stops the work honestly ("Stopped: …" /
`ok: false` / failed task) instead of resetting the counters. There are no
token/cost counters: no provider here reports reliable consumption.

#### 🚀 Manager Mode & Self-Evolution
Open **Projects** in desktop dashboard to run higher-level Manager Mode. ALINA
turns goal into bounded Vision Spec, delegates tasks, runs real test command,
and sends failures plus reviewer remarks into next cycle. Supported engines:

- **Antigravity** — primary external coding engine.
- **OpenCode** — reserved for complex scaffolding when
  `opencode_only_for_complex` is enabled.
- **OpenClaw** — browser, messaging, and gateway work.
- **ALINA coding workflow** — guarded local fallback.

External Windows `.cmd`/`.bat` launchers are resolved to underlying executable
instead of passing model text through `cmd.exe`. Engine failures, missing
deliverables, unsafe target paths, blocked test commands, and malformed review
responses all fail closed. Emergency Stop halts between external calls; process
already running finishes first.

When ALINA records missing capability, review it under **Capability Gaps &
Evolution**. Implementation cannot start from `pending`: user must explicitly
approve pending gap first. Registry uses atomic state transition
`approved -> implementing -> implemented|failed`, preventing duplicate builds.
Agent step exhaustion records redacted, de-duplicated gap automatically. Review
resulting Git changes before committing.

Set `"self_evolution_enabled": false` in config.json (or
`VAVE_DISABLE_SELF_MODIFICATION=1` in the environment, which wins over the
file; `0` unfreezes one process) to freeze autonomous self-modification:
implementing an approved gap is refused before any workspace or status
change, while recording and approving gaps still works. This is the Phase 0
stabilization switch; see `docs/stabilization-baseline-2026-12-15.md`.

Implementation runs on its own `evo/<gap>` branch in a worktree under
`data/self_evolution/worktrees` (branch prefix: `EVO_BRANCH_PREFIX`), never on
the checkout you are working in. The project's test gate runs there, and only
a run that passed it is merged in - as a fast-forward, so what lands is
exactly what was tested. A checkout that moved under the build is not merged
into. Crashed worktrees are swept after 48 hours (`sweep_stale_workspaces`)
and at most a handful may exist at once; their branches are kept, because the
work lives on the branch.

Optional CLI overrides:
```json
"antigravity_cli_path": "",
"opencode_cli_path": "",
"openclaw_cli_path": "",
"opencode_only_for_complex": true
```

Project and self-evolution jobs run from the desktop commands and the mobile app. Only one
project/evolution job runs at a time, preventing concurrent edits.

#### 🗝️ Credentials
Secrets live in an encrypted store rather than in `config.json`. Agents receive
`secret://<name>` and never the value — the control plane resolves it at the
moment a tool runs:
```bash
curl -X POST localhost:8765/api/secrets/import-config   # move existing ones
```
The encryption key lives outside the database (`data/secret.key`, or
`VAVE_SECRET_KEY`), so a copied `control.db` is not a copied set of
credentials. Back it up separately.


#### 🛡️ Safe Verification Modes
```bash
# Read-only subsystem diagnostics (JSON is available with --json)
python main.py --doctor

# Rehearse one goal: safe reads may run, consequential actions are simulated
python main.py --text "send the weekly report email" --dry-run --no-speech

# Run isolated smoke test (stubs desktop side effects)
python main.py --smoke-test

# Test single command without speech
python main.py --text "what time is it" --no-speech

# If your policy asks about safe tools, let a script answer that question
python main.py --text "remember to call the bank" --auto-approve-safe
```
`python main.py --doctor --repair-safe` additionally repairs validated config,
missing runtime directories, and drops settings this
version never reads (it keeps `config.json.bak`). Review diagnostics before
using repair mode. `--auto-approve-safe` never approves a sensitive or
destructive action: those still wait in the approvals queue.

#### 🧪 Dry Run / Rehearsal Mode

Use a one-request prefix:

```text
rehearse send the weekly report email
dry run implement login and run tests
rehearse that
```

Or toggle persistent mode by voice/text:

```text
enable dry run mode
is dry run mode enabled
disable dry run mode
```

Persistent config key is `"dry_run_enabled": false`. While active:

- Safe read-only tools may execute so ALINA can inspect and plan.
- Sensitive, destructive, unknown, and outward-reaching tools return redacted
  `DRY RUN` results without calling underlying action.
- Hard-denied operations remain blocked; rehearsal never weakens invariants.
- Control-plane policy approvals and secret resolution are skipped.
- Coding workflows and Manager Mode may synthesize plans, but do not launch
  coding engines, write files, execute tests, or create commits.
- Self-evolution previews do not change gap status. Google Workspace writes,
  Home Assistant controls, and remote file upload/move/delete are simulated.
- Audit/timeline bookkeeping still records simulation so review remains
  possible. Emergency Stop remains real and always available.

Natural-language planning still needs a configured local Ollama model.

---

## ⌨️ Emergency Keyboard Shortcuts

| Shortcut | Action | Scope |
| :--- | :--- | :--- |
| <kbd>Ctrl</kbd> + <kbd>Alt</kbd> + <kbd>Space</kbd> | **Push-to-Talk** | From any app: press, say one command, ALINA answers. Set `push_to_talk_hotkey` to `""` in config.json to disable. |
| <kbd>Ctrl</kbd> + <kbd>Shift</kbd> + <kbd>Space</kbd> | **Interrupt Speech** | Instantly silences ALINA TTS speech output. |
| <kbd>Ctrl</kbd> + <kbd>Alt</kbd> + <kbd>Shift</kbd> + <kbd>K</kbd> | **GLOBAL KILL-SWITCH** | Freezes all active tasks, revokes temporary tokens, and blocks all tool calls. |
| <kbd>Ctrl</kbd> + <kbd>Shift</kbd> + <kbd>G</kbd> | **Next Walkthrough Step** | Advances the running guided walkthrough, if one is active. |

---

## 🗺️ Engineering Roadmap

- [x] **Phase 0: Foundations** — Bounded event bus, unified logging, append-only JSONL audit ledger.
- [x] **Phase 1: Safety Gate** — Context-aware permissions (`guard.py`), unified prompt broker (`confirm.py`).
- [x] **Phase 2: Autonomous Overwatch** — COM-initialized background UIAutomation scanner with rule matching and rate limiting.
- [x] **Phase 3: Control Dashboard** — Ultra-minimalist ChatGPT-style dark mode UI, native in-app overlays, Live System Log, and dynamic confirmation cards.
- [x] **Phase 4: Helper Network Fabric** — Agent registry with health and a kill switch, plus native and HTTP adapters that MCP, LangGraph and containerised agents plug into.
- [x] **Stage 4.1: Zero-Trust Safety Hardening (Waves 0–4)**:
  - Unified Emergency Stop (`hard_stop()`) wired across GUI, hotkey (`Ctrl+Alt+Shift+K`), chat `/kill` commands, and API (`/api/emergency-stop`).
  - Guard hard-deny policy protecting core system paths (`assistant/*`, `gui/*`, `config.json`, `data/secret.key`) and blocking destructive shell wipe commands (`rm -rf`, `del /f`, `format`).
  - Overwatch auto-click safety gating through Guard kill switch.
  - Honest desktop automation verification (`open_app`, `click_element`).
  - Audit log secret redaction & paired-device tokens.
  - Multi-monitor window snapping, bounded UIA node traversal (800 nodes), and turn-aware conversation history trimming.
- [x] **Stage 4.5: Production Platform Foundations (Waves 5–9)**:
  - Device token 30-day TTL & rotation endpoint (`POST /api/auth/rotate`) + GUI management.
  - Startup task auto-resumption (`lifespan`).
  - Structured regex command router bypassing accidental substring matches.
  - Server-Sent Events stream (`GET /api/events/stream`), opened with a
    single-use ticket (`POST /api/events/ticket`) rather than a device token in
    the URL.
  - Persistent SQLite notifications (`GET /api/notifications`, `POST /api/notifications/{id}/read`).
  - Agent busy lifecycle tracking (`idle` -> `working` with `current_task_id` -> `idle`).
  - Capability-scoped secrets (AES-GCM credentials gated by matching capability patterns).
- [x] **Phase 5: Google Workspace Cloud Sync & Hardening**:
  - Bi-directional Google Drive semantic indexer with ChromaDB vector search and instant export (`sync_google_drive`, `semantic_search_google_drive`, `export_to_google_drive`).
  - Multi-format document parser (Google Docs, Sheets, Slides, plain text).
  - Verified Gmail drafting and sending with recipient syntax validation, zero-trust approval gate, and capability-scoped credential protection (`google.gmail.*`).
  - REST endpoints: `POST /api/google/drive/sync`, `GET /api/google/drive/semantic-search`, `POST /api/google/drive/export`, `POST /api/google/gmail/draft`, `POST /api/google/gmail/send`.
  - Production refinements: Store lifecycle context manager (`close()`), strict RFC 5322 regex email validation, transactional indexer rollback on SQLite commit failure, and unparseable file warnings.
- [x] **Phase 6A: API Hardening & Network Resilience**:
  - Persistent SQLite TokenBucket rate limiting across server restarts (`rate_limits` table).
  - Token rotation audit trail (`token_rotations` table) accessible via `GET /api/auth/audit/rotations`.
  - 25-second WebSocket ping/pong heartbeats on `/ws/activity`, `/ws/notifications`, and `/ws/events`.
- [x] **Phase 6B: Command Intelligence & Frequency Tracking**:
  - SQLite command pattern usage frequency tracker (`command_usage` table) recording usage counts and timestamps.
  - Personal voice shortcuts (`command_shortcuts` table): "when I say X do Y", managed by voice and REST (`GET/POST/DELETE /api/commands/shortcuts`), with use counts and chain protection.
  - Most-used command patterns exposed via `GET /api/commands/frequent`; home screen suggestion chips built from real usage.
- [x] **Phase 8: GUI Observability & Usability**:
  - Real-time System Health Bar rendering CPU %, RAM %, and free disk space.
  - Critical low disk warning badge (< 15 GB free on C: drive).
  - Live Drive Sync status card with one-click background `[Sync]` trigger.
  - Notification drawer `[Mark all read]` instant action button.
- [x] **Phase 9: Developer Git Automation**:
  - GitLab diff-only patch preview in merge request descriptions (`gitlab_propose_fix`).
  - First-class GitHub REST API agent (`assistant/github_agent.py`) supporting issues, file search, file read, and diff-enabled pull requests (`github_propose_fix`).
  - Zero-trust security gates (`guard.py` & `capabilities.py`) with `github.read` and `github.write` capability mapping.
- [x] **Phase 10: Cross-Platform System Layer**:
  - Native macOS volume control via AppleScript (`osascript`).
  - Native Linux volume control via ALSA (`amixer`) and PulseAudio (`pactl`).
  - Multi-distro Linux lock screen support (`loginctl`, `xdg-screensaver`, `gnome-screensaver-command`).
- [x] **Phase 11: Mobile Client Integration & Remote Execution**:
  - Pairing (`/api/pair`), token rotation, and remote goal execution shared by both clients.
  - Native Expo app in `mobile/` plus a dependency-free PWA in `mobile/pwa/` served at `/m` (tasks, approvals, notifications over SSE). See `docs/mobile.md`.
- [x] **Phase 12: Home Assistant Smart Home Bridge**:
  - `assistant/home.py` over the HA REST API: device listing, state reads, and verified control actions (on/off/toggle/brightness/temperature).
  - Zero-trust gating: `home.read` (safe) and `home.control` (sensitive, approval-held, REACHES_OUTWARD); token in the secret store as `homeassistant`.
  - REST: `GET /api/home/devices`, `POST /api/home/control`.
- [x] **Phase 13: Reliability Core — Sweep, Backup, Journal**:
  - Background health sweep thread (`assistant/health_sweep.py`, `health_sweep_seconds` setting).
  - Encrypted secrets backup tool (`python -m assistant.secrets_backup export|verify|restore`). See `docs/secrets-backup.md`.
  - GUI Activity page "Journal" filter over the redacted task ledger.
- [x] **Phase 14: Everyday Refinements**:
  - One timeline and one task list: the Web page and Activity page both read the control plane's real tasks, ordered by recorded time, with "Show more" paging and a real Undo for reversible actions.
  - Preview then run: a plan preview has a "Run this plan" button, and the task list no longer drifts from the task that is actually running.
  - Doctor chip in Settings and `vave doctor --json` for machine-readable results; a Health score built from check failures and recent task outcomes.
  - Settings additions: type a memory directly, refresh knowledge folders on demand with the last-run time, back up the credential vault with a passphrase, and a measured model-speed table.
  - Devices show platform and last-seen time, plus a Check button that verifies the pairing locally (token present and not expired - it is not a network ping).
  - My Files searches real file names in the folders you opted into (`file_shares` and `knowledge_folders`), in a worker thread; it no longer offers Phone/Server sources it cannot read.
  - The approval inbox survives a restart: pending and decided approvals are read back from the control plane, with this session's requests kept on top.
  - Journal history, the daily brief and "why did that fail" also read rotated ledger files, not only the live one.
  - Four more walkthroughs: preview a web task, connect a phone, back up credentials, run a checkup.
  - PWA shows a queued-goal badge and the last successful sync time; offline goals are still queued and sent in order.
- [x] **Phase 22: Follow-up Hardening**:
  - **Free cloud brain, spread across providers.** Eleven free OpenAI-compatible tiers ship as presets, each with its own key (`cloud_api_keys`) and its own daily count, and a request that finds a provider spent, paused after a 429 or broken moves to the next. Only a fully spent chain hands the turn back to Ollama. Keys are stored per provider in `config.local.json`; the settings card shows the live failover order, gives every provider its own Save/Test/Get key/Remove row with its last check and today's count, and the same steps exist in a terminal (`--set-key <provider>`, `--test <provider>`, `--set-key <provider> --remove`). One click of **Test all** walks every saved key in order. A key its provider rejects is remembered and skipped until it is replaced, so a rotated key stops costing a failed round trip on every turn. The first-run wizard now offers one optional key on its third step, with the same Test button, so a small local model is not the end of the first ten minutes. Signup steps for every provider are in [docs/cloud-keys.md](docs/cloud-keys.md).
  - **Cloud vision for screen work (experimental).** Gemini, Groq and GitHub Models read a screen crop when one of them is keyed and `cloud_vision_enabled` is on; anything else falls through to the local moondream model. A hosted look costs one request from that provider's budget. It is written and unit-tested but has never been called against a live provider in this build, so the first real look is a test: `python -m assistant.cloud_brain --test-vision` sends a generated picture and prints the answer or the honest failure, `--test-vision <provider>` checks one provider's vision model, and the **Vision** button on a vision-capable row does the same from Settings.
  - **`vave doctor --repair`.** Fixes what can be fixed mechanically: creates the data, config and screenshot folders, prunes expired approvals, moves a corrupt `cloud_usage.json` aside and clears stray `.tmp` files. It never edits settings or touches notes, and it prints what it did.
  - **Approvals that can be scoped.** `python main.py --approve <id> --always` allows that tool for an hour instead of one exact action (still one tool, still audited, still expiring). The mobile app and PWA answer the same queue from their approvals screens (`--approve <id>` re-runs the stored request).
  - **Shell blocklist, anchored.** `run_terminal_command` cuts a command into the segments a shell runs (`&&`, `||`, `;`, newline), strips wrappers such as `sudo` and `cmd /c`, then matches each segment from the start. `ls && rm -rf /` is refused; `echo halt` and `grep "rm -rf /" notes.txt` are not, because a word is not a command. Recursive deletes are judged by their target: root, home, wildcard and absolute drive paths are refused, `rm -rf ./build` is allowed. A guard against accidents, not a sandbox.
  - **Speed without guessing.** `assistant/fast_path.py` answers `open notepad`, a screenshot and the battery without a model call, through the guard like any other call. The app rule is an allowlist: only names the launcher already resolves, plus websites in `websites`, are answered here, so "open my project folder" still goes to the brain rather than becoming `open_app("my project folder")`. `assistant/cloud_plan.py` remains as a manual tool (`python -m assistant.cloud_plan "goal"`); it is deliberately not wired into `ask_ai`, because a second execution path that skips the conversation history, taint clearing and task journal was more complexity than the request it saved.
  - **Memory hygiene.** A repeated fact is stored once and the newest `memory_max_facts` (2,000) are kept; `python -m assistant.memory --prune` runs it on demand. New facts carry a timestamp.
  - **Telemetry, more playbooks, packaging.** The cloud card shows measured local calls, provider readiness and waiting approvals in one line. Four new walkthroughs (Notepad find/replace, VS Code folders, Chrome downloads, snapping windows). `build/installer.iss` builds a real Windows installer over the PyInstaller output. The probe now measures eleven tool choices, and the doctor reports whether speech recognition is staying offline.
  - **Speech input says where the audio goes.** `stt_engine = auto` uses faster-whisper when it is installed and Google's online recogniser when it is not. That fallback is no longer silent: the listening status reads `Recognizing (Google, online)`, the doctor names the active engine, Settings shows it, and the log warns once that audio leaves the machine. `pip install faster-whisper` (optional - deliberately not in `requirements.txt`, since it downloads a model) keeps recognition local; `stt_engine = whisper` refuses to fall back instead of quietly using Google.
- [x] **Phase 20: Headless Approvals**:
  - A run with no microphone - `python main.py --text "..."`, a cron job - used to deny every destructive step outright and stop. `assistant/approvals.py` now stores the question, prints its id and exits with nothing run. Answer it from a terminal: `python main.py --approvals`, then `python main.py --approve <id>` (which re-runs the stored request) or `--deny <id>`.
  - An approval is one exact action, not a blank cheque: the grant is a hash of the confirmation message (tool, tier and redacted arguments), it is consumed by the first matching call and expires in ten minutes. If the re-run picks different arguments, the grant does not match and a fresh question is recorded. Hard-deny invariants still win over any approval.
  - A retrying agent records one question, not seven: an identical pending action refreshes the existing entry and returns its id. Unanswered questions expire after a day; at most 20 are kept, in `data/pending_approvals.json` (same trust boundary as `config.json`, redacted arguments only).
  - The same queue is in the desktop app now: **Settings → Security → Waiting for your answer** lists every stored question with **Approve & run** (approves once and re-runs the stored request), **Allow 1 hour** (that tool only) and **Deny**, and the **Actions Waiting** count adds the headless queue to the in-session one. A plugin that stalled overnight no longer needs a terminal to unstick. The same card answers a command typed into the dashboard: typed commands run as the `desktop` origin (a `safety.desktop` block in `config.json` mirrors `voice`), so a destructive step asks in the window instead of speaking a question into a microphone nobody is at. A config.json written before this change has no `desktop` block; an origin with no block falls back to the `voice` policy, so it keeps the old safe answer.
  - `vave doctor` lists any waiting approvals, so a cron job that stopped for approval does not go unnoticed.
- [x] **Phase 19: A Free Cloud Brain**:
  - `assistant/cloud_brain.py` puts the free hosted tiers that need no card behind one OpenAI-compatible path: Groq (`gpt-oss-120b`, 1,000 requests/day), Google AI Studio (Gemini Flash), Cerebras, Mistral, OpenRouter's `:free` variants, SambaNova, NVIDIA NIM, GitHub Models, Together's `-Free` models and Hugging Face's router. Featherless became one more provider on that path, so there is one hosted-brain code path and one settings card; an old `featherless_enabled`/`featherless_api_key` config still works until the new switch is used. Off by default; used only when the switch is on and a key is stored, so the local engine stays the default.
  - Every provider keeps its own key (`cloud_api_keys`, in `config.local.json`) and its own daily count, and a request walks a chain: the picked provider first, then every other provider with a key. A provider that is spent, paused after a 429, or simply broken is skipped and the next one answers, so one free tier running dry no longer ends the day. Only when the whole chain is spent does the local model take over.
  - A local daily budget (`cloud_daily_limit`, per-provider by default, tracked in `data/cloud_usage.json`) stops a busy day from burning a provider's own cap, and a 429 pauses only that provider instead of the whole cloud brain. Every miss falls back to Ollama, so a spent free tier or a dropped connection never leaves a request unanswered.
  - A cloud model is a routing target by name: `"model_route_complex": "cloud:groq"` sends only project-scale work to the cloud and leaves clicking and typing on the 3B model. A cloud model is never gated on installed Ollama tags or free RAM.
  - Settings > Free cloud brain: provider picker, switch, the live failover order with each provider's count and reset note, and one row per provider with a masked key field, Save, Test, Vision where the provider has a vision model, Get key and a two-step Remove, plus Test all. Rows show today's count, a 429 pause, a rejected key and when it was last checked; the card shows keyed providers first and expands with Show all. `python -m assistant.cloud_brain` prints the provider table, the chain and the status, `--set-key <provider>` stores one key (a hidden prompt when the key is not an argument, `--verify` checks it immediately), `--test <provider>` sends one real request to that provider alone, `--test` walks one live text round trip across the chain, `--test-vision` does one live picture round trip, and the doctor reports it without spending a request. A key check is not counted against the daily budget, so it keeps working on a day the budget has already stopped. Getting a key for each provider: [docs/cloud-keys.md](docs/cloud-keys.md). A named model (`cloud_model` or `cloud:<model>`) pins the call to the picked provider, because model ids differ between providers.
  - The catch is on the card, not in fine print: free plans are rate limited and may use prompts to improve the provider's models, so this is opt-in.
- [x] **Phase 18: Complexity Routing**:
  - Every request is classified before a model is chosen: `simple` (one or two mechanical steps), `standard` (reasoning, several steps, prose) or `complex` (code, schemas, architecture, test suites). The evidence is logged and shown in the doctor. `assistant/model_router.py` holds the classifier; `select_model` maps each level to a real installed model and falls back towards the small one when a larger model is absent or will not fit.
  - A task that visibly stalls (a tool failing repeatedly, the same dead click) is moved one tier up mid-task instead of being asked to try harder on a model that cannot see the problem.
  - Mapping is configurable: `model_routing_enabled`, `model_route_simple`, `model_route_standard`, `model_route_complex` (blank means `llm_model_fast`/`smart`/`deep`).
  - Routing is gated on measured speed, not size: a tier whose recorded calls average over `model_slow_seconds` (60 by default, 0 disables) is routed around and the skip is logged. Measured here, `qwen3:4b` averaged 107s a call while `qwen2.5:3b` averaged 9s, so every "standard" request sat for minutes before.
  - A file the user names by path is a file job: `write_file`/`read_file` are offered first (not window clicks or typing), a folder the model drops from a path is put back, and arguments a tool does not declare are refused with its real argument list instead of silently swallowed.
  - `main.py --text` states plainly that a destructive step needs approval it cannot ask for, rather than prompting a microphone that is not being listened to.
  - Counting questions have a measuring tool: `analyse_file` reports size, lines, headings and the longest/shortest Markdown sections, plus real row/column stats for `.csv`/`.tsv` and key/list stats for `.json`. Binary files (a workbook, an image) are refused instead of decoded into zip noise.
 Asked which section was longest, the 3B model read the whole file and guessed wrong; a counting question now offers only `analyse_file`, and the right answer comes back in ~19s.
  - Writes are verified on disk: `write_file`/`create_spreadsheet` re-read the file and report a size/content mismatch as a failure instead of "successfully saved".
  - Model quality is measurable: `python -m assistant.model_probe` runs seven unambiguous tool-choice cases per model and stores the pass rate. Routing skips a model scoring below `model_min_quality` (0.6 default, 0 disables), and the doctor shows measured scores and names any tier being skipped (for example `standard=qwen3:4b skipped (slow)`).
  - One request logs one routing line; the repeat inside a turn is no longer duplicated.
  - `openclaw_notify_background` shows a desktop notification when a delegated background job ends, instead of leaving the result only in the journal.
  - Start-menu listing is warmed in the background at startup, so the first app-aware request does not pay ~1.7s for it.
- [x] **Phase 17: Installed Apps First, OpenClaw Worker**:
  - An installed desktop app is the only route offered for that service: Netflix, Spotify and friends open in their own app and the browser tools are not given to the model at all. The hint, the tool list and the empty-elements fallback all say the same thing, so a chained request no longer leaves the app for a website halfway through.
  - “Open Netflix and open my profile” uses your saved name to choose the matching profile from Netflix's profile picker.
  - Add “and play a new movie” to continue from that profile. ALINA follows visible catalog controls and reports playback once it can identify the movie in the player. It stops with the unverified step if the window loses focus or Netflix's controls are unreadable.
  - Installed-app detection is exact. It used to substring-match any word, so "play lofi hip hop" counted as a desktop app request ("hop" lived inside an unrelated shortcut name) and took the browser away from a web task.
  - When no app is installed the same request keeps its browser route, so "desktop app only" never leaves a service with nowhere to go.
  - `choose_from_list` clicks the closest row on a chooser screen (a profile, a menu), and every click now reports whether the focused window changed, so a dead click reads as dead instead of as progress.
  - OpenClaw is installed at `E:\programs\openclaw` and reachable as `ask_openclaw`: it runs one embedded agent turn (local Ollama, no API key) and hands the reply back. Guarded as `agent.delegate` (sensitive), with a doctor line. ALINA still works with OpenClaw absent, as CLAUDE.md requires. A long job can run with `background=true`: the turn returns at once and the outcome is written to the task journal.
  - `create_spreadsheet` writes a real `.xlsx` workbook when openpyxl is installed (now in `requirements.txt`), and still falls back to CSV without it.
  - A multi-word service name counts as one app ("prime video" used to be checked word by word and could never be detected as installed).
  - `find_and_click_text` looks twice in a Store app that was just focused, so a first-frame screenshot no longer reads as "text not found".
- [x] **Phase 16: Chained-Task Quality**:
  - Tool selection puts the domain's own tools first, so a website request always reaches `browse`/`browser_click` and a file request always reaches `find_shared_file`. A named site whose desktop app is installed stays in that app.
  - A step only counts as done when its action actually succeeded, and "done" is never claimed when nothing that ran worked.
  - A tool that keeps failing stops the task with an honest report instead of clicking around, and a silent tool result is spelled out as `FAILED:`.
  - OCR fallback clicks are scoped to the window in focus, so a same-named word in another window is never clicked.
  - `create_spreadsheet` writes a real CSV (Excel opens it) instead of typing a table key by key.
  - Three Excel walkthroughs: create a sheet with data, sort a column properly, save as PDF. A "walk me through …" request with no curated walkthrough is taught by the local model instead of dead-ending.
- [x] **Phase 15: Voice/Text Additions**:
  - "daily brief" / "what happened today" counts only today's journal records.
  - "why did that fail" reads the last non-completed record, including its tools and recorded reason.
  - "undo" reverses the most recent reversible action, and says so when nothing can be undone.
  - "are you online" refreshes the connectivity probe instead of reading a stale card.
  - "my routines" reads back opted-in scheduled routines. Add them under `scheduled_routines` in `config.json`; empty means none run.
  - Files page "Send a file to phone" creates a real expiring link at `/handoff/<token>` while the phone connection is on.

---

## 👥 Contributors & Acknowledgments

Engineered with passion for the Hackathon by **Sohail & Team**. Special thanks to the open-source communities behind **Ollama**, **CustomTkinter**, and **UIAutomation**.

<div align="center">
  <sub>Built for the future of human-agent collaboration.</sub>
</div>
