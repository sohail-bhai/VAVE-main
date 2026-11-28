# TEJAS stabilization plan

Use the local `sohail` line for v1.8. Review pending changes with their owners
and record the exact candidate commit before measuring it. Evaluate the
Project Manager branch after the desktop, voice, and phone paths pass the
recovery and release checks below.

## 1. Give each task one owner

The dashboard and standalone API can run together. Today both can see the
same `RUNNING` or `WAITING_APPROVAL` row and resume it, since
`interrupted_tasks()` has no process ownership check. Even within a single
executor, `submit()` publishes the worker before starting it, so two
concurrent callers can both see an unstarted thread.

- Cover simultaneous submissions in one executor and startup recovery across
  two executors sharing a temporary SQLite database.
- Claim tasks atomically in the control plane. Define how a crashed owner
  loses its claim and how a live owner retains it. Make cancellation and
  approval decisions effective across clients.
- Test crashes before a tool call, after its side effect but before its result
  is saved, and while waiting for approval. Retry verified safe work. Mark
  uncertain changes for review before any replay.
- Use OS-held locks for launcher ownership. The current PID file is briefly
  empty during creation, so a second launcher can mistake it for a stale
  lock. Test simultaneous starts, normal exit, and forced termination.

**Acceptance.** A second submit or launcher never produces a duplicate
side effect. All clients agree on the final task state after a restart.

## 2. Prove approvals and backup recovery

- Run concurrent headless approval, dashboard approval, and grant consumption
  against an isolated data folder. `approvals.py` uses a process-local lock
  for a shared JSON file. Make the read, decision, and write atomic across
  processes, including consumption of a one-use grant.
- Write backups to a temporary archive and publish them after verification.
  Today the final ZIP is opened directly, and a failed SQLite snapshot falls
  back to copying the live database file. Preserve the previous good archive
  on failure and report the failing store.
- Restore synthetic notes, tasks, permissions, and vault entries into a new
  profile. Test a truncated ZIP, an unwritable destination, and a live
  SQLite writer. Treat archives containing `secret.key` as sensitive.

**Acceptance.** A one-use approval authorizes at most one action. A failed
backup leaves the last good archive readable. A restore opens through the
normal app entry points and passes a SQLite integrity check.

## 3. Verify the Windows release

- Reconcile the Python package version (`pyproject.toml` currently says
  `1.3.0`), installer version (`1.4`), and final tag. Keep one version source
  or enforce equality when building.
- Use the [release runbook](release.md) on a clean Windows VM. Record the
  commit, full suite result, fresh usefulness eval (at least 80%), packaged
  doctor result, and artifact SHA-256. Test install, launch, upgrade, and
  uninstall with a synthetic profile.
- Launch as a standard Windows user and verify settings, notes, and the
  control database are writable and survive upgrade. Several current
  default paths are relative to the installed program files.
- Run the suite twice on the same candidate. Investigate intermittent
  Tcl callbacks, lingering SQLite handles, or Windows socket shutdown
  errors before counting the relevant lifecycle path as verified.

**Acceptance.** A clean checkout generates the installer from the intended
commit, and the installed dashboard and doctor report the same version.
Upgrade and uninstall preserve user state.

## 4. Measure everyday use

- Measure installed cold start to the dashboard against the existing
  10-second target. Measure voice listen-to-response p95 against 8 seconds.
  Keep cold and warm runs separate and record model, STT engine, and machine.
- Exercise phone pairing, approval, event reconnect, token rotation, and
  file handoff through the PWA. After disconnect, verify the UI catches up to
  current task state.
- Run a workday soak with the tray, API, and voice features in typical use.
  Track worker count, memory, and database handles through repeated
  start/stop cycles. Record a clear user-visible failure for Ollama
  unavailable, missing speech models, and offline phone requests.

**Acceptance.** Repeated start/stop cycles release their resources. A restart
or network reconnect restores the current state without orphaning work.

## 5. Integrate the Project Manager

Bring the remote-only work onto a separate integration branch after v1.8.
Reconcile its supervisor and doctor with the release implementation. Prove
one small coding workflow in a disposable repository, including cancellation,
failed checks, and a blocked approval, before connecting mobile controls.

---

## Status 2026-11-28 (this branch)

Recorded per the instruction above: measurements ran on the working tree
this section describes (the `fix(paths)` and `feat(release)` commits of
2026-11-28 on `stabilization`); record the exact candidate sha in the
release checklist when the installer pass runs. Suite run twice on the
candidate: **1,467 tests green, twice** (`python scripts/run_tests.py
--fast`), smoke 11/11. Machine: MSI AMD64, Python 3.13.7, model
qwen2.5:3b, STT faster-whisper.

**Section 1 — one owner per task. Done.** `tests/test_task_claims.py`
(atomic claims, dead-owner takeover, live owner keeps its lease,
concurrent submits run once, two-process resume runs each step once,
cross-process stop), `tests/test_instance_lock.py` (OS-held launcher
locks: simultaneous starts, normal exit, forced kill),
`tests/test_recovery.py` (crash before a tool call; an ambiguous replay
is never run and is reported as uncertain instead of guessed at).

**Section 2 — approvals and backup recovery. Done.**
`tests/test_approval_one_use.py` (a one-use grant spends once across six
processes and across headless/dashboard consumers),
`tests/test_backup_publish.py` (13 tests: verify-then-publish, last good
archive preserved, failing store named, truncated archive, unwritable
destination, live SQLite writer not captured, restore into a new profile
with integrity check and path-escape refusal, secret.key sensitivity
noted).

**Section 3 — Windows release.** Code done; the VM pass is not.
- Versions reconciled to 1.8.0 and enforced at build time:
  `scripts/check_version.py` runs first in `build.bat`, and the suite
  pins pyproject.toml == installer.iss.
- Standard-user writability fixed: settings, notes, the control database
  and logs resolve through `assistant/paths.py` - the install folder
  while it is writable, otherwise `%LOCALAPPDATA%\TEJAS`, which survives
  upgrade and uninstall. Pinned by `tests/test_profile_paths.py`.
- The installer was rebuilt on 2026-11-28 after the owner approved it,
  from commit `162e971`: `build.bat --installer` (PyInstaller 6.22.2,
  version gate first) then Inno Setup 6.7.3 on `build\installer.iss`.
  Artifact: `build\output\VAVE-Setup.exe`, 201.0 MB, ProductVersion
  1.8.0, SHA-256
  `412447004526433d04074dfcac7338cf0f1d1f321fb7cfed2684fcdc1abeff0a`.
  The PWA (`mobile\pwa`) ships in the bundle; the build output stays
  untracked.
- Not done here (needs a clean VM): the release runbook pass -
  install/launch/upgrade/uninstall with a synthetic profile, packaged
  doctor, and the installed cold-start measurement. The phone pairing
  and soak items in section 4 also need the VM and a phone.

**Section 4 — everyday use. Partially measured on the dev box.**
- Routing overhead p95 **6.5 ms** against the 50 ms budget
  (`scripts/latency_bench.py`).
- Model roundtrip for a short reply: cold **5.27 s**, warm median
  **3.11 s**, warm p95 **3.37 s**. The 8 s listen-to-response target
  also includes STT and speech; only router + model were measured here.
- Clear user-visible failures verified to exist: Ollama unreachable
  ("I'm sorry, I couldn't reach my local brain..."), missing speech
  recogniser ("Recognition unavailable (nothing sent)"), and PWA
  requests queue offline and flush when back.
- Not done here: installed cold start to the dashboard (10 s target),
  the phone pairing/approval/reconnect pass, and the workday soak - all
  need the installed build, a phone, and a human workday.

**Section 5 — Project Manager. Untouched**, by this plan's own
sequencing ("after v1.8").
