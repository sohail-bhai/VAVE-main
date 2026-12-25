"""The catalog of things an agent can ask to do.

Agents never receive open access to Gmail, the filesystem or the cloud. They
ask for one named capability at a time, and every capability carries a default
risk level, which is what decides whether the user is interrupted.

The names are namespaced and stable: clients, policies and the Phase 2
integrations all key off these exact strings, so add to this catalog rather
than inventing names at the call site.
"""

from assistant.control.models import RiskLevel, matches_pattern

# capability -> (risk, what it means in plain language)
CATALOG = {
    # -- Google Workspace -------------------------------------------------
    "google.gmail.read": (RiskLevel.MEDIUM, "Read your email"),
    "google.gmail.draft": (RiskLevel.LOW, "Draft an email without sending"),
    "google.gmail.send": (RiskLevel.HIGH, "Send email as you"),
    "google.drive.read": (RiskLevel.MEDIUM, "Read your Drive files"),
    "google.drive.write": (RiskLevel.HIGH, "Create or change Drive files"),
    "google.drive.delete": (RiskLevel.CRITICAL, "Delete Drive files"),
    "google.drive.sync": (RiskLevel.MEDIUM, "Synchronize and index Google Drive files"),
    "google.drive.semantic_search": (RiskLevel.MEDIUM, "Search Google Drive files semantically"),
    "google.drive.export": (RiskLevel.HIGH, "Export and index files to Google Drive"),
    "google.calendar.read": (RiskLevel.MEDIUM, "Read your calendar"),
    "google.calendar.write": (RiskLevel.HIGH, "Create or change events"),

    # -- Browser ----------------------------------------------------------
    "browser.navigate": (RiskLevel.LOW, "Open web pages"),
    "browser.read": (RiskLevel.LOW, "Read what is on a page"),
    "browser.download": (RiskLevel.MEDIUM, "Download files"),
    "browser.upload": (RiskLevel.HIGH, "Upload your files to a website"),
    "browser.purchase": (RiskLevel.CRITICAL, "Buy something"),
    "browser.interact": (RiskLevel.HIGH, "Click and type on a website as you"),
    "web.api.read": (RiskLevel.MEDIUM, "Read from a service's API as you"),
    "web.api.write": (RiskLevel.HIGH, "Change something through a service's API"),

    # -- This computer ----------------------------------------------------
    "filesystem.read": (RiskLevel.MEDIUM, "Read files on this computer"),
    "filesystem.write": (RiskLevel.HIGH, "Write files on this computer"),
    "filesystem.delete": (RiskLevel.CRITICAL, "Delete files on this computer"),
    "system.screen.read": (RiskLevel.MEDIUM, "See what is on screen"),
    "system.input.control": (RiskLevel.HIGH, "Control the mouse and keyboard"),
    "system.shell.run": (RiskLevel.CRITICAL, "Run terminal commands"),
    "system.power": (RiskLevel.HIGH, "Lock, restart or shut down"),
    "system.settings.write": (RiskLevel.MEDIUM, "Change ALINA settings"),
    "system.notify": (RiskLevel.LOW, "Send you a message"),
    "system.action": (RiskLevel.LOW, "Trigger multimedia or system events"),
    "system.app.launch": (RiskLevel.MEDIUM, "Launch an application on this computer"),
    "system.window.manage": (RiskLevel.LOW, "Resize, reposition or snap application windows"),
    "system.window.watch": (RiskLevel.LOW, "Watch an open window and notify when it finishes"),
    "system.window.close": (RiskLevel.HIGH, "Close a window on this computer"),

    # -- Agent workers ----------------------------------------------------
    "agent.delegate": (RiskLevel.HIGH, "Hand a task to another agent worker (OpenClaw)"),

    # -- Cloud (Phase 2 builds on these names) ----------------------------
    "gcp.logging.read": (RiskLevel.MEDIUM, "Read cloud logs"),
    "gcp.storage.read": (RiskLevel.MEDIUM, "Read cloud storage"),
    "gcp.storage.write": (RiskLevel.HIGH, "Write to cloud storage"),
    "gcp.cloud_run.deploy": (RiskLevel.CRITICAL, "Deploy to production"),
    "gcp.iam.write": (RiskLevel.CRITICAL, "Change who has access"),

    # -- Source control ---------------------------------------------------
    # GitLab & GitHub. Proposing a change and merging it are deliberately different.
    "gitlab.read": (RiskLevel.MEDIUM, "Read your GitLab issues and code"),
    "gitlab.write": (RiskLevel.HIGH, "Push a branch and open a merge request"),
    "gitlab.merge": (RiskLevel.CRITICAL, "Merge changes into your repository"),
    "github.read": (RiskLevel.MEDIUM, "Read your GitHub issues and code"),
    "github.write": (RiskLevel.HIGH, "Push a branch and open a pull request"),
    "repo.apply": (RiskLevel.HIGH, "Apply a coding change in a repository"),

    # -- Smart home -------------------------------------------------------
    # Reading states reveals presence and habits; acting moves the physical world.
    "home.read": (RiskLevel.MEDIUM, "Read your smart home device states"),
    "home.control": (RiskLevel.HIGH, "Switch home devices on and off"),

    # -- Knowledge --------------------------------------------------------
    "memory.read": (RiskLevel.LOW, "Read what ALINA remembers"),
    "memory.write": (RiskLevel.MEDIUM, "Remember something new"),
    "web.search": (RiskLevel.LOW, "Search the web"),

    # -- Coding -----------------------------------------------------------
    # Reading the roster is harmless; letting agents change project files is not.
    "coding.read": (RiskLevel.LOW, "Inspect coding agents and workflow history"),
    "coding.write": (RiskLevel.HIGH, "Run coding agents that change project files"),
}

# The tools in ai_brain map onto the same capability names, so the voice path
# and an agent asking over the API are judged by one set of rules.
TOOL_CAPABILITIES = {
    "run_terminal_command": "system.shell.run",
    "write_file": "filesystem.write",
    "compress_to_zip": "filesystem.write",
    "create_spreadsheet": "filesystem.write",
    "ask_openclaw": "agent.delegate",
    "read_file": "filesystem.read",
    "analyse_file": "filesystem.read",
    "list_directory": "filesystem.read",
    "find_local_path": "filesystem.read",
    "copy_file_to_clipboard": "system.input.control",
    "shutdown_laptop": "system.power",
    "restart_laptop": "system.power",
    "lock_laptop": "system.power",
    "send_email": "google.gmail.send",
    "read_unread_emails": "google.gmail.read",
    "get_schedule": "google.calendar.read",
    "schedule_meeting": "google.calendar.write",
    "read_screen": "system.screen.read",
    "analyze_screen": "system.screen.read",
    "get_clickable_elements": "system.screen.read",
    "take_screenshot": "system.screen.read",
    "click_at": "system.input.control",
    "click_element": "system.input.control",
    "double_click_at": "system.input.control",
    "right_click_at": "system.input.control",
    "move_mouse": "system.input.control",
    "type_text": "system.input.control",
    "press_key": "system.input.control",
    "scroll": "system.input.control",
    "drag_and_drop": "system.input.control",
    "find_and_click_text": "system.input.control",
    # Phase 2D (F-03): the overwatch engine's scoped click is a classified
    # internal call, not a model tool — deliberately absent from
    # AVAILABLE_FUNCTIONS/LLM_TOOLS. It shares the click capability so
    # plane grants/risk read consistently wherever it is evaluated.
    "overwatch_auto_click": "system.input.control",
    "choose_from_list": "system.input.control",
    "media_control": "system.action",
    "snap_window": "system.window.manage",
    "organize_workspace": "system.window.manage",
    "open_website": "browser.navigate",
    "open_workspace_path": "system.app.launch",
    "search_google": "web.search",
    "search_youtube": "web.search",
    "search_web": "web.search",
    "update_setting": "system.settings.write",
    "remember_fact": "memory.write",
    "recall_memories": "memory.read",
    "ingest_document": "memory.write",
    "notify_user": "system.notify",

    # Driving a real browser. Reading is cheap; acting as you is not.
    "browse": "browser.navigate",
    "browser_read": "browser.read",
    "browser_elements": "browser.read",
    "browser_screenshot": "browser.read",
    "browser_click": "browser.interact",
    "browser_type": "browser.interact",
    "browser_press": "browser.interact",
    "browser_wait_for": "browser.read",
    "browser_ask_site": "browser.interact",
    "browser_fill_form": "browser.interact",
    "browser_new_tab": "browser.navigate",
    "browser_switch_tab": "browser.navigate",
    "browser_tabs": "browser.read",
    "browser_wait_for_login": "browser.read",
    "remember_about_site": "memory.write",
    "web_api_get": "web.api.read",
    "web_api_call": "web.api.write",
    "list_shared_files": "filesystem.read",
    "find_shared_file": "filesystem.read",
    "shared_folders": "filesystem.read",

    # GitLab. Proposing a change and merging it are deliberately different.
    "gitlab_list_issues": "gitlab.read",
    "gitlab_read_issue": "gitlab.read",
    "gitlab_find_file": "gitlab.read",
    "gitlab_read_file": "gitlab.read",
    "gitlab_propose_fix": "gitlab.write",
    "gitlab_merge": "gitlab.merge",
    "github_list_issues": "github.read",
    "github_read_issue": "github.read",
    "github_find_file": "github.read",
    "github_read_file": "github.read",
    "github_propose_fix": "github.write",

    # Smart home (assistant/home.py).
    "list_home_devices": "home.read",
    "get_device_state": "home.read",
    "control_device": "home.control",

    # Google Workspace gateway (assistant/workspace/).
    "search_google_drive": "google.drive.read",
    "read_google_drive_file": "google.drive.read",
    "upload_google_drive_file": "google.drive.write",
    "sync_google_drive": "google.drive.sync",
    "semantic_search_google_drive": "google.drive.read",
    "export_to_google_drive": "google.drive.write",
    "create_google_doc": "google.drive.write",
    "summarize_gmail_inbox": "google.gmail.read",
    "draft_gmail_message": "google.gmail.draft",
    "create_google_calendar_event": "google.calendar.write",

    # Local tools that touch something a person would want a say over.
    "git_auto_commit_and_push": "system.shell.run",
    "scaffold_code": "filesystem.write",
    "deep_test_project": "system.shell.run",
    "read_clipboard": "system.screen.read",
    "write_clipboard": "system.input.control",
    "clear_notes": "filesystem.write",
    "add_note": "filesystem.write",
    "read_notes": "filesystem.read",
    "ask_document": "memory.read",
    "ask_my_files": "memory.read",
    "start_overwatch": "system.input.control",
    "stop_overwatch": "system.notify",
    "disable_voice_input": "system.settings.write",
    "enable_voice_input": "system.settings.write",
    "disable_speech_output": "system.settings.write",
    "enable_speech_output": "system.settings.write",
    "provide_morning_briefing": "google.calendar.read",
    "scrape_project_ideas": "web.search",
    # These four run sub-agents that call tools themselves (assistant/swarm.py
    # goes through guard.call for every inner step). They were filed under
    # web.search, so the approval screen offered "Search the web" for something
    # that can drive a shell or a browser; they are delegation, not reading.
    "spawn_parallel_agents": "agent.delegate",
    "run_actor_critic_research": "agent.delegate",
    "run_swarm_dag": "agent.delegate",
    "run_actor_critic": "agent.delegate",
    "run_coding_workflow": "coding.write",
    "manage_coding_project": "coding.write",
    "list_coding_agents": "coding.read",
    "coding_workflow_stats": "coding.read",
    "run_opencode_task": "coding.write",
    "list_opencode_models": "coding.read",
    "run_openclaw_command": "system.shell.run",
    "record_capability_gap": "memory.write",
    "list_capability_gaps": "coding.read",
    "approve_and_implement_gap": "coding.write",

    # Desktop lifecycle and input. Reads and trivial queries ride LOW
    # capabilities so everyday requests keep working; anything that kills,
    # launches, or drives input goes through approval like everything else.
    "open_app": "system.app.launch",
    "close_app": "system.power",
    "close_window": "system.window.close",
    "focus_window": "system.window.manage",
    "focus_browser_tab": "system.window.manage",
    "list_windows": "system.window.manage",
    "watch_app_until_done": "system.window.watch",
    "press_hotkey": "system.input.control",
    "write_to_screen_line": "system.input.control",
    "create_google_slides": "google.drive.write",
    "set_volume": "system.action",
    "mute_volume": "system.action",
    "tell_time": "system.action",
    "tell_date": "system.action",
    "tell_battery": "system.action",
    "get_weather": "web.search",
    "wait": "system.action",
    "propose_new_feature": "filesystem.write",
    # Focus mode holds notifications and changes how the machine behaves, so
    # it is a settings change rather than one message being sent.
    "start_focus_mode": "system.settings.write",
    "stop_focus_mode": "system.settings.write",
    "recall_clipboard_history": "system.screen.read",
    "daily_digest": "system.notify",
}

# Anything not in the catalog is treated as this risky, because an unknown
# capability is exactly the case where guessing low would be wrong.
UNKNOWN_RISK = RiskLevel.CRITICAL


def is_known(capability):
    return capability in CATALOG


def risk_for(capability):
    """The risk level of a capability. Unknown names are treated as critical."""
    entry = CATALOG.get(capability)
    return entry[0] if entry else UNKNOWN_RISK


def describe(capability):
    """Plain language for the approval screen, never the raw name alone."""
    entry = CATALOG.get(capability)
    return entry[1] if entry else f"Do something ALINA does not recognise ({capability})"


def capability_for_tool(tool_name):
    """The capability a VAVE tool needs, or '' when it needs none."""
    return TOOL_CAPABILITIES.get(tool_name, "")


def namespace(capability):
    """`google.gmail.send` -> `google.gmail`, for grouping in a UI."""
    return capability.rsplit(".", 1)[0] if "." in capability else capability


def catalog(prefix=""):
    """The catalog as plain dicts, optionally filtered by a pattern."""
    return [
        {"capability": name, "risk": risk.value, "description": description,
         "namespace": namespace(name)}
        for name, (risk, description) in sorted(CATALOG.items())
        if not prefix or matches_pattern(prefix, name)
    ]
