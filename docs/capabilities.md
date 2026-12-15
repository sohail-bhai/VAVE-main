# What VAVE can do

Generated from `assistant/control/capabilities.py` by
`python -m assistant.capability_sheet --write`. Do not edit by hand: the
doctor warns when this file no longer matches the catalog.

Risk decides how much friction a request meets: `low` runs, `medium` and
`high` ask through the policy engine, `critical` always needs a fresh
approval.

## Capabilities

| Capability | Risk | What it means |
|---|---|---|
| `agent.delegate` | high | Hand a task to another agent worker (OpenClaw) |
| `browser.download` | medium | Download files |
| `browser.interact` | high | Click and type on a website as you |
| `browser.navigate` | low | Open web pages |
| `browser.purchase` | critical | Buy something |
| `browser.read` | low | Read what is on a page |
| `browser.upload` | high | Upload your files to a website |
| `coding.read` | low | Inspect coding agents and workflow history |
| `coding.write` | high | Run coding agents that change project files |
| `filesystem.delete` | critical | Delete files on this computer |
| `filesystem.read` | medium | Read files on this computer |
| `filesystem.write` | high | Write files on this computer |
| `gcp.cloud_run.deploy` | critical | Deploy to production |
| `gcp.iam.write` | critical | Change who has access |
| `gcp.logging.read` | medium | Read cloud logs |
| `gcp.storage.read` | medium | Read cloud storage |
| `gcp.storage.write` | high | Write to cloud storage |
| `github.read` | medium | Read your GitHub issues and code |
| `github.write` | high | Push a branch and open a pull request |
| `gitlab.merge` | critical | Merge changes into your repository |
| `gitlab.read` | medium | Read your GitLab issues and code |
| `gitlab.write` | high | Push a branch and open a merge request |
| `google.calendar.read` | medium | Read your calendar |
| `google.calendar.write` | high | Create or change events |
| `google.drive.delete` | critical | Delete Drive files |
| `google.drive.export` | high | Export and index files to Google Drive |
| `google.drive.read` | medium | Read your Drive files |
| `google.drive.semantic_search` | medium | Search Google Drive files semantically |
| `google.drive.sync` | medium | Synchronize and index Google Drive files |
| `google.drive.write` | high | Create or change Drive files |
| `google.gmail.draft` | low | Draft an email without sending |
| `google.gmail.read` | medium | Read your email |
| `google.gmail.send` | high | Send email as you |
| `home.control` | high | Switch home devices on and off |
| `home.read` | medium | Read your smart home device states |
| `memory.read` | low | Read what VAVE remembers |
| `memory.write` | medium | Remember something new |
| `repo.apply` | high | Apply a coding change in a repository |
| `system.action` | low | Trigger multimedia or system events |
| `system.app.launch` | medium | Launch an application on this computer |
| `system.input.control` | high | Control the mouse and keyboard |
| `system.notify` | low | Send you a message |
| `system.power` | high | Lock, restart or shut down |
| `system.screen.read` | medium | See what is on screen |
| `system.settings.write` | medium | Change VAVE settings |
| `system.shell.run` | critical | Run terminal commands |
| `system.window.close` | high | Close a window on this computer |
| `system.window.manage` | low | Resize, reposition or snap application windows |
| `system.window.watch` | low | Watch an open window and notify when it finishes |
| `web.api.read` | medium | Read from a service's API as you |
| `web.api.write` | high | Change something through a service's API |
| `web.search` | low | Search the web |

## Tools

| Tool | Capability | Risk |
|---|---|---|
| `add_note` | `filesystem.write` | high |
| `analyse_file` | `filesystem.read` | medium |
| `analyze_screen` | `system.screen.read` | medium |
| `approve_and_implement_gap` | `coding.write` | high |
| `ask_document` | `memory.read` | low |
| `ask_my_files` | `memory.read` | low |
| `ask_openclaw` | `agent.delegate` | high |
| `browse` | `browser.navigate` | low |
| `browser_ask_site` | `browser.interact` | high |
| `browser_click` | `browser.interact` | high |
| `browser_elements` | `browser.read` | low |
| `browser_fill_form` | `browser.interact` | high |
| `browser_new_tab` | `browser.navigate` | low |
| `browser_press` | `browser.interact` | high |
| `browser_read` | `browser.read` | low |
| `browser_screenshot` | `browser.read` | low |
| `browser_switch_tab` | `browser.navigate` | low |
| `browser_tabs` | `browser.read` | low |
| `browser_type` | `browser.interact` | high |
| `browser_wait_for` | `browser.read` | low |
| `browser_wait_for_login` | `browser.read` | low |
| `choose_from_list` | `system.input.control` | high |
| `clear_notes` | `filesystem.write` | high |
| `click_at` | `system.input.control` | high |
| `click_element` | `system.input.control` | high |
| `close_app` | `system.power` | high |
| `close_window` | `system.window.close` | high |
| `coding_workflow_stats` | `coding.read` | low |
| `compress_to_zip` | `filesystem.write` | high |
| `control_device` | `home.control` | high |
| `copy_file_to_clipboard` | `system.input.control` | high |
| `create_google_calendar_event` | `google.calendar.write` | high |
| `create_google_doc` | `google.drive.write` | high |
| `create_google_slides` | `google.drive.write` | high |
| `create_spreadsheet` | `filesystem.write` | high |
| `daily_digest` | `system.notify` | low |
| `deep_test_project` | `system.shell.run` | critical |
| `disable_speech_output` | `system.settings.write` | medium |
| `disable_voice_input` | `system.settings.write` | medium |
| `double_click_at` | `system.input.control` | high |
| `draft_gmail_message` | `google.gmail.draft` | low |
| `drag_and_drop` | `system.input.control` | high |
| `enable_speech_output` | `system.settings.write` | medium |
| `enable_voice_input` | `system.settings.write` | medium |
| `export_to_google_drive` | `google.drive.write` | high |
| `find_and_click_text` | `system.input.control` | high |
| `find_local_path` | `filesystem.read` | medium |
| `find_shared_file` | `filesystem.read` | medium |
| `focus_browser_tab` | `system.window.manage` | low |
| `focus_window` | `system.window.manage` | low |
| `get_clickable_elements` | `system.screen.read` | medium |
| `get_device_state` | `home.read` | medium |
| `get_schedule` | `google.calendar.read` | medium |
| `get_weather` | `web.search` | low |
| `git_auto_commit_and_push` | `system.shell.run` | critical |
| `github_find_file` | `github.read` | medium |
| `github_list_issues` | `github.read` | medium |
| `github_propose_fix` | `github.write` | high |
| `github_read_file` | `github.read` | medium |
| `github_read_issue` | `github.read` | medium |
| `gitlab_find_file` | `gitlab.read` | medium |
| `gitlab_list_issues` | `gitlab.read` | medium |
| `gitlab_merge` | `gitlab.merge` | critical |
| `gitlab_propose_fix` | `gitlab.write` | high |
| `gitlab_read_file` | `gitlab.read` | medium |
| `gitlab_read_issue` | `gitlab.read` | medium |
| `ingest_document` | `memory.write` | medium |
| `list_capability_gaps` | `coding.read` | low |
| `list_coding_agents` | `coding.read` | low |
| `list_directory` | `filesystem.read` | medium |
| `list_home_devices` | `home.read` | medium |
| `list_opencode_models` | `coding.read` | low |
| `list_shared_files` | `filesystem.read` | medium |
| `list_windows` | `system.window.manage` | low |
| `lock_laptop` | `system.power` | high |
| `manage_coding_project` | `coding.write` | high |
| `media_control` | `system.action` | low |
| `move_mouse` | `system.input.control` | high |
| `mute_volume` | `system.action` | low |
| `notify_user` | `system.notify` | low |
| `open_app` | `system.app.launch` | medium |
| `open_website` | `browser.navigate` | low |
| `open_workspace_path` | `system.app.launch` | medium |
| `organize_workspace` | `system.window.manage` | low |
| `press_hotkey` | `system.input.control` | high |
| `press_key` | `system.input.control` | high |
| `propose_new_feature` | `filesystem.write` | high |
| `provide_morning_briefing` | `google.calendar.read` | medium |
| `read_clipboard` | `system.screen.read` | medium |
| `read_file` | `filesystem.read` | medium |
| `read_google_drive_file` | `google.drive.read` | medium |
| `read_notes` | `filesystem.read` | medium |
| `read_screen` | `system.screen.read` | medium |
| `read_unread_emails` | `google.gmail.read` | medium |
| `recall_clipboard_history` | `system.screen.read` | medium |
| `recall_memories` | `memory.read` | low |
| `record_capability_gap` | `memory.write` | medium |
| `remember_about_site` | `memory.write` | medium |
| `remember_fact` | `memory.write` | medium |
| `restart_laptop` | `system.power` | high |
| `right_click_at` | `system.input.control` | high |
| `run_actor_critic` | `agent.delegate` | high |
| `run_actor_critic_research` | `agent.delegate` | high |
| `run_coding_workflow` | `coding.write` | high |
| `run_openclaw_command` | `system.shell.run` | critical |
| `run_opencode_task` | `coding.write` | high |
| `run_swarm_dag` | `agent.delegate` | high |
| `run_terminal_command` | `system.shell.run` | critical |
| `scaffold_code` | `filesystem.write` | high |
| `schedule_meeting` | `google.calendar.write` | high |
| `scrape_project_ideas` | `web.search` | low |
| `scroll` | `system.input.control` | high |
| `search_google` | `web.search` | low |
| `search_google_drive` | `google.drive.read` | medium |
| `search_web` | `web.search` | low |
| `search_youtube` | `web.search` | low |
| `semantic_search_google_drive` | `google.drive.read` | medium |
| `send_email` | `google.gmail.send` | high |
| `send_telegram_screenshot` | `system.notify` | low |
| `send_telegram_update` | `system.notify` | low |
| `set_volume` | `system.action` | low |
| `shared_folders` | `filesystem.read` | medium |
| `shutdown_laptop` | `system.power` | high |
| `snap_window` | `system.window.manage` | low |
| `spawn_parallel_agents` | `agent.delegate` | high |
| `start_focus_mode` | `system.settings.write` | medium |
| `start_overwatch` | `system.input.control` | high |
| `stop_focus_mode` | `system.settings.write` | medium |
| `stop_overwatch` | `system.notify` | low |
| `summarize_gmail_inbox` | `google.gmail.read` | medium |
| `sync_google_drive` | `google.drive.sync` | medium |
| `take_screenshot` | `system.screen.read` | medium |
| `tell_battery` | `system.action` | low |
| `tell_date` | `system.action` | low |
| `tell_time` | `system.action` | low |
| `type_text` | `system.input.control` | high |
| `update_setting` | `system.settings.write` | medium |
| `upload_google_drive_file` | `google.drive.write` | high |
| `wait` | `system.action` | low |
| `watch_app_until_done` | `system.window.watch` | low |
| `web_api_call` | `web.api.write` | high |
| `web_api_get` | `web.api.read` | medium |
| `write_clipboard` | `system.input.control` | high |
| `write_file` | `filesystem.write` | high |
| `write_to_screen_line` | `system.input.control` | high |

52 capabilities, 145 tools.
