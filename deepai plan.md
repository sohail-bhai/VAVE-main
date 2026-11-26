# DEEPAI PLAN.md — TEJAS context for a new working session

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

## 2. CURRENT STATE (as of 2026-11-24, session 2)

- Branch `sohail`, clean working tree. This session added, on top of the
  five commits and two tags from session 1:
  - `3d79b20` — **R2 3.1 identical-args circuit breaker** in `_agent_loop`
    (2nd identical call served from cache + nudge, 3rd refused with an
    honest text answer; look-after-action exempt). Screenshot loop 12x→1x,
    get_weather 15x→2x on the live eval.
  - `c9a42c1` — **R2 3.2 note/remember unification**: `notes.add_note(text)`
    writes without a second listen; "note that …" steers to `add_note` AND
    drops `remember_fact` from the offer (hint alone was ignored by 3B);
    "remember that …" keeps it via a new alias. Both paths land in the
    same notes file now.
  - `df941e2` — **R2 3.3 eval grown to 33 cases with per-class scoring**,
    and the harness now measures the production path: tools offered
    through `select_tools` (budget and all), request-level destructive
    guard first. Exposed and closed real gaps: lock/shutdown/restart/
    weather/search-youtube/remember aliases, two guard holes ("format the
    C drive" article, bare `rm -rf /`), a shared-files hint for "send me
    <file>".
  - `a48f0d5` — **R1.1 bundle diet**: 715 → 572 MB, installer 203 → 170 MB
    (pocketsphinx-data + 597/598 Google discovery docs pruned in
    `build.bat`; doctor still 25 ok). ≤350 MB would mean cutting a
    feature — roadmap updated with the honest numbers.
  - `1ee4231` — **R1.3 `docs/release.md`** runbook.
- Tag: `v1.4.2` (R2 complete). No `v1.4.1` was cut — R1.1 and R1.3 landed
  after, folded into the same tree; next tag is `v1.5.0`.
- **Test suite: 1,500 tests, ALL GREEN** (~210 s per full run). Command:
  ```
  cd "D:\F drive Backup\sohail\jarvis\JarvisAssistant_V1_2_Config"
  .\venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py" -q
  ```
- Live eval baseline: **32/33 (97%) on qwen2.5:3b**, every class at 100%
  except phone 2/3 (one flaky run where the 3B model asked for a path it
  had the tool to find). Results in `data/usefulness_eval.json`, with
  per-class rates under `by_class`. Run-to-run variance ±1 case on
  chains/phone; it scores reruns honestly.
- Bundled exe verified after the diet: `--doctor --json` exit 0, 25 ok,
  the same three expected warnings.
- Session 3 (same day) — **R3/roadmap-R2 first run & trust, tagged
  `v1.5.0`** (`9f66a56`): wizard microphone step (5-step flow, honest
  silence/error reporting), one-click model pull when Ollama runs but the
  model is missing (`check_brain` now reports `reachable`), every red
  journal card names what broke (reason / tool it stopped at / no tool
  ran), details drawer has a Why row + inline Export diagnostics,
  `gui/a11y.py` names icon-only controls (hover/tooltip, Tab focus,
  Enter/Space), and a wired "High contrast text" setting
  (`high_contrast` in DEFAULT_CONFIG + config.json).
- Suite after session 3: **1,512 tests, ALL GREEN**.
- **Suite hygiene:** `tests/support.py` sweeps abandoned `tejas-*` temp
  dirs on import (the old suite leaked 2,590 dirs / 1.2 GB into %TEMP%).

---

## 3. WHAT WAS JUST BUILT (so you don't rebuild it)

| Feature (this session) | Files | Notes |
|---|---|---|
| Identical-args circuit breaker | `assistant/ai_brain.py` (`dup_counts`/`dup_prev` in `_agent_loop`), `assistant/usefulness_eval.py` loop check | 2nd identical call served from cache, 3rd refused; old `action_counts` branch deleted, failure-stall + whole-turn guards untouched |
| Note/remember unification | `assistant/notes.py` (`add_note(text)`), `assistant/ai_brain.py` (`_note_hint`, note-that filter in `select_tools`, remember/search/lock/shutdown/weather aliases) | "note that" -> notes file, "remember that" -> memory; both paths agree |
| Production-faithful eval | `assistant/usefulness_eval.py` (33 cases, `class` per case, `by_class` summary, destructive guard first) | 32/33 live on qwen2.5:3b; harness no longer scores a fantasy full-catalogue path |
| Guard holes closed | `assistant/guard.py` (`_DESTRUCTIVE_REQUEST_PATTERNS`) | "format the C drive" (article) and bare "rm -rf /" now blocked pre-model; pinned in `tests/test_destructive_requests.py` |
| Bundle diet | `build.bat` prune step | 715 -> 572 MB; doctor still 25 ok on the dieted exe |
| Release runbook | `docs/release.md` | suite -> bundle -> doctor -> ISCC -> tag |
| Crash that explains itself | `assistant/crash_report.py`, hooks in `main.py`, `tejas_gui.py`, dialog `_open_crash_dialog` in `gui/app.py` | sys/threading/tk hooks; GUI shows calm copy-details dialog; CLI keeps default exit behaviour |
| Diagnostics export | `assistant/diagnostics.py`, `--diagnostics` in `main.py`, button next to "Run checks" in Settings | Redacted zip: versions, doctor JSON, redacted config, 200 log lines, 10 journal entries. Secret keys dropped, secret-ish names redacted |
| First-run wizard | `gui/wizard.py` + startup hook in `gui/app.py` | Shows when `setup_complete` is false (default False). Steps: Ollama check → local speech install (faster-whisper via pip) → live model test. Dismiss counts as done |
| Usefulness eval | `assistant/usefulness_eval.py`, `--eval` in `main.py`, `doctor.check_usefulness` | 20 scored cases; tool calls **captured, never executed** (patches `assistant.guard.call` with `capture_call`); results to `data/usefulness_eval.json` |
| Latency telemetry | `assistant/latency.py`, hooks in `controller.py` (`process_command`, `_on_speech_started/_finished`), `doctor.check_latency` | act/speak percentiles per class in `data/latency.json`; flags p95 > 12s |
| Palette memory | `gui/palette_memory.py` + upgrades in `gui/widgets/command_palette.py` | Recents persisted in `data/palette_recents.json`; frequency decays with age |
| Help sheet | `gui/widgets/help_sheet.py`, F1 binding in `gui/app.py` | Generated from `ai_brain.LLM_TOOLS` — registries can't drift |
| Version at runtime | `assistant/crash_report.app_version()`, shown in doctor (last check) + Settings header | Reads importlib.metadata, falls back to pyproject.toml |
| Working installer | `build.bat` (fixed), `build/installer.iss` (v1.4), `dist/TEJAS/TEJAS.exe` (631 MB), `build/output/TEJAS-Setup.exe` (203 MB) | Verified: exe runs `--doctor --json` (exit 0) and one live Ollama command; silent install + uninstall tested |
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
   `ISCC.exe build/installer.iss` → `build/output/TEJAS-Setup.exe`.
4. **`build/` and `dist/` are gitignored** — except `build/installer.iss`
   which is force-tracked (it's source). `logs/`, `data/control.db`,
   `data/secret.key` also ignored. CRLF warnings on commit are normal noise.
5. **`tejas_gui.py` forwards CLI flags** to `main.main()`; only bare/no-arg
   launches open the GUI. Don't regress this — it's why `TEJAS.exe --doctor`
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
- `tejas_gui.py` — GUI entry (forwards flags)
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

**R1 — Ship it (v1.4.1) — MOSTLY DONE**
- 1.1 Bundle diet: DONE (715 → 572 MB; see §2). Remaining bulk is
  features, not waste.
- 1.3 `docs/release.md` runbook: DONE.
- 1.2 clean-VM smoke and 1.4 read-only update check still open; 1.2 needs
  the user's involvement, 1.4 can wait for CI.

**R2 — Quality loop fixes (v1.4.2) — DONE**
- 3.1 circuit breaker: DONE (`3d79b20`). 3.2 note/remember: DONE
  (`c9a42c1`). 3.3 eval growth + per-class scoring: DONE (`df941e2`).

**R3 — First run & trust (v1.5.0) — DONE (2026-11-24, `9f66a56`)**
- Wizard mic step, model-pull button, why-did-that-fail on red cards,
  diagnostics inline, accessibility pass: all five landed.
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
  (`TEJAS_DATA_DIR` redirect via `tests/support.py`).
- The product's voice is honest: never claim work that didn't happen,
  always say where audio/keys/data go. That principle is enforced by tests
  (`test_dashboard_truth.py`) — preserve it.
- Docstrings here explain *why*, not what. Match that tone.
- Update AGENTS.md when you add a module — it is the codebase's own map.

---

## 8. STATE OF THE PLAN (as of 2026-11-24, session 4)

Everything codeable in the plan is implemented; 1,521 tests green,
1,517->1,521 through session 4. Tags: v1.4.2, v1.5.0, v1.7.0 (R4).

- R1: 1.1 bundle diet DONE (715->572 MB), 1.3 release runbook DONE
  (docs/release.md), 1.4 update check DONE (assistant/update_check.py;
  read-only, off unless update_check_url is set). 1.2 clean-VM smoke
  NEEDS THE USER at a machine.
- R2/roadmap-R3 quality loop: 3.1 circuit breaker, 3.2 note/remember
  unification, 3.3 33-case per-class eval - DONE (v1.4.2).
- Roadmap-R2 first run & trust: wizard mic step, model pull, failure
  explanations, diagnostics inline, accessibility - DONE (v1.5.0).
- Roadmap-R3 remainder: 3.4 eval gate DONE (doctor warns below 80%,
  docs/release.md requires it), 3.5 A/B tooling DONE
  (python -m assistant.usefulness_eval --compare m1 m2; doctor shows
  tier->model + pass rates). The A/B itself needs a WEEK of live use
  before flipping model_route_complex.
- R4: registry/agent-loop/prompts splits + tasks_common/tasks_windows +
  dead-code retirement - DONE (v1.7.0). ai_brain: 4,133 -> 592 lines;
  system_tasks: 3,377 -> 1,048 + 2,440 in two task modules. Every split
  commit ran the full suite green.

## 9. WHAT REMAINS (none of it codeable today)

1. A/B week: run --eval daily on qwen2.5:3b vs qwen3:4b (or a Groq key
   for the complex tier), then set model_route_complex to the winner.
2. R1.2: clean-VM install/uninstall smoke with the user present.
3. R5 (v2.0) is measurement-gated, not codeable in a session: voice
   p95 < 8 s on the 20 common commands, web agent 9/10 on 5 real sites,
   phone handoff. The eval and latency telemetry are the instruments.
4. Watch-list: eval phone case flake ("send me the report file");
   remember_fact outside the 16-tool budget for unusual phrasings.

## 10. NEXT BACKLOG - "refine to the finest, then make it daily-usable" (added 2026-11-24)

Reminder automation: DeepAI scheduler task "TEJAS daily A/B eval + pending
reminders" (scheduled-task:a34e128f) runs daily at 20:30 - A/B eval on
both models, weak spots, and repeats the pending reminders until done.

### Phase A - polish the core until it never embarrasses itself
(DONE overnight session 5, 2026-11-25: every item below is landed,
committed, and covered by tests; the tree was silent the whole time -
no TTS runs, no volume changes, per the user's instruction.

- A1 Latency instrument, end to end: measure listen->STT->route->reply->TTS
  per stage; p95 shown in the doctor next to the latency check; then fix
  the biggest stall. Target: voice p95 < 8 s on the 20 common commands.
  Also cold-start time of the packaged exe (target < 10 s to tray).
- A2 Real offline speech: faster-whisper is still not installed on this
  machine (doctor warns). Wizard already has the button; verify the
  install flow end to end and make the doctor's warning actionable.
- A3 Barge-in that always works: global interrupt hotkey exists but is
  undiscoverable. Add a "how to interrupt" line to the wizard and the
  settings card; measure stop-latency of speech.
- A4 Transient-failure resilience: one retry with backoff in the model
  call path for connection resets; honest network-down fast path that
  answers only from the fast path + memory while offline.
- A5 Confirmation consistency audit: one confirmation pattern everywhere
  (spoken = GUI = API). Currently three-ish styles.
- A6 Memory quality: relevance ranking before injection; "what do you
  remember about X" readback command; prune quality check.

### Phase B - features that make it a product people open every day

- B1 Global push-to-talk hotkey (e.g. Ctrl+Alt+Space) usable from any
  app; tray icon already exists - wire the hotkey to the existing loop.
- B2 Clipboard voice: "read this aloud", "add this to my notes" acting
  on the current clipboard.
- B3 Routines editor in the GUI: create/edit/disable scheduled routines
  from the settings page instead of JSON.
- B4 Conversation transcript view: last N exchanges with tool calls,
  in the activity page.
- B5 Model manager: pull/delete models, show probe quality and eval
  rate per model, switch routing from the GUI.
- B6 Multi-command batching polish: "open notepad and take a
  screenshot" in one utterance, split with the existing step splitter.

### Gate for everything
Each item lands with: full suite green, eval not regressed, doctor
still clean. No feature merges while the eval is under 80%.

## 11. SESSION 5 (overnight 2026-11-24/25) - WHAT LANDED

All of Phase A and all of Phase B are done, in order, each with the
full suite green:

- c0af151 A1 per-stage latency (stt/brain/cold start; stt never flagged)
- 4a48d73 A2 faster-whisper installed + av pin; verified round trip;
  doctor 29/29 zero warnings
- 5960869 A4 transient retry on the model call (URLError only)
- f503e46 B1 global push-to-talk Ctrl+Alt+Space
- f4a4625 B2 clipboard voice: read aloud + add-to-notes
- 9399e5b A3 the two keys stated in wizard + Settings
- 0d8f054 pyflakes sweep: four silent crashes fixed (controller speak
  hooks, email fallback logger, drawer export threading, agent-loop
  ghost name)
- ec2ffeb bandit triage: update-feed scheme check, SHA1 non-security,
  docs/security-lint.md
- f590a95 B6 batch fast path: two exact actions, no model call
- 150c1b9 B4 journal records the spoken reply (transcript)
- a1c6f5a A6 memory distance filter + recall_memories tool
- b329560 A5 one affirmative word list for all confirmers
- 6668c79 B3 routines editor in Settings
- be83cb0 B5 Models card with pull/delete

Eval after tonight's changes: 16/16 quick, 33/33 full earlier in the
night (100%, every class). Suite 1,591 green.

## 12. WHAT IS ACTUALLY LEFT (nothing codeable tonight)

1. The A/B week keeps running itself (scheduled daily at 20:30).
2. Clean-VM install/uninstall smoke - needs the user at a machine.
3. R5 live measurements (voice p95 on real usage, web agent on real
   sites, phone handoff) - need real usage weeks.
4. Candidate follow-ups found tonight: routines editor does not yet
   edit the command text of an existing routine (toggle/delete only);
   the latency JSON grows unbounded at 400 samples per key (pruned per
   key, fine); bandit LOW findings (try/except-pass) are not triaged.

## 13. SESSION 6 (2026-11-25, continued) - bug-hunt round + follow-ups

Commits: 06d09ba (A/B tie), ec8782f (routines stale state + PTT spam
guard), 5ee0ad1 (bare excepts), 776275c (aware UTC), 74c701b
(cross-process config lock), 4a8acd1 (guard: 4 missed disasters +
clean-up-desktop false positive), 27214b6/11ec452 (shell_guard
PowerShell -Recurse, incl. the -rf regression the suite caught),
8091d5c ([demo] marks + the test harness closes apps it opened),
3528105 (routines edit-in-place), 0d82094 (LOW lint policy).

Suite 1,610 green. Doctor 29/29. Eval 33/33.

Later in session 6 (overnight loop, docs/execution-plan.md section 7):
2aa1ebc (broken-engine resilience, audit sweep), 9a1cebc (calculator
leak fix), 855963d/166b460/cf5a6b7 (execution plan, loop task id,
five-segment mode), 1cbd233 (E1 40-case eval), 9e4a523 (E4 memory
phrasing), 7a7fe24 (wake-word test isolation), b1c7f8c (E3 latency
bench), 1c0a6f3 (E2 file handoff routing), 2ab2c9e (H1 config
migration). Live eval: 37/40 (run 1), 39/40 (run 2, before the E2 hint
fix; its one failure, the Gmail login case, is kept as a finding).

What remains unchanged: the A/B week (automated), the clean-VM smoke
(user), R5 measurements (real-usage weeks).
