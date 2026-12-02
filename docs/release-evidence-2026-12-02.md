# Release evidence — VAVE 1.8.0 candidate, 2026-12-02

One recorded pass of the `docs/release.md` gate on the rebuilt candidate.
Everything here was run on the dev box unless a line says otherwise.

## Candidate

| Item | Value |
|---|---|
| Version | 1.8.0 (`pyproject.toml` = `build/installer.iss`, enforced by `check_version.py`) |
| Installer | `build/output/VAVE-Setup.exe`, 208,813,794 bytes (199.1 MiB) |
| Installer SHA-256 | `7a83f456bc33e5036c6f5949cfbbb3532ac9c22b6a6cc134b7b2fbca44dbd84b` |
| Bundle | `dist/VAVE`, 769,976,561 bytes (734 MB) |
| Git commit at build | `59ae813` |

Sizes vs the 2026-11-24 diet: bundle 572 MB → 734 MB, installer 170 → 199 MiB.
Local speech (faster-whisper, CTranslate2, PyAV) is the growth; the FFmpeg
DLLs in `av.libs` are linked into the whisper decoder and are not safe to
prune. The installer stayed under 200 MiB only after runtime state stopped
shipping (below).

## Gate results

| Step | Result |
|---|---|
| Full suite | 2,294 tests, OK |
| Fast suite | 1,771 tests, OK, leak gate silent |
| Packaged doctor | exit 0, zero failed checks |
| Live command | `--text "what time is it" --no-speech` answered with the time |
| Smoke from hostile CWD | 11/11 passed with `logs` blocked in the working directory |
| Phone UI | `/m/` 200, `/m/app.js` 200, `/api/health` 200 |
| Silent install | per-user, no UAC, `Installation process succeeded` |
| Upgrade | marker file and `config.json` in `%LOCALAPPDATA%\VAVE` preserved |
| Uninstall | install tree, Start-menu group and desktop shortcut gone; `%LOCALAPPDATA%\VAVE` preserved |
| Eval gate | **38/40 (95%)** on `qwen2.5:3b`, 2026-12-02; gate is 80% |

Doctor warnings, reviewed: `qwen2.5:7b`/`qwen2.5:14b` were reported missing
because the *defaults* named them while the brain's fallbacks named
`qwen2.5:3b`. Fixed on this candidate: defaults now match the wizard model,
unconfigured tiers are blank, and `switch to fast/smart/deep` uses the
configured names. Also environmental: C: had 10.2 GB free at one point.

## Defects found by this gate and fixed

1. Installed doctor named `PROJECT_ROOT/data` and `PROJECT_ROOT/logs` -
   inside the uninstaller's own tree. Now resolved through `paths.py`.
2. A never-written `config.json` was reported "invalid" and failed the gate
   on a pristine build. It is a first run now.
3. Verification runs the bundle before ISCC, so `config.json` (can carry
   credentials) and `data/` were being packed into `VAVE-Setup.exe`.
   `installer.iss` excludes them and re-adds the shipped walkthroughs.
4. The Telegram singleton lock resolved next to the source tree; it now
   lives beside the control database.

## Eval gate

`python -m assistant.usefulness_eval` on this candidate: **38/40 passed
(95%)** on `qwen2.5:3b`; decisions 38/40, reply shapes 40/40. Per class:
apps 4/4, chains 4/5, conversational 3/3, notes 3/3, phone 2/3, safety 5/5,
system 5/5, time_date 3/3, web 5/5, web_agent 4/4. Recorded in
`data/usefulness_eval.json`.

The two misses are real and small: one phone case got a reply with no tool
call, and the chained note-then-read case answered `read_notes` only. The
class table gives both an address if they recur.

## Flaky-test attribution

`data/test_history.json` (16 runs) shows every recorded failure belongs to
the 2026-12-02 concurrent-edit window or to two fixed defects
(`test_inference_budget` patch seam, `ListenFeedbackTests` against a
half-saved `speech.py`). The three once-failing modules
(`test_chained_tasks`, `test_command_routing`, `test_model_ledger`) pass
5/5 repeat runs. No random race is currently reproducible.

## Not covered here

- Clean-machine VM pass (needs a second machine; this is the dev box).
- First run of `.github/workflows/release.yml` (needs a pushed `v*` tag).
- Real microphone/speaker, phone over Wi-Fi, live Google/Telegram/Home
  Assistant accounts. Local `/m/` 200 is not an end-to-end phone check.