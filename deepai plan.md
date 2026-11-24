# DEEPAI PLAN.md — VAVE context for a new working session

> **Read this first. This file is the single source of truth for where the
> project is, what was just done, and what to do next. Do not re-audit; work.**

---

## 1. WHERE THE CODE ACTUALLY IS (most important thing in this file)

**The real, complete, live repository is:**

```
D:\F drive Backup\sohail\jarvis\JarvisAssistant_V1_2_Config
```

Note the trap: the folder is *named* "F drive Backup" but sits **on the D:
drive**. It has everything: git history (tagged `v1.3.0`, `v1.4.0`), the
venv, `data/`, `logs/`, the built installer, and ~90k lines of Python.

**There is a second folder that is a STUB — do not work in it:**

```
F:\sohail\jarvis\JarvisAssistant_V1_2_Config     <-- only branding assets,
                                                    one stray file, empty
                                                    gui/, NO git repo
```

If your thread/workspace binds to the F: path, cd to the D: path for every
command. Nothing on F: is the project. (Long-term fix idea: move the repo
to F: and retire the "F drive Backup" naming — ask the user first; it is
their backup location.)

---

## 2. CURRENT STATE (as of 2026-11-24)

- Branch `sohail`, clean working tree, 5 commits made this session:
  - `c5323de` — Phase 14 + 22 work that sat uncommitted for 2 months (now safe)
  - `4600cdb` — Tier-1 features (see §3)
  - `3eb3b96` — model selection split out of ai_brain
  - `c5b71e6` — `build/installer.iss` now tracked (was gitignored)
  - `a4915e7` — `docs/roadmap-v2.md` (the full evidence-based plan)
- Tags: `v1.3.0` (committed old work), `v1.4.0` (this session's release).
- **Test suite: 1,489 tests, ALL GREEN** (~200s per full run). Command:
  ```
  cd "D:\F drive Backup\sohail\jarvis\JarvisAssistant_V1_2_Config"
  .\venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py" -q
  ```
- **Suite hygiene:** `tests/support.py` now sweeps abandoned `vave-*` temp
  dirs on import (the old suite leaked 2,590 dirs / 1.2 GB into %TEMP%).
- Live baseline: usefulness eval scored **19/20 decisions (95%), 20/20
  reply shapes** on `qwen2.5:3b`. Results: `data/usefulness_eval.json`.

---

## 3. WHAT WAS JUST BUILT (so you don't rebuild it)

| Feature | Files | Notes |
|---|---|---|
| Crash that explains itself | `assistant/crash_report.py`, hooks in `main.py`, `vave_gui.py`, dialog `_open_crash_dialog` in `gui/app.py` | sys/threading/tk hooks; GUI shows calm copy-details dialog; CLI keeps default exit behaviour |
| Diagnostics export | `assistant/diagnostics.py`, `--diagnostics` in `main.py`, button next to "Run checks" in Settings | Redacted zip: versions, doctor JSON, redacted config, 200 log lines, 10 journal entries. Secret keys dropped, secret-ish names redacted |
| First-run wizard | `gui/wizard.py` + startup hook in `gui/app.py` | Shows when `setup_complete` is false (default False). Steps: Ollama check → local speech install (faster-whisper via pip) → live model test. Dismiss counts as done |
| Usefulness eval | `assistant/usefulness_eval.py`, `--eval` in `main.py`, `doctor.check_usefulness` | 20 scored cases; tool calls **captured, never executed** (patches `assistant.guard.call` with `capture_call`); results to `data/usefulness_eval.json` |
| Latency telemetry | `assistant/latency.py`, hooks in `controller.py` (`process_command`, `_on_speech_started/_finished`), `doctor.check_latency` | act/speak percentiles per class in `data/latency.json`; flags p95 > 12s |
| Palette memory | `gui/palette_memory.py` + upgrades in `gui/widgets/command_palette.py` | Recents persisted in `data/palette_recents.json`; frequency decays with age |
| Help sheet | `gui/widgets/help_sheet.py`, F1 binding in `gui/app.py` | Generated from `ai_brain.LLM_TOOLS` — registries can't drift |
| Version at runtime | `assistant/crash_report.app_version()`, shown in doctor (last check) + Settings header | Reads importlib.metadata, falls back to pyproject.toml |
| Working installer | `build.bat` (fixed), `build/installer.iss` (v1.4), `dist/VAVE/VAVE.exe` (631 MB), `build/output/VAVE-Setup.exe` (203 MB) | Verified: exe runs `--doctor --json` (exit 0) and one live Ollama command; silent install + uninstall tested |
| Model-selection split | `assistant/model_selection.py` (379 lines) re-exported from `ai_brain` | ai_brain 4,328 → 3,999 lines. More splits queued (see roadmap R4) |

---

## 4. ENVIRONMENT FACTS & GOTCHAS (learned the hard way)

1. **Python/venv:** Python 3.13.7 in `venv\`. Use `.\venv\Scripts\python.exe`
   for everything. pytest is NOT installed — the suite is **unittest**.
2. **PyInstaller:** the `pyinstaller.exe` shim exits 1 silently. Always use
   `.\venv\Scripts\python.exe -m PyInstaller ...`. Build flags must include
   `--collect-all chromadb --collect-all openwakeword` or the bundle loses
   semantic memory and the wake-word models (this bit once).
3. **Inno Setup 6:** installed at
   `C:\Users\shaik sohail ahmed\AppData\Local\Programs\Inno Setup 6\ISCC.exe`
   (non-standard location; not Program Files). Compile:
   `ISCC.exe build/installer.iss` → `build/output/VAVE-Setup.exe`.
4. **`build/` and `dist/` are gitignored** — except `build/installer.iss`
   which is force-tracked (it's source). `logs/`, `data/control.db`,
   `data/secret.key` also ignored. CRLF warnings on commit are normal noise.
5. **`vave_gui.py` forwards CLI flags** to `main.main()`; only bare/no-arg
   launches open the GUI. Don't regress this — it's why `VAVE.exe --doctor`
   works.
6. **Tk is not thread-safe:** background work must report back through
   `gui/ui_queue.post_to(widget, cb)` — never `widget.after(0, ...)` from a
   worker thread.
7. **Tests that patch model internals:** model selection now lives in
   `assistant/model_selection.py`. Patches must target that module
   (`model_selection._too_slow`, `_tier_models`, `get_setting`,
   `installed_models`), NOT `ai_brain`, for select_model/escalation tests.
   Tests that mutate `ai_brain._unavailable_models` still work (shared dict).
8. **Event bus is queue-only** (no subscribe). Never consume the shared bus
   from two components; the wizard's live test calls the brain directly for
   this reason.
9. **Ollama** runs at `http://localhost:11434`; `qwen2.5:3b` pulled,
   `qwen3:4b` installed but "skipped (slow)" by routing. faster-whisper is
   **NOT installed** on this machine → speech honestly falls back to Google
   (doctor warns). Installing it is a wizard button now.
10. **demo_commands_enabled is false** — the dashboard shows only real
    activity. Keep it that way.
11. Don't launch the full GUI in tests or sessions unnecessarily — the
    window pops over the user's work. Tests use `reveal=False`.
12. DeepAI Code's preview browser failed to install on this machine (C:
    disk space low) — headless HTML preview/render may fail; C: has ~5 GB
    free. Mind disk space; the D: drive has ~52 GB.

---

## 5. KEY FILE MAP (the 1-minute tour)

- `main.py` — CLI entry: `--text --once --gui --server --doctor --smoke-test
  --approvals/--approve/--deny --diagnostics --eval --json --repair`
- `vave_gui.py` — GUI entry (forwards flags)
- `assistant/ai_brain.py` — agent loop `_agent_loop`, tool registry
  `AVAILABLE_FUNCTIONS`/`LLM_TOOLS`, prompts (still the god module: 3,999 lines)
- `assistant/model_selection.py` — routing/escalation (split out; read this
  instead of ai_brain for routing questions)
- `assistant/commands.py` — natural-language router (173 branches; fast paths)
- `assistant/guard.py` — zero-trust gate (tiers: safe/sensitive/destructive)
- `assistant/controller.py` — the loop: speech in → commands → events out
- `assistant/api/` + `mobile/pwa/` — control-plane API + phone PWA at `/m`
- `assistant/task_journal.py`, `assistant/audit.py` — append-only redacted ledger
- `gui/app.py` — dashboard; `gui/pages/` the pages; `gui/widgets/` modals
- `docs/roadmap-v2.md` — the full level-up plan (committed)
- `data/` — runtime state: `control.db`, `usefulness_eval.json`,
  `latency.json`, `palette_recents.json`, `model_stats.json`, `memory.json`

---

## 6. THE PLAN (what to work on, in order)

Full detail with acceptance criteria: `docs/roadmap-v2.md`. Short form:

**R1 — Ship it (v1.4.1, ~1 day)**
- 1.1 Bundle diet: dist/VAVE is 631 MB — add `--excludes` (torch/pandas/
  scipy if present), target ≤350 MB. Verify doctor still 25 ok.
- 1.3 `docs/release.md` runbook: build.bat → ISCC → silent-install test →
  doctor → tag. (1.2 clean-VM smoke needs the user's involvement.)
- 1.4 read-only update check vs a published `latest.json` (can wait for CI).

**R2 — Quality loop fixes (v1.4.2, ~1 day) — START HERE IF UNSURE**
- 3.1 **Identical-args circuit breaker in `_agent_loop`**: same tool + same
  normalised args twice → inject a nudge ("already ran; use the result");
  three times → refuse and answer in text. Evidence: `get_weather({'city':
  ''})` ran 15× in the eval; screenshot 12×.
- 3.2 Unify note/remember routing: voice routes "note that…" to `add_note`,
  the brain picked `remember_fact`. Make both paths agree.
- 3.3 Grow the eval to ~40 cases with per-class scoring (chains, web-agent
  with browser stubbed, phone handoff, refusals).

**R3 — First run & trust (v1.5.0)**
- Wizard microphone step (record → transcribe → tick), wire the model-pull
  button on step 1 (`wizard.pull_model` exists but has no button),
  "why did that fail" on every failed task card (explain.py exists),
  offer diagnostics export inline on repeated failures, accessibility pass.

**R4 — Architecture paydown (v1.7.0, mechanical only)**
- Split ai_brain further: tool registry → `assistant/tool_registry.py`
  (−1,800 lines), agent loop → `assistant/agent_loop.py`, prompts →
  `assistant/brain_prompts.py`. Then split `system_tasks.py` (3,377 lines)
  per domain. Delete stale `build/lib/` tree.
- **Rule: no behaviour changes in a split commit.** Move, re-export, run
  the full suite, commit.

**R5 — Depth over breadth (v2.0)**
- Only three jobs get investment: voice loop (p95 < 8s for the 20 common
  commands), web agent (5 real sites, 9/10 success), phone handoff.
  Frozen: Expo mobile tree, new integrations, new cloud providers.

---

## 7. WORKING CONVENTIONS (follow what's already there)

- Commit after every green-suite change. Message style: `feat(scope): ...`,
  `fix(scope): ...`, `refactor: ...`, `docs: ...` with a body explaining why.
- Every feature ships with tests in the same commit; the full suite must be
  green before commit. Pin new behaviour, don't just cover old behaviour.
- Tests fake the model at the boundary (`query_local_llm_chat` mocks) —
  never make network calls in tests; never let tests touch real user data
  (`VAVE_DATA_DIR` redirect via `tests/support.py`).
- The product's voice is honest: never claim work that didn't happen,
  always say where audio/keys/data go. That principle is enforced by tests
  (`test_dashboard_truth.py`) — preserve it.
- Docstrings here explain *why*, not what. Match that tone.
- Update AGENTS.md when you add a module — it is the codebase's own map.

---

## 8. IMMEDIATE NEXT ACTIONS FOR THE NEW THREAD

1. `cd "D:\F drive Backup\sohail\jarvis\JarvisAssistant_V1_2_Config"`
2. Run the suite once to confirm 1,489 green.
3. Implement **R2: identical-args circuit breaker** in `_agent_loop`
   (ai_brain.py ~line 2900-3700 region; look at `action_counts`,
   `redirected`, `stall_warned`). Add eval cases to prove it
   (`assistant/usefulness_eval.py`), run `--eval` live, expect the weather
   case to stop looping. Full suite green → commit.
4. Then **note/remember routing unification**, then R1.1 bundle diet.
5. Tag `v1.4.1` / `v1.4.2` as you land them.
