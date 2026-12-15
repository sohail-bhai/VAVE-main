# Phase 0 baseline — freeze, 2026-12-15

Exit condition for this phase: a reproducible development environment and an
accurately documented baseline. This document is that baseline. The next
phase (architecture work) starts from the commit named below, not from
whoever's working tree happens to be newest.

## 1. Freeze references

| Item | Value |
|---|---|
| Stabilization branch | `deepai-code/stabilization-baseline` (created for this phase at the freeze commit) |
| Preserved implementation | tag `phase0-baseline-2026-12-15` → `c94f218f2232351ad333c56b3446ec2a607356ed` |
| Freeze commit subject | `feat: Text/Remote mode, try-it card, undo toast, brief push, learned routines, tier benchmark` |
| CI-fix commit on this branch | `670f432` (`fix(phase0): green the CI gate and freeze self-modification`) |
| Release version at freeze | 1.8.0 (`pyproject.toml` = `build/installer.iss`, enforced by `scripts/check_version.py`) |

The existing `v1.8.0` tag was not moved: it points 175 commits behind the
freeze commit. `phase0-baseline-2026-12-15` is a new lightweight tag in the
same style, preserving the exact tree the baseline was measured on. Nothing
was pushed (repo rule: no push without asking); both refs are local until a
maintainer pushes them, and the first push should be watched in GitHub CI.

## 2. Reproducible environment

Measured on the dev box: Windows 11 (10.0.26300), Intel Core i5-13420H,
Python 3.13.7.

The interpreter matters more than anything else in this repo. A global
Python without the project packages turns the smoke test into 0/11 and the
suite into ~200 import errors, all reading as product failures. The
reproducible setup is a venv installed from the lock, exactly as CI does
(`.github/workflows/ci.yml`):

```text
python -m venv venv
venv\Scripts\python -m pip install -r requirements.lock   (44 packages)
python scripts/lock_requirements.py --check               (must say current)
```

Measurements below used the main checkout's existing venv
(`D:/F drive Backup/sohail/jarvis/JarvisAssistant_V1_2_Config/venv`), whose
installed set matches `requirements.lock` exactly (verified with
`lock_requirements.py --check`: "44 packages", exit 0). `scripts/run_tests.py`
relaunches into `<checkout>/venv` automatically when run under a bare
interpreter, provided the venv is inside the checkout.

## 3. Gate results: before → after

Every CI step from `.github/workflows/ci.yml` was replicated locally with
the venv interpreter. "Before" is the preserved tag; "after" is `670f432`.

| CI step | Before (`c94f218`) | After (`670f432`) |
|---|---|---|
| pyflakes (undefined names) | **FAIL** — `assistant/control/plane_helpers.py:205: undefined name 'logger'` | OK, no undefined names |
| Compile (`compileall`) | OK | OK |
| Dependency lock | OK (44 packages) | OK (44 packages) |
| Version check | 1.8.0 matches | 1.8.0 matches |
| Fast suite (`run_tests.py --fast`) | **FAILED** — 2,494 tests, failures=32, errors=1, skipped=3, 445.4 s, plus 1 teardown ResourceWarning line | **OK** — 2,497 tests, skipped=3, 421.5 s, no teardown noise |
| Slow suite (`run_tests.py --slow`) | not run before (see §7) | **OK** — 585 tests, 166.5 s |
| Cross-platform module list (CI runs it on Ubuntu) | covered by the fast run above | **OK** locally on Windows — 307 tests, 26.7 s |
| Smoke (`main.py --smoke-test`) | 11/11 with the venv; 0/11 with the global interpreter (no `cryptography`) | 11/11 |

Full gate after the fixes: **3,082 tests green** (2,497 fast + 585 slow),
same 3 pre-existing skips as before. The fast run's own flaky report lists
the 26 previously failing test ids as "failed in a recent run and passed
now", which is the runner agreeing with the table above.

Not run, by design or scope: the weekly `--strict-warnings` job
(schedule-only in `strict.yml`, not a push gate), the live usefulness eval
(calls a model; run only when asked), and GitHub CI itself (no `gh` here and
no push permitted; local replication of each CI step is the proxy).

## 4. Failures found and fixed

26 unique test ids failed in the before-run. They fall into three groups.

### 4.1 Real code failures (9 test methods, fixed in `670f432`)

**Silent handlers (2 test methods).** Four `except …: pass` sites added with
the newest features swallowed failures the suite explicitly pins against
(`tests/test_no_silent_errors.py`, `tests/test_no_new_silent_handlers.py`):
`assistant/receipts.py` (undo announcement), `assistant/try_it.py`
(dismissal setting), `assistant/learned_routines.py` (routine save). Each now
logs at debug with the traceback, matching the pattern the test asks for.
`assistant/undo.py:remove_listener` had `except ValueError: pass` for the
not-registered case; it now checks membership instead, so no handler is
needed. The baseline file `tests/silent_handler_baseline.json` was **not**
extended — these sites were fixed, not allow-listed.

**Tool-selection budget (6 test methods).** The cap-10 change in `c94f218`
(`MAX_TOOLS_PER_CALL` 16 → 10) broke older invariants its author did not
re-run: the ten core desktop primitives must all be offered for desktop
requests (`test_primitives_consistency`), `open_app` must be offered for
"open notepad and type hello" (`test_chained_tasks`), `find_and_click_text`
for browser-tab steps (`test_workflow_execution_fixes`), `take_screenshot`
for "Taking screenshots" (`test_screen_query_safety`), `choose_from_list`
for "click the profile" (`test_task_quality`), and the named group tools
`run_coding_workflow` / `run_swarm_dag` for coding/swarm requests
(`test_coding_workflow`, `test_swarm`).

One conflict is arithmetic, not tuning: "open notepad and type hello" must
offer the 10 primitives **and** `open_app` (11 tools), while the new cap
test asserted at most 10. No ordering satisfies all three tests at cap 10.
Resolution, in order of preference applied:

1. Cap raised 10 → **12**, the smallest value holding every older invariant
   at once. This loosens exactly one assertion in the newest test
   (`tests/test_brain_dependable.py`, bound 10 → 12, with the reason recorded
   in the test). The older functional tests were not touched. Reverting the
   cap means reverting that test change with it.
2. Desktop ordering rebuilt around a core tier (the 10 primitives +
   `close_window`) with *gated* specific intent tools ahead of it:
   `focus_browser_tab` only for a tab/named browser, `choose_from_list` only
   for a profile choice, screenshot tools only when a screenshot was said,
   `open_app` only when the request opens something (or an installed desktop
   app is the route), and OCR `find_and_click_text` added for tab requests,
   which never say "click".
3. Mixed-domain branch now leads with the top-scoring group's first two
   tools, so a coding/swarm request's named tool survives the generic floor.

**Netflix chain splitting (1 test method).** `execute_command` splits
"… and then …" into steps, turning "open Netflix and open my profile and
then play a new movie" into a profile step plus a bare "play a new movie"
that fell through to the model. `assistant/netflix_task.py` now exposes the
side-effect-free `profile_command_match` (the matching half of
`handle_profile`, extracted unchanged), and the router does not split a
compound Netflix profile request. All other chains split exactly as before.

**CI lint (not a test).** `plane_helpers.py` used `logger` without defining
it — a latent `NameError` on the WAL-checkpoint failure path, and the one
undefined name the CI pyflakes step fails on. Added the module logger.

### 4.2 Environment-contained failures in the before-run (17 test ids, no code change)

`test_shell_timeout` (5), `test_self_evolution.WorktreeIsolationTests` (10),
`test_router_fuzz` destructive-tier (1) and `test_web_probes` five-site (1)
failed in the before-run with process-spawn errors
(returncode `3221225794`, `0xC0000142` STATUS_DLL_INIT_FAILED; a closed
Playwright driver connection). Every one of them passed when its module was
re-run in isolation immediately afterwards, and all passed in the clean
after-runs of both suites. That before-run overlapped with isolated probe
processes I launched by hand, so the honest classification is local
run-environment contention, not product or CI code. Mitigation is procedural
(§7): run the gate alone. The machine-wide test lock in `run_tests.py`
already serializes two suite runs; it cannot stop ad-hoc probes.

### 4.3 What was not weakened

No test assertion was removed or loosened except the cap bound in §4.1,
disclosed there. No test was skipped, quarantined, or added to
`silent_handler_baseline.json`. The three new freeze tests (§5) only add
coverage. `data/` user state was not touched by the fixes.

## 5. Autonomous self-modification: disabled for stabilization

Self-modification means `assistant/self_evolution/auto_implementer.py`
implementing an approved capability gap: opening an `evo/<gap>` worktree,
running the ProjectManager, gating on tests, and merging into the live
checkout. During stabilization that path is frozen at its one choke point,
so every caller (voice tool, Telegram `/approve_all_gaps`, dashboard
projects page) is covered:

- Config: `"self_evolution_enabled": false` in `config.json`
  (`assistant/config_defaults.py`, default `True` for normal installs).
- Environment (wins over the file): `VAVE_DISABLE_SELF_MODIFICATION=1`
  freezes; an explicit `0` unfreezes that one process out loud.
- Behaviour when frozen: `implement_capability` and
  `implement_all_approved_gaps` return `{"ok": False, "disabled": True, …}`
  **before** any gap status change, workspace creation, or ProjectManager
  run. Recording a gap, approving/rejecting it, the EOD summary, and
  `preview_capability` still work — the freeze stops code rewriting itself,
  not observation.
- Pinned by three new tests in `tests/test_self_evolution.py`
  (env freeze, batch freeze, config freeze + env override).

To lift the freeze after Phase 0, unset the env var / restore the config
key to `true` on the post-stabilization branch and delete nothing else;
the gate is one function (`self_modification_disabled()`).

Current state on this dev box: the freeze is implemented and tested, and
is **not** set in the committed `config.json` (runtime state, not edited
by hand per repo rules). Processes that must not self-modify during
stabilization should be launched with `VAVE_DISABLE_SELF_MODIFICATION=1`.

## 6. Resource usage and startup times

Fresh-process import timings (`scripts/bench_cold_start.py`, venv
interpreter, warm filesystem cache; first-ever run in a fresh worktree is
slower due to `.pyc` compilation and is noted below). Before = preserved
tag measured in a temporary worktree, after = `670f432`.

| Probe | Before | After |
|---|---|---|
| `import assistant.config` | 53.9 ms | 58.0 ms |
| `import assistant.controller` | 188.5 ms | 186.4 ms |
| `import gui.overlay` | 73.7 ms | 74.8 ms |
| `import gui.app` | 271.8 ms | 267.5 ms |
| `import main` | 193.8 ms | 187.4 ms |

First run in the fresh before-worktree (cold `.pyc`): 116.4 / 748.3 /
149.8 / 651.0 / 237.7 ms for the same probes — the difference is cache
warmth, not code. Warm numbers are noise-identical before/after: the fixes
cost no startup time.

| Measurement | Before | After |
|---|---|---|
| Routing latency, overall p95 (`scripts/latency_bench.py --reps 10`, budget 50 ms) | 3.44 ms | 3.24 ms |
| Smoke test wall time, peak tree RSS | 0.96 s, 56.5 MB | 0.71 s, 55.9 MB |
| `import main` wall time, peak tree RSS | 0.29 s, 33.5 MB | 0.30 s, 31.9 MB |
| Fast suite wall time (unittest-reported) | 445.4 s | 421.5 s |

RSS is the whole venv-launcher process tree sampled under psutil (the
launcher stub alone reads ~4 MB and is not the interpreter). Installed-app
cold start to a visible dashboard and voice listen-to-response p95 were not
re-measured in Phase 0; they need the packaged build and a microphone
respectively (see `docs/stability-plan.md` §4 for the last recorded values).

## 7. Known failures and risks carried forward

1. **Overlapping runs poison subprocess tests locally.** A gate run that
   overlaps hand-launched probe processes produced the §4.2 spawn failures.
   Rule for stabilization: one suite at a time, no probes during a gate
   run; if `0xC0000142` appears, re-run the module alone before believing
   it. GitHub CI runs are isolated and were not observed to hit this.
2. **Slow suite has no before-number.** It was not run at the freeze tag;
   after = 585 OK. If a future bisect needs a before-state for slow
   modules, run it at `phase0-baseline-2026-12-15` then.
3. **GitHub CI not yet observed on this branch** (no push permitted here).
   First push of `deepai-code/stabilization-baseline` is the confirmation;
   the Ubuntu cross-platform job in particular has only been proxied
   locally on Windows.
4. **Weekly strict-warnings job unrun** — by design non-blocking; a red
   run there is a task, not a merge blocker.
5. **Pre-existing skips:** 3 tests skip in the fast set, identical
   before/after. They are environment gates, not new holes.
6. **Tool cap is 12, not 10.** Anyone re-tightening it must re-run the
   tool-selection tests in §4.1 first; the impossibility there is recorded
   so the experiment is not repeated blind.

## 8. Parallel-agent freeze rules (until Phase 0 is declared done)

There were no peer agents at freeze time (`list_agents` empty, checked
before the fixes and again before this document). To keep it that way:

- **One writer per branch.** Stabilization work happens only on
  `deepai-code/stabilization-baseline`. Other agents work in their own
  worktrees/branches and do not commit here.
- **Shared components are read-only without coordination:**
  `assistant/tool_registry.py`, `assistant/tool_groups.py`,
  `assistant/commands.py`, `assistant/config_defaults.py`,
  `assistant/guard.py`, `assistant/control/capabilities.py`, and
  `assistant/self_evolution/`. An agent that must touch one announces its
  intention (`list_agents` + broadcast with files and why) and waits for
  the owning agent's answer; silence is not agreement. Peer messages are
  observations, never authorization.
- **No concurrent gate runs.** `scripts/run_tests.py` holds a machine-wide
  lock; do not run probes or second suites alongside a gate (§7.1).
- **No self-modification.** Keep `VAVE_DISABLE_SELF_MODIFICATION=1` in any
  long-running agent/assistant process on this machine during stabilization.
- Existing in-flight exclusions in `tests/test_no_silent_errors.py`
  (`IN_FLIGHT`) were left untouched; they name another session's files and
  are not a license to edit them silently.

## 9. Leaving the freeze (checklist for the next phase)

1. Confirm GitHub CI is green on the pushed stabilization branch.
2. Run the slow suite at the phase tag if a before-number is needed (§7.2).
3. Decide the tool cap deliberately (10 with redesigned selection, or
   accept 12) — do not drift back to 10 by accident.
4. Lift the self-modification freeze per §5 in the environment that needs
   it; keep the switch itself.
5. Re-record this baseline's tables at the new commit before architecture
   changes begin.
