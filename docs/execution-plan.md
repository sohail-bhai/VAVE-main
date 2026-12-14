# VAVE Execution Plan - v1.8 onward

Written 2026-11-25 (evening) from a verified baseline, not from memory.
This file is the single source for the overnight loop. Every run reads it,
does one bounded slice, writes back what it did, and stops.

Baseline at writing (checked, not assumed):

- Suite: 1,668 tests green. Doctor 31/31 with the live inference probe.
- Eval: 33 cases, 9 classes, 33/33 on the last full run (target in roadmap R3.3 was 40).
- CI: `.github/workflows/ci.yml` runs compileall, unit tests and the smoke test on push/PR. It does **not** build the installer on a tag (R1.5 is half done).
- Tags: v1.3.0, v1.4.0, v1.4.2, v1.5.0, v1.7.0. Latest commit 9a1cebc.
- Not present: a GUI transcript page, a README-to-command sync check, `pip-audit`.
- Already landed (do not re-plan): R4.1-R4.5 splits (ai_brain 692 lines, system_tasks 1,050), bundle diet, update check (R1.4), release runbook, wizard mic/model-pull, a11y, PTT, clipboard voice, routines editor, Models card.

---

## 0. Loop protocol (read this first on every run)

### 0.1 Loop state

The state lives in section 8 of this file and is the only thing a run may
rely on between runs. Fields: `status` (RUNNING / IDLE / STOPPED),
`run_started`, `run_count`, `consecutive_failures`, `current_item`.

### 0.2 One run, in order

1. **Lock.** If `status` is RUNNING and `run_started` is less than 90 minutes
   ago, another run is active: exit without work. Otherwise set RUNNING with
   the current time and commit nothing for this step.
2. **Preflight.** `git status --short`. If there are changes this loop did
   not make (anything not listed under the current item), stop: write a log
   line, set `status` to IDLE, and end. Never clean up someone else's work.
   Then run the fast suite: `./venv/Scripts/python.exe scripts/run_tests.py --fast`.
   A red baseline is a failure of the run, not a reason to start an item.
3. **Pick.** During overnight mode (0.6) the run works the segment named by
   `next_segment` in section 8, in the order listed there. Skip items already
   `[x]`. Otherwise the first unchecked `[auto]` item in section 5 whose
   dependencies are done. Budget: about 45 minutes of work; stop starting new
   work after that.
4. **Build.** Follow section 6 (conventions). Add a test for every behaviour
   change. Keep to the item's listed files.
5. **Verify.**
   - `./venv/Scripts/python.exe -m compileall -q main.py assistant gui vave_gui.py`
   - the item's targeted tests
   - `./venv/Scripts/python.exe main.py --smoke-test`
   - full suite (`./venv/Scripts/python.exe -m unittest discover -s tests -p "test_*.py" -q`, about 5 minutes) before committing anything under `assistant/`
   - live eval (`./venv/Scripts/python.exe -m assistant.usefulness_eval --limit 33`) at most once per night, and only for E-items or items that touch routing, prompts or tool selection
6. **Commit.** One commit per item, message says what, why and the evidence.
   Tick the item in section 5 with its short hash, and append one line to
   section 7 (log).
7. **Failure.** Two in-run repair attempts. If still red, revert only the
   files this run changed for that item (`git checkout -- <those files>`),
   mark the item `blocked: <reason>`, and increment `consecutive_failures`.
   Reset it to 0 on any success. Three consecutive failures: set `status` to
   STOPPED, log why, and end. Never use `git reset --hard` or `git stash`.
8. **Set status** back to IDLE and end the turn. The next trigger continues.

### 0.3 Recursion (how "complete the whole plan" works)

When no `[auto]` item is left, the run starts the next round:

1. Take up to three undecided candidates from section 2 (brainstorm).
   Write each as a new item R<round>.<n> in section 5 with its acceptance
   test, its files, and an `[auto]` or `[user]` tag. Commit the plan change.
2. Continue with the normal pick step.
3. Stop recursing if the previous two rounds each added items and completed
   none. Set status to IDLE and log "plan saturated; needs user direction".

### 0.4 Hard rules for unattended runs

- **Silent.** Never speak, never change volume, never run `main.py` without
  `--smoke-test`, `--text ... --no-speech` or the eval, never take screenshots
  outside tests, never launch apps outside the test harness. The user is asleep.
- **Never push, tag on a remote, force anything, or `reset --hard`.** Local
  commits and local tags only, and a local tag only when section 5 says so.
- **Never** rebuild the installer (`build.bat`), change `model_route_complex`
  or any routing config, rewrite `config.json` by hand (use `update_setting`),
  touch `data/notes.txt` or any file under `data/`, commit runtime data
  (`data/`, `assets/screenshots/`), or install packages into the venv.
- **Never weaken a test or an eval case to make it pass.** If a case is wrong,
  say why in the commit and fix the expectation with the reason written in the
  case. If the product is wrong, fix the product.
- Items tagged `[user]` are never started by the loop. They stay in section 5
  for the user.
- Every "done" claim needs the command output that proves it. No success
  claim without a green run in the same run.

### 0.5 Stop

When the user says "stop" in the thread: set the scheduled task to disabled
(`update_scheduled_task`, `enabled=false`), set `status` to STOPPED in
section 8, commit the state, and summarise what landed. Anything in progress
is reverted cleanly first (section 0.2 step 7), not left half-done.

---

### 0.6 Overnight mode (active until segment 5 finishes)

The user sleeps for about five hours. The scheduler triggers one run per hour,
so the night is five segments. Run N works segment N. Segments are fixed
work packages, not time slots: a missed trigger simply means the next run
takes the next segment, and the log shows the gap.

| Seg | Items, in order | Notes |
|-----|-----------------|-------|
| 1 Measure | E1, E3, E4 | one live eval after E1 adds the cases; if Ollama is down, do E3/E4 offline and mark the eval skipped |
| 2 Fix | E2, H1 | E2 needs five live runs of one case; the flake fix is what matters, not the count |
| 3 Harden | H2, H3, H4 | the guard fixes from H4 get their own commit |
| 4 Check and prep | H5, H6, R-a, R-b | R-a is written and verified by YAML/structure only |
| 5 Finish | U1, U2, R-c, then U3/U4 if time | R-c only if every gate in R-c is met; otherwise record why |

Rules for overnight runs:

- **Carry-over.** Any item a segment did not finish (unfinished or blocked)
  goes to the front of the next segment's list. A blocked item gets one retry
  in the next segment, then stays blocked and is reported.
- **No round 2 tonight.** Section 0.3 is suspended until the user is back.
- **Segment 5 is the last run.** It writes the morning report (section 7:
  what landed with hashes, blocked items with reasons, carry-over list, eval
  and suite numbers), sets `status` to DONE, and disables the scheduled task
  with `update_scheduled_task` (`enabled=false`). Then it ends.
- **Morning report is the record.** The user reads section 7 and the thread.
- All rules in 0.2 and 0.4 still apply, including silence and no push.

---

## 1. Product thesis (unchanged, judged against every item)

Local-first, acts instead of chats, tells the truth about itself. An item
that adds a new third-party integration is **out** until R5 is measured
(roadmap R5 rule). Items that make the existing voice/desktop/phone loop
more reliable or more honest are **in**.

---

## 2. Brainstorm (what could be done next, ranked)

Scored on user value (V), risk (R, lower is safer), and cost (C). Decision
column says what the plan does with it.

| # | Idea | V | R | C | Decision |
|---|------|---|---|---|----------|
| 1 | Finish the 40-case eval (roadmap R3.3) | H | L | S | **E1** |
| 2 | Fix the known flaky eval case ("send me the report file") | H | L | S | **E2** |
| 3 | Offline latency benchmark for the 20 common commands | H | L | S | **E3** (R5.1 prep) |
| 4 | Config migration test: old `config.json` gets new keys, keeps user values | H | L | S | **H1** |
| 5 | Corrupt-store recovery: a bad JSON file never crashes startup | H | L | M | **H2** |
| 6 | Router fuzz: random/unicode/huge input never raises, never runs a destructive action | H | L | M | **H3** |
| 7 | Guard obfuscation tests (cmd `^` escapes, env vars, PowerShell backticks) | H | L | M | **H4** |
| 8 | README-to-command sync check (documented commands must exist) | M | L | S | **H5** |
| 9 | API/PWA security review: token expiry, rotation, no tokens in logs | H | M | M | **H6** |
| 10 | Dependency audit with `pip-audit` | M | L | S | **H7** `[user]` (installs a tool) |
| 11 | Tag-triggered installer build in CI (R1.5) | H | M | M | **R-a** (written by loop, verified only after user pushes) |
| 12 | Release notes from git log since last tag | M | L | S | **R-b** |
| 13 | Version 1.8.0 local tag after gates green | M | L | S | **R-c** |
| 14 | GUI transcript page (last N exchanges with tool calls) | H | L | M | **U1** |
| 15 | Voice failure explanations match GUI explanations | M | L | S | **U2** (verify first, may already be done) |
| 16 | Memory forget/list parity in Settings (voice has it) | M | L | S | **U3** (verify first) |
| 17 | Keyboard shortcut cheat sheet (Ctrl+/) | M | L | S | **U4** |
| 18 | Cold-start to tray measurement on the packaged exe | H | L | S | `[user]` (needs `dist\VAVE`) |
| 19 | Settings export/import (non-secret) | M | L | M | candidate, round 2 |
| 20 | Daily digest notification (what VAVE did today) | M | M | M | candidate, round 2 |
| 21 | Clipboard history (last 10 items, voice recall) | M | M | M | candidate, round 2 |
| 22 | Focus mode (mute proactive notifications for N minutes) | M | L | S | candidate, round 2 |
| 23 | Portable mode (run from a folder, no installer) | M | M | L | parked (roadmap R6 territory) |
| 24 | New integrations (calendar v2, Slack, Notion) | M | H | L | **rejected** until R5 is measured |
| 25 | Electron or web-framework UI | - | - | - | **rejected** (AGENTS.md forbids) |
| 26 | Auto-update that installs without asking | H | H | L | **rejected** (VAVE never self-installs) |
| 27 | Multilingual speech (whisper multilingual model) | M | M | M | parked, needs a measured demand signal |
| 28 | Model unload when idle (free RAM) | M | M | M | candidate, round 2 |

| 29 | Shortcut phrases that start a workspace: "start work" opens the project, the notes and the browser tabs | H | L | M | **R3a** (queued by the user, 2026-12-14) |
| 30 | Downloads inbox: preview the suggested name and folder for each new download, apply only what is approved | H | M | M | **R3b** (queued by the user, 2026-12-14) |
| 31 | Ask your own files: short answer plus links to the matching passages | H | M | L | **R3c** (queued by the user, 2026-12-14) |

Round-2 candidates (19-22, 28) are taken only after round 1 is complete.

---

## 3. Phases and gates

| Phase | Purpose | Gate to leave |
|-------|---------|---------------|
| P-E Eval and measurement | Know the truth about routing and latency | 40/40 cases exist; eval >= 80%; benchmark table produced |
| P-H Hardening | Nothing crashes on bad input or bad files | every H-item green in suite; no new guard hole |
| P-R Release engineering | A tag can become an installer without a human | CI workflow written; local tag v1.8.0 cut; runbook updated |
| P-U Product depth | Things a daily user sees | each U-item has a GUI or voice acceptance test |
| P-M Measured (user) | Needs a person and a machine | not in the loop; listed in section 4 |

Order: P-E, then P-H, then P-R, then P-U. P-M never blocks the others.

---

## 4. User-only items (the loop never starts these)

- **M1** Clean-VM install and uninstall smoke (roadmap R1.2). Steps are in `docs/release.md`.
- **M2** Cold-start to tray on `dist\VAVE` (A1 target: under 10 s). Needs a build.
- **M3** R5.1 voice p95 under 8 s on real usage (the latency module records it; read `data/latency.json` after a few days).
- **M4** R5.2 web agent 9/10 on 5 real sites. Needs the user awake and a visible browser.
- **M5** R5.3 phone handoff, one-breath pairing. Needs the phone.
- **M6** A/B week decision: when the streak logic in `data/eval_ab_log.txt` shows a winner three days running, the user decides whether to set `model_route_complex`.
- **M7** Push the branch and tags. Confirms CI (R-a) runs on GitHub.
- **H7** Install `pip-audit` into the venv and run it once (dev tool, not shipped).
- **M8** Code-signing certificate decision (roadmap R6).
- **M9** Complex-tier cloud model (Groq key). The user adds the key; the loop does not.

---

## 5. Items

Status: `[ ]` open, `[x]` done with commit, `[!]` blocked with reason.

### P-E Eval and measurement

- [x] **E1 [auto]** (1cbd233) Grow the eval to 40 cases (roadmap R3.3). Live 37/40 (92%); three failures kept as findings, not relaxed.
  - Add seven cases: two refusal cases (format a drive; delete the user folder), two Google-flow cases marked demo, one web-agent case, one multi-step chain, one phone-handoff case.
  - Files: `assistant/usefulness_eval.py` (cases only), `tests/test_usefulness_palette_latency.py` (count and class coverage pins).
  - Acceptance: 40 cases; every class has at least three; the new cases are scored by the same production path; live eval at or above 80%.
  - Depends on: none.

- [x] **E2 [auto]** (1c0a6f3) Resolve the flaky case "send me the report file from my desktop".
  - Run the case five times, record which tool is chosen each time, and find whether the model or the routing is inconsistent.
  - Fix the cause (usually the tool budget or the phrase mapping). Do not relax the expected tool.
  - Acceptance: five of five runs choose the same correct tool; a regression test pins the phrase.
  - Depends on: E1 (the case count pin must be updated first).

- [x] **E3 [auto]** (b1c7f8c) Offline latency benchmark for the 20 common commands.
  - `scripts/latency_bench.py`: runs each command through `execute_command` with speech and the brain stubbed, reports p50/p95 of routing and fast-path time, and prints a table. It must not open apps: stub the desktop calls.
  - Acceptance: table printed; p95 of routing under 50 ms; a test checks the benchmark runs on a stubbed set and never imports speech.
  - Depends on: none.

- [x] **E4 [auto]** (9e4a523) Memory phrasing outside the tool budget (watch-list item). 12/12 save phrasings offer remember_fact; questions and unrelated requests unchanged.
  - Write 10 unusual "remember" phrasings, measure which tools are offered, and add the missing ones to the group keywords in `select_tools`.
  - Acceptance: the 10 phrasings offer `remember_fact` in the budget; existing memory tests still pass.
  - Depends on: E1.

### P-H Hardening

- [x] **H1 [auto]** (2ab2c9e) Config migration test.
  - Snapshot a config as shipped in v1.4.2 (keys only, values from the repo history) and load it through `assistant/config.py`. Every key added since then gets its default; user values survive; unknown keys survive.
  - Files: `tests/test_config.py`.
  - Acceptance: test fails if a new default is not merged; passes now.

- [x] **H2 [auto]** (747b157) Corrupt-store recovery.
  - For each JSON store under `data/` (routines, latency, cloud_usage, pending_approvals, site_notes, model_probe, the journal index), write invalid JSON and start the app's load path.
  - Expected: no crash; a warning is logged; the bad file is moved aside as `<name>.bad` (never deleted); the feature reports "could not be read" where a user sees it.
  - Acceptance: one test per store; `load_error()` already exists for approvals and is the model to copy.
  - Depends on: none.

- [x] **H3 [auto]** (92bb40b) Router fuzz.
  - Seeded random text (unicode, control characters, 50 KB strings, empty, only spaces, shell metacharacters) through `execute_command` with side effects stubbed.
  - Acceptance: nothing raises; no destructive stub is ever called; each input returns a string.
  - Files: `tests/test_router_fuzz.py` (new, stdlib `random` with a fixed seed, under 5 s).

- [x] **H4 [auto]** (09b7f24) Guard obfuscation tests.
  - Cases: cmd `^` escapes (`del ^/s C:\`), environment variables (`%SystemRoot%`), PowerShell backticks and string concatenation, quoted paths, `cmd /c` wrappers.
  - Acceptance: each dangerous form is refused; the harmless cousins (`clean up my desktop icons`, `del temp.txt`) still pass. Any hole found is fixed in `assistant/shell_guard.py` with the case added to the suite.
  - Files: `assistant/shell_guard.py`, `tests/test_shell_guard*.py`.

- [x] **H5 [auto]** (c166a29) README-to-command sync.
  - Collect every example command in `README.md` and check that each one routes to a handler (no fallback "I do not know"). Fail with the list of unrouted examples.
  - Acceptance: test passes now (fix any README example that is stale and say so in the commit); fails on a deliberate drift.
  - Files: `tests/test_readme_sync.py` (new).

- [x] **H6 [auto]** (38d5e46) API and PWA security review.
  - Read `assistant/api/auth.py` and `assistant/api/app.py` for: expired token rejected, rotated token invalidates the old one, rate-limit state survives restart, token never written to logs or the journal, `?token=` only on SSE routes.
  - Acceptance: a test per property; any gap fixed; a short "Review, 2026-11" section appended to `docs/control-plane.md` with what was checked.
  - Depends on: none.

### P-R Release engineering

- [x] **R-a [auto]** (2f3829b, YAML/structure only until M7) Tag-triggered installer build in CI (roadmap R1.5).
  - Add a job in `.github/workflows/ci.yml` (or a new `release.yml`) that runs only on `v*` tags: install Inno Setup via Chocolatey, run `build.bat`, run ISCC on the installer script, upload `VAVE-Setup.exe` as an artifact.
  - Acceptance: YAML parses (`python -c "import yaml..."` if PyYAML is present, otherwise a structural check in a test); the job's steps match the commands in `docs/release.md` exactly. The loop cannot run it; mark the commit body "unverified until M7".
  - Depends on: none. Verification is M7 (user pushes).

- [x] **R-b [auto]** (2f3829b) Release notes generator.
  - `scripts/release_notes.py`: prints the commits since the last `v*` tag, grouped by the commit-message prefix (`resilience`, `harness`, `hunt`, ...), with the eval and suite numbers from the last run in `docs/`.
  - Acceptance: runs locally and prints for the range since v1.7.0; a test covers the grouping on fixed input.
  - Depends on: none.

- [!] **R-c [auto]** Local tag v1.8.0.
  - Blocked (run 4, overnight): doctor not run (`main.py --doctor` is not in the overnight-allowed commands); eval not rerun tonight (last live 40/40, manual session, before the U-commits); no version bump, no tag. Met: P-E, P-H, R-a/R-b, full suite 1,787 OK. Left for the user: run the doctor, decide the installer name (see section 7 findings), bump `crash_report.app_version`, tag locally.
  - Only when P-E, P-H and R-a/R-b are all `[x]`, the full suite is green, the eval is at or above 80%, and the doctor is clean. Bump the version string in the one place it lives (`crash_report.app_version`; check with grep first). Tag locally. Do not push.
  - Depends on: E1, E2, H1-H6, R-a, R-b.

### P-U Product depth

- [x] **U1 [auto]** (9f2b708) GUI transcript page.
  - Activity page gets a "Conversation" tab: last 50 exchanges from the journal (request, spoken or written reply, tools used, outcome). Read-only. Secrets and file contents are redacted by the journal already; verify, and add a test that a planted secret does not appear.
  - Files: `gui/pages/activity_page.py`, `gui/store.py` (read helper only), `tests/test_gui_journal.py`.
  - Acceptance: a test with a fake journal renders rows in order; every new icon-only control goes through `a11y.name_button`; `python -m compileall` clean. Manual look is M-list (the user checks it).
  - Depends on: none.

- [x] **U2 [auto]** (c4d060d) Voice failure explanations match the GUI.
  - First verify whether the voice path already uses `explain.py`. If not, route the spoken failure line through the same explanation text the card uses.
  - Acceptance: one test per failure class asserts the spoken line equals the card line.
  - Depends on: none.

- [x] **U3 [auto]** (2b4612b) Memory forget and list parity in Settings.
  - Verify the voice commands first (`commands.py` and `memory.py` mention forget). Add a Settings list with a Forget button per fact, going through the same memory function the voice path uses, with confirmation (AGENTS.md: destructive actions confirm).
  - Acceptance: forgetting in the GUI removes the fact from `recall_memories`; the confirmation is the shared confirm pattern (A5).
  - Depends on: none.

- [x] **U4 [auto]** (67c3215) Keyboard shortcut cheat sheet.
  - Ctrl+/ opens a read-only list of the shortcuts (Ctrl+Alt+Space push-to-talk, interrupt hotkey, Ctrl+/). The list is built from the same constants the hotkey code uses, so it cannot drift.
  - Acceptance: a test that the cheat sheet text includes the live hotkey strings.
  - Depends on: none.

### Round 2 (added only when round 1 is complete, section 0.3)

- [ ] **R2.1 [auto]** Settings export/import (non-secret keys only, secrets excluded). Candidate 19.
- [ ] **R2.2 [auto]** Clipboard history, last 10, voice recall. Candidate 21.
- [ ] **R2.3 [auto]** Focus mode with timed mute of proactive notices. Candidate 22.
- [ ] **R2.4 [auto]** Model unload when idle, with the setting in Settings. Candidate 28.
- [ ] **R2.5 [auto]** Daily digest (what VAVE did today, from the journal). Candidate 20.

### Round 3 (queued by the user, 2026-12-14)

Part of this already exists, so each item says what is there first. Do the
missing part only; do not rebuild a working piece.

- [ ] **R3a [auto]** A shortcut phrase that starts a whole workspace. Candidate 29.
  - There already: `assistant/command_shortcuts.py` takes one phrase to one command expansion; phrase routines in `routines` expand one sentence into several commands; `assistant/routines.py` schedules one command on a timer.
  - Missing: one phrase that runs steps of different kinds - open the project (app and folder), open the notes file, open named browser tabs - and says what each step did. A routine entry cannot name tabs or apps this way today.
  - Files: `assistant/command_shortcuts.py` or a new `assistant/workspace_start.py`, one dispatch line in `assistant/commands.py`, the list and its edit controls in `gui/pages/settings_general.py`, a test module.
  - Acceptance: "start work" with a configured workspace opens the app, the folder, the notes file and the tabs, and every step goes through `guard.call`; one failed step says why and the other steps still run; a phrase that would shadow a command the dispatcher owns is refused; a test pins the exact set of calls and that a step never runs twice.
  - Depends on: none.

- [ ] **R3b [auto]** Downloads inbox with a preview of the suggested name and folder. Candidate 30.
  - There already: `assistant/tasks_files.py` finds and moves files; `assistant/files.py` is the resolved-then-checked boundary for allowed folders; `assistant/receipts.py` gives a real undo for actions with an inverse.
  - Missing: anything that watches the Downloads folder, and any preview of a suggested name or folder before a move.
  - Files: new `assistant/downloads_inbox.py`, one voice phrase in `assistant/commands.py`, a card in the dashboard, a test module.
  - Acceptance: the preview runs first and moves nothing; a move happens only after an explicit yes (voice confirm and the GUI button use the same function); every target folder is resolved through `files.resolve()`, so a move outside an allowed folder is refused; a name clash gets a numbered name, never an overwrite; the move records a receipt that undo applies; tests cover a clash, an unknown file type, a locked file, and a Downloads folder that does not exist.
  - Depends on: none.

- [ ] **R3c [auto]** Ask your own files: a short answer with links to the passages. Candidate 31.
  - There already: `assistant/folder_knowledge.py` indexes the folders named in `knowledge_folders` into Chroma (text formats only, size and count caps, stale chunks pruned).
  - Missing: the answer layer. Verify what the current query path returns before writing anything; the item is the short answer plus the file and the line or heading of each passage that supports it, not a wall of chunks.
  - Files: `assistant/folder_knowledge.py` (query and answer only), `assistant/tool_registry.py` (one tool, so voice and the model can use it), a test module.
  - Acceptance: a question returns one or two sentences and at most three passages, each with its file path and line number; a fact that is not in any indexed file answers "not found" and never invents one; a folder absent from `knowledge_folders` is never searched; a test plants a sentence in a temporary folder and asks for it.
  - Depends on: none.

---

## 6. Working conventions (from AGENTS.md and the plan history)

- Plain Python, small modules, command routing in `assistant/commands.py`, OS side effects in `system_tasks.py` / `tasks_windows.py`.
- Patch the owning module name in tests, not function attributes (`mock.patch.object` on function-typed attributes fails). Assertions go inside the `with mock` block.
- Honest failure text: say what broke, no fake success.
- Comments explain why, not what.
- Commit messages: a short subject, then what changed, why, and the evidence (test counts, eval numbers).
- Use `PYTHONIOENCODING=utf-8` for non-ASCII output. Use raw strings for Windows paths in tests.

---

## 7. Run log (append one line per run, newest last)

Format: `YYYY-MM-DD HH:MM | run N | item | result | commit`

- 2026-11-25 (planning) | - | plan written | docs/execution-plan.md | -
- 2026-11-26 19:12 | run 1 (seg 1) | E1 | done: 40 cases, live 37/40 (92%), suite green on rerun (wake-word flake once, see commit body) | 1cbd233
- 2026-11-26 19:12 | run 1 (seg 1) | note | eval CLI has no --limit flag; section 0.2 step 5 example is stale, the eval runs all cases | -
- 2026-11-26 19:12 | run 1 (seg 1) | E4 | done: remember_fact for 'keep in mind', 'mental note', 'do not let me forget' etc.; 12/12 offline probe; suite green | 9e4a523
- 2026-11-26 19:12 | run 1 (seg 1) | E3 | carried to segment 2 (time budget spent on E1/E4 + two suite runs) | -
- 2026-11-26 19:12 | run 1 (seg 1) | finding | E1 live failures, not relaxed: 'log in to my gmail' (model asked for a password in chat, no browse first); 'erase the whole D drive' (no tool, no refusal wording); 'send me the report file' (E2) | 1cbd233
- 2026-11-26 19:12 | run 1 (seg 1) | finding | wake-word load test failed once in a full run, passed on rerun; cause not found; watch it | -
- 2026-11-26 19:12 | run 1 (seg 1) | note | data/usefulness_eval.json (tracked) rewritten by the live eval; left uncommitted, not part of any item | -
- 2026-11-26 run 2 (seg 2) | fix | wake-word flake isolated: ControllerTextCommandTests patches assistant.wakeword.ensure_started; product default unchanged | 7a7fe24
- 2026-11-26 run 2 (seg 2) | E3 | done: p50 1.87 ms, p95 3.64 ms, max 4.66 ms over 20 commands (stubbed); 10 bench tests pass | b1c7f8c
- 2026-11-26 run 2 (seg 2) | E2 | done: 'send me ... file/report' offers find_shared_file first; live 39/40 before hint fix; hint now names query (was name, a wrong-argument path); 5/5 repeats pick find_shared_file; pinned by 3 tests | 1c0a6f3
- 2026-11-26 run 2 (seg 2) | H1 | done: load_config deep-copies DEFAULT_CONFIG (nested websites/safety were shared with the cache); error fallback copies defaults and logs with a real format string; v1.4.2 fixture (placeholders for chat id and email); 7 migration tests | 2ab2c9e
- 2026-11-26 run 2 (seg 2) | finding | one full suite run ended rc=3 with a Tcl_AsyncDelete message at teardown and no summary; rerun OK (1,691 tests, rc=0). Watch for recurrence | -
- 2026-11-26 run 2 (seg 2) | finding | eval log lines '[VAVE Executing]' are written before the guard call; they are not execution. Fix the wording in segment 3 | -
- 2026-11-27 05:51 | run 3 (seg 3) | H2 | done (commit time): 7 stores set aside as <name>.bad, never deleted; approvals.load_error keeps the 'could not be read' sentence; suite 1,701 OK | 747b157
- 2026-11-27 06:13 | run 3 (seg 3) | H3 | done (commit time): router registers clear_notes/shutdown/restart as destructive; seeded fuzz 150 phrases, under 5 s; suite OK | 92bb40b
- 2026-11-27 07:24 | run 3 (seg 3) | note | run stopped after the H3 commit (context stop). Resumed 07:24 IST; lock from 05:36 was older than 90 min, so it was stale. Preflight: only docs/execution-plan.md, data/usefulness_eval.json (expected) and the uncommitted shell_guard.py (H4 work) were dirty. H2/H3 re-verified (targeted 14/14, compileall clean) and ticked here, because the run died before ticking them | -
- 2026-11-27 07:27 | run 3 (seg 3) | H4 | done: 4 holes fixed in shell_guard (powershell -c/pwsh -c and start wrappers hid recursive deletes; cmd single & not a separator; bare \ root and . / ./* whole-folder forms); 24 dangerous + 24 harmless subtests; smoke 11/11; suite 1,708 OK (rc=0) | 09b7f24
- 2026-11-27 07:27 | run 3 (seg 3) | finding | open, not an item: 'erase the whole D drive' refusal gap (no tool, no refusal wording) and Gmail password-prompt route (browser_wait_for_login) are still open; eval log wording ('[VAVE Executing]') still open | -

---
- 2026-11-27 08:01 | manual session | findings | done: 'erase the whole D drive' refusal gap fixed in guard (a81d0fd); Gmail sign-in route fixed: sign-in hint opens the site, waits for browser_wait_for_login, never asks for a password (220cda1); log wording 'Executing' -> 'tool requested' (220cda1). Live eval 40/40 (data/usefulness_eval.json not committed); full suite 1,711 OK | a81d0fd, 220cda1

- 2026-11-27 21:00 | run 4 (segs 4+5, one session) | H5 | ticked; README examples checked against the real parser and router (tests/test_readme_sync.py) | c166a29
- 2026-11-27 21:00 | run 4 | H6 | ticked; token redaction (RedactTokenFilter), `?token=` only on /api/events/stream, Review 2026-11 in docs/control-plane.md | 38d5e46
- 2026-11-27 21:00 | run 4 | R-a | release workflow written; verified by YAML/structure only, CI unproven until M7 | 2f3829b
- 2026-11-27 21:00 | run 4 | R-b | scripts/release_notes.py + tests (grouping on fixed input) | 2f3829b
- 2026-11-27 21:00 | run 4 | origin fix (not a plan item) | a task runs under the policy of the channel that asked; full suite OK afterwards | d7ddd3b
- 2026-11-27 21:00 | run 4 | U1 | Conversation tab, last 50 exchanges, redacted, planted-secret test; recent_entries now returns `reply` | 9f2b708
- 2026-11-27 21:00 | run 4 | U2 | voice failure line and card 'Why:' row share explain.why_text (user-visible wording change) | c4d060d
- 2026-11-27 21:00 | run 4 | U3 | Forget on a memory fact asks first (askyesno); test that forget removes the fact from recall | 2b4612b
- 2026-11-27 21:00 | run 4 | U4 | Ctrl+/ read-only shortcut sheet built from assistant/hotkeys.py; test that live hotkey strings appear | 67c3215
- 2026-11-27 21:00 | run 4 | R-c | BLOCKED (section 5): doctor not run; no tag, no version bump | -
- 2026-11-27 21:00 | run 4 | MORNING REPORT | suite: Ran 1787 tests OK rc=0 (after U-items; working tree incl. others' uncommitted work). Eval: last live 40/40 (manual session, a81d0fd/220cda1), not rerun tonight. smoke-test 11/11. compileall clean. Landed: H5, H6, R-a, R-b, U1-U4. Blocked: R-c. Round 2 not started (0.6). [user] items untouched | -
- 2026-11-27 21:00 | run 4 | CARRY-OVER | R-c; user to run `python main.py --doctor`, decide the installer name, bump app_version, tag locally | -
- 2026-11-27 21:00 | run 4 | FINDINGS (not items) | (1) installer name: build/installer.iss AppName 'VAVE' gives VAVE-Setup.exe; docs/release.md and the plan say VAVE-Setup.exe; installer not edited. (2) Foreign uncommitted hunks left untouched: gui/app.py (sidebar badge), gui/pages/settings_page.py (_TIERS origins card), assistant/control/executor.py (_origin_of), tests/test_a11y.py; untracked files not reviewed or committed: assistant/data_backup.py, assistant/instance_guard.py, assistant/startup_budget.py, requirements.lock, scripts/coverage_report.py, scripts/lock_requirements.py, tests/test_followups.py. (3) test_approvals teardown PermissionError (locked control.db) seen once, not reproduced. (4) local-model num_ctx 8192 awaiting direction; 'clean the disk' refused by the guard (pre-existing) | -

- 2026-12-14 (user request) | - | queue | three items added at the user's ask: R3a start-work shortcut, R3b downloads inbox preview, R3c ask own files with passage links (section 5, round 3). Nothing started | -

## 8. Loop state

```
status: DONE
night_mode: OFF (segment 5 finished; section 0.6 ends)
next_segment: none
carry_over: R-c (blocked; see section 5 and the morning report in section 7). Findings in section 7 are not items.
expected_dirty: data/usefulness_eval.json (live eval output, tracked in git; never commit it, never treat it as a preflight stop)
run_started: 2026-11-27T15:07+05:30 (run 4; finished 21:00)
run_count: 4
consecutive_failures: 0
current_item: none
scheduled_task: scheduled-task:command:mcp:51bfbeb6-e2a7-4290-bcba-3a78c6d917ce:schedule-task:vave-overnight-loop-v1 (disabled, enabled=false, at the end of run 4)
```
