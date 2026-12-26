# Root Cause Register - Phase 3A.1 (corrected)

> **ALINA follow-up, 2026-12-24.** Counts below describe the historical audit. [Current matrix](FEATURE_HEALTH_MATRIX.md) and [report](../ALINA_REPORT.md) supersede them. The 463 registry entries plus four matrix additions give 467 rows. Current tests mention all but 20 tool names. Exact guarded voice controls exist for T-038, T-039, T-043 and T-044. Three tools still lack demonstrated product routes. F-07 remains open. R-23 reproduced in a Tk harness with a zero deadline. A distinct `EVENT_CONFIRM_EXPIRED` now retires the stale card on the next poll. Late resolution fails and cancellation still denies. R-22 remains source-blocked.

**Audit date:** 2026-12-23 · **Branch:** `deepai-code/stabilization-baseline` · **HEAD:** `5ab6358`

This register defines the defects (`DEF-01`..`DEF-20`) and root causes (`RC-01`..`RC-12`) used in
`FEATURE_HEALTH_MATRIX.md`. Row counts are computed from the corrected matrix by
`scripts/phase3_audit.py --check`; one row can link to several defects. Existing references
(`F-07`, `F-09`, `F-11`, `F-12`, `D-01`..`D-15`, `2H-09`..`2H-14`) are preserved. No deferred
release blocker is closed here.

Phase 3A.1 changes: **DEF-20** (self-evolution fail-open on a config read error) is new. The
review's proposed approval request/resolution race is **rejected with evidence**: the broker
timeout, late-resolve and concurrent-resolve behaviour is already pinned by
`tests/test_approvals.py::ConfirmationRacePhase2HTests` (3 tests, green in the gate), including
"no spurious `EVENT_CONFIRM_RESOLVED` after timeout" and "late resolve cannot duplicate the
record". Only the GUI card's lifetime after a timeout is unobserved; that is a verification item
in WP-3B.0A, not a defect. DEF-05, DEF-08, DEF-10, DEF-12, DEF-15
and DEF-18 are corrected against source. DEF-05 now names all six credential-bearing bare callers.
DEF-08 no longer claims a browser TLS problem. DEF-12 records that webhook signatures are verified.

## 1. Defect priority summary

| Priority | Defects | Count |
|---|---|---:|
| P0 | DEF-01, DEF-02 | 2 |
| P1 | DEF-03, DEF-04, DEF-05, DEF-06 | 4 |
| P2 | DEF-07..DEF-16, DEF-20 | 11 |
| P3 | DEF-17, DEF-18, DEF-19 | 3 |
| **Total** | | **20** |

Row-level priority roll-up from `FEATURE_HEALTH_MATRIX.md`: P0 = 15 rows, P1 = 75 rows, P2 = 84 rows, P3 = 11 rows, none = 276 rows (total 461).

## 2. Defect register

| ID | Pri | Title | Evidence (static / read-only / gate) | Rows | Root cause | Fix WP |
|---|---|---|---:|---|---|---|
| DEF-01 | P0 | Leaked credentials in pushed history (`F-07`, `2H-09`) | Phase 2H acceptance report: owner Telegram token, email and cloud keys were committed and pushed in history; rotation not evidenced. Audit did not read secret values. | 14 | RC-06 | WP-3H.4 |
| DEF-02 | P0 | Owner credential/profile migration and rotation incomplete (`2H-10`) | `2H-10` outstanding; `doctor_selftest.check_shared_config_secrets()` returns `WARN`, not `FAIL`; live profile not migrated to vault. | 6 | RC-06 | WP-3H.4 |
| DEF-03 | P1 | Tool selection and reachability gap | 16 schema tools are never offered by the static selector; 7 have no product call path. `CORE_TOOL_NAMES` has **13** entries while `MAX_TOOLS_PER_CALL = 12` (`assistant/tool_groups.py:271,307`), so the core set can never be offered whole. Probes: `select_tools("run terminal command dir")` returns 12 core desktop tools without `run_terminal_command`; `"start overwatch and click continue"` returns no overwatch tool. Names live in `tool_groups.py`/`tool_registry.py`; dispatch mapping is in `tool_registry.py`. A name-only probe misses for all 142 tools and is **not** evidence of unreachability. | 32 | RC-01 | WP-3B.1 |
| DEF-04 | P1 | Mock/demo Google Workspace responses presented as real | Disconnected workspace: `gmail.summarize_emails` and `calendar.format_upcoming_events_summary` return fake demo content; `create_calendar_event`, `create_google_doc`, `create_google_slides` return fake success without a demo flag; `draft_email`/`send_email` add `[Demo Mode]`; Drive fallback unlabelled. `demo_commands_enabled` is checked only in `gui/app.py`. README §15 claims "Nothing claims work that did not happen unless you explicitly turn the demo on." | 24 | RC-02 | WP-3F.1 |
| DEF-05 | P1 | Credential-bearing bare `urllib` calls can follow redirects **(code hardened in WP-3B.0B / RC2)** | Originally 6 callers added credential headers to bare `urlopen` (`github_agent.py`, `gitlab_agent.py`, `home.py`, `remote.py`, `channels/sms_twilio.py`, `channels/whatsapp.py`); scan also identified `control/agent_auth.py::_post_json` (grant secrets). All 7 now route through `web_api.open_checked()` with `block_downgrade=True`, `reject_cross_origin_credentials=True`, effective-port check, `allowed_hosts`, bounded redirect loops, `unredirected_hdrs` stripping, and `sanitize_http_error()`. Covered by `tests/test_redirect_credentials.py`; live provider verification remains in WP-3H.2. | 18 | RC-06 | WP-3B.0B |
| DEF-06 | P1 | Live external accounts and providers unverified | Google, GitHub/GitLab, Home Assistant, cloud model and push paths are exercised only with mocks or are owner-blocked. `2H-12` is open; no live proof exists. | 11 | RC-04 | WP-3H.2 |
| DEF-07 | P2 | Live desktop, hardware and local-model paths unverified | 3 named live tests are skipped (live model title choice, two real-window Notepad tests). UI Automation, OCR/VLM, microphone/wake word, local Ollama, Overwatch clicks and installer need an idle interactive desktop or hardware (`2H-13`). | 11 | RC-04 | WP-3H.3 |
| DEF-08 | P2 | Browser automation bounded behaviour **(hardened in WP-3C.1, uncommitted)** | `find()` now rejects empty/ambiguous targets with structured candidates (`AmbiguousElementError`); `elements(query, offset, limit)` exposes truncation over `MAX_SCAN_ELEMENTS=400` (`MAX_ELEMENTS=60` default window); `_fill_control()` supports select/checkbox/radio/date/number/restricted file inputs with verification and no auto-submit; `click()` removed `force=True`/JS fallbacks; `_BrowserThread.call()` polls caller cancellation; `_validate_browser_url()` blocks non-HTTP schemes and metadata hosts with `ignore_https_errors=False`; `looks_like_login()` eliminates header-link false positives; `SiteMemory` rejects credential notes and frames hints as advisory. Covered by `tests/test_wp3c1_browser_reliability.py` + `tests/test_web_probes.py` (10/10). Live public-page verification stays in WP-3H.2/3H.3. | 19 | RC-03 | WP-3C.1 |
| DEF-09 | P2 | External/blocked surface concentration without a rehearsable acceptance path | 51 rows are BLOCKED BY ENVIRONMENT or BY OWNER ACTION. Each is classified honestly, but there is no single scripted acceptance replay; the blocked state hides regressions. | 51 | RC-04 | WP-3H.2 |
| DEF-10 | P2 | Test blind spots for tools and modules | 24 tools have zero direct test-name mention (list in `TEST_COVERAGE_GAPS.md`). In addition, 128 matrix rows were previously VERIFIED WORKING on a test-module **mention** with no behavioural assertion; they are now UNVERIFIED (E1). | 27 | RC-09 | WP-3H.1 |
| DEF-11 | P2 | Duplicate and legacy execution paths **(mapped & routing-hardened in WP-3B.2 / RC3)** | Canonical vs legacy map recorded in `docs/phase3/WP3B2_ROUTING_AND_DUPLICATES.md` without deleting callers (`calendar_sync`, `email_tasks`, `ask_openclaw`, `propose_new_feature`, `open_website`, unwired `coding_supervisor` `F-11`). `open_website` now runs before `handle_app_command` with truthful failure reporting; 5 unguarded command routes now go through `guard.call()`; `command_routines.py` prevents restricted origins from escalating into `origin="routine"`. | 12 | RC-05 | WP-3B.2 |
| DEF-12 | P2 | Webhook idempotency and reminder routing gaps | **Correction:** provider authentication is implemented and tested: Twilio `X-Twilio-Signature` (`app.py:548-561`), WhatsApp `X-Hub-Signature-256` (`app.py:563-582`) and the `hub.verify_token` handshake (`app.py:613-615`), covered by `test_channels`. The real gap is duplicate delivery: no `MessageSid`/event id idempotency, so a retried webhook can act twice. Reminders are wired only to chat adapters. | 12 | RC-10 | WP-3F.3 |
| DEF-13 | P2 | Plaintext push subscriptions and local secret residue | Web Push subscriptions stored in plaintext; `credentials.json` in repo root; legacy `token*.json`; Phase 2H `F-09` partial for non-config stores. | 6 | RC-06 | WP-3F.4 |
| DEF-14 | P2 | Mobile/remote parity gaps (`TELEGRAM_PARITY` §3) | Gaps 1-8: remote tap/scroll, photo vision, voice note, family/guest roles, reminders UI, mobile gap approval, RN kill verification, digest/policy UI. RN app has no gate tests; live phone/push/TLS unproven. | 11 | RC-07 | WP-3G.3 |
| DEF-15 | P2 | Skipped/flaky test history and gate transparency | 3 exact skips remain (DEF-07). Phase 2H reported `OK (skipped=3)` twice on `bba97a1`. **Correction:** there is no persistent skip-telemetry store; `data/test_history.json` is generated owner data and was polluted during Phase 3A by an invalid env-flag run, so it is not evidence. Skip reasons live only in test code. | 2 | RC-09 | WP-3H.1 |
| DEF-16 | P2 | Self-evolution freeze is opt-in, not default-off (`D-11`) **(fixed in WP-3B.3 / RC3)** | Owner approved `DEF-16`: `DEFAULT_CONFIG["self_evolution_enabled"]` is now `False` in `assistant/config_defaults.py`. Owner's `config.json` (which explicitly sets `true`) was untouched. `tests/test_self_evolution.py` and `tests/test_dry_run.py` explicitly opt into `VAVE_DISABLE_SELF_MODIFICATION=0` where testing enabled paths. Verified by `tests/test_wp3b4_execution_contracts.py` and full isolated strict gate (`3,400` tests, exit `0`). | 4 | RC-11 | WP-3B.3 |
| DEF-17 | P3 | Local API documentation/openapi exposure and localhost trust defaults | `OPEN_PATHS` includes `/docs`, `/redoc`, `/openapi.json`; defaults `api_host=127.0.0.1`, `api_trust_localhost=True`. Low risk on loopback. | 7 | RC-11 | WP-3G.2 |
| DEF-18 | P3 | Documentation drift against source | `tool_usage_report.py` docstring says "138 entries/49 capabilities"; `AGENTS.md` says "roughly 57 registered functions"; registry says "~20 scored requests" while `usefulness_eval.CASES` has **40** (pinned by `test_usefulness_palette_latency`); registry appendix says "235 test files" vs 236 at HEAD. | 3 | RC-08 | WP-3H.1 |
| DEF-19 | P3 | JSON store schema/version residual (`F-09`) | Several JSON stores lack an explicit schema/version migration path; SQLite control store and config contract are covered. | 2 | RC-05 | WP-3F.4 |
| DEF-20 | P2 | Self-evolution fail-open on config read error **(fixed in WP-3B.3 / RC3)** | `self_evolution/auto_implementer.py::self_modification_disabled()` now fails closed on missing config (without auto-creating it), malformed JSON, backup/default fallback, `local.config` read errors, omitted key, non-boolean values, validation issues, and any read exception. `VAVE_DISABLE_SELF_MODIFICATION=1` always wins; `=0` remains the explicit process override. Verified by `tests/test_wp3b3_config_controls.py` (`13/13 OK`) and full isolated strict gate (`3,388` tests, exit `0`). | 2 | RC-12 | WP-3B.3 |
| DEF-21 | P1 | Legacy dict adapter marks negative `status` and `{"ok": "false"}` as `SUCCEEDED` **(reproduced & fixed, uncommitted)** | `assistant/execution_result.py::_from_dict()` now rejects negative `status` (`failed`/`failure`/`error`/`errored`) ahead of `ok` and validates `ok` strictly (malformed → `UNCERTAIN`). Regression: `tests/test_cross_system_addendum.py::ExecutionResultContractTests`. | 22 | RC-05 | WP-3B.4 |
| DEF-22 | P1 | Browser error strings adapted as `SUCCEEDED` **(reproduced & fixed, uncommitted)** | `assistant/browser/actions.py` returned plain strings for missing/ambiguous/stale/blocked/timeout/refused outcomes. Now returns `BrowserToolText(str)` carrying canonical `.action_result: ActionResult` consumed directly by `execution_result.from_legacy()` without error-prefix hacks. Regression: `tests/test_cross_system_addendum.py::BrowserStructuredResultTests`. | 15 | RC-03 | WP-3C.1 |
| DEF-23 | P1 | `guard.call()` emits `tool_call_success` when a returned value reports failure **(reproduced & fixed, uncommitted)** | `assistant/guard.py::call()` now evaluates `_record_action()` before appending the audit event and maps non-succeeded `ActionStatus` values to truthful events (`tool_call_error`, `tool_call_denied`, `tool_call_pending_approval`, `tool_call_cancelled`, `tool_call_uncertain`, `tool_call_simulated`) plus `verification`. Regression: `tests/test_cross_system_addendum.py::GuardAuditAccuracyTests`. | 22 | RC-05 | WP-3B.4 |
| DEF-24 | P1 | `_redact_text()` returns unsanitized raw text on exception **(source-confirmed & fixed, uncommitted)** | `assistant/execution_result.py::_redact_text()` previously returned `raw` on any exception; now fails closed to `"[redacted: redaction failed]"`. Regression: `tests/test_cross_system_addendum.py::test_redaction_failure_never_returns_unsanitized_secret`. | 22 | RC-06 | WP-3B.4 |
| DEF-25 | P2 | `command_chain.split_chain()` splits inside quoted literals and paths **(reproduced & fixed, uncommitted)** | `assistant/command_chain.py` now parses unquoted delimiters only (respecting `'`, `"`, backslash escapes, and `;` inside paths). Regression: `tests/test_cross_system_addendum.py::CommandChainQuoteTests`. | 17 | RC-05 | WP-3B.2 |
| DEF-26 | P1 | `cloud_plan.execute()` treats returned failures as `ok=True`; `parse()` drops invalid prerequisites **(source-confirmed, deferred)** | `assistant/cloud_plan.py:43-71,120-146`: `execute()` sets `"ok": True` without checking returned `ActionResult`/`{"ok": False}`, and `parse()` silently skips invalid items while retaining dependent later steps. Assigned to `WP-3E.1`. | 18 | RC-05 | WP-3E.1 |
| DEF-27 | P1 | `ai_brain.py` sensitivity check fails open on exception **(source-confirmed, deferred)** | `assistant/ai_brain.py:433-447`: if `select_cloud_options()` raises, `_sensitive_turn` remains `False` instead of failing closed to local Ollama. Assigned to `WP-3E.1`. | 18 | RC-12 | WP-3E.1 |
| DEF-28 | P2 | Cloudflare Neuron budget reservation under concurrency/retries/restarts **(source-inspection risk, deferred)** | `assistant/cloud_usage.py:399-461,541-606,685-735`: requires explicit conservative pre-call reservation, concurrent-reservation, retry, and restart-persistence audit/tests. Assigned to `WP-3E.1`. | 18 | RC-04 | WP-3E.1 |
| DEF-29 | P2 | `control/executor.py` collects `fb_effects` without ambiguity handling **(fixed in WP-3C.2, uncommitted)** | `assistant/control/executor.py:572-645`: `_try_fallback_branch()` now invokes `_ambiguous_failure(task_id, step, fb_effects)` on exception or `not res.ok`, and caller returns without overwriting the ambiguous-failure detail. Regression in `tests/test_wp3c2_desktop_reliability.py`. | 19 | RC-05 | WP-3E.4 / WP-3C.2 |

## 3. Root causes

| ID | Root cause | Defects | Rows | Fix WP | Risk |
|---|---|---|---:|---|---|
| RC-01 | Static selector groups/keywords and a 12-tool cap were never reconciled with the registered tool set. | DEF-03 | 32 | WP-3B.1 | Selection changes can crowd the cap; protect with must/must-not goldens. |
| RC-02 | Demo fallbacks live inside integration modules, not behind the demo gate. | DEF-04 | 24 | WP-3F.1 | Labelling changes are low risk; removing fake success needs tests. |
| RC-03 | Browser session assumptions (60-element cap, partial-match fallback, UI-oriented fill) were never revisited. | DEF-08 | 19 | WP-3C.1 | Medium: 14 browser tools and web-interact commands depend on it. |
| RC-04 | Live-proof debt accumulated behind mock tests and open owner tasks (`2H-12`, `2H-13`). | DEF-06, DEF-07, DEF-09 | 51 blocked rows | WP-3H.2, WP-3H.3, WP-3H.4 | No code change; converts blocked/untested into evidence. |
| RC-05 | Feature accretion left duplicate/legacy paths and unwired modules with no canonical owner. | DEF-11, DEF-19 | 12 + 2 | WP-3B.2, WP-3F.4 | Choose canonical path with shims; do not delete. |
| RC-06 | Credential/network residue: history leak, incomplete vault cutover, six bare `urlopen` callers, plaintext push subscriptions. | DEF-01, DEF-02, DEF-05, DEF-13 | 18 | WP-3B.0B, WP-3F.4, WP-3H.4 | Owner-gated for rotation; redirect code risk is low. |
| RC-07 | Mobile/remote parity drifted while Telegram was decommissioned. | DEF-14 | 11 | WP-3G.3 | Needs live phone/TLS proof. |
| RC-08 | Documentation counts were not regenerated from source. | DEF-18 | 3 | WP-3H.1 | Low risk. |
| RC-09 | Tests were written per module; registry/risk tests mention tools without asserting behaviour, and 24 tools have no test. | DEF-10, DEF-15 | 27 | WP-3H.1, WP-3H.3 | Test-only risk unless it exposes real bugs. |
| RC-10 | Webhook protocol hardening deferred with `2H-14`; signatures exist but idempotency does not. | DEF-12 | 12 | WP-3F.3 | Medium risk to channel adapters; Telegram stays decommissioned. |
| RC-11 | Security/config defaults (self-evolution default on, localhost trust, open API docs) survived stabilization. | DEF-16, DEF-17 | 4 + 7 | WP-3B.3, WP-3G.2 | Low regression risk. |
| RC-12 | Capability gates read a preference and treat any read failure as "enabled". | DEF-20 | 2 | WP-3B.3 | Fail-closed change; test the exception path. |

## 4. Repair ordering logic

1. **Owner action first (`DEF-01`, `DEF-02`):** owner rotates `F-07` secrets, runs the 2G migration
   and confirms doctor checks. Tracked as `2H-09`, `2H-10` and WP-3H.4. No agent code change.
2. **Approval verification (WP-3B.0A)** first: the broker lifecycle is already covered by
   `ConfirmationRacePhase2HTests`; the remaining work is to observe the GUI card after a timeout
   and close the card on a terminal event only if that observation shows it outlives its request.
3. **Credential redirect hardening (`DEF-05`) in WP-3B.0B** - small, local, no owner input.
4. **Core routing (`DEF-03`) in WP-3B.1**, then execution integrity (WP-3B.4) and self-evolution
   safeguards (`DEF-20`, WP-3B.3), then routing/duplicates (WP-3B.2).
5. **Trust and reliability (`DEF-04`, `DEF-08`)** in 3F.1/3C.1 after selection is stable.
6. **Evidence closure (`DEF-06`, `DEF-07`, `DEF-09`, `DEF-10`, `DEF-15`)** runs continuously from 3H.
7. **Hygiene (`DEF-14`, `DEF-16`..`DEF-19`)** last, except the small default changes in 3B.3.
