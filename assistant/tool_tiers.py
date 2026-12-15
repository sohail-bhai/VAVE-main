"""Risk tier classifications for VAVE's tools.

Extracted from `assistant.ai_brain` so lightweight entrypoints (`mcp_server`,
`fast_path`, `guard` callers) populate `guard._REGISTRY` without importing the
full brain/LLM stack. `assistant.ai_brain` re-exports all three lists unchanged.
"""
from __future__ import annotations

DESTRUCTIVE_TOOLS = [
    "run_terminal_command", "shutdown_laptop", "restart_laptop", "clear_notes",
    "write_file", "scaffold_code", "deep_test_project", "disable_voice_input", "disable_speech_output",
    "gitlab_merge", "gitlab_propose_fix", "github_propose_fix",
    # Coding orchestrators can rewrite many files or delegate to CLIs with
    # auto-approved filesystem access. Voice/model invocation must confirm.
    "run_coding_workflow", "manage_coding_project",
    "approve_and_implement_gap", "run_opencode_task",
    # Generic OpenClaw subcommands can run remote agents, browser actions, or
    # messaging workflows. Treat that command bridge like a shell.
    "run_openclaw_command",
]

SENSITIVE_TOOLS = [
    "update_setting", "take_screenshot", "read_file", "send_email",
    "git_auto_commit_and_push", "spawn_parallel_agents",
    "run_actor_critic_research", "run_swarm_dag", "run_actor_critic",
    "send_telegram_update",
    "upload_google_drive_file", "export_to_google_drive", "draft_gmail_message",
    "create_google_calendar_event", "create_google_doc",
    "create_google_slides", "enable_voice_input", "enable_speech_output",
    # Pointing and clicking: a click can submit a form, buy something or
    # confirm a dialog, and VAVE cannot know which until it has happened.
    "click_element", "choose_from_list", "click_at", "double_click_at",
    "right_click_at", "drag_and_drop",
    "find_and_click_text", "create_spreadsheet",
    # Delegation runs another agent with its own hands on this machine.
    "ask_openclaw",
    "close_window", "scroll", "move_mouse",
    # Typing is how most work gets done. The dangerous part is which keys, and
    # the guard reads the chord itself: alt+f4 and win+r are destructive, the
    # alphabet is not.
    "press_key", "press_hotkey", "type_text", "write_to_screen_line",
    "lock_laptop",
    # The browser reaches the outside world, and a form is a form.
    "browse", "browser_click", "browser_type", "browser_press",
    "browser_fill_form", "browser_ask_site", "browser_new_tab",
    "open_website", "search_google", "search_youtube",
    # Anything that writes over HTTP.
    "web_api_call", "write_clipboard", "copy_file_to_clipboard", "compress_to_zip", "remember_fact", "ingest_document",
    "start_overwatch", "stop_overwatch", "open_app", "close_app",
    "set_volume", "mute_volume", "schedule_meeting", "add_note",
    "send_telegram_screenshot", "media_control",
    "control_device",
]

# Reading the machine changes nothing, and asking before every look would make
# the assistant unusable. These are the only tools that stay safe.
SAFE_TOOLS = [
    "tell_time", "tell_date", "tell_battery", "read_notes", "list_windows",
    "recall_memories",
    "focus_window", "focus_browser_tab", "snap_window", "organize_workspace", "get_clickable_elements", "read_screen", "analyze_screen",
    "list_directory", "find_local_path", "analyse_file", "list_shared_files", "find_shared_file",
    "shared_folders", "read_clipboard", "wait", "browser_read",
    "browser_elements", "browser_screenshot", "browser_tabs",
    "browser_wait_for", "browser_switch_tab", "browser_wait_for_login",
    "search_web", "web_api_get", "get_weather", "get_schedule",
    "read_unread_emails", "summarize_gmail_inbox", "search_google_drive",
    "sync_google_drive", "semantic_search_google_drive",
    "read_google_drive_file", "ask_document", "ask_my_files", "propose_new_feature",
    "scrape_project_ideas", "provide_morning_briefing",
    "gitlab_list_issues", "gitlab_read_issue", "gitlab_find_file",
    "gitlab_read_file", "remember_about_site",
    "github_list_issues", "github_read_issue", "github_find_file",
    "github_read_file",
    "list_home_devices", "get_device_state",
    "notify_user", "watch_app_until_done",
    "list_coding_agents", "coding_workflow_stats", "list_opencode_models", "record_capability_gap", "list_capability_gaps",
    "start_focus_mode", "stop_focus_mode", "recall_clipboard_history", "daily_digest",
]


def ensure_registered() -> None:
    """Populate `guard._REGISTRY` if any tier is not yet registered."""
    from assistant import guard

    for name in DESTRUCTIVE_TOOLS:
        guard.register_name("destructive", name)
    for name in SENSITIVE_TOOLS:
        guard.register_name("sensitive", name)
    for name in SAFE_TOOLS:
        guard.register_name("safe", name)
