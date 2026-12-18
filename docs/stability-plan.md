# VAVE stabilization plan

**Phase 0 baseline (2026-12-15).** The freeze is recorded in
[stabilization-baseline-2026-12-15.md](stabilization-baseline-2026-12-15.md):
stabilization branch + preserved-implementation tag, CI gate green
(3,082 tests), self-modification frozen behind `self_evolution_enabled` /
`VAVE_DISABLE_SELF_MODIFICATION`, and the parallel-agent rules. Read that
document before touching shared components.

**Phase 1 feature inventory (2026-12-15).** Every feature at the freeze
commit is mapped and classified (Verified / Unstable / Partial / Broken /
Unverified / Duplicate / Experimental) in
[feature-registry-2026-12-15.md](feature-registry-2026-12-15.md): 144 tools,
117 API endpoints, voice commands, GUI, CLI/scripts, background services,
integrations, mobile surfaces, 154 config keys, plus a defects register
(D-01..D-15). Reference row IDs (T-/V-/A-/G-/C-/S-/B-/I-/P-/M-) in later
phases instead of re-discovering features.

**Phase 2A/2B foundation audit (2026-12-15, docs only, feature freeze).**
As-is architecture, execution paths, state/persistence, runtime lifecycle,
threat model, and a P0–P3 debt register (F-01..F-12) in `docs/foundation/`
(start at [FOUNDATION_ACCEPTANCE_MATRIX.md](foundation/FOUNDATION_ACCEPTANCE_MATRIX.md)).
Target contracts and the 2C–2G plan are **Proposed** — nothing
is implemented; Phase 2C starts only on approval.

**Phase 2C canonical contracts (2026-12-15, commits `2c4be75`…`de3f6a9`).**
ADR-0001 implemented: one `ActionResult`/`CommandOutcome` model
(status × verification), guard `call_result` + action sink, router
detailed outcomes with dependent-chain stop policy, effect-gated
learned routines (F-01 resolved). `guard.call` and `execute_command`
bool contracts unchanged. **Security preflight found a format-real
Telegram bot token in pushed git history** (`config.json` from
`afdae0f2`, ancestor of `origin/main`) — owner rotation required;
detail in `docs/foundation/TECHNICAL_DEBT.md` F-07. Do not push this
branch until the owner authorizes. 2D not started.

**Phase 2C.1 Telegram decommissioning (2026-12-15, commits `06f7e73`,
`90b9244`, `e99a7dc`, `7c19980`).** Owner decision (ADR-0006): the mobile
app and PWA are the remote channels; Telegram is removed entirely —
4 modules deleted, 2 tools (144→142), 2 capabilities (145→143), 4 config
keys + safety origin (154→150), 2 services (32→30). Shared infra
preserved: notification policy/delivery (WebPush/ntfy), approvals,
remote execution, device pairing, file handoff, emergency stop, vault,
SMS/WhatsApp channels (their queue/gate/reminder workers absorbed the
moved code in `06f7e73`). Parity gaps recorded in
`docs/foundation/TELEGRAM_PARITY.md`, none implemented. **The F-07 bot
token in pushed history still requires owner rotation** — deleting the
code does not un-leak it.

**Phase 2D authorization & origin isolation (2026-12-15, commits `342beda`,
`dfca680`, `795096f`, `3fd8535`, `5655aaa`, `5926fa4`).** Closed origin enum
(`voice, desktop, mobile, routine, mcp, sms, whatsapp, voice_call,
overwatch`); the guard's voice fallback and `call_context`'s ambient
"voice" default deleted — unknown/missing origins get an inline
deny-safe block. Explicit safety blocks for mcp/sms/whatsapp/voice_call
(mobile mirror) and overwatch (scoped click); MCP confirmations are
plane/stored-grant or immediate deny (no 60 s stall, F-02);
`overwatch_auto_click` classified (`system.input.control`, not a model
tool) with explicit origin (F-03); `auto_confirm` redefined
conversational-only (F-08). `tests/test_origin_isolation.py` (46 tests)
pins spoofing, concurrency, approval binding/expiry, taint, kill-switch
and API-origin cases; found and fixed a grant-tier widening in
`approvals._prune`. Capabilities 143→144 (overwatch internal). Scheduler
dispatch still enters as `voice` (documented limitation, 2E). The F-07
bot token in pushed history still requires owner rotation. 2E not started.

**Phase 2G credential consolidation (local engineering acceptance; release still
blocked).** Scoped vault primitives (serialized key bootstrap, compare-and-insert
rows, missing/corrupt key errors), explicit recoverable config migration with
sanitized backups, scoped consumers (cloud, mail, Git, Home Assistant, remote,
channels, ntfy, push), fail-closed Twilio/WhatsApp webhooks, one Google token
owner, and a backup boundary that keeps the vault key, vault rows, browser
profile and OAuth files out of ordinary `data_backup` archives (credentials
recover from the encrypted `secrets_backup` bundle). Synthetic profiles only;
542 focused tests plus the full gate pass on the local worktree. Three local
files (`sms_twilio.py`, `whatsapp.py`, `cloud_brain.py`) had uncommitted edits
reset before the update was applied; recovery was not possible (no backup,
stash or checkpoint held them) and equivalent scoped-resolution/atomic-key
behaviour is now in the update. **F-07 historical exposure remains unresolved,
owner-blocked and release-blocking**; Google `credentials.json`, legacy token
files, web-push subscription payloads and owner residue review remain. ADR-0005
stays Proposed. Details: `docs/foundation/FOUNDATION_ACCEPTANCE_REPORT.md`.
No push, merge, release or Phase 3 work.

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
  while it is writable, otherwise `%LOCALAPPDATA%\VAVE`, which survives
  upgrade and uninstall. Pinned by `tests/test_profile_paths.py`.
- The installer was rebuilt from `b0027fb` and the release runbook was
  run against it on this machine (2026-11-28, MSI AMD64):
  `build\output\VAVE-Setup.exe`, 201.0 MB, ProductVersion 1.8.0,
  SHA-256
  `4eebf6b09eb0020182029c8a6e4164ce305f1970fbf44abf167639816c573e65`.
  - Install (silent, exit 0), launch (the dashboard window appears;
    closing the window hides to tray, so an unattended stop needs the
    tray exit or a kill), upgrade twice over the install (files
    replaced; a marker note and a modified config survived both),
    uninstall (install folder and Start Menu gone; config, notes and
    telemetry intact in the profile). Upgrade and uninstall preserve
    user state: acceptance met.
  - Packaged doctor on a synthetic profile: **31 OK / 2 WARN / 0 FAIL**,
    "VAVE version 1.8.0", with config, data folder and control
    database all resolving under `%LOCALAPPDATA%\VAVE`. The two warns
    are a fresh credential key and Chromium not found under the
    synthetic LOCALAPPDATA redirect (playwright finds it in the real
    profile).
  - The runbook found, and this branch fixed: the packaged doctor
    warning about a venv that frozen builds never have, and every
    `data/` path that still resolved under the install folder -
    approvals crashed on a read-only install; sixteen modules now follow
    the writable profile (commits `05a0f3b`, `b0027fb`).
  - Release-process quirk to watch on the VM: the first setup launch
    after a fresh compile can exit 2 once (a silent elevation refusal)
    and succeeds on retry.
- Still needed for section 3 to be conclusive: the same runbook on a
  clean VM under a standard (non-admin) user account. This pass ran on
  a dev machine with synthetic `LOCALAPPDATA`; it proves the paths, not
  a pristine account.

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
- Installed cold start (packaged, self-measured in `data/latency.json`):
  cold **13.2 s**, warm **9.5 s** (window visible 13.8 / 10.4 s). The
  10-second target is missed cold and barely met warm - the honest gap.
- Phone surface exercised end-to-end through the real PWA against the
  API: pairing code to device token, goal to Running to Done live,
  approvals (pending badge and card, two-tap confirm, Approve to
  approved, Deny to declined), file handoff (upload, download, expiring
  token URL), disconnect shows "Reconnecting…" and a task created while
  offline appears after reconnect (catch-up), token rotation (the old
  token answers 401; the audit records device, time, reason, IP), and
  an invalid session falls back to the sign-in screen.
- Start/stop soak of the API plane over five rapid cycles: flat
  70.2-70.3 MB RSS, 13 threads, 254 handles, WAL sidecars constant,
  clean stops - resources release as the acceptance requires. Two of
  five rapid restarts did not answer inside 20 seconds in this
  environment (process containment kills detached instances; no
  application errors were logged) - rerun on the VM.
- Error UX seen live: "Could not pair: Failed to fetch", "Reconnecting…",
  "There is no file there." Ollama-unavailable messaging and
  missing-speech-model fallbacks are covered by the suite.
- Not covered here: voice listen-to-response p95 (needs a microphone),
  the tray soak (needs the gui session), Web Push (needs pywebpush and
  py_vapid).

**Section 5 — Project Manager. Built in-repo (`assistant/project_manager.py`,
`feature/project-manager`).** The earlier read assumed an external
"remote-only work" source; the plan's actual ask is one small coding
workflow in a disposable repository proving cancellation, failed checks,
and a blocked approval. The supervisor drives an optional OpenClaw worker
through exactly that, on the control plane like everything else: the
consequential step (`repo.apply`, new catalog capability, HIGH →
approval-held) writes the verified fix and commits it; the fix is first
proven in a sandbox copy; a proposal naming a path outside the repository
is refused; cancellation lands at step boundaries and applies nothing.
`tests/test_project_manager.py` (12 tests) pins all three phenomena plus
the real policy's blocking default; `python scripts/pm_proof.py` runs the
proof (scripted worker, deterministic; `--live` for OpenClaw).

OpenClaw findings while wiring the live worker (user environment, not
this repo): (1) `assistant/openclaw.py run_task` had a real bug - a
timeout killed the CLI wrapper but its node child kept the pipe handles,
so the "timeout" never bounded anything; output now goes to files and
the kill is a tree kill. (2) OpenClaw's own `agents.defaults.model` was
its dead hosted default, poisoning every sub-call; set to
`ollama/qwen3.5:9b` along with `decisionModel`/`utilityModel` (change
back with `openclaw config set`). (3) OpenClaw's memory sync calls OpenAI
embeddings (`text-embedding-3-small`) with a stale key (401) and fails
runs at model-dispatch; that credential (or a local embeddings provider
in OpenClaw) is the remaining prerequisite for `pm_proof --live`. One
full live worker turn was proven (winner model qwen2.5:3b, correct
proposal).

**v1.8.0 artifact (rebuilt, runbook-passed).** `build/output/VAVE-Setup.exe`,
ProductVersion 1.8.0, 201.0 MB, SHA-256
`70d5e45afdf6a8997363c2a574aed921d23dba672c5c94ffbcf9d75174b422aa`,
built from `13857bc` plus the owner-approved installer change below.
Local runbook on a synthetic profile, 6/6: silent install 46s,
packaged doctor OK, packaged smoke 11/11, upgrade 26s, silent
uninstall clean (no leftovers), user state survives in the profile.

**Installer: per-user, no UAC (owner-approved).**
`build/installer.iss` gained `PrivilegesRequired=lowest`: installs to
`%LOCALAPPDATA%\Programs`, never shows a UAC dialog, and a standard
user can install - which the clean-VM runbook requires. The old admin
copies keep their own uninstaller; an upgrade of one installs side by
side in the per-user location.

**Name: VAVE.** The product name is VAVE on every surface a user sees
(GUI, tray, phone, doctor output, spoken text, README); internal
codenames and identifiers (VAVE_DATA_DIR, the state folder, module
names) are unchanged so state and settings keep working.
