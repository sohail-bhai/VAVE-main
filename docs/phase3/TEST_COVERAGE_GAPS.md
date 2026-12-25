# Test Coverage Gaps — Phase 3A

> **ALINA follow-up, 2026-12-24.** Counts below describe the historical audit. [Current matrix](FEATURE_HEALTH_MATRIX.md) and [report](../ALINA_REPORT.md) supersede them. The 463 registry entries plus four matrix additions give 467 rows. Current tests mention all but 20 tool names. Exact guarded voice controls exist for T-038, T-039, T-043 and T-044. Three tools still lack demonstrated product routes. F-07 remains open.

**Audit date:** 2026-12-23 · **Branch:** `deepai-code/stabilization-baseline` · **HEAD:** `a2b4ba1` · **Code candidate:** `bba97a1`

This file records what the automated gate covers, what it does not, and the tests required in Phase 3.
It is static/read-only analysis of test names, test files, skips and the Phase 2H acceptance report. No new
tests were run in Phase 3A beyond the existing gate baseline (3,257 tests, `OK (skipped=3)` twice on
`bba97a1`, exit 0). There is no skip-telemetry store: the 3 skips are named in test code, and
`data/test_history.json` is generated owner data (polluted during Phase 3A by an invalid env-flag
run) and is not used as evidence.

## 1. Gate baseline

| Metric | Value | Source |
|---|---|---|
| Test files | 236 `tests/test_*.py` at HEAD (`232` at `670f432`; 9 added, 5 Telegram test files removed) | filesystem scan + `scripts/phase3_audit.py` |
| Last accepted gate | 3,257 tests, `OK (skipped=3)`, exit 0, twice on `bba97a1` | Phase 2H acceptance report |
| Skips | 3 exact named live tests (see §4) | test source inspection |
| Historical flaky entries | 10 entries, all cleared on `bba97a1` | FOUNDATION_ACCEPTANCE_REPORT §9.3 |
| Test history | 40 runs, last pass | `data/test_history.json` (generated owner data, not committed) |
| API inventory | 122 test route entries incl. 4 docs routes + `/m`; 117 live feature endpoints (114 HTTP + 3 WS) | `scripts/phase3_audit.py` |
| Registry drift | registry appendix says 235 test files; actual 232 at `670f432` | DEF-18 |

The gate is broad, but **a passing mocked unit test is not live proof**. The gate covers:
command routing, guard tiers/approvals/audit (P-01..P-03), capability registry (P-05), execution result
contract (P-27), tool dispatch, browser mocks, desktop mocks, voice/speech mocks, model routing mocks,
memory/vector retrieval mocks, control-plane SQLite, vault/migration unit tests, API auth/routes, GUI
widget tests, Phase 2G/H regressions. It does **not** cover live accounts, live desktop windows, real
audio devices, real local VLM/Ollama, real Chromium pages, mobile device/TLS, or the Windows installer/VM.

## 2. Tools with zero direct test-name mention (24)

These 24 schema tool names appear in no `tests/` file (searched by exact tool name). They may still be
covered transitively through route/dispatch tests, but no behavior test names them.

| # | Tool ID | Tool | Owner WP | Required test |
|---:|---|---|---|---|
| 1 | T-014 | `browser_press` | WP-3C.1 | key map + press action mock; real page check in 3H.3 |
| 2 | T-113 | `search_google_drive` | WP-3F.1 | disconnected demo/live/error states |
| 3 | T-090 | `read_google_drive_file` | WP-3F.1 | demo notice + live mock + auth error |
| 4 | T-116 | `semantic_search_google_drive` | WP-3F.1 | index query, empty index, live error |
| 5 | T-045 | `export_to_google_drive` | WP-3F.1 | live/demo contract + selection reachability |
| 6 | T-041 | `draft_gmail_message` | WP-3F.1 | demo flag/notice, live mock, no fake send |
| 7 | T-093 | `read_unread_emails` | WP-3F.1 | summary honesty (DEF-04) |
| 8 | T-032 | `create_google_calendar_event` | WP-3F.1 | confirmed only when live; demo flag |
| 9 | T-053 | `get_schedule` | WP-3F.1 | demo vs live + empty schedule |
| 10 | T-034 | `create_google_slides` | WP-3F.1 | live: False demo metadata, notice |
| 11 | T-142 | `write_clipboard` | WP-3C.4 | clipboard write + redaction/history |
| 12 | T-144 | `write_to_screen_line` | WP-3C.2 | widget path mock + text bounds |
| 13 | T-133 | `tell_date` | WP-3B.2 | deterministic date response |
| 14 | T-126 | `start_overwatch` | WP-3C.5 | selection + start idempotency + guard |
| 15 | T-128 | `stop_overwatch` | WP-3C.5 | selection + stop when idle/active |
| 16 | T-038 | `disable_speech_output` | WP-3B.3 | toggle round-trip + selection |
| 17 | T-043 | `enable_speech_output` | WP-3B.3 | toggle round-trip + selection |
| 18 | T-039 | `disable_voice_input` | WP-3B.3 | toggle round-trip + selection |
| 19 | T-044 | `enable_voice_input` | WP-3B.3 | toggle round-trip + selection |
| 20 | T-067 | `ingest_document` | WP-3E.2 | temp-dir ingest → retrieve |
| 21 | T-110 | `scrape_project_ideas` | WP-3E.3 | selection + guarded file output |
| 22 | T-115 | `search_youtube` | WP-3C.1 | web search route mock + selection |
| 23 | T-087 | `provide_morning_briefing` | WP-3F.3 | brief assembly with fake data + selection |
| 24 | T-004 | `approve_and_implement_gap` | WP-3E.3 | approval required, freeze blocks, dry-run |

Note: `schedule_meeting` (T-109) appears only inside `test_origin_isolation` data, not as a behavior test;
it should gain a real Google/calendar test in WP-3F.1. This list is the current measured state from the
audit scan.

## 3. Modules with no direct test-name mention

Top-level assistant modules with no direct test-name mention (may be imported or exercised indirectly):

- `cloud_brain_cli`, `coding_agents`, `command_handlers`, `commands_system`, `doctor_common`,
  `doctor_selftest`, `doctor_system`, `store_recovery`, `tasks_common`, `tasks_windows_uia`.

Packages/modules exercised indirectly through API or other suites:

- `routes_*` (tested via API suite; add route-specific tests in WP-3G.2),
- `plane_access`, `devices`, `helpers`, `limits`, `tasks` (control-plane suite; add direct tests in WP-3E.4),
- `store_migrations` (covered through control store tests; add explicit migration up/rollback tests),
- `scanner`, `eod_reviewer` (add direct tests in WP-3E.3/3C.4),
- `browser` `browser_press` (zero tests, DEF-08).

Missing behavioral areas:

| Area | Gap | Owner WP |
|---|---|---|
| Selector reachability | No test asserts every schema tool is offered for a representative prompt or documented capability-only. 16 tools absent from selection. | WP-3B.1 |
| Google demo boundary | Mock fallbacks produce fabricated data without `demo: true`/notice; API layer adds notice but tool wrappers bypass it. | WP-3F.1 |
| Redirect safety | Bare `urllib.request.urlopen` in `github_agent`, `gitlab_agent`, `home`, `remote`; no cross-host redirect tests. | WP-3F.2 |
| Webhook idempotency | No `MessageSid`/dedup/idempotency tests; WhatsApp inbound is synchronous. | WP-3F.3 |
| Reminders local path | `reminders.py` only invoked via chat `channels/base.py`; no local command/GUI test. | WP-3F.3 |
| Browser matching/forms | `MAX_ELEMENTS=60`, exact-or-first-partial silent match, `_fill_text` excludes checkbox/radio/file/select, `verify=False`, no caller cancel. | WP-3C.1 |
| Real desktop windows | 3 skipped tests: `test_real_model_chooses_between_eligible_titles_after_navigation` and both real-window `NotepadWorkflowTests`. | WP-3H.3 |
| Real hardware/model | Mic/wake, TTS engines, OCR/VLM, Ollama tier models, Overwatch click, voice pack. | WP-3H.3 |
| Live accounts | Google/GitHub/GitLab/Home Assistant/cloud providers/ntfy/Web Push/Twilio/WhatsApp/remote phone/TLS. | WP-3H.2 |
| Mobile RN | React Native app has no gate tests; PWA google/drive partial. | WP-3G.3 |
| Installer/VM | `M-05` installer and clean-VM install (`2H-11`). | WP-3H.4 |
| Doc drift | Counts/claims not regenerated from source (DEF-18). | WP-3H.1 |

## 4. Exact skipped tests (3)

| Test | Reason | Owner | Required evidence |
|---|---|---|---|
| `test_real_model_chooses_between_eligible_titles_after_navigation` | Live desktop gate / local model, skipped in normal gate | WP-3H.3 | pass in isolated desktop with local model, or keep explicit skip status |
| `NotepadWorkflowTests` real-window test 1 | Requires isolated interactive desktop window | WP-3H.3 / WP-3C.2 | isolated desktop gate pass |
| `NotepadWorkflowTests` real-window test 2 | Requires isolated interactive desktop window | WP-3H.3 / WP-3C.2 | isolated desktop gate pass |

Skip conditions must be reported with a machine-readable reason in the test summary. Removing/skipping
tests or weakening assertions to make the gate green is prohibited; fixes belong to the owning WP.

## 5. Required automated tests by phase (summary)

| Phase/WP | Required tests |
|---|---|
| WP-3B.1 | Selector goldens (terminal/overwatch/toggles/Google), reachability meta-test for all 142 tools, capability-sheet `--check`, audit script checks. |
| WP-3B.2 | Table-driven routes for V-02..V-35 local handlers, chain split/partial-failure, routine load/schedule, notes/date/time/battery. |
| WP-3B.3 | Toggle on/off round-trips with mocked audio, config-default contract, settings transfer, self-evolution default test. |
| WP-3B.4 | Result-contract tests per wrapper, guard tier/approval tests, audit ledger completeness, emergency stop, CLI approval/deny/dry-run. |
| WP-3C.1 | Per-tool browser tests (14), ambiguity matching, fill types/select/file, element cap/truncation, timeout/cancel, `browser_press`, login heuristic, web-interact. |
| WP-3C.2 | Per-tool UIA/pyautogui mock tests (desktop rows), window lifecycle, watcher timeout, power refusal, desktop gate. |
| WP-3C.3 | OCR fixtures, VLM-unavailable result, region capture, walkthrough loop with fake frames. |
| WP-3C.4 | Sandbox allow/deny matrix, file read/write/analyse, zip/spreadsheet round-trip, clipboard worker, API file routes. |
| WP-3C.5 | Overwatch start/stop/idempotency, guard requirement for T-146, focus toggle, workspace open, Netflix helper. |
| WP-3D.1 | Fake-stream STT fallback, wake worker lifecycle, barge-in gating, shortcut mapping. |
| WP-3D.2 | TTS fallback chain, mute, cadence queue, voice-pack manifest. |
| WP-3D.3 | Controller loop, cancel/continue, fast-path determinism, fallback contract. |
| WP-3E.1 | Provider routing matrix, breaker states, cloud redirect safety, unload timing, eval smoke. |
| WP-3E.2 | Memory/fact tests, ingest/retrieve on temp dir, folder index refresh, QA-unavailable contract. |
| WP-3E.3 | Workflow/swarm state machines with fake agents, gap approval gate, self-evolution freeze, adapter unavailable labels. |
| WP-3E.4 | Control store migration/rollback, executor lifecycle/lease/retry/cancel, planner rejection, notifier retry, API control routes. |
| WP-3F.1 | All Google T/V/API paths with disconnected/live/demo states, notice propagation, OAuth state, drive index. |
| WP-3F.2 | Redirect policy matrix (same-host/cross-host/https→http), auth header stripping, GitHub/GitLab/Home Assistant/REST mocks, CLI-missing. |
| WP-3F.3 | Signature valid/invalid, duplicate MessageSid, async ack, reminder parse/due/fire, brief loop fake transport. |
| WP-3F.4 | Vault scopes, migration dry-run/rollback on temp profile, JSON store version upgrade, backup/restore, doctor checks, health sweep. |
| WP-3G.1 | Page smoke per G-row, API error rendering, redaction, approvals, toast/undo. |
| WP-3G.2 | Auth matrix across 117 endpoints + WebSocket, pairing flow, docs exposure, request validation. |
| WP-3G.3 | PWA unit/smoke, mobile API contract, RN typecheck/unit. |
| WP-3G.4 | MCP initialize/list/call/error, remote arg validation, release-notes script, event follower fake source. |
| WP-3H.1 | Coverage floor per tool/route, doc-drift test, audit script regression test. |
| WP-3H.2/3/4 | Live/manual checklists in `LIVE_VERIFICATION_REQUIREMENTS.md`; full gate + slow gate before release. |

## 6. Coverage closure rule

A matrix row is promoted from UNVERIFIED/BLOCKED to VERIFIED WORKING only when:

1. a named automated behavior test passes in the gate, and
2. for live-dependent rows, the corresponding live evidence in `LIVE_VERIFICATION_REQUIREMENTS.md` is
   recorded (or the row stays honestly blocked with owner/environment reason).

Static inspection or a mocked provider test alone never upgrades a live row.


## 7. Phase 3A.1 evidence correction

The Phase 3A count of 24 zero-mention tools is unchanged, but name mention is not coverage. The
corrected matrix adds an evidence level: 156 rows are E1 (static or mention only), 231 are E2
(isolated/mocked unit tests), 60 are E3 (FastAPI TestClient or app boot) and none are E4 (live).
74 rows that were VERIFIED WORKING on a module mention are now UNVERIFIED. A cited test module
counts as E2 only when an assertion-bearing test names the surface. The audit check enforces this
rule and fails if an E2/E3 row cites no named test. Webhook signature verification is covered by
`test_channels`; webhook idempotency is not. No skip telemetry exists.
