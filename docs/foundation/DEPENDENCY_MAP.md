# Dependency Map (Phase 2A)

Sources reconciled: `requirements.txt`, `requirements.lock` (44 packages,
Phase 0 gate), `pyproject.toml` [project] dependencies (:15+),
`build/installer.iss`, `.gitignore`, and a mechanical import/env scan.
Phase 0 established: venv built from the lock is required (global Python
3.13.7 without `cryptography` fails 11/11 smoke); lock↔pyproject↔version
(1.8.0) gates are green at `670f432`.

## 1. Dependency files — who wins

| File | Role | Known divergence |
|---|---|---|
| `requirements.lock` | **source of truth for installs** (44 pkgs) | — |
| `requirements.txt` | human-facing, annotated | matches lock intent; `cairosvg` marked `# optional:` (native Cairo; UI falls back to text labels) — exempt from lock comparison by design |
| `pyproject.toml` | packaging metadata | mirrors requirements.txt lists; gated by `check_version` (string consistency) |
| `build/installer.iss` | ships PyInstaller `dist\VAVE\*` | excludes `config.json, config.local.json, data\*, logs\*, assets\screenshots\*` (:51); adds `data\walkthroughs.json`, `assets\icon.ico`. Not rebuilt in Phase 0/1 (repo rule) |

## 2. Runtime dependency groups (from requirements.txt, verified present in lock unless noted)

| Group | Packages | Used by | Optional? |
|---|---|---|---|
| Control plane | fastapi, uvicorn, websockets, python-multipart | `assistant/api/` | no |
| Speech in | SpeechRecognition, standard-aifc, PyAudio==0.2.14 (needs PortAudio) | `speech.py`, `controller.py` | degrades to Google recogniser / errors surfaced by doctor |
| Speech out | pyttsx3==2.90, edge-tts, pygame, piper-tts | `speech.py` engines | engine chain falls back |
| Offline STT | faster-whisper==1.2.1, av==15.1.0 (pinned: av16 breaks kwarg) | whisper engine | base build omits by size (registry M-06, doctor says so) |
| Wake word | openwakeword, numpy | `wakeword.py` | quiet-disable on failure (B-10) |
| Vision/clicks | pyautogui, pyscreeze, pillow, pytesseract (+Tesseract binary), rapidocr-onnxruntime | `system_tasks`, `overwatch`, find-text tools | rapidocr removes binary need |
| Browser | playwright>=1.42.0 (greenlet note for py3.13) | `browser/` | no |
| Google | google-api-python-client, google-auth-httplib2, google-auth-oauthlib, python-dateutil | `workspace/`, `calendar_sync.py` | demo gateway without creds |
| Memory/docs | chromadb, PyPDF2==3.0.1, openpyxl (optional csv fallback) | `memory.py`, `file_summary` | openpyxl optional |
| Desktop | customtkinter, pystray (optional tray), cairosvg (optional, lock-exempt) | `gui/` | graceful fallbacks coded |
| System probes | psutil==5.9.8 | doctor/health/idle | no |
| Clipboard/hotkey | pyperclip==1.11.0, keyboard (Linux root caveat documented) | clipboard, `hotkeys.py` | degrades |
| Search/knowledge | wikipedia, googlesearch-python, duckduckgo-search | web tools | no |
| Windows-only | pycaw, comtypes, uiautomation==2.0.29 (`sys_platform=="win32"`, lazy imports per repo rule) | `tasks_windows.py`, overwatch UIA | absent on Linux/macOS by design |
| Crypto | cryptography | vault (`control/secrets.py`) | **required** — missing = smoke 0/11 |
| Push | pywebpush, py_vapid | `web_push.py` | sends held back without them |
| HTTP | requests | requests/urllib (the telegram urllib path was removed with the bridge in 2C.1) | — |

## 3. External binaries / CLIs (not pip)

Ollama (local LLM server, `ollama_url`), Piper (TTS), Tesseract binary
(optional), `agy` Antigravity CLI (PM default engine — silent-unavailable
risk D-08), `opencode` CLI, `openclaw` CLI, Inno Setup (packaging only),
Playwright browsers (`PLAYWRIGHT_BROWSERS_PATH`). Doctor checks cover
Ollama/models/secret key (`doctor_system.py` 14 `check_*`, `doctor_brain.py` 10).

## 4. Environment variables (mechanical scan)

`VAVE_DATA_DIR`, `VAVE_STATE_ROOT`, `VAVE_DOWNLOADS_DIR`,
`VAVE_ALLOW_MULTI`, `VAVE_DISABLE_SELF_MODIFICATION` (Phase 0 freeze),
`VAVE_TEST_QUIET` (test toast suppression), `OLLAMA_MODELS`,
`PLAYWRIGHT_BROWSERS_PATH`, plus platform `LOCALAPPDATA`, `XDG_DATA_HOME`.
No other `VAVE_*` switches exist — freeze/test behaviour is env-only, not
config-file, by design (config.json is user-editable state).

## 5. Import-graph facts that shape Phase 2C–2G

- **Lazy heavy imports are load-bearing**: orchestrators enter the
  registry via `__import__` (`tool_registry.py:204-209`) so importing the
  registry never pulls swarm/PM/coding_workflow. Any contract refactor
  must preserve this (startup budget: controller ~187 ms warm).
- **Circular-import pressure** is managed by function-local imports
  throughout (`guard`↔`confirm`↔`approvals`, plane↔guard grant check
  "consulted, never depended upon", `guard.py:297`). Target contracts
  must not add top-level cycles.
- **Platform imports lazy** (repo rule): `uiautomation`/`pycaw` only on
  win32 paths; Linux CI (xplat job) is the gate.
- **Singletons**: global EventBus, executor/plane getters, supervisor,
  confirm broker, traceable via `bootstrap_safety` configure calls —
  entry points that skip bootstrap get *unconfigured* safety (deny-safe
  for confirm broker: "No EventBus. Denying." `confirm.py:129`).
