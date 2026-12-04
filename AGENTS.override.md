# VAVE: DeepAI agent rules

Loaded by DeepAI Code (pi) in this repo instead of AGENTS.md. Other apps keep using AGENTS.md. Read docs/ and README.md for detail; open only what the task needs.

## Project
VAVE Desktop Assistant, Version 1.8, Python. (The version the code reports lives in pyproject.toml; keep this line in step with it.) Voice loop, CustomTkinter dashboard, and the control plane (`assistant/control/`, `assistant/api/`). The mobile client in `mobile/` is a separate tree; don't restructure it.

## Map
- `main.py`: entry point. `vave_gui.py` and `gui/`: dashboard.
- `assistant/commands.py`: voice command routing. Add new voice commands here.
- `assistant/system_tasks.py`: OS side effects, with `tasks_common.py` and `tasks_windows.py` behind it.
- `assistant/ai_brain.py`, `agent_loop.py`, `tool_registry.py`: model calls and tools.
- `assistant/control/`: control plane (service, executor, policy, capabilities).
- `assistant/api/`: HTTP and WebSocket over the control plane.
- Safety layer, keep intact: `assistant/guard.py`, `confirm.py`, `audit.py`, `overwatch/`.
- `assistant/config.py`: defaults. `config.json`: runtime state, don't hand-edit.
- `data/`: user state. Never clear or overwrite `data/notes.txt` or other data files unless the task says so.

## Rules
- Never run `python main.py` for verification; it starts the voice loop. Allowed: `--smoke-test`, `--text "..." --no-speech`, tests, eval.
- Don't speak, change volume, take screenshots, lock, shut down, restart, or launch apps outside tests.
- Keep confirmation prompts for destructive or disruptive actions (shutdown, restart, clearing notes).
- No credentials in tool arguments, logs, or events. Store with `plane.secrets.put()` and pass `secret://<name>`.
- File access goes through `files.resolve()`. Never bypass it.
- A new control-plane tool needs a `TOOL_CAPABILITIES` entry in `capabilities.py`, or it is denied. Tests enforce this.
- Keep platform imports lazy. The app is Windows-first.
- GUI: CustomTkinter calls only on the main thread. Workers emit through `EventBus`. Icon-only buttons go through `a11y.name_button`. No web frameworks, Electron, or Node UI.
- GUI must not start microphone listening on its own.
- Keep changes small and in plain-Python style. Update README.md when commands, setup, or config keys change.
- Don't edit `venv/`, `dist/`, or `build/installer.iss` (no installer rebuild without asking).
- Never weaken a test or eval case to make it pass.
- Git: no push, `reset --hard`, or stash. Commit with explicit paths only. Don't commit or revert changes you didn't make; other agents may be working in this repo.

## Verify
- `python -m compileall -q main.py assistant gui vave_gui.py`
- `python main.py --smoke-test`
- Targeted tests while working. `python scripts/run_tests.py --fast` (about 1 min) or the full run (about 6 min) before any `assistant/` commit.
- Live eval (`python -m assistant.usefulness_eval`) calls a model. Run it only when asked.

## Replies
Terse. Drop filler and hedging. Fragments are fine. Show file paths. Code, commits, and PRs use normal prose. Write full sentences for security warnings and irreversible actions.
