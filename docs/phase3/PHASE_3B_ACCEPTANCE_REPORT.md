# Phase 3B Consolidated Acceptance Report (`RC3`)

**Date:** 2026-12-26  
**Previous remote checkpoint (RC2):** `origin/feature/alina-stabilization-rc2` @ `5dbce90`  
**Target checkpoint branch (RC3):** `origin/feature/alina-core-stabilization-rc3`  
**Base branch:** `deepai-code/stabilization-baseline`  
**Owner config (`config.json`):** Untouched (SHA-256 `b0bc0f15…ea0942`)  
**Cloud defaults (fresh install):** `cloud_brain_enabled: false`, `cloud_zero_cost_only: true`  
**Voice experimentation:** Frozen (no new TTS experiments)  
**Phase 3C status:** **Not started**

## 1. Work Package Reconciliation

| WP | Scope | Defects | Status | Automated Evidence |
|---|---|---|---|---|
| WP-3B.0A | Approval lifecycle verification & GUI expiry separation (`EVENT_CONFIRM_EXPIRED`) | R-23 | Accepted in RC2 | `tests/test_approvals.py::ConfirmationRacePhase2HTests` + card poll expiry test |
| WP-3B.0B | Credential-bearing HTTP redirect hardening across 7 callers (`open_checked`) | DEF-05 | Accepted in RC2 | `tests/test_redirect_credentials.py` (14/14 OK, loopback + synthetic creds) |
| WP-3B.1 | Tool registry, selection & reachability (`142/142`, schema fix, audit drift gate) | DEF-03 | Accepted in RC2 | `tests/test_wp3b1_reachability.py` (8/8 OK); probes `1/19 → 19/19`; `phase3_audit.py --check` |
| WP-3B.2 | Command routing, chains, shortcuts, routines & 5 guarded command routes + origin-escalation fix | DEF-11 | Accepted in RC3 | `tests/test_wp3b2_routing_chains_routines.py` (10/10 OK), `test_routine_replay_outcomes`, `test_routines_and_workspace` |
| WP-3B.3 | Settings/config integrity, fail-closed self-evolution, default-off `DEF-16`, local mute policy, atomic transfer | DEF-16, DEF-20 | Accepted in RC3 | `tests/test_wp3b3_config_controls.py` (13/13 OK), `test_config_contract`, `test_self_evolution`, `test_dry_run` |
| WP-3B.4 | Canonical execution outcomes (`ActionResult` / `CommandOutcome`), timeout-as-uncertain & audit secret redaction | P-27 | Accepted in RC3 | `tests/test_wp3b4_execution_contracts.py` (8/8 OK), `test_execution_result*`, `test_command_outcomes` |

## 2. Key Before / After Changes

- **Self-evolution (`DEF-20`, `DEF-16`):** `self_modification_disabled()` used to fail open on read/validation errors and default `self_evolution_enabled` to `True`. It now fails closed without auto-creating missing config, honors `VAVE_DISABLE_SELF_MODIFICATION=1` unconditionally, and defaults fresh installs to `False` (`assistant/config_defaults.py`). Owner `config.json` remains untouched.
- **Voice & speech controls (Owner Decision 2):** Generic NL voice/speech toggles were expanded with negation/meta/status exclusions and strict persistence truthfulness. Local untainted `voice`/`desktop` requests to disable speech or mute the mic run immediately without confirmation; remote, mobile, background, unknown, and tainted origins stay gated by `DESTRUCTIVE_TOOLS`.
- **Protected settings & transfer:** `guard._is_hard_denied("update_setting", ...)` blocks safety, overwatch, self-evolution, cloud/privacy, API/TLS/TTL, remote, file-share, wake-phrase, and credential/local keys. `settings_transfer.py` excludes non-transferable authority keys and applies imports atomically under `_write_lock()`.
- **Execution outcomes (`P-27`):** `assistant/execution_result.py` maps real failure/cancelled/approval/timeout phrases, dict/agent statuses, and `TimeoutError`/`TimeoutExpired` → `ActionStatus.UNCERTAIN` with secret redaction across `_summary_of()`, `from_exception()`, and `guard.py` audit logs. No competing abstractions or new enum values were added.
- **Routing, chains, shortcuts & guards (`WP-3B.2`):**
  - `open_website` runs before `handle_app_command`; `_open_url_safely()` reports real `webbrowser.open()` failures/False.
  - `handle_app_command` excludes pronouns; `google_search` excludes local/personal search hints.
  - `command_chain.split_chain()` preserves self-corrections and leading negation+pronoun clauses.
  - `command_shortcuts.py` enforces `MAX_SHORTCUT_DEPTH=3`, routes through `execute_command_detailed()`, and propagates `_QuitRoutine`.
  - `command_routines.py` checks cancellation before each step (`ActionStatus.CANCELLED`) **and preserves restricted outer origins** (`mobile`, `mcp`, `sms`, `whatsapp`, `overwatch`, `""`, etc.) instead of widening into `origin="routine"` (RC3 cross-package fix). Only local interactive origins (`voice`, `desktop`, `routine`) transition to `"routine"`.
  - Five previously unguarded routes (`take_screenshot`, `lock_laptop`, `git_auto_commit_and_push`, `deep_test_project`, `scrape_project_ideas`) now call `guard.call()`.
- **Development infrastructure:** 10 compact workspace skills under `.agents/skills/` (750–1,172 bytes each, zero embedded credentials or host-specific paths) and pure-stdlib `scripts/dev.py` (11 commands, external cache, secret redaction, `tests/test_dev_cli.py` 4/4 OK).

## 3. Security & Configuration Verification

- Default and custom `safety.routine` fixtures tested: hard-deny invariants, taint confirmation, and kill-switch enforcement hold regardless of permissive operator `safety.routine` rules.
- Nested/phrase routine origin escalation closed: restricted/untrusted callers (`mobile`, `mcp`, `sms`, `whatsapp`, `overwatch`, `""`) remain pinned to their outer origin even if `safety.routine` permits destructive actions.
- `auto_confirm=True` inside `command_routines.py` remains conversational only (Phase 2D / F-08); `guard.call()` enforces authorization from `call_context.get_origin()`.
- `coding_workflow.py:1065` invokes `git_auto_commit_and_push(push=False)` inside `run_coding_workflow`, which is itself a `DESTRUCTIVE_TOOLS` guarded tool.
- **`F-07` (`DEF-01` / `DEF-02`, P0) remains explicitly OPEN.** Production deployment is not approved until owner rotation and live vault migration complete.
- **Recommended owner action (local `config.json`, NOT applied automatically):** review `safety.routine`, which currently grants `allow_destructive: true, confirm_destructive: false` locally. Shipped defaults remain deny-safe (`allow_sensitive: false, allow_destructive: false, confirm_sensitive: true, confirm_destructive: true`).

## 4. Capability Health Summary (Honest Classification)

Not all registered capabilities are operational or end-to-end verified. Latest reconciled matrix (`scripts/phase3_audit.py --check` / `python -m assistant.capability_sheet --check`):
- **467** matrix rows across **96** capability families
- **Evidence tiers:** `E0=14`, `E1=153`, `E2=237`, `E3=63`, `E4=0`
- **Statuses:** `229` VERIFIED WORKING, `114` UNVERIFIED, `49` BLOCKED BY OWNER ACTION, `38` BLOCKED BY ENVIRONMENT, `29` PARTIALLY WORKING, `5` DECOMMISSIONED, `3` BROKEN

## 5. Remaining Legacy Adapters, Flaky Tests & Unverified Live Items

- **Mapped legacy adapters (`DEF-11`, preserved without deletion):** `calendar_sync`, `email_tasks`, `ask_openclaw`, `propose_new_feature`, `open_website`, and unwired `coding_supervisor` (`F-11`). Details in [WP3B2_ROUTING_AND_DUPLICATES.md](WP3B2_ROUTING_AND_DUPLICATES.md).
- **Previously observed intermittent/flaky test notes (all passed in latest run):** `test_approved_gap_stays_approved_during_rehearsal` (fixed by explicit opt-in after `DEF-16`), `test_no_new_bare_except_pass_handlers`, `test_no_except_exception_is_silently_passed`, `test_natural_language_voice_commands_and_exclusions`.
- **Skipped tests (3, environment-gated):** Netflix live model selection test and two interactive-desktop Notepad workflow tests.
- **Unverified live capabilities (WP-3H.2 / WP-3H.3):** real microphone/wake-word/TTS acoustic delivery, interactive GUI/Notepad/UIA actions, live Chromium flows, external account OAuth/Google Workspace, push delivery, Tailscale/mobile pairing, and live provider redirect verification.

## 6. Automated Acceptance Evidence

Pre-RC3-commit full isolated strict-warnings gate (2026-12-25): `3,409` tests in `1146.237s`, `OK (skipped=3)`, exit `0`, `real config unchanged: True`.  
Clean-worktree RC3 candidate gate (post-commit, including the `command_routines.py` origin-preservation fix and regression test) is executed on the committed RC3 SHA in an isolated disposable worktree and recorded in the RC3 final report.

## 7. Open Owner Actions & Phase 3C Prerequisites

- **Owner actions (not closed by RC3):**
  1. `F-07` (`DEF-01` / `2H-09`): rotate leaked credentials from pushed history and confirm revocation.
  2. `DEF-02` (`2H-10`): back up profile and complete live vault migration.
  3. Review local `config.json` custom `safety.routine` (and explicit `self_evolution_enabled: true`).
  4. `F-09` (`DEF-13` / `DEF-19`): plaintext push subscription / JSON residue decisions.
  5. `F-11`: decide disposition of unwired `coding_supervisor`.
- **Phase 3C prerequisites (met after RC3 clean-worktree gate passes):**
  - Clean committed RC3 baseline pushed to `origin/feature/alina-core-stabilization-rc3`.
  - Next package scope: **`WP-3C.1 — Browser & Web Access`** (`DEF-08`: element cap/matching, `_fill_text` select/checkbox/radio/file, `_BrowserThread` cancel/timeout, tests for all 14 browser tools including `browser_press`, login heuristic/site memory).
