# Phase 1 — master feature registry, 2026-12-15

Every feature that exists in the tree at the Phase 0 freeze, whether or not
the README advertises it: 142 model tools (144 at the freeze) + 1 capability-only pseudo-tool,
voice/text command handlers, 117 API endpoints, the CustomTkinter dashboard
and its widgets, CLI modes and scripts, background services, integrations,
internal platforms, mobile/companion surfaces, and the 161 config keys
(154 at the freeze). **Phase 2C.1 (2026-12-15) decommissioned Telegram**
(owner decision, ADR-0006): its rows below are marked Decommissioned and
retained for traceability, not silently dropped.
Nothing is silently dropped: overlaps are marked Duplicate and kept, dead
or legacy paths are named, and every row carries its completion criterion.

Code state inventoried: `670f432` (Phase 0 fixes) on
`deepai-code/stabilization-baseline`, documented at `41593ec`. The
stabilization freeze rules (baseline doc §8) apply: inventory changed no
behavior, no tests, and no shared components.

## How to read this registry

Statuses are the seven from the Phase 1 brief, operationalized against
evidence available without violating repo rules (never run the voice loop
or cause desktop side effects outside tests; live-model eval only when
asked):

| Status | Meaning here | Completion criterion ("done when") |
|---|---|---|
| Verified | Implemented and exercised end-to-end by tests in the green gate (real local substitutes allowed: localhost sites for the browser, TestClient for the API, temp repos for git). Registration-only coverage does **not** count. | V — stays green in the full gate incl. named tests; live-only debt listed in Gaps. |
| Unstable | Implementation complete, but depends on a condition often absent: live model, cloud/account credentials, external CLI, microphone/GPU, network service, idle desktop. Mocked-transport tests pass; the live path is unproven here. | U — one recorded proof run under the stated condition, then re-classify. |
| Partial | A named subset is missing (see Gaps/Defects). | P — close the named gaps with tests, then re-classify. |
| Broken | Demonstrably fails its intended behavior today. **None found at 670f432**: the full gate is green (§3 of the baseline doc). Closest candidates sit in Unstable/Unverified with the flipping condition named. | B — failing behavior becomes a test first, fix, green gate. |
| Unverified | Exists, but no test names its behavior (or only import/registration coverage). | X — add behavior tests naming it, then re-classify. |
| Duplicate | Two live implementations of one capability. Both stay inventoried; Phase 2 picks the canonical one. | D — canonical named in Phase 2; other routed to it or removed then. |
| Experimental | Not for production reliance: research-shaped, benchmark-only, or the frozen self-modification path. | E — graduate with gate + live proof and a named use-case, or schedule removal. |

Global caveat applying to every Verified row: "proven through actual usage"
means proven through the test gate's actual execution of the feature code
with OS/network/model boundaries stubbed or localized — the strongest
evidence repo rules permit. Rows whose Gaps mention live-proof debt carry
that debt explicitly (D-13). A future phase with a sacrificial VM / live
accounts can promote those notes without re-inventorying.


## Summary counts (rows in this registry)


| Section | Status mix |
|---|---|
| §1 Tools | Verified 81, Unstable 32, Partial 1, Unverified 21, Duplicate 7, Experimental 2, Decommissioned 2 (total 146) |
| §2 Voice/text commands | Verified 31, Unstable 5, Duplicate 1 (total 37) |
| §3 API endpoints | Verified 88, Unstable 29 (total 117) |
| §4 GUI surfaces | Verified 20, Unverified 1 (total 21) |
| §5 CLI entry points | Verified 16, Unstable 2 (total 18) |
| §5 Scripts | Verified 10, Unstable 2, Partial 1, Unverified 6, Experimental 2 (total 21) |
| §6 Background services | Verified 22, Unstable 6, Unverified 1, Experimental 1, Decommissioned 2 (total 32 rows; 30 operational services) |
| §7 Integrations | Verified 7, Unstable 23, Unverified 1, Duplicate 1, Decommissioned 1 (total 33) |
| §8 Internal platforms | Verified 24, Unstable 2 (total 26) |
| §9 Mobile & companion | Verified 1, Unstable 1, Unverified 3, Experimental 1 (total 6) |
| **All sections** | 457 classified rows; Broken 0 at 670f432 (full gate green). 5 rows decommissioned in 2C.1 (Telegram), retained here for traceability. |

## 1. Tools (142 model tools + 1 capability-only; 144 at the freeze)

Dispatch table `AVAILABLE_FUNCTIONS` (`assistant/tool_registry.py`) and the
model schemas (`assistant/tool_schemas/`) match exactly, 142/142 — verified
mechanically for this inventory (144/144 at the freeze). Every tool has a `TOOL_CAPABILITIES`
mapping (`assistant/control/capabilities.py`, 143 entries; 145 at the freeze) or the control
plane denies it. "Tests" lists primary test files by name-mention; counts
are name-mentions across `tests/test_*.py`, so generic words ("browse")
inflate — judge by the primary file, not the count. Selection policy
(cap 12, groups, gated specifics) is row T-000, so the table has 146
rows for 143 tool entries (142 + capability-only T-145; 145 at the freeze).


| ID | Tool | Implementation | Capability | Tests | Status | Needs / gaps / defects |
|---|---|---|---|---|---|---|
| T-001 | add_note | notes.py | filesystem.write | 6 files (e.g. capability_risk) | Verified |  |
| T-002 | analyse_file | tasks_files.py | filesystem.read | edge_cases_phase17 | Verified |  |
| T-003 | analyze_screen | system_tasks.py | system.screen.read | 3 files (e.g. performance_fixes) | Unstable | Needs running Ollama + installed VLM (vlm_model, default moondream). Tests mock transport. |
| T-004 | approve_and_implement_gap | self_evolution.py | coding.write | self_evolution | Experimental | Self-modification; frozen in stabilization (Phase 0). Completion = unfreeze decision + gated live run. |
| T-005 | ask_document | tool_registry.py (wrapper) | memory.read | reply_hygiene | Unstable | Needs local LLM for QA over ingested docs; retrieval tested, generation mocked. |
| T-006 | ask_my_files | tool_registry.py (wrapper) | memory.read | folder_knowledge | Unstable | Needs folder index + local LLM. |
| T-007 | ask_openclaw | openclaw.py | agent.delegate | 4 files (e.g. capability_risk) | Duplicate | assistant/openclaw.py bridge; overlaps run_openclaw_command (integrations/openclaw.py CLI runner). See D-06. |
| T-008 | browse | browser/actions.py | browser.navigate | 44 files (e.g. agents) | Verified |  |
| T-009 | browser_ask_site | browser/actions.py | browser.interact | browser | Verified |  |
| T-010 | browser_click | browser/actions.py | browser.interact | 10 files (e.g. browser) | Verified |  |
| T-011 | browser_elements | browser/actions.py | browser.read | 5 files (e.g. browser) | Verified |  |
| T-012 | browser_fill_form | browser/actions.py | browser.interact | 3 files (e.g. browser) | Partial | Text inputs/textarea/contenteditable only; no select/checkbox/radio/file/date (LookupError). Ambiguous label = silent first partial match. No read-back verification. No caller cancellation (worker timeout abandons thread). See D-01..D-04. |
| T-013 | browser_new_tab | browser/actions.py | browser.navigate | browser | Verified |  |
| T-014 | browser_press | browser/actions.py | browser.interact | — none | Unverified | Implemented (session.press key map) but zero tests name it. |
| T-015 | browser_read | browser/actions.py | browser.read | 3 files (e.g. browser) | Verified |  |
| T-016 | browser_screenshot | browser/actions.py | browser.read | browser | Verified |  |
| T-017 | browser_switch_tab | browser/actions.py | browser.navigate | browser | Verified |  |
| T-018 | browser_tabs | browser/actions.py | browser.read | browser | Verified |  |
| T-019 | browser_type | browser/actions.py | browser.interact | 2 files (e.g. browser) | Verified |  |
| T-020 | browser_wait_for | browser/actions.py | browser.read | 3 files (e.g. browser) | Verified |  |
| T-021 | browser_wait_for_login | browser/actions.py | browser.read | 3 files (e.g. browser) | Verified |  |
| T-022 | choose_from_list | tasks_windows_uia.py | system.input.control | 6 files (e.g. chain_status) | Verified |  |
| T-023 | clear_notes | notes.py | filesystem.write | 5 files (e.g. capability_risk) | Verified |  |
| T-024 | click_at | tasks_windows.py | system.input.control | 16 files (e.g. chained_tasks) | Verified |  |
| T-025 | click_element | tasks_windows_uia.py | system.input.control | 11 files (e.g. chain_status) | Verified |  |
| T-026 | close_app | tasks_apps.py | system.power | 5 files (e.g. harness_cleanup) | Verified |  |
| T-027 | close_window | tasks_windows.py | system.window.close | 6 files (e.g. command_routing) | Verified |  |
| T-028 | coding_workflow_stats | coding_workflow.py | coding.read | coding_workflow | Verified | Deterministic read of coding-workflow state files (coding.read). |
| T-029 | compress_to_zip | tasks_files.py | filesystem.write | workflow_execution_fixes | Verified |  |
| T-030 | control_device | home.py | home.control | 3 files (e.g. capability_risk) | Unstable | Needs Home Assistant URL/token reachable. |
| T-031 | copy_file_to_clipboard | tasks_files.py | system.input.control | workflow_execution_fixes | Verified |  |
| T-032 | create_google_calendar_event | tool_registry.py (wrapper) | google.calendar.write | — none | Unverified | No test file names this tool. Needs connected Google Workspace account (OAuth/vault creds); clients mocked in tests. |
| T-033 | create_google_doc | tool_registry.py (wrapper) | google.drive.write | 2 files (e.g. command_routing) | Unstable | Needs connected Google Workspace account (OAuth/vault creds); clients mocked in tests. |
| T-034 | create_google_slides | tool_registry.py (wrapper) | google.drive.write | — none | Unverified | No test file names this tool. Needs connected Google Workspace account (OAuth/vault creds); clients mocked in tests. |
| T-035 | create_spreadsheet | tasks_files.py | filesystem.write | 3 files (e.g. capability_risk) | Verified |  |
| T-036 | daily_digest | daily_brief.py | system.notify | integrated_wiring | Verified |  |
| T-037 | deep_test_project | dev_tools.py | system.shell.run | 2 files (e.g. capability_risk) | Verified |  |
| T-038 | disable_speech_output | system_tasks.py | system.settings.write | test_alina | Partial | Exact guarded command. Live hardware and model selector still pending. |
| T-039 | disable_voice_input | system_tasks.py | system.settings.write | test_alina | Partial | Exact guarded command. Live hardware and model selector still pending. |
| T-040 | double_click_at | tasks_windows.py | system.input.control | 2 files (e.g. command_routing) | Verified |  |
| T-041 | draft_gmail_message | tool_registry.py (wrapper) | google.gmail.draft | — none | Unverified | No test file names this tool. Needs connected Google Workspace account (OAuth/vault creds); clients mocked in tests. |
| T-042 | drag_and_drop | tasks_windows.py | system.input.control | 3 files (e.g. command_routing) | Verified |  |
| T-043 | enable_speech_output | system_tasks.py | system.settings.write | test_alina | Partial | Exact guarded command. Live hardware and model selector still pending. |
| T-044 | enable_voice_input | system_tasks.py | system.settings.write | test_alina | Partial | Exact guarded command. Live hardware and model selector still pending. |
| T-045 | export_to_google_drive | tool_registry.py (wrapper) | google.drive.write | — none | Unverified | No test file names this tool. Needs connected Google Workspace account (OAuth/vault creds); clients mocked in tests. |
| T-046 | find_and_click_text | tasks_windows_uia.py | system.input.control | 7 files (e.g. brain_dependable) | Verified |  |
| T-047 | find_local_path | tasks_files.py | filesystem.read | workflow_execution_fixes | Verified |  |
| T-048 | find_shared_file | files.py | filesystem.read | 3 files (e.g. command_routing) | Verified |  |
| T-049 | focus_browser_tab | tasks_windows.py | system.window.manage | phase1_reliability | Verified |  |
| T-050 | focus_window | tasks_windows.py | system.window.manage | 13 files (e.g. chain_status) | Verified |  |
| T-051 | get_clickable_elements | tasks_windows_uia.py | system.screen.read | 10 files (e.g. chain_status) | Verified |  |
| T-052 | get_device_state | home.py | home.read | 2 files (e.g. capability_risk) | Unstable | Needs Home Assistant URL/token reachable. |
| T-053 | get_schedule | calendar_sync.py | google.calendar.read | — none | Duplicate | calendar_sync legacy Google client; overlaps create_google_calendar_event + /api/google/calendar*. Zero direct tests. See D-06. |
| T-054 | get_weather | system_tasks.py | web.search | 2 files (e.g. chained_tasks) | Unstable | Network API; mocked in tests. |
| T-055 | git_auto_commit_and_push | dev_tools.py | system.shell.run | 4 files (e.g. capability_risk) | Verified |  |
| T-056 | github_find_file | github_agent.py | github.read | developer_git | Unstable | Needs API token + network; transport mocked in tests. |
| T-057 | github_list_issues | github_agent.py | github.read | developer_git | Unstable | Needs API token + network; transport mocked in tests. |
| T-058 | github_propose_fix | github_agent.py | github.write | developer_git | Unstable | Needs API token + network; transport mocked in tests. |
| T-059 | github_read_file | github_agent.py | github.read | developer_git | Unstable | Needs API token + network; transport mocked in tests. |
| T-060 | github_read_issue | github_agent.py | github.read | developer_git | Unstable | Needs API token + network; transport mocked in tests. |
| T-061 | gitlab_find_file | gitlab_agent.py | gitlab.read | gitlab_agent | Unstable | Needs API token + network; transport mocked in tests. |
| T-062 | gitlab_list_issues | gitlab_agent.py | gitlab.read | gitlab_agent | Unstable | Needs API token + network; transport mocked in tests. |
| T-063 | gitlab_merge | gitlab_agent.py | gitlab.merge | 3 files (e.g. capability_risk) | Unstable | Needs API token + network; transport mocked in tests. |
| T-064 | gitlab_propose_fix | gitlab_agent.py | gitlab.write | 2 files (e.g. developer_git) | Unstable | Needs API token + network; transport mocked in tests. |
| T-065 | gitlab_read_file | gitlab_agent.py | gitlab.read | 2 files (e.g. gitlab_agent) | Unstable | Needs API token + network; transport mocked in tests. |
| T-066 | gitlab_read_issue | gitlab_agent.py | gitlab.read | gitlab_agent | Unstable | Needs API token + network; transport mocked in tests. |
| T-067 | ingest_document | memory.py | memory.write | — none | Unverified | Zero tests name it; needs embedding model + ChromaDB. |
| T-068 | list_capability_gaps | self_evolution.py | coding.read | 2 files (e.g. self_evolution) | Verified |  |
| T-069 | list_coding_agents | coding_workflow.py | coding.read | coding_workflow | Verified | Static roster read from coding_agents.py data (coding.read). |
| T-070 | list_directory | tasks_files.py | filesystem.read | 4 files (e.g. capability_risk) | Verified |  |
| T-071 | list_home_devices | home.py | home.read | home_assistant | Unstable | Needs Home Assistant URL/token reachable. |
| T-072 | list_opencode_models | integrations/opencode.py | coding.read | opencode_integration | Unstable | Needs opencode CLI installed. |
| T-073 | list_shared_files | files.py | filesystem.read | files | Verified |  |
| T-074 | list_windows | tasks_windows.py | system.window.manage | 12 files (e.g. capability_risk) | Verified |  |
| T-075 | lock_laptop | system_tasks.py | system.power | 2 files (e.g. cross_platform_stubs) | Verified |  |
| T-076 | manage_coding_project | project_manager/manager.py | coding.write | 2 files (e.g. capability_risk) | Unstable | ProjectManager over LLM/coding engines (antigravity/opencode/openclaw/swarm). |
| T-077 | media_control | system_tasks.py | system.action | media_and_window | Verified |  |
| T-078 | move_mouse | tasks_windows.py | system.input.control | 2 files (e.g. command_routing) | Verified |  |
| T-079 | mute_volume | system_tasks.py | system.action | report_edgecases | Verified |  |
| T-080 | notify_user | system_tasks.py | system.notify | 3 files (e.g. confirmation_words) | Verified |  |
| T-081 | open_app | tasks_apps.py | system.app.launch | 29 files (e.g. brain_dependable) | Verified |  |
| T-082 | open_website | tool_registry.py (wrapper) | browser.navigate | 2 files (e.g. command_intelligence) | Verified |  |
| T-083 | organize_workspace | tasks_windows.py | system.window.manage | routines_and_workspace | Verified |  |
| T-084 | press_hotkey | tasks_windows.py | system.input.control | 3 files (e.g. command_routing) | Verified |  |
| T-085 | press_key | tasks_windows.py | system.input.control | 13 files (e.g. chained_tasks) | Verified |  |
| T-086 | propose_new_feature | system_tasks.py | filesystem.write | dry_run | Duplicate | Appends to docs/plan.md; overlaps record_capability_gap (self-evolution store). Canonical: record_capability_gap. See D-06. |
| T-087 | provide_morning_briefing | system_tasks.py | google.calendar.read | — none | Unverified | No test file names this tool. |
| T-088 | read_clipboard | system_tasks.py | system.screen.read | clipboard_voice | Verified |  |
| T-089 | read_file | tasks_files.py | filesystem.read | 10 files (e.g. cloud_brain) | Verified |  |
| T-090 | read_google_drive_file | tool_registry.py (wrapper) | google.drive.read | — none | Unverified | No test file names this tool. Needs connected Google Workspace account (OAuth/vault creds); clients mocked in tests. |
| T-091 | read_notes | notes.py | filesystem.read | 4 files (e.g. capability_risk) | Verified |  |
| T-092 | read_screen | tasks_windows_uia.py | system.screen.read | 8 files (e.g. command_routing) | Verified |  |
| T-093 | read_unread_emails | email_tasks.py | google.gmail.read | — none | Duplicate | IMAP transport; overlaps summarize_gmail_inbox (Gmail API). Zero direct tests. See D-06. |
| T-094 | recall_clipboard_history | clipboard_history.py | system.screen.read | integrated_wiring | Verified |  |
| T-095 | recall_memories | memory.py | memory.read | 2 files (e.g. capability_risk) | Verified |  |
| T-096 | record_capability_gap | self_evolution.py | memory.write | 3 files (e.g. dry_run) | Verified |  |
| T-097 | remember_about_site | browser/actions.py | memory.write | browser | Verified |  |
| T-098 | remember_fact | memory.py | memory.write | 3 files (e.g. chained_tasks) | Verified |  |
| T-099 | restart_laptop | system_tasks.py | system.power | 2 files (e.g. router_fuzz) | Verified |  |
| T-100 | right_click_at | tasks_windows.py | system.input.control | 2 files (e.g. command_routing) | Verified |  |
| T-101 | run_actor_critic | swarm.py | agent.delegate | 2 files (e.g. capability_risk) | Unstable | LLM-dependent; tests mock model calls. |
| T-102 | run_actor_critic_research | swarm.py | agent.delegate | capability_risk | Experimental | Research-shaped swarm mode; LLM-dependent, thin tests. |
| T-103 | run_coding_workflow | coding_workflow.py | coding.write | 3 files (e.g. capability_risk) | Unstable | Multi-agent LLM workflow; tests mock the model. Needs Ollama + time. |
| T-104 | run_openclaw_command | integrations/openclaw.py | system.shell.run | 2 files (e.g. capability_risk) | Duplicate | integrations/openclaw.py CLI runner; overlaps ask_openclaw. See D-06. |
| T-105 | run_opencode_task | integrations/opencode.py | coding.write | 3 files (e.g. capability_risk) | Unstable | Needs opencode CLI installed (graceful 'not available' otherwise). |
| T-106 | run_swarm_dag | swarm.py | agent.delegate | 2 files (e.g. capability_risk) | Unstable | LLM-dependent DAG execution; tests mock model calls. |
| T-107 | run_terminal_command | system_tasks.py | system.shell.run | 17 files (e.g. capabilities) | Verified |  |
| T-108 | scaffold_code | dev_tools.py | filesystem.write | 2 files (e.g. capability_risk) | Verified |  |
| T-109 | schedule_meeting | calendar_sync.py | google.calendar.write | — none | Duplicate | calendar_sync legacy Google client; overlaps create_google_calendar_event + /api/google/calendar*. Zero direct tests. See D-06. |
| T-110 | scrape_project_ideas | dev_tools.py | web.search | — none | Unverified | No test file names this tool. |
| T-111 | scroll | tasks_windows.py | system.input.control | 8 files (e.g. command_routing) | Verified |  |
| T-112 | search_google | tool_registry.py (wrapper) | web.search | orchestrator | Verified |  |
| T-113 | search_google_drive | tool_registry.py (wrapper) | google.drive.read | — none | Unverified | No test file names this tool. Needs connected Google Workspace account (OAuth/vault creds); clients mocked in tests. |
| T-114 | search_web | system_tasks.py | web.search | phase22_followups | Unstable | Network fetch; transport mocked in tests. |
| T-115 | search_youtube | tool_registry.py (wrapper) | web.search | — none | Unverified | No test file names this tool. |
| T-116 | semantic_search_google_drive | tool_registry.py (wrapper) | google.drive.read | — none | Unverified | No test file names this tool. Needs connected Google Workspace account (OAuth/vault creds); clients mocked in tests. |
| T-117 | send_email | email_tasks.py | google.gmail.send | 10 files (e.g. capability_risk) | Duplicate | Workspace-API-first with SMTP fallback; overlaps POST /api/google/gmail/send surface. Only model-callable send; canonical candidate for tool surface. See D-06. |
| T-118 | send_telegram_screenshot | — removed in 2C.1 (`90b9244`) | — | — | Decommissioned | Telegram removed by owner decision (ADR-0006); screenshot-to-phone is an app/PWA parity gap (TELEGRAM_PARITY). |
| T-119 | send_telegram_update | — removed in 2C.1 (`90b9244`) | — | — | Decommissioned | Telegram removed by owner decision (ADR-0006). |
| T-120 | set_volume | system_tasks.py | system.action | 4 files (e.g. cross_platform_stubs) | Verified |  |
| T-121 | shared_folders | files.py | filesystem.read | 2 files (e.g. api) | Verified |  |
| T-122 | shutdown_laptop | system_tasks.py | system.power | 3 files (e.g. mcp_server) | Verified |  |
| T-123 | snap_window | tasks_windows.py | system.window.manage | 2 files (e.g. media_and_window) | Verified |  |
| T-124 | spawn_parallel_agents | swarm.py | agent.delegate | 2 files (e.g. capability_risk) | Unstable | LLM-dependent; tests mock model calls. |
| T-125 | start_focus_mode | focus_mode.py | system.settings.write | 2 files (e.g. capability_risk) | Verified |  |
| T-126 | start_overwatch | overwatch/engine.py | system.input.control | — none | Unverified | No test file names this tool. |
| T-127 | stop_focus_mode | focus_mode.py | system.settings.write | integrated_wiring | Verified |  |
| T-128 | stop_overwatch | overwatch/engine.py | system.notify | — none | Unverified | No test file names this tool. |
| T-129 | summarize_gmail_inbox | tool_registry.py (wrapper) | google.gmail.read | command_routing | Unstable | Needs connected Google Workspace account (OAuth/vault creds); clients mocked in tests. |
| T-130 | sync_google_drive | tool_registry.py (wrapper) | google.drive.sync | mcp_server | Unstable | Needs connected Google Workspace account (OAuth/vault creds); clients mocked in tests. |
| T-131 | take_screenshot | system_tasks.py | system.screen.read | 5 files (e.g. chained_tasks) | Verified |  |
| T-132 | tell_battery | system_tasks.py | system.action | 4 files (e.g. chained_tasks) | Verified |  |
| T-133 | tell_date | system_tasks.py | system.action | — none | Unverified | No test file names this tool. |
| T-134 | tell_time | system_tasks.py | system.action | 16 files (e.g. capability_risk) | Verified |  |
| T-135 | type_text | tasks_windows.py | system.input.control | 16 files (e.g. browser) | Verified |  |
| T-136 | update_setting | config.py | system.settings.write | 23 files (e.g. a11y) | Verified |  |
| T-137 | upload_google_drive_file | tool_registry.py (wrapper) | google.drive.write | capability_risk | Unstable | Needs connected Google Workspace account (OAuth/vault creds); clients mocked in tests. |
| T-138 | wait | tasks_windows.py | system.action | 60 files (e.g. api) | Verified |  |
| T-139 | watch_app_until_done | app_watcher.py | system.window.watch | 2 files (e.g. app_watcher) | Verified |  |
| T-140 | web_api_call | web_api.py | web.api.write | 3 files (e.g. roadmap_features) | Unstable | Arbitrary API write; needs network, auth via secret:// where configured. |
| T-141 | web_api_get | web_api.py | web.api.read | 2 files (e.g. followups) | Unstable | Arbitrary API URL; needs network + target shape. |
| T-142 | write_clipboard | system_tasks.py | system.input.control | — none | Unverified | No test file names this tool. |
| T-143 | write_file | tasks_files.py | filesystem.write | 14 files (e.g. approval_one_use) | Verified |  |
| T-144 | write_to_screen_line | tasks_windows_uia.py | system.input.control | — none | Unverified | No test file names this tool. |
| T-145 | open_workspace_path *(capability-only, no model schema)* | workspace_start.py via guard.call + capabilities.py | system.app.launch | test_workspace_start | Verified | Internal pseudo-tool: authorizes _open_path through the guard. Not callable by the model/agent loop (no schema/dispatch fn). See D-09. |
| T-000 | — tool groups / selection (not a tool) — | tool_groups.py + tool_registry.select_tools | — | test_task_quality, test_primitives_consistency, test_workflow_execution_fixes | Verified | Cap is 12 (Phase 0 §4.1). 10 groups: coding, computer, files, github, gitlab, google, home, notes, swarm, web. |

## 2. Voice & text commands (deterministic routing layer)

`assistant/commands.py` (~865 lines) routes in a fixed handler order
(`execute_single_command`), after chain splitting and phrase-routine
expansion, before the model fallback `ask_ai`. Handlers moved to
`commands_desktop.py` / `commands_system.py` / `command_handlers.py` keep
names and patch-points via re-export. The model-tool surface (§1) is what
the fallback and the agent loop then use; this section is the layer in
front of it that needs no model.


| ID | Command family | Implementation | Tests | Status | Needs / gaps |
|---|---|---|---|---|---|
| V-01 | Model chat fallback (ask_ai) | commands.py ask_ai → ai_brain/agent_loop | test_command_routing | Unstable | Everything unmatched goes to the local/cloud model; quality depends on model present. |
| V-02 | Chain splitting ('… and then …') | commands.py execute_command + command_chain.py | test_chained_tasks | Verified | Netflix profile compounds guarded (Phase 0). |
| V-03 | Phrase routines (config `routines`) | command_routines.py check_routines | test_routines_and_workspace | Verified | One phrase expands to several commands. |
| V-04 | Learned routines (suggest saver) | learned_routines.py (records 3× success, offers save) | test_roadmap_features | Verified | Writes into phrase-routine table only after user says yes. |
| V-05 | Dry-run control | commands.py handle_dry_run_control | test_dry_run | Verified | Rehearse consequential actions without executing. |
| V-06 | Teach / walkthrough guide | handle_teach_command, handle_guide_request (+ walkthrough_teach.py) | test_walkthrough_teach, test_guidance_matching | Unstable | Needs GUI + target apps open. |
| V-07 | Continue / cancel | handle_continue, handle_cancel | test_command_routing | Verified |  |
| V-08 | Model switch | handle_model_switch_command (model_selection.py) | test_model_routing | Verified | Routing logic tested; switched model must be installed. |
| V-09 | Explain (last action) | handle_explain_command | test_explain | Verified | Reads task journal. |
| V-10 | Failure report ('why did that fail') | handle_failure_command | test_command_routing | Verified |  |
| V-11 | Daily brief request | handle_brief_command (daily_brief.py) | test_round2_features | Verified | Push variant §6; this is on-request. |
| V-12 | Undo last action | handle_undo_command (undo.py, receipts.py) | test_dependability_round2 | Verified | Toast + spoken paths. |
| V-13 | Connection status | handle_connection_command | test_command_routing | Verified |  |
| V-14 | Schedule / calendar ask | handle_schedule_command (calendar_sync) | test_command_routing (routing only) | Duplicate | Routes to legacy calendar client; see T-0xx calendar duplicates D-06. |
| V-15 | Stuck-app help | handle_stuck_command (stuck.py) | test_stuck | Verified |  |
| V-16 | Settings read/change by voice | handle_settings_command | test_command_routing | Verified | Config writes go through config API + contract. |
| V-17 | Workspace start ('start <name>') | handle_workspace_command (workspace_start.py) | test_workspace_start, test_routines_and_workspace | Verified | Steps run via guard.call; per-step failure isolation. |
| V-18 | Personal shortcuts | handle_shortcut_command (command_shortcuts.py) | test_command_shortcuts, test_shortcut_sheet | Verified |  |
| V-19 | Focus mode on/off | handle_focus_command (focus_mode.py) | test_round2_features | Verified |  |
| V-20 | Clipboard history recall | handle_clipboard_history_command (clipboard_history.py) | test_clipboard_voice | Verified | Non-secret items only. |
| V-21 | Point-and-ask ('what is this') | handle_point_request (point_at.py, point_choice.py) | test_point_at, test_point_choice, test_point_question_routing | Unstable | Needs screen capture + OCR; engine fallback RapidOCR→Tesseract. |
| V-22 | Folder knowledge ask | handle_knowledge_request (folder_knowledge.py) | test_folder_knowledge | Unstable | Needs index built + LLM. |
| V-23 | Downloads inbox | handle_downloads_command (downloads_inbox.py) | test_downloads_inbox | Verified |  |
| V-24 | Workspace split (two apps side by side) | handle_workspace_split_command | test_routines_and_workspace | Verified |  |
| V-25 | Media control | handle_media_command | test_media_and_window | Verified |  |
| V-26 | Window snap | handle_window_snap_command | test_media_and_window | Verified |  |
| V-27 | Volume up/down/mute | handle_volume_command | test_command_routing | Verified |  |
| V-28 | Netflix profile + play | handle_netflix_profile_command (netflix_task.py, netflix_playback.py) | test_netflix_playback | Unstable | Needs Netflix signed in on desktop browser; matching tested with fakes. |
| V-29 | Atomic GUI commands (click/type/scroll…) | handle_atomic_gui_command → commands_desktop.py primitives | test_primitives_consistency, test_desktop_gate fixtures | Verified | Live-app drive is the desktop gate's separate tier (Unstable-live, see §8). |
| V-30 | Read screen aloud | handle_read_screen_command (vision.read_screen_text) | test_screen_query_safety | Verified | OCR engines: RapidOCR, Tesseract fallback. |
| V-31 | Write one line / sign text | handle_line_write_command | test_command_routing | Verified |  |
| V-32 | App open/close by name | handle_app_command (tasks_apps.py) | test_window_lookup, test_chained_tasks | Verified | Start-menu cache; warm_start thread. |
| V-33 | Web interact ('open X and …') | handle_web_interact_ai_command | test_workflow_execution_fixes | Verified | Routes into browser tools. |
| V-34 | Fast path (no-model deterministic routes) | fast_path.py | test_usefulness_palette_latency | Verified | Latency-tested; later handlers still model-fallback. |
| V-35 | Notes add/read/clear by voice | commands.py add_note/read_notes/clear_notes (notes.py) | test_notes | Verified | Clear is confirmation-gated (repo rule). |
| V-36 | Name change (assistant/user) | change_assistant_name, change_user_name | test_command_routing | Verified |  |
| V-37 | Emergency stop / resume (voice-adjacent) | safety_stop.py + /api/emergency-stop | test_safety_hardening | Verified | Also keyboard shortcuts (README §Emergency). |

## 3. HTTP/WebSocket API (117 endpoints, `assistant/api/`)

FastAPI app (`app.py` + 8 route modules) over the control plane
(`assistant/control/`). Auth is the pairing/bearer middleware in `app.py`
unless the row says otherwise; the route surface is pinned by a test so
endpoints cannot appear/disappear silently. "Tests" for the section:
`test_api`, `test_api_auth`, `test_api_hardening`, `test_api_route_surface`,
`test_api_tls`, `test_sse_ticket`, plus per-domain files in §7/§8.


| ID | Endpoint | File | Handler | Auth | Status | Needs / gaps |
|---|---|---|---|---|---|---|
| A-001 | GET / | app.py | root | public | Verified |  |
| A-002 | GET /api/auth/audit/rotations | app.py | list_rotation_audit | bearer/pairing | Verified |  |
| A-003 | POST /api/auth/rotate | app.py | rotate_token | bearer/pairing | Verified |  |
| A-004 | DELETE /api/devices/{device_id}/token | app.py | unpair_device | bearer/pairing | Verified |  |
| A-005 | GET /api/health | app.py | health_detail | public | Verified |  |
| A-006 | POST /api/pair | app.py | pair_device | pairing bootstrap | Verified |  |
| A-007 | POST /api/pair/code | app.py | pairing_code | pairing bootstrap | Verified |  |
| A-008 | POST /api/push/subscribe | app.py | push_subscribe | bearer/pairing | Unstable | Needs real browser permission + service worker; logic tested with fakes. |
| A-009 | POST /api/push/unsubscribe | app.py | push_unsubscribe | bearer/pairing | Unstable | Needs real browser permission + service worker; logic tested with fakes. |
| A-010 | GET /api/push/vapid-public-key | app.py | push_public_key | bearer/pairing | Unstable | Needs real browser permission + service worker; logic tested with fakes. |
| A-011 | GET /api/status | app.py | status | bearer/pairing | Verified |  |
| A-012 | POST /api/webhooks/sms | app.py | sms_inbound | provider signature | Unstable | Provider-signature webhook; needs live Twilio/Meta/Google config + public URL. |
| A-013 | POST /api/webhooks/voice | app.py | voice_incoming | provider signature | Unstable | Provider-signature webhook; needs live Twilio/Meta/Google config + public URL. |
| A-014 | POST /api/webhooks/voice/answer | app.py | voice_answer | provider signature | Unstable | Provider-signature webhook; needs live Twilio/Meta/Google config + public URL. |
| A-015 | GET /api/webhooks/whatsapp | app.py | whatsapp_verify | provider signature | Unstable | Provider-signature webhook; needs live Twilio/Meta/Google config + public URL. |
| A-016 | POST /api/webhooks/whatsapp | app.py | whatsapp_inbound | provider signature | Unstable | Provider-signature webhook; needs live Twilio/Meta/Google config + public URL. |
| A-017 | GET /health | app.py | health | public | Verified |  |
| A-018 | GET /api/activity | routes_activity.py | list_activity | bearer/pairing | Verified |  |
| A-019 | GET /api/commands/frequent | routes_activity.py | frequent_commands | bearer/pairing | Verified |  |
| A-020 | GET /api/commands/shortcuts | routes_activity.py | list_shortcuts | bearer/pairing | Verified |  |
| A-021 | POST /api/commands/shortcuts | routes_activity.py | create_shortcut | bearer/pairing | Verified |  |
| A-022 | DELETE /api/commands/shortcuts/{trigger} | routes_activity.py | delete_shortcut | bearer/pairing | Verified |  |
| A-023 | POST /api/emergency-stop | routes_activity.py | emergency_stop | bearer/pairing | Verified |  |
| A-024 | GET /api/event-types | routes_activity.py | list_event_types | bearer/pairing | Verified |  |
| A-025 | GET /api/notifications | routes_activity.py | list_notifications | bearer/pairing | Verified |  |
| A-026 | POST /api/notifications/{notification_id}/read | routes_activity.py | mark_notification_read | bearer/pairing | Verified |  |
| A-027 | POST /api/resume | routes_activity.py | resume | bearer/pairing | Verified |  |
| A-028 | GET /api/agents | routes_agents.py | list_agents | bearer/pairing | Verified |  |
| A-029 | POST /api/agents | routes_agents.py | register_agent | bearer/pairing | Verified |  |
| A-030 | GET /api/agents/health | routes_agents.py | agent_health | bearer/pairing | Verified |  |
| A-031 | GET /api/agents/{agent_id} | routes_agents.py | get_agent | bearer/pairing | Verified |  |
| A-032 | POST /api/agents/{agent_id}/disable | routes_agents.py | disable_agent | bearer/pairing | Verified |  |
| A-033 | POST /api/agents/{agent_id}/enable | routes_agents.py | enable_agent | bearer/pairing | Verified |  |
| A-034 | POST /api/agents/{agent_id}/heartbeat | routes_agents.py | agent_heartbeat | bearer/pairing | Verified |  |
| A-035 | POST /api/agents/{agent_id}/kill | routes_agents.py | kill_agent | bearer/pairing | Verified |  |
| A-036 | DELETE /api/agents/{agent_id}/token | routes_agents.py | revoke_agent_token | bearer/pairing | Verified |  |
| A-037 | GET /api/agents/{agent_id}/token | routes_agents.py | agent_token_status | bearer/pairing | Verified |  |
| A-038 | POST /api/agents/{agent_id}/token | routes_agents.py | mint_agent_token | bearer/pairing | Verified |  |
| A-039 | GET /api/approvals | routes_agents.py | list_approvals | bearer/pairing | Verified |  |
| A-040 | POST /api/approvals/{approval_id} | routes_agents.py | resolve_approval | bearer/pairing | Verified |  |
| A-041 | GET /api/confirmations | routes_agents.py | list_confirmations | bearer/pairing | Verified |  |
| A-042 | POST /api/confirmations/{req_id} | routes_agents.py | resolve_confirmation | bearer/pairing | Verified |  |
| A-043 | GET /api/devices | routes_agents.py | list_devices | bearer/pairing | Verified |  |
| A-044 | POST /api/devices | routes_agents.py | register_device | bearer/pairing | Verified |  |
| A-045 | POST /api/devices/{device_id}/heartbeat | routes_agents.py | device_heartbeat | bearer/pairing | Verified |  |
| A-046 | GET /api/helpers | routes_agents.py | list_agents | bearer/pairing | Verified |  |
| A-047 | POST /api/helpers | routes_agents.py | register_agent | bearer/pairing | Verified |  |
| A-048 | GET /api/permissions | routes_agents.py | list_permissions | bearer/pairing | Verified |  |
| A-049 | POST /api/permissions | routes_agents.py | grant_permission | bearer/pairing | Verified |  |
| A-050 | DELETE /api/permissions/{permission_id} | routes_agents.py | revoke_permission | bearer/pairing | Verified |  |
| A-051 | GET /api/secrets | routes_agents.py | list_secrets | bearer/pairing | Verified |  |
| A-052 | POST /api/secrets/grants | routes_agents.py | request_secret_grant | bearer/pairing | Verified |  |
| A-053 | POST /api/secrets/grants/{grant_id}/approve | routes_agents.py | approve_secret_grant | bearer/pairing | Verified |  |
| A-054 | POST /api/secrets/grants/{grant_id}/deny | routes_agents.py | deny_secret_grant | bearer/pairing | Verified |  |
| A-055 | POST /api/secrets/import-config | routes_agents.py | import_config_secrets | bearer/pairing | Verified |  |
| A-056 | POST /api/secrets/redeem | routes_agents.py | redeem_secret_grant | bearer/pairing | Verified |  |
| A-057 | DELETE /api/secrets/{name} | routes_agents.py | delete_secret | bearer/pairing | Verified |  |
| A-058 | PUT /api/secrets/{name} | routes_agents.py | put_secret | bearer/pairing | Verified |  |
| A-059 | GET /api/events/stream | routes_events.py | sse_activity_stream | bearer or SSE ticket | Verified |  |
| A-060 | POST /api/events/ticket | routes_events.py | mint_stream_ticket | bearer/pairing | Verified |  |
| A-061 | WEBSOCKET /ws/activity | routes_events.py | activity_stream | bearer or SSE ticket | Verified |  |
| A-062 | WEBSOCKET /ws/events | routes_events.py | event_stream | bearer or SSE ticket | Verified |  |
| A-063 | WEBSOCKET /ws/notifications | routes_events.py | notification_stream | bearer or SSE ticket | Verified |  |
| A-064 | DELETE /api/files | routes_files.py | delete_file | bearer/pairing | Verified |  |
| A-065 | GET /api/files | routes_files.py | list_files | bearer/pairing | Verified |  |
| A-066 | GET /api/files/download | routes_files.py | download_file | bearer/pairing | Verified |  |
| A-067 | POST /api/files/folder | routes_files.py | create_folder | bearer/pairing | Verified |  |
| A-068 | POST /api/files/move | routes_files.py | move_file | bearer/pairing | Verified |  |
| A-069 | GET /api/files/search | routes_files.py | search_files | bearer/pairing | Verified |  |
| A-070 | GET /api/files/shares | routes_files.py | list_shares | bearer/pairing | Verified |  |
| A-071 | POST /api/files/upload | routes_files.py | upload_file | bearer/pairing | Verified |  |
| A-072 | GET /handoff/{token} | routes_files.py | handoff_file | handoff token | Verified |  |
| A-073 | GET /api/capabilities | routes_policy.py | list_capabilities | bearer/pairing | Verified |  |
| A-074 | POST /api/capabilities/request | routes_policy.py | request_capability | bearer/pairing | Verified |  |
| A-075 | GET /api/policies | routes_policy.py | list_policies | bearer/pairing | Verified |  |
| A-076 | POST /api/policies | routes_policy.py | add_policy | bearer/pairing | Verified |  |
| A-077 | DELETE /api/policies/{rule_id} | routes_policy.py | remove_policy | bearer/pairing | Verified |  |
| A-078 | GET /api/system/clipboard | routes_system.py | get_remote_clipboard | bearer/pairing | Verified |  |
| A-079 | POST /api/system/clipboard | routes_system.py | set_remote_clipboard | bearer/pairing | Verified |  |
| A-080 | POST /api/system/focus | routes_system.py | system_focus | bearer/pairing | Verified |  |
| A-081 | POST /api/system/notify-test | routes_system.py | send_test_notification | bearer/pairing | Verified |  |
| A-082 | GET /api/system/overview | routes_system.py | system_overview | bearer/pairing | Verified |  |
| A-083 | POST /api/system/remote-input | routes_system.py | send_remote_input | bearer/pairing | Unstable | Needs live desktop session / microphone + model. |
| A-084 | GET /api/system/screenshot | routes_system.py | system_screenshot | bearer/pairing | Unstable | Needs live desktop session / microphone + model. |
| A-085 | POST /api/system/voice | routes_system.py | transcribe_remote_voice | bearer/pairing | Unstable | Needs live desktop session / microphone + model. |
| A-086 | GET /api/system/watchers | routes_system.py | list_watchers | bearer/pairing | Verified |  |
| A-087 | POST /api/system/watchers | routes_system.py | create_watcher | bearer/pairing | Verified |  |
| A-088 | DELETE /api/system/watchers/{watch_id} | routes_system.py | cancel_watcher | bearer/pairing | Verified |  |
| A-089 | GET /api/tasks | routes_tasks.py | list_tasks | bearer/pairing | Verified |  |
| A-090 | POST /api/tasks | routes_tasks.py | create_task | bearer/pairing | Verified |  |
| A-091 | POST /api/tasks/plan | routes_tasks.py | plan_goal | bearer/pairing | Verified |  |
| A-092 | POST /api/tasks/resume | routes_tasks.py | resume_interrupted | bearer/pairing | Verified |  |
| A-093 | GET /api/tasks/{task_id} | routes_tasks.py | get_task | bearer/pairing | Verified |  |
| A-094 | POST /api/tasks/{task_id}/cancel | routes_tasks.py | cancel_task | bearer/pairing | Verified |  |
| A-095 | POST /api/tasks/{task_id}/complete | routes_tasks.py | complete_task | bearer/pairing | Verified |  |
| A-096 | POST /api/tasks/{task_id}/delegate | routes_tasks.py | delegate_step | bearer/pairing | Verified |  |
| A-097 | POST /api/tasks/{task_id}/run | routes_tasks.py | run_task | bearer/pairing | Verified |  |
| A-098 | POST /api/tasks/{task_id}/steps/finish | routes_tasks.py | finish_step | bearer/pairing | Verified |  |
| A-099 | POST /api/tasks/{task_id}/steps/start | routes_tasks.py | start_step | bearer/pairing | Verified |  |
| A-100 | GET /api/google/calendar | routes_workspace.py | google_calendar | bearer/pairing | Unstable | Google/Home live account or device required; clients mocked in tests. |
| A-101 | POST /api/google/calendar/events | routes_workspace.py | google_create_event | bearer/pairing | Unstable | Google/Home live account or device required; clients mocked in tests. |
| A-102 | POST /api/google/connect | routes_workspace.py | google_connect | bearer/pairing | Unstable | Google/Home live account or device required; clients mocked in tests. |
| A-103 | POST /api/google/disconnect | routes_workspace.py | google_disconnect | bearer/pairing | Unstable | Google/Home live account or device required; clients mocked in tests. |
| A-104 | POST /api/google/docs | routes_workspace.py | google_create_doc | bearer/pairing | Unstable | Google/Home live account or device required; clients mocked in tests. |
| A-105 | GET /api/google/drive | routes_workspace.py | google_drive | bearer/pairing | Unstable | Google/Home live account or device required; clients mocked in tests. |
| A-106 | POST /api/google/drive/export | routes_workspace.py | google_drive_export | bearer/pairing | Unstable | Google/Home live account or device required; clients mocked in tests. |
| A-107 | GET /api/google/drive/search | routes_workspace.py | google_drive_search | bearer/pairing | Unstable | Google/Home live account or device required; clients mocked in tests. |
| A-108 | GET /api/google/drive/semantic-search | routes_workspace.py | google_drive_semantic_search | bearer/pairing | Unstable | Google/Home live account or device required; clients mocked in tests. |
| A-109 | POST /api/google/drive/sync | routes_workspace.py | google_drive_sync | bearer/pairing | Unstable | Google/Home live account or device required; clients mocked in tests. |
| A-110 | POST /api/google/drive/upload | routes_workspace.py | google_upload | bearer/pairing | Unstable | Google/Home live account or device required; clients mocked in tests. |
| A-111 | GET /api/google/gmail | routes_workspace.py | google_gmail | bearer/pairing | Unstable | Google/Home live account or device required; clients mocked in tests. |
| A-112 | POST /api/google/gmail/draft | routes_workspace.py | google_draft_email | bearer/pairing | Unstable | Google/Home live account or device required; clients mocked in tests. |
| A-113 | POST /api/google/gmail/send | routes_workspace.py | google_send_email | bearer/pairing | Unstable | Google/Home live account or device required; clients mocked in tests. |
| A-114 | POST /api/google/slides | routes_workspace.py | google_create_slides | bearer/pairing | Unstable | Google/Home live account or device required; clients mocked in tests. |
| A-115 | GET /api/google/status | routes_workspace.py | google_status | bearer/pairing | Unstable | Google/Home live account or device required; clients mocked in tests. |
| A-116 | POST /api/home/control | routes_workspace.py | home_control | bearer/pairing | Unstable | Google/Home live account or device required; clients mocked in tests. |
| A-117 | GET /api/home/devices | routes_workspace.py | home_devices | bearer/pairing | Unstable | Google/Home live account or device required; clients mocked in tests. |

## 4. GUI surfaces (CustomTkinter dashboard + overlay)


| ID | Surface | Implementation | Tests | Status | Needs / gaps |
|---|---|---|---|---|---|
| G-01 | Dashboard shell (sidebar/topbar/log/drawer) | gui/app.py, widgets/sidebar.py, widgets/topbar.py, widgets/system_log.py, widgets/drawer.py | test_gui, test_dashboard_modals, test_dashboard_truth | Verified | Headless widget tests; live Tk pass is manual. |
| G-02 | Home page | gui/pages/home_page.py | test_gui | Verified |  |
| G-03 | Projects page | gui/pages/projects_page.py | test_gui_tasks | Verified | Drives coding workflow via gui/tasks; live runs need model (tool T-rows Unstable). |
| G-04 | Devices page | gui/pages/devices_page.py | test_gui | Verified |  |
| G-05 | Files page (shares, open-in-folder) | gui/pages/files_page.py | test_files (via API+resolve) | Verified | All access through files.resolve(). |
| G-06 | Google page | gui/pages/google_page.py | test_gui_cloud_layout | Verified | Live actions = §7 Google rows (Unstable). |
| G-07 | Web page (task progress card) | gui/pages/web_page.py + gui/tasks.py (preview_plan, start_web_task) | test_gui_tasks | Verified | Local or remote plane (vave_server) behind one card. |
| G-08 | Activity page (journal/tasks) | gui/pages/activity_page.py | test_gui_journal | Verified |  |
| G-09 | Settings page (+general/security/cloud) | gui/pages/settings_page.py + settings_*.py mixins | test_gui, test_config_contract | Verified | Security tab edits policy/secrets surfaces. |
| G-10 | Approval modal + headless approvals | gui/widgets/approval_modal.py | test_gui_headless_approvals, test_dashboard_modals | Verified | Same queue as CLI --approvals and the app/PWA approvals screens. |
| G-11 | Command palette (+memory) | gui/widgets/command_palette.py, gui/palette_memory.py | test_usefulness_palette_latency | Verified | Frecency store; latency-tested. |
| G-12 | Notifications modal | gui/widgets/notifications_modal.py | test_gui | Verified |  |
| G-13 | Help sheet / shortcut sheet | gui/widgets/help_sheet.py, widgets/shortcut_sheet.py | test_shortcut_sheet | Verified |  |
| G-14 | Toast (undo/action feedback) | gui/widgets/toast.py (+ receipts.py, try_it.py card) | test_dependability_round2 | Verified | Try-it card dismissal logged (Phase 0 fix). |
| G-15 | Presence overlay orb | gui/overlay.py (Tk always-on-top per README Desktop Presence) | test_overlay | Verified | State-reactive; live window-stack behavior manual. |
| G-16 | System tray (close-to-tray) | gui/tray.py | test_gui | Verified | Windows tray; config close_to_tray. |
| G-17 | First-run wizard | gui/wizard.py | test_gui_wizard | Verified |  |
| G-18 | Region select + screen pointing | gui/region_select.py, gui/screen_pointing.py | test_region_select, test_vision_pointing | Verified |  |
| G-19 | Guidance halo/highlight | gui/guidance_halo.py (+ guidance.py engine) | test_guidance_halo, test_guidance_overlay | Verified |  |
| G-20 | Screen-write line widget path | gui/scrolling.py + write_to_screen_line tool T-row | test_gui | Unverified | Tool itself has zero direct tests (D-05). |
| G-21 | GUI support libs (theme/icons/a11y/ui_queue/store/redaction) | gui/theme.py, icons.py, a11y.py, ui_queue.py, store.py, redaction.py | test_a11y, test_gui_contracts | Verified | a11y.name_button rule enforced by tests. |

GUI rules from the repo map hold throughout: CustomTkinter only on the
main thread, workers emit through `EventBus`, icon-only buttons via
`a11y.name_button`, and the GUI never starts microphone listening itself
(the Home page voice toggle asks the controller; see `test_gui`/`test_overlay`).


## 5. CLI entry points & scripts


| ID | Entry point | Implementation | Tests | Status | Needs / gaps |
|---|---|---|---|---|---|
| C-01 | `vave --gui` / `vave gui` dashboard | main.py → vave_gui.py/gui/app.py | test_main_cli, test_gui | Verified |  |
| C-02 | `vave --server` / `vave serve` control-plane API | main.py --host/--port → assistant/api/server.py | test_api, test_remote_host_startup | Verified | Bind 127.0.0.1 default; 0.0.0.0 for phone. |
| C-03 | `python -m assistant.api` | assistant/api/__main__.py | test_api | Verified | Same app as --server. |
| C-04 | Voice loop (default) / `--once` | main.py → controller.run_forever / run_once | test_controller | Unstable | Needs microphone; loop logic tested with fakes. Never auto-run in verification (repo rule). |
| C-05 | `--text "…" [--no-speech]` one-shot | main.py | test_main_cli | Verified | Primary automation entry. |
| C-06 | `--smoke-test` / `vave smoke` | assistant/smoke_test.py (11 checks) | Phase 0 gate | Verified | Stubs all desktop side effects. |
| C-07 | `--doctor [--json] [--repair-safe]` | assistant/doctor*.py (system/brain/common/selftest) | test_doctor, test_doctor_cli, test_doctor_unified | Verified | Repair keeps config.json.bak; drops never-read keys. |
| C-08 | `--diagnostics` support bundle | assistant/diagnostics.py (redacted zip) | test_setup_and_diagnostics | Verified |  |
| C-09 | `--eval` usefulness eval | assistant/usefulness_eval.py | — (live only) | Unstable | Calls the installed model; run only when asked (repo rule). |
| C-10 | Approval admin: `--approvals --notify`, `--approve ID --always`, `--deny ID` | main.py + approvals.py | test_approvals, test_approval_one_use | Verified | --always = 1-hour allow. |
| C-11 | `--toast-action vave://…` URI answers | main.py + uri_actions.py | test_approval_one_use | Verified | Nonce-bound single-question answers. |
| C-12 | `--revoke-handoff TOKEN_OR_URL` | main.py + routes_files handoff store | test_files | Verified | Deletes copied file too. |
| C-13 | `--dry-run`, `--auto-approve-safe` | main.py + guard/dry-run policy | test_dry_run | Verified | Auto-approve-safe only reaches guard-safe tools. |
| C-14 | `vave pair` pairing-code client | main.py _pair_args → API /api/pair/code | test_api_auth | Verified |  |
| C-15 | Console script `vave …` subcommands | main.py _SUBCOMMANDS (gui/serve/once/smoke/doctor/approvals/approve/deny) | test_main_cli | Verified | Flag forms keep working. |
| C-16 | `python -m assistant.cloud_brain [--set-key]` | assistant/cloud_brain.py CLI | test_cloud_brain | Verified | Key entry writes vault, never logs (repo rule). |
| C-17 | `python -m assistant.mcp_server` (stdio) | assistant/mcp_server.py main() | test_mcp_server, test_mcp_limits | Verified | allowlist + max-calls limits; risky tools gated. 2D note (status unchanged): origin `mcp` explicit policy — sensitive/destructive need plane/stored grant, else immediate deny; enumeration grants nothing (`test_origin_isolation` McpOriginPolicyTests). |
| C-18 | Emergency keyboard shortcuts | assistant/hotkeys.py (push-to-talk etc.) | test_push_to_talk | Verified | README lists them; push_to_talk_hotkey config. |

| ID | Script | Implementation | Tests | Status | Needs / gaps |
|---|---|---|---|---|---|
| S-01 | scripts/run_tests.py (fast/slow gate + lock) | scripts/run_tests.py | itself (Phase 0 gate) | Verified | Machine-wide lock; auto-relaunches into ./venv; flaky report. |
| S-02 | scripts/run_desktop_gate.py | fixtures + live-apps + optional --model tiers | test_desktop_gate | Verified | Fixtures tier = CI; live-apps tier needs idle desktop (Unstable-live). |
| S-03 | scripts/check_version.py | pyproject vs installer.iss | CI step | Verified |  |
| S-04 | scripts/lock_requirements.py | requirements.lock check/regen | CI step | Verified | 44 packages at Phase 0. |
| S-05 | scripts/bench_cold_start.py | fresh-process import timings | test_cold_start_bench | Verified | Numbers in baseline doc §6. |
| S-06 | scripts/latency_bench.py | routing latency p95 (50 ms budget) | test_latency_bench | Verified |  |
| S-07 | scripts/bench_model_tiers.py | model tier benchmark harness | test_model_tier_bench | Experimental | Measurement only; not a production path. |
| S-08 | scripts/coverage_report.py | stdlib-only line coverage of assistant/ | — | Verified | coverage.py deliberately not a dependency. |
| S-09 | scripts/build_voice_pack.py | offline voice pack builder | test_voice_pack | Unstable | Piper voice presence gates TTS tier (§7). |
| S-10 | scripts/probe_tool_choice.py | ask model to pick a tool, discard call | — | Unverified | Manual probe; needs live model. |
| S-11 | scripts/probe_chained_tasks.py / probe_task_chain.py / probe_click.py | manual desktop probes | — | Unverified | Dev probes; do not run during gate (Phase 0 §7.1). |
| S-12 | scripts/pm_proof.py | repo stability-plan §5 disposable-repo proof | test_coding_supervisor (Section-5 phenomena are separate) | Unverified | Stability-plan evidence script; needs model. |
| S-13 | scripts/test_autonomous_levels.py | autonomy levels 1-3 benchmark | — | Experimental | Benchmark harness, live desktop. |
| S-14 | scripts/test_history_report.py | cross-checkout test history view | test_test_history_report | Verified |  |
| S-15 | scripts/tool_usage_report.py | tool reach vs capability coverage | test_tool_usage_report | Partial | Logic tested; docstring counts stale (138/49 vs 142/143 now). D-07. |
| S-16 | scripts/wakeword_report.py | wake-word detection outcome report | test_wakeword_measurement | Verified | Reads wakeword event log. |
| S-17 | scripts/release_notes.py | notes from git history since v* tag | test_release_notes | Verified |  |
| S-18 | scripts/main_shortcut.py | desktop shortcut to local build | test_main_shortcut | Unverified | Windows shell side effect; trivial. |
| S-19 | scripts/start_remote_host.py | headless Ollama+API launcher (Telegram leg removed in 2C.1) | test_remote_host_startup | Unstable | Starts long-lived services; condition = local model stack. |
| S-20 | scripts/install_tailscale.ps1 | Tailscale install helper | — | Unverified | System-changing installer script. |
| S-21 | scripts/land.sh <branch> | fast-forward main in its worktree + push | — | Unverified | Not run in Phase 0/1 (no-push rule). --dry-run prints plan. |

## 6. Background services (threads, loops, singletons)


Started by `bootstrap_safety(start_runtime_services=...)` for the always-on
ones, by mode entry in `main.py`, or on demand. The suite lock in
`run_tests.py` serializes gate runs; services themselves are exercised
with loop ticks driven by tests, not wall-clock waits, wherever a test
exists.

| ID | Service | Implementation | Tests | Status | Needs / gaps |
|---|---|---|---|---|---|
| B-01 | EventBus (in-process pub/sub) | assistant/events.py; configured in bootstrap.py | test_events, test_bootstrap | Verified | Workers emit; GUI consumes on main thread. |
| B-02 | Audit ledger (JSONL, rotating) | assistant/audit.py (5 MB × 20 backups) | test_bootstrap | Verified | No secrets in events (repo rule). |
| B-03 | Guard + Confirm policy | assistant/guard.py, confirm.py (configured at bootstrap) | test_safety_hardening, test_capabilities | Verified | Safety layer kept intact per repo map. |
| B-04 | Health sweep loop | assistant/health_sweep.py Thread(_loop); start_runtime_services | test_health_sweep | Verified | Sleeps first; only touches existing plane. |
| B-05 | Reliability supervisor loop | assistant/reliability/supervisor.py Thread(_loop) | test_reliability_runtime | Verified | Lightweight; full probes only via doctor. |
| B-06 | Circuit breaker (cloud/edge) | assistant/reliability/circuit_breaker.py | test_phase1_reliability | Verified | Used by speech + cloud chain. |
| B-07 | Browser worker thread | assistant/browser/session.py _BrowserThread | test_browser, test_web_probes | Verified | 120 s call timeout → thread abandoned + relaunch (D-04). |
| B-08 | Speech audio worker + cadence | assistant/speech.py Thread(_audio_worker), Thread(_cadence_loop) | test_speech_lifecycle | Verified | Engines themselves §7. |
| B-09 | Controller task runner | assistant/controller.py Thread(_runner) task-auto-resume | test_controller | Verified |  |
| B-10 | Wakeword worker | assistant/wakeword.py Thread(_wakeword_worker) | test_wakeword, test_wakeword_lazy | Unstable | Needs mic + openWakeWord model; quiet-disable on failure. |
| B-11 | Barge-in listener | assistant/barge_in.py Thread(_run) | test_barge_in | Unstable | Mic energy gate while speaking. |
| B-12 | Interrupter / safety stop | assistant/interrupter.py, safety_stop.py | test_safety_hardening | Verified |  |
| B-13 | Telegram long-poll worker | — removed in 2C.1 (`90b9244`) | — (5 test files deleted) | Decommissioned | Owner decision (ADR-0006); mobile app/PWA are the remote channels. |
| B-14 | Telegram reminder worker | — firing preserved: `assistant/channels/base.py` reminder worker (2C.1, `06f7e73`) | test_reminders, test_channels | Decommissioned | The Telegram-thread incarnation is gone; chat reminders fire from the channels worker. |
| B-15 | Daily brief push loop | assistant/brief_push.py Thread(_loop); started main.py:424 + gui/app.py:255 | test_dependability_round2 | Unstable | Due daily at config hour; needs ntfy topic (Telegram leg removed in 2C.1). |
| B-16 | Clipboard history watcher | assistant/clipboard_history.py Thread(_loop) | test_clipboard_voice | Verified | Config-gated; non-secret capture policy. |
| B-17 | Knowledge auto-refresh loop | assistant/knowledge_refresh.py Thread(_loop) | test_knowledge_refresh | Verified | Interval from config; folder index only. |
| B-18 | Folder knowledge background indexer | assistant/folder_knowledge.py Thread(_index_in_background) | test_folder_knowledge | Unstable | Embeddings/LLM conditions. |
| B-19 | Scheduled routines loop | assistant/routines.py Thread(_loop) over scheduled_routines | test_routines_and_workspace | Verified | Missed intervals run once, no backfill storm. |
| B-20 | Walkthrough teach loop | assistant/walkthrough_teach.py Thread(self._loop) | test_walkthrough_teach | Unstable | GUI/app conditions. |
| B-21 | App watcher threads (per watch) | assistant/app_watcher.py Thread(_run_watch) | test_app_watcher | Verified | Window-state polling. |
| B-22 | Overwatch engine loop | assistant/overwatch/engine.py Thread(self._run_loop); configure() at bootstrap, start via tool | test_bootstrap (configure only) | Unverified | start/stop_overwatch tools zero direct tests; UIAutomation(optional import). 2D note (status unchanged): click classified (`system.input.control`, not model-offered), explicit origin `overwatch`, scope/limiter/kill tested via fakes — live UIA click remains Unverified (D-13). |
| B-23 | API server thread(s) | assistant/api/server.py Thread(self._run) uvicorn; TLS variant assistant/api/tls.py | test_api, test_api_tls | Verified |  |
| B-24 | API auto-resume on startup | assistant/api/app.py Thread(_auto_resume) + config auto_resume_tasks | test_task_resume | Verified |  |
| B-25 | Control executor (task threads + lease renew) | assistant/control/executor.py Thread(self._run_quietly), Thread(renew) | test_control_plane, test_executor | Verified | CancelToken between tool calls; ambiguous-failure stop. |
| B-26 | Control notifier delivery loop | assistant/control/notifier.py Thread(self._deliver_loop) | test_notifier | Verified |  |
| B-27 | Idle model unload runner | assistant/idle_unload.py Thread(_runner) | test_round2_features, test_api | Verified | Ollama unload after config idle minutes. |
| B-28 | Remote-plane event follower | assistant/remote.py Thread(_follow_events) when vave_server set | test_remote_host_startup | Unstable | Needs reachable remote host. |
| B-29 | Warm-start cache warmer | assistant/bootstrap.py warm_start() off-main-thread | test_cold_start_bench | Verified | Start-menu + app caches. |
| B-30 | Desktop execution ask thread | assistant/desktop_execution.py Thread(ask) | test_desktop_execution | Verified | Foreground-window execution context. |
| B-31 | Call-context wrapper threads | assistant/call_context.py Thread(wrapper) | test_control_plane | Verified | Origin/grant/cancellation propagation. |
| B-32 | Self-evolution EOD summary | assistant/self_evolution (on-demand via tools/GUI, no daemon found) | test_self_evolution | Experimental | Auto-implement frozen (Phase 0); recording/approving live. |

## 7. Integrations & external dependencies


| ID | Integration | Implementation | Tests | Status | Needs / gaps |
|---|---|---|---|---|---|
| I-01 | Ollama text models (tiers qwen2.5:3b etc.) | assistant/ai_brain.py, model_router.py, model_selection.py; config llm_model* | test_model_routing, test_orchestrator | Unstable | Needs ollama running + model pulled; routing logic itself Verified. |
| I-02 | Ollama vision model (moondream) | assistant/vision.py analyze_screen; config vlm_model | test_vision_pointing (pointing), analyze mocked | Unstable | Needs VLM pulled. |
| I-03 | Cloud provider chain (RC1) | assistant/cloud_brain.py: Cloudflare, Z.AI, Groq, Gemini, Cerebras, Mistral, OpenRouter, SambaNova, NVIDIA, GitHub Models, Together, HF, Featherless + cloud_plan.py | test_cloud_brain | Unstable | Needs per-provider keys (vault) + network; daily caps local-budgeted. |
| I-04 | Edge TTS (cloud neural) | assistant/speech.py _audio_worker opt-in (en-US-JennyNeural) | No live request | Unstable | Network + circuit breaker; falls back offline. |
| I-05 | Piper TTS (offline) | assistant/speech.py _get_piper_voice + winsound playback | Ryan synthesis probe | Unstable | Needs voice model file (voice pack); Windows playback path. |
| I-06 | pyttsx3 / SAPI | assistant/speech.py system voice | test_speech_lifecycle | Partial | Default system voice, playback pending. |
| I-07 | faster-whisper STT | assistant/speech.py transcribe_local/_load_whisper; config stt_engine, whisper_model=base.en | test_speech_lifecycle | Unstable | CUDA→CPU fallback; model download absent in base build (voice_pack). |
| I-08 | SpeechRecognition (Google web STT) | assistant/speech.py setup_voice/_get_recognizer | test_speech_lifecycle | Unstable | Network recognition; 'auto' prefers whisper when installed. |
| I-09 | openWakeWord (ONNX) | assistant/wakeword.py _load_wakeword_model (default hey_jarvis) | test_wakeword_lazy | Unstable | Mic + model; custom .onnx path supported. |
| I-10 | Playwright/Chromium session | assistant/browser/session.py (dedicated browser profile dir) | test_browser, test_web_probes (real local sites) | Verified | 5-site probe harness runs real Chromium against localhost fixtures. |
| I-11 | pyautogui + UIAutomation desktop drive | assistant/system_tasks.py (tasks_windows.py, tasks_windows_uia.py), vision.py template match | test_desktop_gate fixtures; live tier separate | Unstable | Fixtures Verified; live apps need idle interactive desktop (run_desktop_gate live tier). |
| I-12 | OCR: RapidOCR primary, Tesseract fallback | assistant/point_at.py _rapid_text/_tesseract_text, vision.py | test_ocr_click, test_vision_pointing | Verified | Two-engine fallback; missing engines degrade to error text. |
| I-13 | ChromaDB vector memory/docs | assistant/memory.py (persistent client, data dir) | test_memory_quality | Verified | remember/recall; ingest/QA generation tiers Unstable (T-rows). |
| I-14 | Google Drive API (+ semantic index) | assistant/workspace/drive.py + drive_indexer.py; tools via tool_registry wrappers; /api/google/drive* | test_google_api, test_drive_indexer | Unstable | OAuth/vault creds (workspace/auth.py); local index. Live proof pending. |
| I-15 | Gmail API (read/draft/send) | assistant/workspace/gmail.py; /api/google/gmail* | test_gmail_verified | Unstable | Live-account proof pending. |
| I-16 | Google Calendar/Docs/Slides APIs | assistant/workspace/calendar.py, docs_sheets.py, slides.py; /api/google/{calendar,docs,slides} | test_google_api | Unstable | Live-account proof pending; legacy calendar_sync client = Duplicate D-06. |
| I-17 | IMAP/SMTP Gmail transport | assistant/email_tasks.py (imap.gmail.com / smtp.gmail.com:465) | — (tools zero-mention) | Duplicate | Canonical candidate: Gmail API. IMAP remains for app-password setups. D-06. |
| I-18 | GitHub REST API | assistant/github_agent.py | test_developer_git (mentions) | Unstable | Token + network; fix/merge-write scope needs repo perms. |
| I-19 | GitLab REST API | assistant/gitlab_agent.py | test_gitlab_agent | Unstable | Token + network; incl. merge tool (highest-risk write). |
| I-20 | Home Assistant REST | assistant/home.py; /api/home/* | test_home_assistant | Unstable | Needs reachable HA + token. |
| I-21 | Telegram Bot API | — removed in 2C.1 (`90b9244`) | — (5 test files deleted) | Decommissioned | Owner decision (ADR-0006). **The bot token from git history must still be rotated** (F-07) — decommissioning the code does not un-leak the credential. |
| I-22 | WhatsApp Cloud API | assistant/channels/whatsapp.py + /api/webhooks/whatsapp | test_channels | Unstable | Meta app/token/verify token + public URL. |
| I-23 | Twilio SMS | assistant/channels/sms_twilio.py + /api/webhooks/sms | test_channels | Unstable | Twilio creds + signature validation implemented. |
| I-24 | Twilio Voice (TwiML gather) | assistant/channels/voice_twilio.py + /api/webhooks/voice* | test_channels | Unstable | Calling-a-phone-back flow; live call unproven here. |
| I-25 | Web Push (VAPID) | assistant/web_push.py + /api/push/*; mobile/pwa sw.js | test_web_push, test_push_delivery | Unstable | Browser permission/SW live proof pending. |
| I-26 | ntfy push (brief channel) | assistant/brief_push.py deliver_brief (ntfy_send seam) | test_dependability_round2 | Unstable | Needs ntfy_topic/server; ntfy only since 2C.1. |
| I-27 | MCP stdio clients (external hosts) | assistant/mcp_server.py serve() JSON-RPC over stdio | test_mcp_server, test_mcp_limits | Verified | Real protocol loop in tests; allowlist + call caps. 2D note (status unchanged): arguments cannot spoof origin (extra `origin` arg → TypeError, no execution); per-call origin `mcp` policy (`test_origin_isolation`). |
| I-28 | OpenClaw CLI (external worker) | assistant/integrations/openclaw.py + assistant/openclaw.py bridge | test_openclaw, test_openclaw_integration | Unstable | CLI at E:\programs\openclaw default / config path; graceful absence. |
| I-29 | OpenCode CLI | assistant/integrations/opencode.py | test_opencode_integration | Unstable | CLI presence gated. |
| I-30 | Antigravity `agy` CLI (primary PM engine) | assistant/integrations/antigravity.py via project_manager engine dispatch | test_antigravity_integration | Unstable | No direct tool (D-08); availability-gated silently. |
| I-31 | Ollama model directory mgmt | assistant/model_directory? (config ollama_models_dir) + bootstrap apply | test_model_directory | Verified |  |
| I-32 | Windows notifications + vave:// URI actions | assistant/uri_actions.py, notify paths | test_approval_one_use | Verified | Toast buttons answer own approval only. |
| I-33 | Tailscale (remote reach) | scripts/install_tailscale.ps1 only | — | Unverified | No in-app integration surface found. |

## 8. Internal platforms (no direct user surface)


| ID | Platform | Implementation | Tests | Status | Needs / gaps |
|---|---|---|---|---|---|
| P-01 | Safety: guard policy engine | assistant/guard.py (+ shell_guard.py, capability risk tiers) | test_capability_risk, test_shell_guard_obfuscation | Verified | Zero-trust deny-by-default for unmapped tools. |
| P-02 | Safety: confirmations + approvals queue | assistant/confirm.py, approvals.py (one-use, expiry) | test_approval_one_use, test_approvals, test_confirmation_words | Verified | Headless-safe: unanswered → queue, never auto-run. |
| P-03 | Safety: audit ledger | assistant/audit.py | test_bootstrap | Verified | Redacted events; secrets never logged. |
| P-04 | Secrets vault + grants + broker | assistant/control/secrets.py, secret_broker.py, plane.secrets.put() | test_secrets, test_secret_kdf | Verified | secret:// refs; per-capability resolve. |
| P-05 | Capability registry (143 mappings; 145 at freeze) | assistant/control/capabilities.py TOOL_CAPABILITIES | test_capabilities (mapping completeness) | Verified | 143 caps vs 142 tools: open_workspace_path extra (D-09). |
| P-06 | Control store SQLite + migrations | assistant/control/store.py, store_migrations.py | test_store_corruption, test_store_migrations | Verified | Corruption-recovery tested. |
| P-07 | Control planner (LLM plan + deterministic guards) | assistant/control/planner.py (sequential-order enforcement, JSON extraction) | test_control_plane | Unstable | Plan quality needs model; guardrails deterministic. |
| P-08 | Control executor (retry/cancel/lease/ambiguous-stop) | assistant/control/executor.py | test_executor, test_task_claims | Verified | State-changing failures are not blindly replayed. |
| P-09 | Task adapters (native loop / HTTP agents) | assistant/control/adapters.py NativeAdapter/HttpAdapter + registry | test_agents, test_control_plane | Verified | HTTP contract {instruction,context}->{output}; TLS+redirect checks. |
| P-10 | Agent/device token auth + pairing | assistant/control/agent_auth.py, assistant/api/auth.py | test_agent_tokens, test_agent_token_expiry, test_api_auth | Verified | Pairing codes expire 10 min; rotation audited. |
| P-11 | Files sandbox (resolve-or-refuse) | assistant/files.py resolve() + file_shares config | test_files, test_workspace_gateway | Verified | Every file surface funnels here (repo rule). |
| P-12 | Doctor suite (checks + safe repair) | assistant/doctor.py + doctor_system/brain/common/selftest | test_doctor* ×3, test_phase4_security_doctor | Verified | --repair-safe backs up config first. |
| P-13 | Diagnostics bundle (redacted zip) | assistant/diagnostics.py | test_setup_and_diagnostics | Verified | Redaction via gui/redaction.py rules. |
| P-14 | Backup / restore / transfer / recovery | assistant/data_backup.py, secrets_backup.py, settings_transfer.py, store_recovery.py | test_backup_publish, test_backup_restore_drill | Verified | Restore drill is a test, not a hope. |
| P-15 | Degraded-mode fallbacks | assistant/reliability/* + degraded paths (voice/cloud/model) | test_degraded_modes | Verified | Design premise of dual engines in §7. |
| P-16 | Smoke test (11 stubbed checks) | assistant/smoke_test.py | gate step (Phase 0) | Verified | Must stay side-effect-free. |
| P-17 | Usefulness eval (~20 scored requests) | assistant/usefulness_eval.py | — (live, on demand) | Unstable | Calls installed model; recorded per run. |
| P-18 | Crash reporting hooks | assistant/crash_report.py install() | test_crash_report | Verified | Versioned tracebacks to logs/. |
| P-19 | Logging setup (bus-fed, rotating) | assistant/logging_setup.py | test_bootstrap | Verified |  |
| P-20 | Paths/instance guard (single instance, writable data root) | assistant/paths.py, instance_guard.py, instance_lock tests | test_instance_lock, test_data_dir_guard | Verified | Installed-app writable profile handling. |
| P-21 | Task journal/progress/receipts | assistant/task_journal.py, task_progress.py, receipts.py | test_task_journal, test_task_progress, test_receipts | Verified | Feeds explain + undo + dashboard truth. |
| P-22 | Model routing/ledger/stats/tier decisions | assistant/model_router.py, model_selection.py, model_ledger.py, model_stats.py, latency.py | test_model_routing, test_model_ledger, test_latency_bench | Verified | Decisions deterministic; chosen model may be absent (Unstable §7). |
| P-23 | Question answering (pending prompt) | assistant/questions.py | test_journal_reply | Verified | Spoken/typed answers to running tasks. |
| P-24 | Try-it card (feature hints) | assistant/try_it.py | test_dependability_round2 (wiring) | Verified | Dismissal setting; Phase 0 logging fix. |
| P-25 | Coverage floors (meta-tests) | tests/test_coverage_floors.py | gate | Verified | Pins minimum coverage areas so suites cannot silently thin. |
| P-26 | Settings transfer + config contract | assistant/config.py DEFAULT_CONFIG deep-merge/sanitize | test_config_contract, test_config_reliability | Verified | 189 keys in ALINA (161 at freeze), unknown keys rejected at edit points. |

The desktop-gate split belongs here too: `scripts/run_desktop_gate.py`
fixtures tier (mocked screens, isolated Win32 fixture window, OCR route,
dialog matrix) is Verified and is what CI runs; its live-apps tier drives
real Notepad/apps on an idle desktop and its model tier needs Ollama —
that tier is Unstable by the §7 definition, and §13 carries the proof debt.


## 9. Mobile & companion surfaces


| ID | Surface | Implementation | Tests | Status | Needs / gaps |
|---|---|---|---|---|---|
| M-01 | Mobile PWA served at /m | mobile/pwa/ (index.html, app.js, sw.js, manifest) mounted by assistant/api/app.py:671 | test_mobile_pwa | Verified | TestClient-proven; live phone pairing/SW proof pending (criteria §13). |
| M-02 | Expo/React Native companion app | mobile/app/*.tsx screens: connect, approvals, away, devices, google, remote, security; build-apk scripts | — (not in python gate) | Experimental | Separate tree (repo rule: don't restructure). No gate tests. |
| M-03 | Showcase/marketing static site | showcase/ (index, features, get-started) + vercel.json + run-server.sh | — | Unverified | Static HTML; no tests. Claims inventory, not behavior. |
| M-04 | VAVE Presentation.html (root artifact) | repo root file | — | Unverified | Static artifact. |
| M-05 | Windows installer (Inno Setup) | build/installer.iss + build_release.py + build.bat | check_version (string only) | Unverified | Not rebuilt in Phase 0/1 (repo rule). Version-consistency gated. |
| M-06 | Packaged voice pack (optional download) | scripts/build_voice_pack.py + assistant/voice_pack.py | test_voice_pack | Unstable | Base build omits faster-whisper by size; doctor says so plainly. |

## 10. Duplicate implementations (index)

Both sides stay in the registry above; this is the Phase-2 decision list.


| Pair | Implementations | Canonical recommendation | Status driver |
|---|---|---|---|
| Calendar | calendar_sync.py (legacy OAuth client; tools get_schedule/schedule_meeting) vs Google Workspace calendar (create_google_calendar_event, /api/google/calendar*) | Google Workspace path (vault creds, API surface exists); retire or repoint calendar_sync behind it. | D-06: legacy pair also has zero direct tests. |
| Email read | email_tasks.read_unread_emails (IMAP) vs summarize_gmail_inbox (Gmail API) | Gmail API; keep IMAP only if app-password installs must live. | D-06. |
| Email send | email_tasks.send_email (Workspace-first, SMTP fallback) vs POST /api/google/gmail/send | send_email already prefers Workspace — converge on one code path behind both surfaces. | D-06. |
| OpenClaw | assistant/openclaw.py ask_openclaw (session bridge) vs integrations/openclaw.py run_openclaw_command (CLI runner) | Pick by intended semantics (chat session vs one-shot command); today both are tools. | D-06; both Unstable (CLI). |
| Feature requests | propose_new_feature → docs/plan.md vs record_capability_gap → self-evolution store | record_capability_gap (queryable, gated, frozen-write). | D-06/D-10. |
| Desktop browser driving | Playwright session (§1 browser tools) vs pyautogui/UIA control of the user's real browser (handle_app_command, commands_desktop) | Complementary, not clones: scripted web vs personal-profile desktop. Keep both; name the distinction in help text. | §7 rows. |
| Agent orchestration | coding_workflow.py vs swarm.py vs project_manager/ vs self_evolution ProjectManager | Four overlapping orchestrators; Phase 2 should state when each is the right tool (single-project / parallel research / external engines / self-change). | Unstable/Experimental rows in §1. |
| Surfaces (not defects) | GUI / API / PWA / RN app / MCP over one control plane (Telegram decommissioned in 2C.1) | By design (remote + local twins). Listed so Phase 2 does not fix the multiplicity by accident. | §3/§4/§9. |
| Engines (not defects) | TTS Edge→Piper→pyttsx3; STT whisper↔SpeechRecognition; OCR RapidOCR→Tesseract | Layered fallbacks with circuit breakers. Keep; the debt is live-proof, not duplication. | §7. |

## 11. Defects & gaps register

Features above reference these by number. Severity is about user-visible
correctness if the feature is used as documented, not code smell.

| ID | Where | Defect / gap | Severity |
|---|---|---|---|
| D-01 | `browser_fill_form` (session._fill_text) | Only text inputs, textareas, contenteditable. Selects, checkboxes, radios, file inputs, buttons, date-style inputs all excluded by the editable predicate → LookupError. A form with a dropdown/checkbox cannot be completed. | Medium — core form automation is Partial. |
| D-02 | `BrowserSession.find` | Ambiguous labels resolve silently: exact match wins, else first substring match in DOM order. No "did you mean" list is returned when several items partially match (the error path does list elements; the success path does not warn). | Medium — wrong-field fills possible. |
| D-03 | `browser_fill_form` / `browser_type` | No read-back verification: success reports the labels filled + a page glance, never that the value stuck (masked/input-formatted fields can diverge). Playwright `fill()` exceptions do surface. | Low-Medium. |
| D-04 | Browser worker (`_BrowserThread.call`) | No caller-facing cancellation for a running call. The 120 s worker timeout abandons the thread (daemon corpse until process exit) and relaunches. Leaked threads accumulate under repeated hangs. | Medium. |
| D-05 | 25 tools at freeze (22 Unverified + 3 Duplicate in §1; 24 remain after 2C.1) | Zero test files name them: browser_press, create_google_calendar_event, create_google_slides, disable/enable_speech_output, disable/enable_voice_input, draft_gmail_message, export_to_google_drive, get_schedule, ingest_document, provide_morning_briefing, read_google_drive_file, read_unread_emails, schedule_meeting, scrape_project_ideas, search_google_drive, search_youtube, semantic_search_google_drive, start/stop_overwatch, (send_telegram_update removed in 2C.1), tell_date, write_clipboard, write_to_screen_line. Registration/capability tests touch the *names as data* in a few cases; behavior is unproven. | Medium as a class. |
| D-06 | Duplicate pairs (§10) | Calendar, email, OpenClaw, feature-request pairs run two transports each. Failures/config differ per path, so "it works" depends on which twin the surface picks. | Medium. |
| D-07 | scripts/tool_usage_report.py | Docstring says "138 entries in the schema and 49 capabilities"; actuals at 670f432 are 144 tools / 145 capabilities (142/143 after 2C.1). Script logic is tested; its stated premise is stale. | Low. |
| D-08 | Antigravity engine | `run_antigravity_task` is reachable only as project_manager's default engine, not as a tool. When the `agy` CLI is absent the engine is silently skipped (availability gate) with no user-visible "engine unavailable" surface in the tool result. | Low-Medium. |
| D-09 | open_workspace_path | Capability-only pseudo-tool (no schema, no dispatch fn). Works via workspace_start's guard.call path only; a planner/agent-loop step naming it cannot be executed by the model surface. Intentional today, fragile if planners start emitting it. | Low. |
| D-10 | propose_new_feature | Appends markdown to docs/plan.md (repo docs) as a *product* feature request — a dev-workflow side effect inside a user tool, duplicating the gap store (§10). | Low. |
| D-11 | Self-modification | approve_and_implement_gap refuses while frozen (Phase 0). Record/approve/preview remain live. Unfreeze is a config/env decision, recorded in baseline §5. | By design (stabilization). |
| D-12 | TTS chain | Cloud-first Edge TTS: first failure per process only logs at info before offline fallback (breaker-gated). Piper playback is winsound (Windows-only) in a Windows-first app — fine, but the "offline voice" tier is not portable. | Low. |
| D-13 | Live-proof debt (class) | Unstable rows share one debt: a recorded live proof (model installed+running, Google account connected, Twilio/Meta numbers live, HA reachable, mic/GPU speech, phone PWA/RN, idle-desktop live apps). None was producible under Phase 0/1 constraints. | Medium as a class. |
| D-14 | Browser element cap | `elements()` stops at MAX_ELEMENTS=60 visible interactive elements; very dense pages silently truncate the model's choices. Labels also truncate at 80 chars. | Low. |
| D-15 | Auth heuristics | `looks_like_login` = password field OR keyword list ("sign in", "two-factor", …). Pages that merely mention sign-in read as login walls; `browser_wait_for_login` then waits the full 180 s. | Low. |


## 12. Configuration keys (161, `assistant/config_defaults.py`; 154 at the freeze)


| Group | Count | Keys |
|---|---|---|
| Other | 9 | agent_max_steps, agent_token_ttl_seconds, auto_resume_tasks, device_token_ttl_seconds, notes_pause_seconds, teach_record_clicks, vlm_model, vlm_timeout_seconds, whisper_model |
| Coding engines | 8 | antigravity_cli_path, coding_max_parallel_agents, coding_test_command, coding_test_timeout_seconds, openclaw_cli_path, openclaw_notify_background, opencode_cli_path, opencode_only_for_complex |
| API server & auth | 8 | api_cors_origins, api_host, api_port, api_rate_limit_per_minute, api_require_auth, api_sse_query_token, api_tls_enabled, api_trust_localhost |
| App behaviour | 16 | assistant_name, clipboard_history_enabled, close_to_tray, default_volume_step, demo_commands_enabled, fast_path_enabled, high_contrast, self_evolution_enabled, setup_complete, try_it_dismissed, update_check_url, user_name, vave_data_dir, vave_server, vave_server_token, websites |
| Browser | 2 | browser_cdp_url, browser_headless |
| Channels (WhatsApp/SMS/voice) | 11 | channel_peers, sms_enabled, twilio_account_sid, twilio_auth_token, twilio_from_number, whatsapp_access_token, whatsapp_app_secret, whatsapp_api_version, whatsapp_enabled, whatsapp_phone_number_id, whatsapp_verify_token |
| Cloud brain chain | 13 | cloud_api_key, cloud_api_keys, cloud_base_url, cloud_brain_enabled, cloud_daily_limit, cloud_model, cloud_pause_seconds, cloud_provider, cloud_timeout_seconds, cloud_vision_enabled, featherless_api_key, featherless_enabled, featherless_model |
| Notifications & brief push | 7 | daily_brief_push_enabled, daily_brief_push_hour, notify_phone_policy, notify_quiet_hours, ntfy_enabled, ntfy_server, ntfy_topic (2C.1 removed notify_telegram, telegram_bot_token, telegram_chat_id, telegram_peers; notify_telegram_policy renamed to notify_phone_policy, legacy key still read) |
| Reliability & doctor | 6 | disk_warning_gb, doctor_probe_timeout_seconds, health_sweep_seconds, reliability_failure_threshold, reliability_recovery_seconds, reliability_supervisor_interval_seconds |
| Files | 4 | downloads_inbox_folders, file_shares, files_allow_delete, files_allow_write |
| Safety policy | 2 | dry_run_enabled, safety |
| Email (IMAP) | 2 | email_address, email_app_password |
| Presence/pointing/guidance | 13 | guidance_enabled, guidance_highlight, guidance_hold_ms, point_announce_events, point_announce_spoken, point_at_enabled, point_at_question, point_hold_ms, point_hold_until_dismissed, presence_enabled, presence_hold_seconds, presence_position, presence_reduced_motion |
| Home Assistant | 1 | home_assistant_url |
| Knowledge & memory | 6 | knowledge_auto_refresh_minutes, knowledge_folders, knowledge_max_file_bytes, knowledge_max_files, memory_max_distance, memory_max_facts |
| Speech & listening | 15 | listen_pause_threshold_seconds, listen_phrase_time_limit_seconds, listen_timeout_seconds, normal_max_phrase_time, normal_pause_seconds, notes_max_phrase_time, push_to_talk_hotkey, speech_enabled, stt_engine, voice_calls_enabled, voice_rate, voice_volume, wake_word_enabled, wakeword_model, wakeword_threshold |
| Models & Ollama | 20 | llm_chat_temperature, llm_model, llm_model_deep, llm_model_fast, llm_model_smart, llm_timeout_seconds, llm_tool_temperature, llm_transient_retries, model_escalation_enabled, model_min_quality, model_route_complex, model_route_simple, model_route_standard, model_routing_enabled, model_slow_seconds, ollama_idle_unload_minutes, ollama_models_dir, ollama_num_gpu, ollama_think, ollama_url |
| Orchestration budgets | 10 | orchestration_deadline_seconds, orchestration_max_child_tasks, orchestration_max_concurrent, orchestration_max_depth, orchestration_max_model_calls, orchestration_max_retries, orchestration_max_side_effects, orchestration_max_subprocesses, orchestration_max_tool_calls, swarm_max_parallel |
| Overwatch | 1 | overwatch |
| Routines & workspaces | 3 | routines, scheduled_routines, workspaces |
| Web push | 4 | web_push_enabled, web_push_vapid_private, web_push_vapid_public, web_push_vapid_subject |

Every key is also listed verbatim so a key cannot be forgotten by
grouping: the table above *is* the full list (161 keys, counted from
`DEFAULT_CONFIG`). Contract tests (`test_config_contract`) pin that the
README/config surfaces and this default table agree; new keys must enter
through `DEFAULT_CONFIG` (config.py refuses edits to unknown keys).
The Phase 0 freeze key is `self_evolution_enabled` (group "App behaviour").


## 13. Completion criteria & what Phase 2 inherits

Per-status done-when is in the front table; the class-level debts Phase 2
must schedule, in order:

1. **Live-proof pass (D-13)** for every Unstable row the product claims in
   the README: local model + VLM, one Google account end-to-end,
   PWA on a real phone, wake-word + whisper on hardware,
   desktop live-apps tier. Each proof is one recorded run, then the row
   flips to Verified with the date.
2. **Browser form gaps (D-01..D-04):** select/checkbox/radio handling,
   ambiguous-match surfacing, read-back verification, cancellable calls.
   `test_web_probes`' five localhost sites are the natural fixture home.
3. **Direct tests for the 25 Unverified tools (D-05)**, cheapest first
   (tell_date, write_clipboard, toggles), then the Google five.
4. **Duplicate decisions (§10/D-06):** canonical calendar + email
   transports, OpenClaw semantics, propose_new_feature retirement into
   the gap store. Nothing was removed by this inventory.
5. **Normalizations:** tool_usage_report docstring (D-07), antigravity
   unavailable-engine visibility (D-08), planner emit-list vs
   open_workspace_path (D-09).

Exit condition for Phase 1: this registry exists, every 670f432 feature
above appears exactly once in its primary section (duplicates appear in
§10 only as cross-references), and counts reconcile with the mechanical
enumeration (144 tools, 145 capabilities, 117 endpoints, 154 config keys,
235 test files). Architecture proposals (Phase 2+) reference row IDs
(T-/V-/A-/G-/C-/S-/B-/I-/P-/M-) instead of re-discovering features.


## Appendix — evidence base

- Gate: baseline doc §3 (fast 2,497 OK skipped=3; slow 585 OK; xplat-local
  307 OK; smoke 11/11; pyflakes/compile/lock/version OK) at `670f432`.
- Mechanical enumeration at inventory time: `AVAILABLE_FUNCTIONS` (144),
  `TOOL_CAPABILITIES` (145), `LLM_TOOLS` schemas (144, exact match with
  dispatch), `TOOL_GROUPS` (10 groups, 20 web services), FastAPI route
  decorators (117 incl. 3 WebSockets), `DEFAULT_CONFIG` (154 keys),
  `tests/test_*.py` (235 files) name-mention counts per tool.
- Deep-read evidence (beyond name/test mapping): browser session/actions
  (fill/find/timeout/auth), speech engine chain, calendar_sync/email_tasks
  transports, both OpenClaw modules, workspace_start guard path, executor
  authorize/cancel path, bootstrap service starts, main.py CLI surface.
- Not inventoried by execution: installer build, Expo RN runtime, live
  external accounts — rows say so (Unverified/Unstable), per repo rules.


## ALINA working inventory additions

The original 457-row freeze remains historical. These six rows extend it to 463. Four earlier audit additions (T-146, S-22, P-27, P-28) remain matrix-only. See [current evidence](phase3/FEATURE_HEALTH_MATRIX.md).

| ID | Surface | Implementation | Evidence | Status | Gap |
|---|---|---|---|---|---|
| V-38 | Conversation styles | assistant/personality.py and commands.py | test_alina | Partial | Verify longer dialogue and remote mode controls. |
| V-39 | Hey Alina and follow-up | identity.voice_request and controller.run_once | test_alina | Partial | Measure owner speech, room echo and false activations. |
| S-23 | scripts/preview_alina.py | Kokoro file-only comparison | test_alina plus local WAV generation (ALINA_REPORT.md) | Verified | Owner listening test before selecting a voice. |
| I-34 | Kokoro ONNX | assistant/local_voice.py and speech.py | test_alina plus local preview run | Partial | Check playback, interruption and simultaneous Ollama use. |
| P-29 | Assistant identity | assistant/identity.py and config.get_setting | test_alina, test_overlay, test_mobile_pwa | Partial | Inspect packaged and mobile builds. |
| B-33 | Channel reminder worker | assistant/channels/base.py and reminders.py | test_channels, test_reminders | Partial | Verify delivery after restart on a real paired channel. |
