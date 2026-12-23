# Root Cause Register — Phase 3A

**Audit date:** 2026-12-23 · **Branch:** `deepai-code/stabilization-baseline` · **HEAD:** `a2b4ba1` · **Code candidate:** `bba97a1`

This register defines the 19 defects (`DEF-01`..`DEF-19`) and 11 shared root causes (`RC-01`..`RC-11`) used in
`FEATURE_HEALTH_MATRIX.md`. Row counts are the number of matrix rows linked to the defect (one row can link
to several defects). Existing references (`F-07`, `F-09`, `F-11`, `F-12`, `D-01`..`D-15`, `2H-09`..`2H-14`)
are preserved unchanged; no deferred release blocker is closed here.

## 1. Defect priority summary

| Priority | Defects | Count |
|---|---|---:|
| P0 | DEF-01, DEF-02 | 2 |
| P1 | DEF-03, DEF-04, DEF-05, DEF-06 | 4 |
| P2 | DEF-07, DEF-08, DEF-09, DEF-10, DEF-11, DEF-12, DEF-13, DEF-14, DEF-15, DEF-16 | 10 |
| P3 | DEF-17, DEF-18, DEF-19 | 3 |
| **Total** | | **19** |

Row-level priority roll-up from `FEATURE_HEALTH_MATRIX.md`: P0 = 15 rows, P1 = 75 rows, P2 = 84 rows,
P3 = 11 rows, no defect = 276 rows (total 461). A row takes the highest priority of any defect linked to it.

## 2. Defect register

| ID | Pri | Title | Evidence (static / read-only / gate) | Rows | Root cause | Fix WP |
|---|---|---|---:|---|---|---|
| DEF-01 | P0 | Leaked credentials in pushed history (`F-07`, `2H-09`) | Phase 2H acceptance report and `docs/foundation/PHASE_2H_TODO.md`: owner Telegram token, email and cloud keys were committed and pushed in history; rotation has not been evidenced. Audit did not read secret values. | 14 | RC-06 | WP-3H.4 |
| DEF-02 | P0 | Owner credential/profile migration and rotation incomplete (`2H-10`) | `2H-10` outstanding; `doctor_selftest.check_shared_config_secrets()` returns `WARN`, not `FAIL`; owner live profile not migrated to vault (`P-28` tests exist, live cutover not run). | 6 | RC-06 | WP-3H.4 |
| DEF-03 | P1 | Tool selection and reachability gap | Static analysis: 16 schema tools are never offered by the static selector — `disable_speech_output`, `disable_voice_input`, `enable_speech_output`, `enable_voice_input`, `export_to_google_drive`, `move_mouse`, `open_website`, `propose_new_feature`, `provide_morning_briefing`, `scrape_project_ideas`, `semantic_search_google_drive`, `start_overwatch`, `stop_overwatch`, `sync_google_drive`, `update_setting`, `write_to_screen_line`. Seven have no product call path at all (4 toggles, start/stop_overwatch, `propose_new_feature`); the other nine are reachable only via voice/API/GUI wrappers. `select_tools("run terminal command dir")` and `"open a terminal and run python --version"` return 12 core desktop tools, no `run_terminal_command`; `"start overwatch and click continue"` returns no overwatch tool. `tool_registry.py` contains only the dispatch mapping for each unreachable name. | 32 | RC-01 | WP-3B.1 |
| DEF-04 | P1 | Mock/demo Google Workspace responses presented as real | In a disconnected workspace (`is_workspace_live()` False): `gmail.summarize_emails(2)` prints "You have 2 unread email(s)" with fake `team@hackwave.dev` mail; `calendar.format_upcoming_events_summary(2)` returns fake "Hackwave Demo Presentation"/"Architecture Review Sync"; `calendar.create_calendar_event` returns `{status:'confirmed'}` fake without a demo flag; `docs_sheets.create_google_doc` returns a fake link without a demo flag; `slides.create_google_slides` has `live: False`; `draft_email`/`send_email` have `demo: True` + `[Demo Mode]` notice; `search_drive` fallback unlabeled; `drive.read_drive_file` returns "File content simulated for demo." `demo_commands_enabled` default False is gated only at `gui/app.py:811`, not in Google mocks. README lines 212–215 claim "Nothing claims work that did not happen unless you explicitly turn the demo on." API routes `_google_payload` add a notice (`docs/google.md:138`) and GUI shows Demo mode, but tool wrappers bypass gateway labelling. | 24 | RC-02 | WP-3F.1 |
| DEF-05 | P1 | Unsafe redirect handling in bare `urllib` calls | Bare `urllib.request.urlopen` in `github_agent.py:65-73`, `gitlab_agent.py:68-75`, `home.py:85-91`, `remote.py:107-115` can follow redirects to another host while carrying authorization headers. `web_api.py:68 _CheckedRedirectHandler` and Cloud Brain `_CloudRedirectHandler` are hardened; these four are not. | 18 | RC-06 | WP-3F.2 |
| DEF-06 | P1 | Live external accounts and providers unverified | All Google (Gmail/Drive/Calendar/Docs/Slides), GitHub/GitLab, Home Assistant, cloud model and push paths are exercised only with mocks or env/owner-blocked rows (DEF-09). Phase 2H live accounts task `2H-12` is open; no live proof exists for this audit. | 11 | RC-04 | WP-3H.2 |
| DEF-07 | P2 | Live desktop, hardware and local-model paths unverified | 3 skipped tests: `test_real_model_chooses_between_eligible_titles_after_navigation` (live desktop gate) and both real-window `NotepadWorkflowTests` (isolated desktop). UI Automation, OCR/VLM, microphone/wake word, local Ollama models, overwatch clicks (`T-146`), remote host and installer need an idle interactive desktop/hardware (`2H-13`). | 11 | RC-04 | WP-3H.3 |
| DEF-08 | P2 | Browser automation bounded behavior | `session.py` caps `MAX_ELEMENTS=60`; `find()` silently accepts exact-or-first-partial (lines ≈389–405); `_fill_text` excludes checkbox/radio/file and uses `is_editable` so native `<select>` fails; `verify=False`; `_BrowserThread` default worker timeout 120 s with no caller cancel; `looks_like_login` is heuristic; `browser_press` has zero tests. | 19 | RC-03 | WP-3C.1 |
| DEF-09 | P2 | External/blocked surface concentration without rehearsable acceptance path | 51 matrix rows are BLOCKED BY ENVIRONMENT or BLOCKED BY OWNER ACTION (Google, developer, smart-home, messaging, remote, mobile). Each is classified honestly, but the repo has no single scripted acceptance replay for them; the blocked state itself hides regressions. | 51 | RC-04 | WP-3H.2 |
| DEF-10 | P2 | Test blind spots for tools and modules | 24 tools have zero direct test-name mention (`browser_press`, `search_google_drive`, `read_google_drive_file`, `semantic_search_google_drive`, `export_to_google_drive`, `draft_gmail_message`, `read_unread_emails`, `create_google_calendar_event`, `get_schedule`, `create_google_slides`, `write_clipboard`, `write_to_screen_line`, `tell_date`, `start_overwatch`, `stop_overwatch`, `disable_speech_output`, `enable_speech_output`, `disable_voice_input`, `enable_voice_input`, `ingest_document`, `scrape_project_ideas`, `search_youtube`, `provide_morning_briefing`, `approve_and_implement_gap`). Modules without direct test-name mention include `cloud_brain_cli`, `coding_agents`, `command_handlers`, `commands_system`, `doctor_common`, `doctor_selftest`, `doctor_system`, `store_recovery`, `tasks_common`, `tasks_windows_uia` and packages `routes_*`, `plane_access/devices/helpers/limits/tasks`, `store_migrations`, `scanner`, `eod_reviewer`. | 27 | RC-09 | WP-3H.1 |
| DEF-11 | P2 | Duplicate, legacy or unwired implementations | Overlaps: `calendar_sync` legacy vs Workspace calendar; `email_tasks` IMAP vs Gmail API; `ask_openclaw` vs `run_openclaw_command`; `propose_new_feature` → `docs/plan.md` vs `record_capability_gap`; `coding_supervisor` unwired (`F-11`); antigravity engine labelled `[engine unavailable]`/`[engine diverted]` at `project_manager/manager.py:258,276,291,307`. | 12 | RC-05 | WP-3B.2 |
| DEF-12 | P2 | Inbound webhook and reminder protocol robustness | No `MessageSid`/idempotency/dedup in channels or API; WhatsApp inbound route is synchronous (`2H-14`); `reminders.py` is invoked only via `channels/base.py` (`parse_when/add/due/fire`) for chat channels; no local voice command or GUI for reminders. | 12 | RC-10 | WP-3F.3 |
| DEF-13 | P2 | Plaintext/suboptimal credential storage residue (`F-09` partial) | `push_subscriptions.json` stored plaintext; OAuth client `credentials.json` in repo root; legacy `token*.json`; Phase 2H `F-09` remains partial for non-config stores. | 6 | RC-06 | WP-3F.4 |
| DEF-14 | P2 | Mobile/remote parity gaps (`TELEGRAM_PARITY` §3) | Gaps 1–8: remote tap/scroll, photo vision, voice note, family/guest roles, reminders UI, gap approval mobile, RN kill verification, digest/policy UI. RN app has no gate tests; PWA google/drive screens partial; live phone/push/TLS unproven. | 11 | RC-07 | WP-3G.3 |
| DEF-15 | P2 | Skipped/flaky test history and gate transparency | 3 exact skips remain (see DEF-07); Phase 2H runs reported `OK (skipped=3)` (3,257 tests) twice on `bba97a1`; `data/test_history.json` has 40 runs, last pass; 10 historical flaky entries cleared on `bba97a1` per FOUNDATION_ACCEPTANCE_REPORT §9.3; skip reasons live only in test code. | 2 | RC-09 | WP-3H.1 |
| DEF-16 | P2 | Self-evolution freeze is opt-in, not default-off (`D-11`) | `self_modification_disabled()` returns False unless env `VAVE_DISABLE_SELF_MODIFICATION=1` or config `self_evolution_enabled` is False; `config_defaults.py:132` sets `self_evolution_enabled: True`. Approval guard still applies, but the freeze is not the default. | 4 | RC-11 | WP-3B.3 |
| DEF-17 | P3 | Local API documentation/openapi exposure and localhost trust defaults | `OPEN_PATHS` includes `/docs`, `/redoc`, `/openapi.json`; `/docs` prefix is open; defaults `api_host=127.0.0.1`, `api_trust_localhost=True`. Low risk on loopback; list for hardening review after P0/P1. | 7 | RC-11 | WP-3G.2 |
| DEF-18 | P3 | Documentation drift against source | `tool_usage_report.py:3` docstring says "138 entries...49 capabilities"; `AGENTS.md:14` says "roughly 57 registered functions"; registry `P-17` says "~20 scored requests" vs 33 in usefulness eval; registry appendix says "235 test files" vs 232 at `670f432`; README claims cross-device/secondary-laptop search and framework-agnostic helper mesh beyond implementation. | 3 | RC-08 | WP-3H.1 |
| DEF-19 | P3 | JSON store schema/version residual (`F-09`) | Several JSON stores lack an explicit schema/version migration path (Phase 2H `F-09` residual); SQLite control store and config contract are covered. Watch item for Phase 3F.4. | 2 | RC-05 | WP-3F.4 |

## 3. Shared root-cause register

| RC | Root cause | Defects | Affected rows (approx., union) | Repair WPs | Leverage / regression risk |
|---|---|---|---|---|---|
| RC-01 | Tool-selection drift: selector rules, grouped catalog and schema grew independently; capability-only/unregistered tests mask reachability. | DEF-03 | 32 | WP-3B.1, WP-3B.4 | **Highest leverage for core flow.** Restores 7 currently unreachable tools and reduces mis-selection for desktop/overwatch/Google; low-to-medium risk if selector stays deterministic and goldens are updated. |
| RC-02 | Demo/mock boundary implemented per module and labelled only at GUI/API gateway, not in tool wrappers. | DEF-04 | 24 | WP-3F.1, WP-3B.4 | Fixes trust in every Workspace/Google flow (Gmail, Calendar, Docs, Slides, Drive). Medium risk: tests assert mock strings; update contracts with explicit `demo`/`live` metadata. |
| RC-03 | Browser session assumptions (fixed 60-element cap, partial-match fallback, `verify=False`, UI-oriented fill) never revisited. | DEF-08 | 19 | WP-3C.1 | Restores reliability of all 14 browser tools and web-interact commands; medium risk of breaking existing mocks/pages. |
| RC-04 | Live-proof debt accumulated behind mock tests and open owner tasks (`2H-12`, `2H-13`). | DEF-06, DEF-07, DEF-09 | 51 unique blocked rows | WP-3H.2, WP-3H.3, WP-3H.4 | Does not change code; converts "blocked/untested" to evidence or logged owner actions. Low regression risk. |
| RC-05 | Feature accretion left duplicate/legacy paths and unwired modules with no single canonical owner. | DEF-11, DEF-19 | 12 | WP-3B.2, WP-3B.4, WP-3E.4, WP-3F.4 | Reduces confusion and test cost; choose canonical path with deprecation shims, not deletion. Medium risk of breaking callers. |
| RC-06 | Credential/network security residue: history leak, incomplete vault cutover, four bare `urlopen` callers, plaintext push subscriptions. | DEF-01, DEF-02, DEF-05, DEF-13 | 18 (DEF-05) + 14 + 6 + 6 | WP-3F.4, WP-3F.2, WP-3H.4 | **Owner-gated P0.** Rotating credentials and hardening redirects restores security boundary for all developer/REST/remote features. Low code risk once owner approves; rotation cannot be automated by audit. |
| RC-07 | Mobile/remote parity drifted from `TELEGRAM_PARITY` §3 while Telegram was decommissioned. | DEF-14 | 11 | WP-3G.3, WP-3B.4 | Restores remote usability; needs live phone/TLS proof. Medium risk. |
| RC-08 | Documentation counts and claims not regenerated from source. | DEF-18 | 3 | WP-3H.1 | Low risk, high maintainability.
| RC-09 | Tests written per module left 24 tools and several modules with no direct behavior test; skips live only in test code. | DEF-10, DEF-15 | 27 + 2 | WP-3H.1, WP-3H.3 | Closes regression gaps before 3B–3G; test-only risk unless it exposes real bugs (expected). |
| RC-10 | Background/webhook protocol hardening deferred with `2H-14`; reminders only wired to chat channels. | DEF-12 | 12 | WP-3F.3 | Fixes duplicate webhook effects and missing local reminders; medium risk to channel adapters (Telegram stays decommissioned). |
| RC-11 | Security/config defaults (self-evolution default enabled, localhost trust, API docs open) survived stabilization. | DEF-16, DEF-17 | 4 + 7 | WP-3B.3, WP-3G.2 | Low regression risk, security hygiene. |

## 4. Repair ordering logic

1. **Owner action first (`DEF-01`, `DEF-02`):** no code change by the agent; owner rotates `F-07` secrets,
   runs the 2G migration and confirms doctor checks. Tracked as `2H-09`, `2H-10` and WP-3H.4.
2. **Core routing (`RC-01`, `DEF-03`)** in Phase 3B fixes reachability for 32 rows and is a prerequisite for
   browser, desktop, Google and Overwatch work in 3C/3F.
3. **Security code defects (`DEF-05`)** can land early in 3F.2/3B.4 without waiting for owner action.
4. **Trust and reliability (`DEF-04`, `DEF-08`)** in 3F.1/3C.1 after selection is stable.
5. **Evidence closure (`DEF-06`, `DEF-07`, `DEF-09`, `DEF-10`, `DEF-15`)** runs continuously from 3H and per-WP.
6. **Hygiene (`DEF-14`, `DEF-16`..`DEF-19`)** last, except `DEF-16` default-off decision which is a small
   settings change in WP-3B.3.
