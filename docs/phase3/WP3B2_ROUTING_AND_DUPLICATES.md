# WP-3B.2 — Command Routing, Chains, Routines & Canonical Duplicates (`DEF-11`)

**Date:** 2026-12-25 · **Baseline:** RC2 (`5dbce90`) + local WP-3B.3 / WP-3B.4 · **Status:** Implemented locally (uncommitted)

## 1. Local Command Route Table (`V-02`..`V-35`)

Ordered execution inside `commands.execute_command_detailed()` → `execute_single_command()`:

1. Pre-chain guards: dry-run control (`V-05`), voice interrupt / speak-normal / personality switch, quit (`V-34` boundary), `imagine`/`suppose` hypothetical keep-whole.
2. Chain split (`V-02`, `command_chain.py::split_chain`): splits on `;`, `then`, `and then`; refuses conditionals, self-corrections (`actually`/`instead`/`never mind`/`i meant`), and leading negation + pronoun clauses (`don't delete the file; rename it`). Dependent-step stop policy stops at `STOP_STATUSES` (`NOT_ATTEMPTED` for remaining steps).
3. Deterministic single-step routes: file summary, dry-run pass-through, `_handle_voice_speech_control` (WP-3B.3), teach/point (`V-06`/`V-21`), Netflix continue/cancel (`V-07`/`V-28`), model switch (`V-08`), explain (`V-09`), failure report (`V-10`), brief (`V-11`), undo (`V-12`), connection (`V-13`), schedule (`V-14`), stuck (`V-15`), settings (`V-16`), workspace start (`V-17`), phrase routines (`V-03`/`V-04`), shortcuts (`V-18`), focus (`V-19`), clipboard history (`V-20`), point-choice / guide, folder knowledge (`V-22`), downloads inbox (`V-23`), workspace split (`V-24`), media (`V-25`), window snap (`V-26`), volume (`V-27`), Netflix profile, notes (`V-35`), atomic GUI (`V-29`), read screen (`V-30`), write line (`V-31`), **`open_website` (now BEFORE `handle_app_command`)**, `handle_app_command` (`V-32`), web interact (`V-33`), `youtube_search`, `google_search`, guarded developer commands, calendar/email/swarm/coding workflows, weather/windows/time/date/battery, guarded screenshot/lock/shutdown/restart, and finally `ask_ai` fallback.

## 2. Canonical vs Legacy Duplicate Map (`DEF-11`, no callers deleted)

| Area | Canonical Path | Legacy / Duplicate Path | Status & Disposition |
| --- | --- | --- | --- |
| Website opening | `system_tasks.open_website` (tool + `guard`) | `command_handlers.open_website` (fast path) | Now checked **before** `handle_app_command`; reports failures honestly via `_open_url_safely`. Keep fast-path shim. |
| Calendar | `assistant/workspace/calendar.py` (Workspace gateway) | `assistant/calendar_sync.py` (`commands.py` / `schedule_meeting`) | Legacy route preserved until WP-3F.1 (`DEF-04` demo honesty). |
| Email | `assistant/workspace/gmail.py` (Workspace gateway) | `assistant/email_tasks.py` (IMAP/SMTP) | Coexist; reconcile behind explicit adapter in WP-3F.1. |
| Delegation | `assistant/coding_workflow.py` | `assistant/openclaw.py` (`ask_openclaw`) / unwired `coding_supervisor` (`F-11`) | `run_coding_workflow` guarded; `coding_supervisor` remains unwired (Phase 3E). |
| Feature proposals | `record_capability_gap` (`self_evolution/gaps.py`) | `system_tasks.propose_new_feature` | Both reachable (WP-3B.1); keep shim pending unification. |
| Command execution | `commands.execute_command_detailed()` (`CommandOutcome`) | `execute_command()` / `execute_single_command()` (`bool`) | Legacy bool adapters preserved for callers expecting continue/quit. |

## 3. Routine Authorization Hierarchy & Custom `safety.routine`

- **Scheduled routines (`main.py:417`):** always dispatched under `origin="routine"` via `controller.handle_text_command(command, origin="routine")`.
- **Phrase routines (`command_routines.py::check_routines`):** switch `origin` to `"routine"` (bounded `MAX_REPLAY_DEPTH=3`), check cancellation before each step (now records `ActionStatus.CANCELLED`), and stop at the first unhandled step or `STOP_STATUSES`.
- **Mandatory safeguards that even custom `safety.routine` cannot bypass:**
  1. Emergency kill switch (`_kill_switch`).
  2. Hard-deny invariants (`_is_hard_denied`: protected config/secret/code reads & writes, catastrophic shell wipes, protected `update_setting` keys).
  3. Taint confirmation (`call_context.is_tainted()`).
- **Fixed in WP-3B.2:** 5 previously unguarded command routes (`take_screenshot`, `lock_laptop`, `git_auto_commit_and_push`, `deep_test_project`, `scrape_project_ideas`) now route through `guard.call(...)`, closing bypasses even under the shipped deny-safe default `safety.routine`.
- **Owner security decision flagged (config untouched):** Your local `config.json` explicitly sets `safety.routine = {allow_safe: true, allow_sensitive: true, allow_destructive: true, confirm_sensitive: false, confirm_destructive: false}`. Per policy, explicit operator config is preserved (and pinned by `test_security.py` and `test_safety_hardening.py`). **Recommendation:** set `allow_destructive: false` and `confirm_destructive: true` in your personal `config.json` for unattended routine safety.

## 4. Contextual Follow-Ups (Deferred Larger Scope to Phase 3E)

- **Fixed locally:** `handle_app_command()` no longer launches/closes pronouns or relative phrases (`"open it"`, `"close that"`, `"open the previous project"`, `"use the other browser"`).
- **Deferred to Phase 3E:** full multi-turn entity/project/target resolution (`"do the same thing again"`, `"save it there"`, `"run its tests"` with session-scoped authorization checks).
