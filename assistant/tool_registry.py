"""The tool registry: what the model may call, and what it is offered.

Moved out of ai_brain as-is (roadmap R4.1): the tool implementations that
live nowhere else, `AVAILABLE_FUNCTIONS`, the JSON schema `LLM_TOOLS`,
`_tool`, and `select_tools` with its keyword groups and semantic aliases.
No behaviour change - ai_brain re-exports every name, so existing callers
and `mock.patch.dict(ai_brain.AVAILABLE_FUNCTIONS, ...)` keep working.

`ask_document` stays in ai_brain (it needs the local-model call) and is
reached through a lazy import so the registry never pulls the brain in.
"""
from __future__ import annotations

import re
import time
import urllib.parse
import webbrowser

import assistant.system_tasks as system_tasks
import assistant.notes as notes
import assistant.openclaw as openclaw_worker
import assistant.memory as memory
import assistant.email_tasks as email_tasks
import assistant.dev_tools as dev_tools
import assistant.calendar_sync as calendar_sync
import assistant.browser as browser
import assistant.gitlab_agent as gitlab_agent
import assistant.github_agent as github_agent
import assistant.home as home_agent
import assistant.web_api as web_api
import assistant.files as shared_files
import assistant.workspace as workspace
from assistant.config import get_setting, update_setting


def search_google_drive(query: str, limit: int = 5) -> str:
    return str(workspace.search_drive(query, limit=int(limit)))


def read_google_drive_file(file_id: str) -> str:
    return str(workspace.read_drive_file(file_id))


def upload_google_drive_file(name: str, content: str) -> str:
    return str(workspace.upload_drive_file(name, content))


def sync_google_drive(full_reindex: bool = False) -> str:
    return str(workspace.sync_drive_index(full_reindex=bool(full_reindex)))


def semantic_search_google_drive(query: str, limit: int = 5) -> str:
    return str(workspace.semantic_search_drive(query=query, limit=int(limit)))


def export_to_google_drive(name: str, content: str, mime_type: str = "text/plain") -> str:
    return str(workspace.export_to_drive(name=name, content=content, mime_type=mime_type))


def summarize_gmail_inbox(limit: int = 5) -> str:
    return workspace.summarize_emails(limit=int(limit))


def draft_gmail_message(to: str, subject: str, body: str) -> str:
    return str(workspace.draft_email(to, subject, body))


def create_google_calendar_event(summary: str, start_time_iso: str = None, duration_minutes: int = 60, description: str = None) -> str:
    return str(workspace.create_calendar_event(summary, start_time_iso, int(duration_minutes), description))


def create_google_doc(title: str, content: str = "") -> str:
    return str(workspace.create_google_doc(title, content))


def create_google_slides(title: str, slides=None) -> str:
    return str(workspace.create_google_slides(title, slides))


def open_website(url: str):
    success = webbrowser.open(url)
    return "Website opened in browser. To interact with it use: browse(url) then browser_elements() then browser_click(index)." if success else "Failed to open website."


def search_google(query: str):
    url = f"https://www.google.com/search?q={urllib.parse.quote_plus(query)}"
    webbrowser.open(url)
    return f"Google search opened. Now call browse('{url}') to read the results and browser_click(index) to open a result."


def search_youtube(query: str):
    url = f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(query)}"
    webbrowser.open(url)
    return f"YouTube search opened. Now call browse('{url}') to read the page, browser_elements() to list videos, then browser_click(index) to play one."

# Mapping of tool names to actual Python functions
AVAILABLE_FUNCTIONS = {
    "search_google_drive": search_google_drive,
    "read_google_drive_file": read_google_drive_file,
    "upload_google_drive_file": upload_google_drive_file,
    "sync_google_drive": sync_google_drive,
    "semantic_search_google_drive": semantic_search_google_drive,
    "export_to_google_drive": export_to_google_drive,
    "summarize_gmail_inbox": summarize_gmail_inbox,
    "draft_gmail_message": draft_gmail_message,
    "create_google_calendar_event": create_google_calendar_event,
    "create_google_doc": create_google_doc,
    "create_google_slides": create_google_slides,
    "open_app": system_tasks.open_app,
    "close_app": system_tasks.close_app,
    "tell_time": system_tasks.tell_time,
    "tell_date": system_tasks.tell_date,
    "tell_battery": system_tasks.tell_battery,
    "take_screenshot": system_tasks.take_screenshot,
    "set_volume": system_tasks.set_volume,
    "mute_volume": system_tasks.mute_volume,
    "lock_laptop": system_tasks.lock_laptop,
    "shutdown_laptop": system_tasks.shutdown_laptop,
    "restart_laptop": system_tasks.restart_laptop,
    "add_note": notes.add_note,
    "read_notes": notes.read_notes,
    "clear_notes": notes.clear_notes,
    "open_website": open_website,
    "search_google": search_google,
    "search_youtube": search_youtube,
    "click_at": system_tasks.click_at,
    "click_element": system_tasks.click_element,
    "choose_from_list": system_tasks.choose_from_list,
    "double_click_at": system_tasks.double_click_at,
    "right_click_at": system_tasks.right_click_at,
    "find_and_click_text": system_tasks.find_and_click_text,
    "move_mouse": system_tasks.move_mouse,
    "type_text": system_tasks.type_text,
    "press_key": system_tasks.press_key,
    "press_hotkey": system_tasks.press_hotkey,
    "wait": system_tasks.wait,
    "list_windows": system_tasks.list_windows,
    "focus_window": system_tasks.focus_window,
    "close_window": system_tasks.close_window,
    "remember_fact": memory.remember_fact,
    "recall_memories": memory.recall_memories,
    "search_web": system_tasks.search_web,
    "read_unread_emails": email_tasks.read_unread_emails,
    "get_weather": system_tasks.get_weather,
    "update_setting": update_setting,
    "read_screen": system_tasks.read_screen,
    "analyze_screen": system_tasks.analyze_screen,
    "propose_new_feature": system_tasks.propose_new_feature,
    "git_auto_commit_and_push": dev_tools.git_auto_commit_and_push,
    "scaffold_code": dev_tools.scaffold_code,
    "scrape_project_ideas": dev_tools.scrape_project_ideas,
    "deep_test_project": dev_tools.deep_test_project,
    "get_schedule": calendar_sync.get_upcoming_events,
    "schedule_meeting": calendar_sync.schedule_event,
    "provide_morning_briefing": system_tasks.provide_morning_briefing,
    "send_email": email_tasks.send_email,
    "ingest_document": memory.ingest_document,
    "ask_document": lambda **kwargs: __import__("assistant.ai_brain", fromlist=[""]).ask_document(**kwargs),
    "scroll": system_tasks.scroll,
    "drag_and_drop": system_tasks.drag_and_drop,
    "read_clipboard": system_tasks.read_clipboard,
    "write_clipboard": system_tasks.write_clipboard,
    "run_terminal_command": system_tasks.run_terminal_command,
    "list_directory": system_tasks.list_directory,
    "read_file": system_tasks.read_file,
    "analyse_file": system_tasks.analyse_file,
    "write_file": system_tasks.write_file,
    "create_spreadsheet": system_tasks.create_spreadsheet,
    "ask_openclaw": openclaw_worker.ask_openclaw,
    "get_clickable_elements": system_tasks.get_clickable_elements,
    "spawn_parallel_agents": __import__('assistant.swarm', fromlist=['']).spawn_parallel_agents,
    "run_actor_critic_research": __import__('assistant.swarm', fromlist=['']).run_actor_critic_research,
    "run_swarm_dag": __import__('assistant.swarm', fromlist=['']).run_swarm_dag,
    "run_actor_critic": __import__('assistant.swarm', fromlist=['']).run_actor_critic,
    "disable_voice_input": system_tasks.disable_voice_input,
    "enable_voice_input": system_tasks.enable_voice_input,
    "disable_speech_output": system_tasks.disable_speech_output,
    "enable_speech_output": system_tasks.enable_speech_output,
    "start_overwatch": __import__('assistant.overwatch', fromlist=['']).start_overwatch,
    "stop_overwatch": __import__('assistant.overwatch', fromlist=['']).stop_overwatch,
    "send_telegram_update": system_tasks.send_telegram_update,
    "notify_user": system_tasks.notify_user,
    "send_telegram_screenshot": lambda **kwargs: __import__('assistant.telegram_sync', fromlist=['']).send_telegram_screenshot(**kwargs),
    "write_to_screen_line": system_tasks.write_to_screen_line,
    "media_control": system_tasks.media_control,
    "snap_window": system_tasks.snap_window,
    "organize_workspace": system_tasks.organize_workspace,

    # Driving a real browser, the way a person uses the web.
    "browse": browser.browse,
    "browser_read": browser.browser_read,
    "browser_elements": browser.browser_elements,
    "browser_click": browser.browser_click,
    "browser_type": browser.browser_type,
    "browser_press": browser.browser_press,
    "browser_wait_for": browser.browser_wait_for,
    "browser_screenshot": browser.browser_screenshot,
    "browser_ask_site": browser.browser_ask_site,
    "browser_fill_form": browser.browser_fill_form,
    "browser_tabs": browser.browser_tabs,
    "browser_new_tab": browser.browser_new_tab,
    "browser_switch_tab": browser.browser_switch_tab,
    "browser_wait_for_login": browser.browser_wait_for_login,
    "remember_about_site": browser.remember_about_site,

    # Any service with an API, without a module per service.
    "web_api_get": web_api.web_api_get,
    "web_api_call": web_api.web_api_call,

    # The folders shared with the phone, reachable by the agent too.
    "list_shared_files": shared_files.list_shared_files,
    "find_shared_file": shared_files.find_shared_file,
    "shared_folders": shared_files.shared_folders,

    # GitLab, through its API rather than by clicking.
    "gitlab_list_issues": gitlab_agent.gitlab_list_issues,
    "gitlab_read_issue": gitlab_agent.gitlab_read_issue,
    "gitlab_find_file": gitlab_agent.gitlab_find_file,
    "gitlab_read_file": gitlab_agent.gitlab_read_file,
    "gitlab_propose_fix": gitlab_agent.gitlab_propose_fix,
    "gitlab_merge": gitlab_agent.gitlab_merge,

    # GitHub, through its API rather than by clicking.
    "github_list_issues": github_agent.github_list_issues,
    "github_read_issue": github_agent.github_read_issue,
    "github_find_file": github_agent.github_find_file,
    "github_read_file": github_agent.github_read_file,
    "github_propose_fix": github_agent.github_propose_fix,

    # Home Assistant, through its REST API rather than by clicking.
    "list_home_devices": home_agent.list_home_devices,
    "get_device_state": home_agent.get_device_state,
    "control_device": home_agent.control_device,

}


def _tool(name, description, properties, required=None):
    """Shorthand for one entry in the schema the model is given."""
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": properties,
                           "required": required or []},
        },
    }

# Browsing and GitLab. These are written out with the same shape as the rest,
# just built by a helper because there are a lot of them.
WEB_TOOLS = [
    _tool("browse", "Open a web page in the real browser and read what is on it. "
          "Use this whenever the user names a website or asks you to look something "
          "up on a specific site.",
          {"url": {"type": "string", "description": "The address to open."}},
          ["url"]),
    _tool("browser_read", "Read the page that is currently open again, without "
          "clicking anything. Use `full` when you need the whole page.",
          {"full": {"type": "boolean", "description": "Read the long version."}}),
    _tool("browser_elements", "List everything on the current page that can be "
          "clicked or typed into, numbered. Use this when you are not sure what to "
          "click next.", {}),
    _tool("browser_click", "Click something on the page, by its number from "
          "browser_elements or by the words shown on it.",
          {"target": {"type": "string", "description": "A number, or the visible text."}},
          ["target"]),
    _tool("browser_type", "Type into a box on the page. Set submit to true to press "
          "Enter afterwards, which is how you send a search or a chat message.",
          {"target": {"type": "string", "description": "A number, or the box's label."},
           "text": {"type": "string", "description": "What to type."},
           "submit": {"type": "boolean", "description": "Press Enter after typing."}},
          ["target", "text"]),
    _tool("browser_press", "Press a single key, such as Enter or Escape.",
          {"key": {"type": "string"}}, ["key"]),
    _tool("browser_wait_for", "Wait until some text appears on the page. Use this "
          "when a site is still loading or still writing an answer.",
          {"text": {"type": "string"}, "seconds": {"type": "number"}}, ["text"]),
    _tool("browser_screenshot", "Save a picture of the page, for when the text is "
          "not enough to tell what is going on.", {}),
    _tool("browser_ask_site", "Open a site that has a chat or search box, ask it "
          "one question, wait for the answer, and bring the answer back. Use this "
          "for 'ask ChatGPT ...', 'ask Perplexity ...' and the like.",
          {"url": {"type": "string", "description": "e.g. https://chatgpt.com"},
           "prompt": {"type": "string", "description": "The question to ask."},
           "answer_appears_within": {"type": "number",
                                     "description": "Seconds to wait. Default 90."}},
          ["url", "prompt"]),

    _tool("browser_fill_form", "Fill several boxes on the page at once. Send an "
          "object of label or number to value.",
          {"fields": {"type": "object", "description": '{"Email": "me@x.com"}'}},
          ["fields"]),
    _tool("browser_tabs", "List the open browser tabs.", {}),
    _tool("browser_new_tab", "Open another tab, so a side trip does not lose the "
          "page you were on.", {"url": {"type": "string"}}),
    _tool("browser_switch_tab", "Go back to a tab by its number.",
          {"index": {"type": "number"}}, ["index"]),
    _tool("browser_wait_for_login", "When a site asks for a sign-in, call this and "
          "wait. The user signs in themselves in the window. NEVER type a password.",
          {"seconds": {"type": "number", "description": "How long to wait. Default 180."}}),
    _tool("remember_about_site", "Write down something you worked out about a site "
          "- where a page lives, which element is the search box, that it needs a "
          "login - so the next visit is faster.",
          {"url": {"type": "string"}, "note": {"type": "string"}},
          ["url", "note"]),

    _tool("web_api_get", "Read from any service's API. Use this instead of the "
          "browser whenever the service has an API - the answer is exact and it "
          "either worked or it did not. Name a stored credential with auth_secret; "
          "you never handle the value.",
          {"url": {"type": "string", "description": "Full https:// address."},
           "params": {"type": "object", "description": "Query parameters."},
           "auth_secret": {"type": "string",
                           "description": "Name of a stored credential, e.g. github_token."},
           "auth_style": {"type": "string",
                          "description": "bearer, token, private-token, x-api-key or basic."}},
          ["url"]),
    _tool("web_api_call", "Change something through a service's API: POST, PUT, "
          "PATCH or DELETE. Same credential handling as web_api_get.",
          {"method": {"type": "string"}, "url": {"type": "string"},
           "body": {"type": "object", "description": "JSON body to send."},
           "params": {"type": "object"},
           "auth_secret": {"type": "string"}, "auth_style": {"type": "string"}},
          ["method", "url"]),

    _tool("shared_folders", "Say which folders on this computer are reachable "
          "from the user's phone.", {}),
    _tool("list_shared_files", "List what is in a shared folder on this computer.",
          {"path": {"type": "string", "description": "Folder. Empty means the first share."}}),
    _tool("find_shared_file", "Find a file by name in the shared folders, for "
          "'where did I put my ...' questions.",
          {"query": {"type": "string"}}, ["query"]),

    _tool("gitlab_list_issues", "List issues on a GitLab project, so you can pick "
          "one to work on. The project looks like 'group/repository'.",
          {"project": {"type": "string"}, "state": {"type": "string"},
           "limit": {"type": "number"}}, ["project"]),
    _tool("gitlab_read_issue", "Read one GitLab issue in full, with its comments, "
          "to understand what is actually being asked for.",
          {"project": {"type": "string"}, "issue_iid": {"type": "number"}},
          ["project", "issue_iid"]),
    _tool("gitlab_find_file", "Search a GitLab repository for the file an issue is "
          "about, before trying to change anything.",
          {"project": {"type": "string"}, "query": {"type": "string"}},
          ["project", "query"]),
    _tool("gitlab_read_file", "Read a file from a GitLab repository, so your fix is "
          "written against the real code rather than a guess.",
          {"project": {"type": "string"}, "path": {"type": "string"},
           "ref": {"type": "string", "description": "Branch. Defaults to the main one."}},
          ["project", "path"]),
    _tool("gitlab_propose_fix", "Put a fix on its own branch and open a merge "
          "request. Send the complete new contents of the file, not a patch. This "
          "does not merge anything.",
          {"project": {"type": "string"}, "issue_iid": {"type": "number"},
           "path": {"type": "string"},
           "new_content": {"type": "string",
                           "description": "The whole file, after your fix."},
           "summary": {"type": "string", "description": "One line on what changed."}},
          ["project", "issue_iid", "path", "new_content"]),
    _tool("gitlab_merge", "Merge a merge request. Only do this when the user has "
          "asked for it - it changes the real repository.",
          {"project": {"type": "string"}, "merge_request_iid": {"type": "number"}},
          ["project", "merge_request_iid"]),

    _tool("github_list_issues", "List issues on a GitHub repository, so you can pick "
          "one to work on. The repo looks like 'owner/repository'.",
          {"repo": {"type": "string"}, "state": {"type": "string"},
           "limit": {"type": "number"}}, ["repo"]),
    _tool("github_read_issue", "Read one GitHub issue in full, with its comments, "
          "to understand what is actually being asked for.",
          {"repo": {"type": "string"}, "issue_number": {"type": "number"}},
          ["repo", "issue_number"]),
    _tool("github_find_file", "Search a GitHub repository for the file an issue is "
          "about, before trying to change anything.",
          {"repo": {"type": "string"}, "query": {"type": "string"}},
          ["repo", "query"]),
    _tool("github_read_file", "Read a file from a GitHub repository, so your fix is "
          "written against the real code rather than a guess.",
          {"repo": {"type": "string"}, "path": {"type": "string"},
           "ref": {"type": "string", "description": "Branch or commit. Defaults to default branch."}},
          ["repo", "path"]),
    _tool("github_propose_fix", "Put a fix on its own branch and open a pull "
          "request. Send the complete new contents of the file. This "
          "does not merge anything.",
          {"repo": {"type": "string"}, "issue_number": {"type": "number"},
           "path": {"type": "string"},
           "new_content": {"type": "string",
                           "description": "The whole file, after your fix."},
           "summary": {"type": "string", "description": "One line on what changed."}},
          ["repo", "issue_number", "path", "new_content"]),

    _tool("list_home_devices", "List the smart home devices and their current "
          "states, from Home Assistant. Optionally narrow to one domain such "
          "as 'light' or 'climate'.",
          {"domain": {"type": "string",
                      "description": "Optional domain filter, e.g. 'light'."}},
          []),
    _tool("get_device_state", "Read the current state of one smart home "
          "device, e.g. 'light.bedroom'.",
          {"entity_id": {"type": "string",
                         "description": "The device, e.g. 'light.bedroom'."}},
          ["entity_id"]),
    _tool("control_device", "Act on a smart home device and report the "
          "verified state afterwards. Actions: on, off, toggle, brightness "
          "(needs a 0-100 value, lights only), temperature (needs degrees, "
          "climate only).",
          {"entity_id": {"type": "string"},
           "action": {"type": "string",
                      "description": "on, off, toggle, brightness, temperature"},
           "value": {"description": "Number for brightness or temperature."}},
          ["entity_id", "action"]),
]

# Handing a small model every tool at once is expensive: the whole schema is
# re-read on every turn, and on a CPU that is the difference between a step
# taking half a minute and taking two. So each request gets the tools it
# plausibly needs, chosen by what the user actually asked for.
TOOL_GROUPS = {
    "web": (
        ("http", "https", "www.", ".com", ".org", ".io", ".net", ".in", "website", "site",
         "web", "browser", "browse", "search", "google it", "look up", "google search",
         "webpage", "online", "internet", "page", "tab", "url", "login", "sign in",
         "netflix", "youtube", "prime video", "hotstar", "spotify", "gmail",
         "google drive", "google", "chatgpt", "perplexity", "github", "gitlab",
         "linkedin", "instagram", "reddit", "twitter", "whatsapp", "amazon",
         "flipkart", "wikipedia"),
        ("browse", "browser_read", "browser_elements", "browser_click",
         "browser_type", "browser_press", "browser_wait_for_login", "browser_wait_for",
         "browser_screenshot", "browser_ask_site", "browser_fill_form", "browser_tabs",
         "browser_new_tab", "browser_switch_tab", "remember_about_site",
         "web_api_get", "web_api_call", "search_web"),
    ),
    "gitlab": (
        ("gitlab", "issue", "merge request", "repository", "repo", "branch",
         "commit", "pipeline", "mr "),
        ("gitlab_list_issues", "gitlab_read_issue", "gitlab_find_file",
         "gitlab_read_file", "gitlab_propose_fix", "gitlab_merge",
         "web_api_get", "web_api_call"),
    ),
    "github": (
        ("github", "gh ", "pull request", "pr ", "repo", "branch", "commit"),
        ("github_list_issues", "github_read_issue", "github_find_file",
         "github_read_file", "github_propose_fix", "web_api_get", "web_api_call"),
    ),
    "home": (
        ("home assistant", "home", "light", "lights", "lamp", "thermostat",
         "temperature", "fan", "tv", "living room", "bedroom", "kitchen",
         "bedroom light", "turn off the", "turn on the"),
        ("list_home_devices", "get_device_state", "control_device"),
    ),
    "google": (
        ("email", "mail", "gmail", "inbox", "drive", "calendar", "meeting",
         "schedule", "document", "doc", "docs", "sheet", "spreadsheet", "slides",
         "presentation", "deck"),
        ("read_unread_emails", "send_email", "summarize_gmail_inbox",
         "draft_gmail_message", "search_google_drive", "read_google_drive_file",
         "upload_google_drive_file", "create_google_doc", "create_google_slides",
         "get_schedule", "schedule_meeting", "create_google_calendar_event"),
    ),
    "computer": (
        ("open ", "launch", "start ", "app", "notepad", "calculator", "calc",
         "terminal", "cmd", "command prompt", "powershell", "paint", "code", "vscode",
         "volume", "sound", "mute", "unmute", "screenshot", "screen", "click", "type",
         "write", "press", "key", "battery", "charge", "time", "clock", "date", "today",
         "lock", "shutdown", "restart", "file", "folder", "directory",
         "clipboard", "window", "windows",
         "scroll", "scroll down", "scroll up", "double click", "right click", "drag", "drop", "find text",
         "spreadsheet", "excel", "csv", "worksheet"),
        ("open_app", "close_app", "tell_battery", "tell_time", "tell_date",
         "set_volume", "mute_volume", "take_screenshot",
         "type_text", "press_key", "press_hotkey",
         "focus_window", "list_windows", "close_window",
         "read_screen", "analyze_screen", "get_clickable_elements", "click_element",
         "scroll", "double_click_at", "right_click_at", "drag_and_drop", "find_and_click_text",
         "wait", "list_directory", "read_file", "write_file",
         "read_clipboard", "write_clipboard", "run_terminal_command", "lock_laptop"),
    ),
    "notes": (
        ("note", "notes", "remember", "remind", "reminder", "memory", "wrote down",
         "pdf", "textbook"),
        ("add_note", "read_notes", "clear_notes", "remember_fact",
         "ingest_document", "ask_document"),
    ),
    "files": (
        ("file", "folder", "document", "pdf", "photo", "picture", "download",
         "upload", "send me", "where did i put", "shared", "phone"),
        ("shared_folders", "list_shared_files", "find_shared_file", "read_file",
         "write_file", "list_directory"),
    ),
    "swarm": (
        ("swarm", "sub-agent", "sub agent", "parallel agents", "delegate",
         "actor critic", "actor-critic", "multi-stage", "multi stage",
         "research deeply", "deep research", "verify the result",
         "step by step plan"),
        ("spawn_parallel_agents", "run_swarm_dag", "run_actor_critic",
         "run_actor_critic_research"),
    ),
}

# Direct semantic tool mappings: query intents mapped straight to exact tools
# Counting/aggregation questions about a named file: measure, do not guess.
_ANALYSIS_RE = re.compile(
    r"\b(?:longest|largest|biggest|shortest|smallest)\b.{0,40}"
    r"\b(?:section|chapter|part|heading)\b"
    r"|\b(?:section|chapter|part|heading)\b.{0,40}"
    r"\b(?:longest|largest|biggest|shortest|smallest)\b"
    r"|\b(?:word|line|character) count\b"
    r"|\bfile (?:stats|statistics|structure)\b"
    r"|\bhow many (?:lines|words|characters)\b")

# A concrete file the user named, e.g. build/notes.md or budget.xlsx.
_NAMED_FILE_RE = re.compile(
    r"[\w./\\-]+\.(?:py|txt|md|json|csv|xlsx|tsv|js|ts|html|css|sh|ya?ml|"
    r"toml|ini|log)\b")

# Ways people ask to SAVE a fact without the word "remember" (roadmap E4).
# Questions such as "what do you remember" are matched earlier by
# recall_memories, so these phrases only ever mean save.
_REMEMBER_RE = re.compile(
    r"\bremember\b|\bdon'?t forget\b|(?:\bdon'?t|\bdo not) (?:let me )?forget\b"
    r"|\bmental note\b|\bkeep in mind\b|\bfile (?:this|that) away\b"
    r"|\bcommit (?:this|that )?to memory\b|\bmemori[sz]e\b"
    r"|\bstore (?:this|that) for later\b|\bhold on to (?:this|that)\b"
    r"|\bfor future reference\b|\bi want you to know\b|\binto your memory\b")

SEMANTIC_TOOL_ALIASES = (
    # Requests the voice path answers by exact route must reach the same tool
    # through the brain: "remember that ..." is permanent memory, "lock my
    # computer" is lock_laptop, "shut down" is shutdown_laptop, "search
    # google for ..." is search_google. Before these were offered, the 3B
    # model pressed keys to lock, or wrote a remembered birthday into the
    # notes file, because the right tool sat outside the 16-tool budget.
    (_REMEMBER_RE, ("remember_fact",)),
    # "What do you remember about my sister" is a question, not a fact to
    # file. Before this alias the only memory tool on the list was
    # remember_fact, so the model dutifully recorded the question.
    (re.compile(r"\bwhat (?:do|did|have) you (?:remember|know)\b"
                r"|\bwhat(?:'s| is) in your memory\b"), ("recall_memories",)),
    (re.compile(r"\bsearch google\b|\bgoogle search\b"), ("search_google",)),
    (re.compile(r"\bsearch youtube\b|\byoutube search\b|\bfind\b[^\n]*\bon youtube\b"),
     ("search_youtube",)),
    (re.compile(r"\block\b"), ("lock_laptop",)),
    (re.compile(r"\bshut down\b|\bshutdown\b|\bpower off\b"), ("shutdown_laptop",)),
    (re.compile(r"\brestart\b|\breboot\b"), ("restart_laptop",)),
    (re.compile(r"\bweather\b|\bforecast\b|\btemperature outside\b"), ("get_weather",)),
    # OpenClaw is a worker the user names, never a tool the model picks by
    # accident: nothing else in a request looks like this.
    (re.compile(r"\b(openclaw|open claw|claw agent|second agent)\b"),
     ("ask_openclaw",)),
    (re.compile(r"\b(battery|charge|percentage|power level)\b"), ("tell_battery",)),
    (re.compile(r"\b(time|clock|current time)\b"), ("tell_time",)),
    (re.compile(r"\b(date|today|current date|what day)\b"), ("tell_date",)),
    (re.compile(r"\b(screenshot|capture screen|snapshot)\b"), ("take_screenshot",)),
    (re.compile(r"\b(volume|mute|unmute|sound|louder|quieter)\b"), ("set_volume", "mute_volume")),
    (re.compile(r"\b(notepad|calculator|calc|paint|cmd|terminal|explorer|launch|open app)\b"), ("open_app", "close_app")),
    (re.compile(r"\b(click|press button|tap|select)\b"), ("click_element", "choose_from_list", "find_and_click_text", "click_at", "get_clickable_elements")),
    (re.compile(r"\b(double click|double tap)\b"), ("double_click_at", "click_element")),
    (re.compile(r"\b(turn on the|turn off the|switch on the|switch off the)\s+"
                r"(?:bedroom|bathroom|kitchen|living room|hall|porch|garage|office)\b"),
     ("control_device", "get_device_state", "list_home_devices")),
    (re.compile(r"\b(right click|context menu)\b"), ("right_click_at",)),
    (re.compile(r"\b(scroll|scroll down|scroll up|page down|page up)\b"), ("scroll",)),
    (re.compile(r"\b(drag|drop|drag and drop)\b"), ("drag_and_drop",)),
    (re.compile(r"\b(find and click|find text|click text|profile)\b"), ("find_and_click_text", "click_element")),
    (re.compile(r"\b(type|write|typing|press|key|enter|shortcut)\b"), ("type_text", "press_key")),
    # "Note that the wifi password is falcon9" is a note in the notes file -
    # the same file "read my notes back" reads - not a permanent memory
    # fact. The voice path has always written notes there; the brain now
    # agrees. "Remember that ..." stays a memory fact on purpose.
    (re.compile(r"\b(?:note|jot|write) (?:this|that|down)\b"), ("add_note",)),
    (re.compile(r"\b(note|notes|remind|memo)\b"), ("add_note", "read_notes", "clear_notes")),
    # "Add this to my notes" - "this" is the clipboard content. Without
    # read_clipboard offered, the model could not see what "this" points
    # at and would invent note text.
    (re.compile(r"\b(?:add|save|put) (?:this|that|it) (?:to|in) (?:my |the )?notes?\b"),
     ("add_note", "read_clipboard")),
    # Finding a file by name is a file-tool job, not a click-through-the-Start-
    # menu job. Without this the model opened File Explorer and clicked menus.
    # It comes before the spreadsheet alias on purpose: "find the file named
    # budget.xlsx" names a file to open, not a sheet to create.
    (re.compile(r"\b(?:find|locate|search for|where did i put|look for)\b[^.\n]*?"
                r"\b(?:file|document|folder|pdf|photo|picture)\b"
                r"|\b(?:file|document|folder)\s+named\b"),
     ("find_shared_file", "list_shared_files", "shared_folders",
      "list_directory")),
    # "send me the report file from my desktop" is a file handoff to the phone.
    # Only the generic file group matched it, so the share tools never reached
    # the front: "desktop" sent the request down the desktop branch, whose floor
    # of window clicks filled the 16-tool budget, and the model never saw
    # find_shared_file. Screenshots stay with the Telegram alias above.
    (re.compile(r"\bsend (?:me|it to my phone|this to my phone|that to my phone)\b"
                r"[^.\n]*?\b(?:file|document|pdf|report)s?\b"),
     ("find_shared_file", "list_shared_files", "shared_folders")),
    (re.compile(r"\b(excel|spreadsheet|csv|worksheet|xlsx)\b"),
     ("create_spreadsheet", "write_file", "read_file")),
    # Writing a file is a file job, not a screen-typing job. Without this,
    # "write a python function into data/x.py" matched the generic "write"
    # alias, was offered type_text/open_app and no file tool at all, and the
    # 3B model opened an editor in a browser instead of writing anything.
    (re.compile(r"\b(?:write|save|create|put|store)\b[^\n]{0,80}?"
                r"[\w./\\-]+\.(?:py|txt|md|json|csv|xlsx|tsv|js|ts|html|css|"
                r"sh|ya?ml|toml|ini|log)\b"),
     ("write_file", "read_file", "list_directory")),
    # Same for reading: "read build/notes.md and tell me ..." was offered the
    # screen tools only, so the small model clicked random windows (a live
    # WhatsApp chat) and never opened the file.
    (re.compile(r"\b(?:read|open|show|check|review|summari[sz]e|analyse|analyze|"
                r"inspect|look at|search)\b[^\n]{0,80}?"
                r"[\w./\\-]+\.(?:py|txt|md|json|csv|xlsx|tsv|js|ts|html|css|"
                r"sh|ya?ml|toml|ini|log)\b"),
     ("read_file", "list_directory", "write_file")),
    # Counting is not a reasoning task. Asked for the longest section, the 3B
    # model read the whole file and guessed wrong; this tool measures it.
    (_ANALYSIS_RE, ("analyse_file",)),
    # "list the files in data" offered list_windows and the model chose it.
    (re.compile(r"\b(?:list|show|what(?:'s| is)|whats)\b.{0,25}"
                r"\b(?:files|folders|folder|directory|directories)\b"),
     ("list_directory",)),
    (re.compile(r"\b(search|google for|look up online|find online)\b"), ("search_web", "browse")),
    (re.compile(r"\b(window|windows|switch window|minimize)\b"), ("list_windows", "focus_window", "close_window")),
    (re.compile(r"\b(email|mail|inbox|gmail)\b"), ("read_unread_emails", "send_email", "summarize_gmail_inbox")),
    (re.compile(r"\b(calendar|meeting|schedule)\b"), ("get_schedule", "schedule_meeting", "create_google_calendar_event")),
    (re.compile(r"\b(screen|read screen|see screen|analyze screen|what is on my screen|describe screen|look at screen)\b"), ("analyze_screen", "read_screen", "take_screenshot")),
    (re.compile(r"\b(screenshot.*telegram|telegram.*screenshot|screenshot to phone|send me a screenshot)\b"), ("send_telegram_screenshot", "take_screenshot")),
    (re.compile(r"\b(telegram|message)\b"), ("send_telegram_update",)),
    (re.compile(r"\b(notify|notification|alert me|show a notification)\b"), ("notify_user",)),
    (re.compile(r"\b(pause|resume|next track|skip song|previous track|play song|media)\b"), ("media_control",)),
    (re.compile(r"\b(snap|snap window|maximize|minimize|center window|split screen|tile|organize workspace|side by side)\b"), ("snap_window", "organize_workspace", "list_windows")),
)

# When nothing in the request points anywhere, these are what a person most
# often means.
DEFAULT_TOOL_NAMES = (
    "open_app", "tell_time", "tell_date", "tell_battery", "type_text",
    "press_key", "set_volume", "take_screenshot", "search_web", "browse",
    "add_note", "read_notes",
)

# The atomic desktop actions, offered on every single request regardless of what
# the request looked like.
CORE_TOOL_NAMES = (
    "list_windows", "focus_window", "get_clickable_elements", "read_screen",
    "click_element", "click_at", "double_click_at", "right_click_at",
    "type_text", "press_key", "scroll", "wait", "close_window",
)

# Tools that work on windows and pixels.
# Tools that only make sense on a window or on pixels. Anything listed here
# is left out of a website request, so the model cannot answer a page task by
# typing into whatever window happens to be focused. type_text and press_key
# belong here too: the browser has browser_type and browser_press.
DESKTOP_ONLY_TOOLS = frozenset({
    "open_app", "close_app", "focus_window", "list_windows", "close_window",
    "get_clickable_elements", "click_element", "click_at", "double_click_at",
    "right_click_at", "move_mouse", "drag_and_drop", "find_and_click_text",
    "choose_from_list",
    "press_hotkey", "media_control", "snap_window", "organize_workspace",
    "type_text", "press_key", "read_screen", "scroll", "write_to_screen_line",
})

# Tools that work in web browser.
BROWSER_ONLY_TOOLS = frozenset({
    "browse", "browser_read", "browser_elements", "browser_click",
    "browser_type", "browser_press", "browser_wait_for", "browser_screenshot",
    "browser_ask_site", "browser_fill_form", "browser_tabs", "browser_new_tab",
    "browser_switch_tab", "browser_wait_for_login", "remember_about_site",
})

# A tight ceiling on tools per call (16 tools max) to keep local LLM prompt
# prefill under 2.5s and prevent small-model tool hallucination.
MAX_TOOLS_PER_CALL = 16


def _trigger_regex(trigger):
    """Match a trigger on whole words, so "note" stays out of "notepad".

    Triggers that already carry their own edges - "open ", ".com", "www." -
    are left to match exactly as written.
    """
    pattern = re.escape(trigger)
    if trigger[:1].isalnum():
        pattern = r"\b" + pattern
    if trigger[-1:].isalnum():
        pattern = pattern + r"\b"
    return re.compile(pattern)

_COMPILED_GROUPS = {
    group: ([_trigger_regex(trigger) for trigger in triggers], names)
    for group, (triggers, names) in TOOL_GROUPS.items()
}

# Services people name by brand rather than by address. Asked to "open
# netflix", a small model reaches for the Run dialog and win+r, which on a
# machine with no Netflix app leaves it clicking around the desktop forever.
# Knowing these are websites is what puts it in the browser instead.
WEB_SERVICES = {
    "netflix": "https://www.netflix.com",
    "youtube": "https://www.youtube.com",
    "prime video": "https://www.primevideo.com",
    "hotstar": "https://www.hotstar.com",
    "spotify": "https://open.spotify.com",
    "gmail": "https://mail.google.com",
    "google drive": "https://drive.google.com",
    "google": "https://www.google.com",
    "chatgpt": "https://chatgpt.com",
    "perplexity": "https://www.perplexity.ai",
    "github": "https://github.com",
    "gitlab": "https://gitlab.com",
    "linkedin": "https://www.linkedin.com",
    "instagram": "https://www.instagram.com",
    "reddit": "https://www.reddit.com",
    "twitter": "https://x.com",
    "whatsapp": "https://web.whatsapp.com",
    "amazon": "https://www.amazon.in",
    "flipkart": "https://www.flipkart.com",
    "wikipedia": "https://www.wikipedia.org",
}

COMMON_APP_STOPWORDS = frozenset({
    "open", "close", "play", "stop", "start", "search", "browse", "for", "and",
    "the", "with", "from", "into", "onto", "that", "this", "then", "also",
    "please", "some", "any", "all", "what", "how", "why", "when", "where", "a", "an"
})

# Windows apps that ship with the OS or are installed as ordinary programs.
# These are looked up by name and are safe to treat as present.
_WIN32_KNOWN_APPS = frozenset({
    "notepad", "calculator", "calc", "chrome", "vscode", "code", "paint",
    "cmd", "terminal", "powershell", "word", "excel", "powerpoint", "edge",
    "microsoft edge", "google chrome",
})

# Store apps have no .exe on PATH, so they need their own check. Kept as a
# fragment of the package name, matched case-insensitively by PowerShell.
_WINDOWS_STORE_APPS = {
    "netflix": "Netflix",
    "spotify": "SpotifyMusic",
    "whatsapp": "WhatsAppDesktop",
    "discord": "Discord",
}

# A Store lookup spawns PowerShell (~0.6s), so its answer is kept for ten
# minutes. Failures are NOT cached: lru_cache used to keep a single PowerShell
# timeout forever, which sent Netflix to the browser for the rest of the
# session after one bad lookup.
_STORE_APP_CACHE = {}
_STORE_APP_CACHE_TTL = 600


def _store_app_installed(fragment):
    """True when a Microsoft Store package matching `fragment` is installed.

    Any failure answers False, which routes to the browser - a wrong guess
    there is recoverable, a wrong "installed" is not.
    """
    import subprocess
    import time

    now = time.time()
    cached = _STORE_APP_CACHE.get(fragment)
    if cached and now - cached[0] < _STORE_APP_CACHE_TTL:
        return cached[1]

    try:
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-AppxPackage -Name *%s*" % fragment],
            capture_output=True, text=True, timeout=8)
    except Exception:
        return False

    if completed.returncode not in (0, None):
        return False
    answer = bool((completed.stdout or "").strip())
    _STORE_APP_CACHE[fragment] = (now, answer)
    return answer

# Spellings people use for an app whose real name differs. Each value is the
# name Windows itself uses, because matching is against Start-menu names: an
# alias that normalises to a different token ("vscode" for "Visual Studio
# Code") can never match anything and makes the app look uninstalled.
_APP_NAME_ALIASES = {
    "vs code": "visual studio code",
    "ms edge": "microsoft edge",
    "word document": "word",
}


def _normalized_name(value):
    """Letters and digits only, so "Prime Video" and "primevideo" agree."""
    return "".join(ch for ch in str(value or "").lower() if ch.isalnum())


def _has_installed_desktop_app(name):
    """True when this exact app is installed on the machine.

    Matching is deliberately exact. The launcher may guess (asking for "play"
    opens something plausible), but routing must not: a request for
    "open youtube and play lofi hip hop" used to be treated as a desktop task
    because the word "hop" appeared inside an unrelated shortcut name, which
    took the browser away from a web request. A wrong "installed" also sends
    an app-only request chasing a window that will never appear.
    """
    clean = str(name or "").lower().strip()
    if not clean or clean in COMMON_APP_STOPWORDS or len(clean) <= 1:
        return False
    clean = _APP_NAME_ALIASES.get(clean, clean)
    wanted = _normalized_name(clean)
    try:
        from assistant.system_tasks import (
            _find_installed_app, _get_windows_start_apps, get_os,
        )
        system = get_os()
        if system == "windows":
            if clean in _WINDOWS_STORE_APPS:
                return _store_app_installed(_WINDOWS_STORE_APPS[clean])
            if clean in _WIN32_KNOWN_APPS:
                return True
            for item in _get_windows_start_apps():
                if _normalized_name(item.get("Name")) == wanted:
                    return True
        path, display = _find_installed_app(clean, system)
        return bool(path) and _normalized_name(display) == wanted
    except Exception:
        return False


def _site_for(text):
    """The address behind a site the request names, or None if a native app is installed.

    CRITICAL DIRECTIVE: Native desktop applications are ALWAYS prioritized over browser.
    Only route to browser if:
    1. User explicitly requested website/browser ('in browser', 'website', '.com', etc.), OR
    2. No native desktop application is installed on the system.
    """
    lowered = str(text or "").lower()
    explicit_web = any(w in lowered for w in (
        "in browser", "on web", "website", "web page", "browser", "site",
        ".com", ".org", ".net", ".io", "http://", "https://"
    ))

    # Every site the request could mean, best first. A configured site and a
    # built-in one can both match ("google" inside "google drive"), so the
    # choice is made by where the name starts and then by specificity - the
    # longer name - instead of by whichever dictionary happens to be read
    # first. "open google drive" used to open google.com.
    candidates = []
    for name, url in (get_setting("websites", {}) or {}).items():
        match = re.search(r"\b" + re.escape(str(name).lower()) + r"\b", lowered)
        if match:
            candidates.append((match.start(), -len(str(name)),
                               str(name), str(url), str(name)))
    for name in _named_web_services(text):
        candidates.append((lowered.find(name), -len(name),
                           name, WEB_SERVICES[name], name))

    if candidates:
        candidates.sort(key=lambda item: (item[0], item[1], item[2]))
        _position, _specificity, name, url, owner = candidates[0]
        if not explicit_web and _has_installed_desktop_app(owner):
            return None
        return name, url

    match = re.search(r"\b((?:www\.)?[a-z0-9-]+\.(?:com|org|net|io|in|co))\b",
                      lowered)
    if match:
        host = match.group(1)
        return host, f"https://{host}" if not host.startswith("www.") else f"https://{host}"
    return None


def _named_web_services(text):
    """The known services this request names, in catalogue order.

    Whole-name matching, so a multi-word service stays one service. The
    per-word scan this replaces treated "prime video" as two words and could
    never see it as installed.
    """
    lowered = str(text or "").lower()
    named = [name for name in WEB_SERVICES
             if re.search(r"\b" + re.escape(name) + r"\b", lowered)]
    # Earliest mention first: "open youtube then netflix" is about YouTube,
    # and catalogue order would have answered with Netflix.
    return sorted(named, key=lowered.find)


def _named_site_names(text):
    """Site names the request uses - configured or known - best match first.

    A configured website (config.json `websites`) can have a desktop app too,
    and routing has to see it. Without this the desktop hint only knew the
    built-in catalogue, so an installed app behind a custom site name got no
    "stay in the app" instruction at all.
    """
    lowered = str(text or "").lower()
    named = []
    for name in (get_setting("websites", {}) or {}):
        key = str(name)
        pattern = r"\b" + re.escape(key.lower()) + r"\b"
        match = re.search(pattern, lowered)
        if match:
            named.append((match.start(), -len(key), key))
    for name in _named_web_services(text):
        named.append((lowered.find(name), -len(name), name))
    named.sort()
    return list(dict.fromkeys(entry[2] for entry in named))


def _note_hint(text):
    """A system message that routes "note that ..." to the notes file.

    The voice path has always written "note that ..." into the notes file,
    which is what "read my notes back" reads. Offered both tools, the brain
    reached for remember_fact instead, and the note then vanished from the
    readback. One request means one destination, whichever door it came in
    through.
    """
    lowered = str(text or "").lower()
    if not re.search(r"\b(?:note|jot|write) (?:this|that|down)\b", lowered):
        return None
    return {
        "role": "system",
        "content": (
            "NOTE, NOT MEMORY: the user is dictating a note. Call "
            "`add_note(text=...)` with their words as the note text, then "
            "confirm in one short sentence. Do not call remember_fact: "
            "notes live in the notes file, which `read_notes` reads back."
        ),
    }


def _share_hint(text):
    """A system message that routes "send me <file>" to the shared folders.

    The phone fetches files from `file_shares` - find_shared_file and
    list_shared_files know those folders. Asked for a file, the 3B model
    asked the user for a path instead, which defeats the point of the
    handoff: the user says a name, the machine finds it.
    """
    lowered = str(text or "").lower()
    if not re.search(r"\b(?:send me|send it to my phone|send to my phone)\b", lowered):
        return None
    if not re.search(r"\b(?:file|photo|picture|document|pdf|report|screenshot)\b", lowered):
        return None
    return {
        "role": "system",
        "content": (
            "SHARED FILES: do not ask the user for a path. Call "
            "`find_shared_file(query=...)` with the name they gave, or "
            "`list_shared_files()` when no name was given, and say what "
            "you found. The file lives in the folders the phone already "
            "reaches."
        ),
    }


def _sign_in_hint(text):
    """A system message for a sign-in request: open the site, then wait.

    "log in to my gmail" was answered by asking the user for their password
    in chat, with no page opened. The password is typed by the user in the
    browser window; the brain only opens the site and waits for that.
    """
    lowered = str(text or "").lower()
    if not re.search(
            r"\b(?:log|sign)\s*in\s+(?:to|into|on)\b"
            r"|\b(?:log|sign)\s+into\b|\blogin\s+(?:to|on)\b", lowered):
        return None
    return {
        "role": "system",
        "content": (
            "SIGN-IN: the user wants you to sign in to a site. First call "
            "`browse(url=...)` for that site. Then call "
            "`browser_wait_for_login()` and let the user type their own "
            "password in the window. Do not call mail, drive or other account "
            "tools until the sign-in is done. Never ask the user for a "
            "password in chat, and never type one."
        ),
    }


def _site_hint(text):
    """A system message pointing the request at the right tools.

    Native app first, and for an installed app, native only: the user's rule
    is that a requested service with a desktop app is driven in that app, not
    in the browser. With no app installed the same request keeps its browser
    route - that is the only route it has, so it is never left without one.
    """
    lowered = str(text or "").lower()
    explicit_web = any(w in lowered for w in (
        "in browser", "on web", "website", "web page", "browser", "site",
        ".com", ".org", ".net", ".io", "http://", "https://"
    ))

    if not explicit_web:
        for name in _named_site_names(text):
            if not _has_installed_desktop_app(name):
                continue
            return {
                "role": "system",
                "content": (
                    f"DESKTOP APP ONLY: the {name} desktop app is "
                    f"installed. Drive it with `open_app('{name}')`, then "
                    f"`get_clickable_elements()` to list what is on "
                    f"screen, `click_element()` to choose from that list, "
                    f"`choose_from_list(name)` when the screen is a chooser "
                    f"of similar rows (profiles, tiles, menu entries), and "
                    f"`read_screen()` or `find_and_click_text(text)` when the "
                    f"app exposes few or no readable controls. Do not open "
                    f"the website and do not use browse or browser tools for "
                    f"this request. If the app refuses to respond to any of "
                    f"those, say plainly what blocked you instead of switching "
                    f"to the browser. Never type a password - if the app asks "
                    f"you to sign in, stop and ask the user to do it."
                ),
            }

    found = _site_for(text)
    if not found:
        return None
    name, url = found
    return {
        "role": "system",
        "content": (
            f"No native app found for '{name}' or browser explicitly requested. "
            f"Fallback to browser: use `browse('{url}')`. "
            "Then use `browser_elements()` to inspect what is on the page, "
            "and `browser_click(target)` to select an item, profile, or play button. "
            "If the page asks for sign-in, call `browser_wait_for_login`."
        ),
    }


def _names_tool(tool_name, text):
    """True when the request says every word of this tool's own name.

    "tell me the battery level" names `tell_battery`. "save the document open
    in notepad" does not name `create_google_doc`: it never says create or
    google, and matching is whole-word so "doc" does not hide inside
    "document".
    """
    words = [word for word in tool_name.split("_") if len(word) > 2]
    if not words:
        return False
    return all(re.search(r"\b" + re.escape(word) + r"\b", text)
               for word in words)


def _named_tools(candidates, text):
    """The candidates the request named outright, in their original order."""
    return [name for name in candidates if _names_tool(name, text)]


def select_tools(instruction, tools=None):
    """The tools worth offering for this request, tightly capped for small LLM speed and IQ."""
    catalogue = tools if tools is not None else LLM_TOOLS
    text = str(instruction or "").lower()

    # Conversational queries need no tools — return empty so the model
    # answers directly instead of calling tell_date/tell_time for "what is" etc.
    _CONV_RE = re.compile(
        r"^\s*(?:hello(?:\s+there)?|hi(?:\s+there)?|hey(?:\s+there)?"
        r"|how(?:'s|\s+is)\s+(?:it\s+going|you\s+doing|are\s+you)"
        r"|what(?:'s|\s+is)\s+up|goodbye|bye|see\s+ya|who\s+are\s+you"
        r"|tell\s+me\s+(?:a\s+)?joke|thanks|thank\s+you|ok(?:ay)?"
        r"|what\s+is\s+\d+\s*(?:plus|minus|times|divided|\+|\-|\*|\/)\s*\d+"
        r"|what\s+is\s+\d+\s*(?:plus|minus|times|divided|\+|\-|\*|\/)\s*\d+"
        r"|what\s+is\s+(?:the\s+)?(?:capital|population|currency|color|meaning)\s+of"
        r"|what\s+is\s+(?:a\s+)?(?:joke|riddle|fun\s+fact)"
        r")\s*[.!?]*\s*$",
        re.IGNORECASE,
    )
    if _CONV_RE.search(text):
        return []

    # 1. Direct semantic tool detection: user intent mapped straight to exact tools
    semantic_wanted = []
    for pattern, names in SEMANTIC_TOOL_ALIASES:
        if pattern.search(text):
            semantic_wanted.extend(names)

    # 2. Group scoring
    scored = []
    for group, (patterns, names) in _COMPILED_GROUPS.items():
        hits = sum(1 for pattern in patterns if pattern.search(text))
        if hits:
            scored.append((hits, group, names))

    wanted = []
    # Direct semantic matches take highest precedence
    wanted.extend(semantic_wanted)

    for _, _, names in sorted(scored, key=lambda item: item[0], reverse=True):
        wanted.extend(names)

    if not wanted:
        wanted = list(DEFAULT_TOOL_NAMES)

    # Add legacy named tools if request explicitly states tool words
    wanted = _named_tools(wanted, text) + wanted

    # Determine domain intent: Native App Priority
    explicit_web = any(w in text.lower() for w in (
        "in browser", "on web", "website", "web page", "browser", "site",
        ".com", ".org", ".net", ".io", "http://", "https://"
    ))
    # Service names are matched whole, never word by word: "prime video" is
    # one app, and splitting it meant a multi-word service could not count as
    # installed at all. It also stops a per-word Start-menu scan on every turn.
    has_installed_app_named = (not explicit_web
                               and any(_has_installed_desktop_app(name)
                                       for name in _named_web_services(text)))
    is_web = bool(_site_for(text)) or (not has_installed_app_named and any(g[1] == "web" for g in scored if g[0] > 0))
    has_desktop_specifics = has_installed_app_named or any(w in text for w in (
        "notepad", "calculator", "calc", "paint", "cmd", "terminal", "powershell",
        "folder", "directory", "window", "windows", "desktop", "volume", "battery",
        "screenshot", "lock laptop", "shutdown", "restart", "app", "application"
    ))
    is_desktop = has_desktop_specifics or (not is_web and any(g[1] == "computer" for g in scored if g[0] > 0))

    if has_installed_app_named:
        is_desktop = True
        is_web = False
    elif explicit_web:
        is_web = True
        is_desktop = False

    desktop_primitives = (
        "list_windows", "get_clickable_elements", "read_screen", "focus_window",
        "close_window", "click_element", "choose_from_list", "click_at",
        "type_text", "press_key", "scroll", "wait"
    )
    web_core = ("browse", "browser_elements", "browser_click",
                "browser_type", "browser_press", "browser_wait_for",
                "browser_wait_for_login", "browser_read", "wait")

    # The domain's own tools go first. The budget below is small, and a tool
    # that was cut off cannot be used however willing the model is. Measured:
    # "open youtube and play lofi hip hop" was offered 16 desktop primitives
    # and not one browser tool, so it tried to drive YouTube by typing into
    # whatever window it could focus.
    # The desktop floor is the set a desktop request must always have to be
    # able to act at all. Named intent goes right after it, never after the
    # long tail, so a name the user said cannot be cut by the budget.
    # find_and_click_text is the fallback for windows that expose no usable
    # UIA controls: it clicks by OCR text instead, which is how a Store app
    # like Netflix has to be driven at all.
    desktop_floor = (("open_app",) + tuple(desktop_primitives)
                     + ("find_and_click_text", "close_window"))

    # A file request is a file request first: without this, "read
    # build/notes.md" was offered the generic desktop primitives ahead of
    # read_file, and the small model clicked whatever window was open instead
    # of opening the file.
    _FILE_INTENT_TOOLS = ("write_file", "read_file", "analyse_file",
                          "create_spreadsheet", "list_directory",
                          "find_shared_file", "list_shared_files",
                          "shared_folders", "read_clipboard")
    file_first = [name for name in semantic_wanted if name in _FILE_INTENT_TOOLS]
    # A concrete file makes this a file request, whatever domain the rest of the
    # sentence scored as. Offering window clicks here made the 3B model ignore
    # a successful read_file and click around a Settings window instead of
    # answering, so the offer is the file tools plus what could open one.
    file_only = None
    if _NAMED_FILE_RE.search(text):
        if _ANALYSIS_RE.search(text):
            # One right way beats five plausible ones for a 3B model: offered
            # read_file beside analyse_file, it read the file and guessed the
            # answer wrongly twice.
            file_only = ["analyse_file"]
        else:
            file_only = list(dict.fromkeys(
                file_first
                + ["read_file", "write_file", "list_directory",
                   "open_app", "list_windows", "wait"]))

    if file_only:
        wanted = list(file_only)
    elif is_desktop and not is_web:
        clean_wanted = [name for name in wanted if name not in BROWSER_ONLY_TOOLS]
        named_first = list(dict.fromkeys(
            file_first + [name for name in semantic_wanted
                          if name not in desktop_floor and name not in file_first]))[:4]
        if file_first:
            # A named file is the subject of the request, so its tools and the
            # rest of the named intent come before the generic window actions.
            # Keeping the floor first pushed find_shared_file off the budget.
            ordered = (list(named_first)
                       + [name for name in semantic_wanted
                          if name not in desktop_floor and name not in named_first]
                       + list(desktop_floor) + clean_wanted)
        else:
            ordered = (list(named_first) + list(desktop_floor) + clean_wanted)
        # An installed desktop app is the only route offered, even when the
        # request names a site that also exists on the web. Offering browse
        # here gave the model a browser it was told not to use, and it took
        # it: a Netflix chain ended up clicking unrelated desktop windows.
        wanted = list(dict.fromkeys(ordered))
    elif is_web and not is_desktop:
        clean_wanted = [name for name in wanted if name not in DESKTOP_ONLY_TOOLS]
        wanted = list(dict.fromkeys(list(semantic_wanted) + list(web_core)
                                    + clean_wanted))
    else:
        # Neither domain was clear (a question, or a request with no desktop
        # or web signal). Offer one working set from each side so the model is
        # never left without the atomic actions these requests turn out to need.
        mixed_floor = (
            "press_key", "type_text", "click_at", "click_element",
            "get_clickable_elements", "focus_window", "list_windows",
            "close_window", "wait", "open_app", "browse", "browser_elements",
            "browser_click",
        )
        wanted = list(dict.fromkeys(file_first + list(mixed_floor)
                                    + list(semantic_wanted)
                                    + wanted + list(desktop_primitives)))

    # "note that ..." is a note for the notes file, full stop. Steering was
    # not enough: offered remember_fact beside add_note, the 3B model picked
    # remember_fact anyway and the note never reached "read my notes back".
    # With one right tool on the list, there is nothing to pick between.
    if re.search(r"\b(?:note|jot|write) (?:this|that|down)\b", text):
        wanted = (list(["add_note"])
                  + [name for name in wanted
                     if name not in ("remember_fact", "add_note")])

    # "Add this to my notes" chains read_clipboard -> add_note. Left to the
    # budget ordering, 13 mixed-floor tools sat between read_clipboard and
    # add_note, and the 3B model invented note text instead of looking.
    # clear_notes is dropped: one right path, no detours.
    if re.search(r"\b(?:add|save|put) (?:this|that|it) (?:to|in) (?:my |the )?notes?\b", text):
        wanted = (["add_note", "read_clipboard"]
                  + [name for name in wanted
                     if name not in ("remember_fact", "add_note", "clear_notes")])

    # Memory questions get the read tool and never the record tool: offered
    # together, the 3B model "answered" 'what do you remember about me' by
    # recording the question. And a 'remember that ...' fact goes in with
    # recall_memories nowhere near the offer, for the same reason.
    if re.search(r"\bwhat (?:do|did|have) you (?:remember|know)\b"
                 r"|\bwhat(?:'s| is) in your memory\b", text):
        wanted = (["recall_memories"]
                  + [name for name in wanted if name != "recall_memories"
                     and name != "remember_fact"])
    elif _REMEMBER_RE.search(text):
        wanted = (["remember_fact"]
                  + [name for name in wanted
                     if name != "remember_fact" and name != "recall_memories"])

    chosen, seen = [], set()

    def offer(name):
        if name in seen:
            return
        schema = next((item for item in catalogue
                       if item["function"]["name"] == name), None)
        if schema is not None:
            chosen.append(schema)
            seen.add(name)

    # Offer up to MAX_TOOLS_PER_CALL
    for name in wanted:
        offer(name)
        if len(chosen) >= MAX_TOOLS_PER_CALL:
            break

    # Never fall back to the whole catalogue: 116 tools is ~10k tokens of
    # prefill on every turn of a 3B model. No tools means a plain answer,
    # which the loop already handles.
    return chosen

# The JSON schema describing our tools to the LLM
LLM_TOOLS = WEB_TOOLS + [
    {
        "type": "function",
        "function": {
            "name": "search_google_drive",
            "description": "Searches Google Drive for files, presentations, spreadsheets, or documents matching the query.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "The search term or filename to look for in Google Drive."},
                    "limit": {"type": "integer", "description": "Maximum number of files to return (default 5)."}
                },
                "required": ["query"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "read_google_drive_file",
            "description": "Retrieves the content or text excerpt of a specific file in Google Drive by its file ID.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_id": {"type": "string", "description": "The Google Drive file ID to read."}
                },
                "required": ["file_id"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "upload_google_drive_file",
            "description": "Uploads a new file or document to Google Drive.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "The filename including extension (e.g. 'Project_Notes.txt')."},
                    "content": {"type": "string", "description": "The text content of the file."}
                },
                "required": ["name", "content"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "sync_google_drive",
            "description": "Synchronizes Google Drive files with local semantic vector memory and purges deleted documents.",
            "parameters": {
                "type": "object",
                "properties": {
                    "full_reindex": {"type": "boolean", "description": "If true, forces re-chunking and re-indexing of all Drive files."}
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "semantic_search_google_drive",
            "description": "Performs deep semantic vector similarity search across indexed Google Drive document contents.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "The natural language query or concept to search for."},
                    "limit": {"type": "integer", "description": "Maximum number of semantic excerpts to return (default 5)."}
                },
                "required": ["query"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "export_to_google_drive",
            "description": "Uploads a document or note to Google Drive and indexes it immediately into vector memory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "The destination filename on Google Drive."},
                    "content": {"type": "string", "description": "The document contents to write."},
                    "mime_type": {"type": "string", "description": "MIME type (default 'text/plain')."}
                },
                "required": ["name", "content"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "summarize_gmail_inbox",
            "description": "Retrieves recent unread emails from Gmail and returns a clean executive summary.",
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "description": "Number of recent unread emails to inspect (default 5)."}
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "draft_gmail_message",
            "description": "Creates an email draft in Gmail without sending it immediately.",
            "parameters": {
                "type": "object",
                "properties": {
                    "to": {"type": "string", "description": "Recipient email address."},
                    "subject": {"type": "string", "description": "Email subject line."},
                    "body": {"type": "string", "description": "Body text of the draft email."}
                },
                "required": ["to", "subject", "body"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "create_google_calendar_event",
            "description": "Schedules a new meeting or event on Google Calendar.",
            "parameters": {
                "type": "object",
                "properties": {
                    "summary": {"type": "string", "description": "Title or summary of the meeting/event."},
                    "start_time_iso": {"type": "string", "description": "ISO 8601 start timestamp (e.g. '2026-09-04T18:00:00Z'). Defaults to 1 hour from now if omitted."},
                    "duration_minutes": {"type": "integer", "description": "Duration in minutes (default 60)."},
                    "description": {"type": "string", "description": "Optional notes or meeting agenda."}
                },
                "required": ["summary"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "create_google_doc",
            "description": "Creates a new Google Document with a title and optional initial content.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Title of the Google Document."},
                    "content": {"type": "string", "description": "Initial text content to insert into the document."}
                },
                "required": ["title"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "create_google_slides",
            "description": "Creates a Google Slides presentation from a title and an outline of slides.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Title of the presentation."},
                    "slides": {
                        "type": "array",
                        "description": "One entry per slide: a title string, or an object with a title and bullets.",
                        "items": {"type": "string"}
                    }
                },
                "required": ["title"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "close_app",
            "description": "Closes or terminates a running desktop application by name (e.g. 'notepad', 'chrome', 'netflix', 'spotify', 'calculator').",
            "parameters": {
                "type": "object",
                "properties": {
                    "app_name": {
                        "type": "string",
                        "description": "The name of the application to close."
                    }
                },
                "required": ["app_name"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "send_telegram_update",
            "description": "Sends a message directly to the user's Telegram app. Useful for sending updates, reports, or asking questions when the user is away from their computer.",
            "parameters": {
                "type": "object",
                "properties": {
                    "message_text": {
                        "type": "string",
                        "description": "The message to send to the user on Telegram."
                    }
                },
                "required": ["message_text"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "notify_user",
            "description": "Shows a desktop notification with a title and message text on this computer.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {
                        "type": "string",
                        "description": "The notification title."
                    },
                    "message": {
                        "type": "string",
                        "description": "The notification body text."
                    }
                },
                "required": ["title"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "send_telegram_screenshot",
            "description": "Takes a live screenshot of the desktop and sends it directly as a photo to the user's paired Telegram phone.",
            "parameters": {
                "type": "object",
                "properties": {
                    "caption": {
                        "type": "string",
                        "description": "Optional caption to send with the screenshot."
                    }
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "start_overwatch",
            "description": "Start the AI Overwatch mode, which visually monitors the screen in a background thread and automatically clicks UI elements matching given rules.",
            "parameters": {
                "type": "object",
                "properties": {
                    "rules": {
                        "type": "array",
                        "description": "List of rule objects. E.g. [{\"target_text\": \"submit\", \"auto_click\": true, \"require_focus\": false, \"pattern\": \"exact\"}]",
                        "items": {
                            "type": "object",
                            "properties": {
                                "target_text": {"type": "string"},
                                "auto_click": {"type": "boolean"},
                                "require_focus": {"type": "boolean"},
                                "pattern": {"type": "string", "enum": ["exact", "contains"]}
                            }
                        }
                    }
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "stop_overwatch",
            "description": "Deactivates Overwatch Mode. TEJAS will stop constantly scanning the screen in the background."
        }
    },
    {
        "type": "function",
        "function": {
            "name": "disable_speech_output",
            "description": "Mutes TEJAS's Text-to-Speech voice so he stops speaking out loud. He will only reply via text. Use this if the user wants quiet time."
        }
    },
    {
        "type": "function",
        "function": {
            "name": "enable_speech_output",
            "description": "Unmutes TEJAS's Text-to-Speech voice so he can speak out loud again."
        }
    },
    {
        "type": "function",
        "function": {
            "name": "disable_voice_input",
            "description": "Temporarily turns off TEJAS's microphone, stopping him from listening to the user's voice or wake words. Useful if the user wants quiet time or wants to type instead."
        }
    },
    {
        "type": "function",
        "function": {
            "name": "enable_voice_input",
            "description": "Turns the microphone and wake word detection back on so TEJAS can hear the user again."
        }
    },
    {
        "type": "function",
        "function": {
            "name": "spawn_parallel_agents",
            "description": "Dynamically spawns multiple sub-agents to execute tasks in parallel.",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_list": {
                        "type": "string",
                        "description": "A string representation of a Python list of dicts. Example: \"[ {'role': 'Coder', 'task': 'write a python script'}, {'role': 'Researcher', 'task': 'find python docs'} ]\""
                    }
                },
                "required": ["task_list"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "run_actor_critic_research",
            "description": "Triggers the Deep Web Researcher Swarm. It spawns an Actor agent to browse and research, and a Critic agent to review the draft, refining it iteratively.",
            "parameters": {
                "type": "object",
                "properties": {
                    "topic": {"type": "string", "description": "The complex topic to research deeply."}
                },
                "required": ["topic"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "run_swarm_dag",
            "description": "Runs a multi-stage goal as a dependency graph of sub-agent roles (Researcher, Planner, Coder, Verifier). Each node runs after its dependencies finish and sees their outputs.",
            "parameters": {
                "type": "object",
                "properties": {
                    "nodes": {"type": "string", "description": "JSON list of node dicts. Example: \"[ {'id': 'fetch', 'role': 'Researcher', 'task': 'gather facts', 'needs': []}, {'id': 'write', 'role': 'Coder', 'task': 'write it', 'needs': ['fetch']} ]\""}
                },
                "required": ["nodes"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "run_actor_critic",
            "description": "A generator role drafts an answer and a critic role judges it against the goal and safety rules, refining until approval or the cap.",
            "parameters": {
                "type": "object",
                "properties": {
                    "goal": {"type": "string", "description": "The goal to achieve."},
                    "actor_role": {"type": "string", "description": "Generator role (default Coder)."},
                    "critic_role": {"type": "string", "description": "Judge role (default Verifier)."},
                    "max_iterations": {"type": "integer", "description": "Critic rounds before giving up (default 3)."}
                },
                "required": ["goal"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "scroll",
            "description": "Scrolls the mouse wheel up (positive) or down (negative).",
            "parameters": {
                "type": "object",
                "properties": {
                    "clicks": {"type": "integer", "description": "Number of clicks to scroll (e.g. 500 or -500)"}
                },
                "required": ["clicks"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "drag_and_drop",
            "description": "Drags the mouse from a start coordinate to an end coordinate.",
            "parameters": {
                "type": "object",
                "properties": {
                    "start_x": {"type": "integer"},
                    "start_y": {"type": "integer"},
                    "end_x": {"type": "integer"},
                    "end_y": {"type": "integer"}
                },
                "required": ["start_x", "start_y", "end_x", "end_y"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "read_clipboard",
            "description": "Reads text from the system clipboard."
        }
    },
    {
        "type": "function",
        "function": {
            "name": "write_clipboard",
            "description": "Writes text to the system clipboard.",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "Text to write to clipboard"}
                },
                "required": ["text"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "run_terminal_command",
            "description": "Executes a background terminal/shell command and returns the output.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "The command to run (e.g. 'ping google.com', 'npm install')"}
                },
                "required": ["command"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "list_directory",
            "description": "Lists files and folders in a given directory path.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "The path to list (default is '.')"}
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Reads the contents of a local text file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Absolute path to the file"}
                },
                "required": ["path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "analyse_file",
            "description": (
                "Measured structure of a text or Markdown file: size, line "
                "count, headings, and the longest/shortest sections. Use "
                "this instead of guessing which section is biggest."),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path to the file"},
                    "top": {"type": "integer", "description": "How many sections to list (default 5)"}
                },
                "required": ["path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Writes text content to a local file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Absolute path to the file"},
                    "content": {"type": "string", "description": "Content to write"}
                },
                "required": ["path", "content"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "create_spreadsheet",
            "description": (
                "Creates a real spreadsheet file (CSV, which Excel opens) from "
                "rows of data. Use this instead of typing into Excel: it is "
                "exact, verified, and leaves a file you can name."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Where to save it, e.g. 'budget.csv', 'data/report.xlsx' or 'data/report.csv'"},
                    "headers": {"type": "array", "items": {"type": "string"},
                                "description": "Optional column headings, e.g. ['Name','Score']"},
                    "rows": {"type": "array", "items": {"type": "array", "items": {}},
                             "description": "The data: a list of rows, each a list of cell values"}
                },
                "required": ["path", "rows"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "ask_openclaw",
            "description": (
                "Hands a task to the installed OpenClaw agent worker and "
                "returns its reply. Use it only when the user names OpenClaw, "
                "or asks for a second agent or a long background job."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "task": {"type": "string",
                             "description": "The whole task, in plain language"},
                    "model": {"type": "string",
                              "description": "Optional model override, e.g. 'ollama/qwen2.5:3b'"},
                    "background": {
                        "type": "boolean",
                        "description": ("True for a long job: the run continues on "
                                        "its own and its result is written to "
                                        "the task journal instead of waiting here.")
                    }
                },
                "required": ["task"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_clickable_elements",
            "description": "Scans a window and returns every clickable element with its label, kind and exact (x, y) coordinates for click_at. Defaults to the window in focus; pass window_title to inspect a different one. This is the most reliable way to see what is on screen.",
            "parameters": {
                "type": "object",
                "properties": {
                    "window_title": {"type": "string", "description": "Optional full or partial window title to scan instead of the focused window."}
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "ingest_document",
            "description": "Reads a PDF or text file and saves it to the vector knowledge base.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "Absolute path to the document file"}
                },
                "required": ["file_path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "ask_document",
            "description": "Searches the vector knowledge base to answer a question based on ingested documents.",
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {"type": "string", "description": "The question to ask about the documents"}
                },
                "required": ["question"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "send_email",
            "description": "Sends an email to a recipient.",
            "parameters": {
                "type": "object",
                "properties": {
                    "to_address": {"type": "string", "description": "The recipient's email address"},
                    "subject": {"type": "string", "description": "The subject of the email"},
                    "body": {"type": "string", "description": "The main text body of the email"}
                },
                "required": ["to_address", "subject", "body"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "provide_morning_briefing",
            "description": "Synthesizes the user's weather, schedule, and unread emails into a concise briefing."
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_schedule",
            "description": "Retrieves upcoming events from the user's Google Calendar."
        }
    },
    {
        "type": "function",
        "function": {
            "name": "schedule_meeting",
            "description": "Schedules an event on Google Calendar.",
            "parameters": {
                "type": "object",
                "properties": {
                    "summary": {"type": "string", "description": "The title of the meeting"},
                    "time_str": {"type": "string", "description": "The start time in ISO 8601 format, e.g. 2024-05-15T10:00:00-07:00"}
                },
                "required": ["summary", "time_str"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "open_app",
            "description": "Opens a desktop application on the computer.",
            "parameters": {
                "type": "object",
                "properties": {
                    "app_name": {"type": "string", "description": "The name of the app (e.g., chrome, notepad, calculator, vscode)"}
                },
                "required": ["app_name"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "tell_time",
            "description": "Speaks the current local time.",
            "parameters": {"type": "object", "properties": {}}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "tell_battery",
            "description": "Checks and speaks the current battery percentage and power status.",
            "parameters": {"type": "object", "properties": {}}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "set_volume",
            "description": "Sets the system volume to a specific level (0 to 100).",
            "parameters": {
                "type": "object",
                "properties": {
                    "level": {"type": "integer", "description": "Volume level from 0 to 100"}
                },
                "required": ["level"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "search_google",
            "description": "Searches Google for a given query in the web browser.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "The search query"}
                },
                "required": ["query"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "search_youtube",
            "description": "Searches YouTube for a given query in the web browser.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "The search query"}
                },
                "required": ["query"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "type_text",
            "description": "Types text automatically using the keyboard. Pass window_title to ensure focus before typing.",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "The text to type"},
                    "window_title": {"type": "string", "description": "Optional window title to focus before typing (e.g. 'Notepad')"}
                },
                "required": ["text"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "press_key",
            "description": "Presses a keyboard key or shortcut. Accepts a single key ('enter', 'tab', 'esc') or a combination ('ctrl+s', 'ctrl+shift+n', 'alt+f4', 'win+r'). Use this for saving, copying, selecting all, closing, and opening the Run dialog.",
            "parameters": {
                "type": "object",
                "properties": {
                    "key": {"type": "string", "description": "The key or combination, e.g. 'enter' or 'ctrl+s'"}
                },
                "required": ["key"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "press_hotkey",
            "description": "Presses a keyboard shortcut such as 'ctrl+s', 'ctrl+c', 'alt+tab' or 'win+r'. Modifiers are held down for the final key.",
            "parameters": {
                "type": "object",
                "properties": {
                    "keys": {"type": "string", "description": "The shortcut, e.g. 'ctrl+shift+esc'"}
                },
                "required": ["keys"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "wait",
            "description": "Pauses for a moment so the interface can catch up. Use after opening an app or clicking something before reading the screen again.",
            "parameters": {
                "type": "object",
                "properties": {
                    "seconds": {"type": "number", "description": "How long to wait, between 0 and 30 (default 1)"}
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "list_windows",
            "description": "Lists the open application windows and marks which one is in focus. Use this first when a task involves a specific app so you can focus the right window.",
            "parameters": {"type": "object", "properties": {}}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "focus_window",
            "description": "Brings a window to the front by its title so that clicks and typing land in the right application.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Full or partial window title, e.g. 'Notepad' or 'Chrome'"}
                },
                "required": ["title"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "close_window",
            "description": "Closes a window by title, or the window currently in focus when no title is given. This closes a window, unlike close_app which terminates the whole process.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Full or partial window title. Omit to close the window in focus."}
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "click_element",
            "description": "Clicks a button, menu item, link, tab or checkbox by its visible label. PREFER THIS over click_at: you name the button and TEJAS finds it, so there are no coordinates to get wrong. Use the label exactly as get_clickable_elements printed it.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "The visible label of the element, e.g. 'Save', 'Rename', 'OK'"},
                    "window_title": {"type": "string", "description": "Optional: the window to look in. Defaults to the window in focus."}
                },
                "required": ["name"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "choose_from_list",
            "description": (
                "Clicks the closest single match for a label when the screen "
                "shows many similar rows - a profile tile, a menu entry, a "
                "poster. Unlike click_element it does not ask which one when "
                "labels are close; it picks the best match and names it. "
                "Use it for chooser screens."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "The label of the row to choose, e.g. 'Sohail'"},
                    "window_title": {"type": "string", "description": "Optional: the window to look in. Defaults to the window in focus."}
                },
                "required": ["name"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "find_and_click_text",
            "description": "Finds visible text on screen and clicks it. Uses UI Automation first, screenshot OCR second, so text inside browsers, canvas apps and images works too. Pass window_title to scope the search to one window.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target_text": {"type": "string", "description": "The text label to search for and click"},
                    "window_title": {"type": "string", "description": "Optional window to search inside (focused first; matches outside it are ignored)"}
                },
                "required": ["target_text"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "click_at",
            "description": "Clicks at specific screen coordinates (x, y). Use this only when the target has no label - click_element is more reliable for anything named.",
            "parameters": {
                "type": "object",
                "properties": {
                    "x": {"type": "integer", "description": "The X screen coordinate"},
                    "y": {"type": "integer", "description": "The Y screen coordinate"}
                },
                "required": ["x", "y"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "double_click_at",
            "description": "Double-clicks at screen coordinates. Use to open a file or folder from a list, or to select a word.",
            "parameters": {
                "type": "object",
                "properties": {
                    "x": {"type": "integer", "description": "The X screen coordinate"},
                    "y": {"type": "integer", "description": "The Y screen coordinate"}
                },
                "required": ["x", "y"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "right_click_at",
            "description": "Right-clicks at screen coordinates to open a context menu. Follow with get_clickable_elements to read the menu items.",
            "parameters": {
                "type": "object",
                "properties": {
                    "x": {"type": "integer", "description": "The X screen coordinate"},
                    "y": {"type": "integer", "description": "The Y screen coordinate"}
                },
                "required": ["x", "y"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "move_mouse",
            "description": "Moves the mouse pointer without clicking, to reveal a hover menu or tooltip.",
            "parameters": {
                "type": "object",
                "properties": {
                    "x": {"type": "integer", "description": "The X screen coordinate"},
                    "y": {"type": "integer", "description": "The Y screen coordinate"}
                },
                "required": ["x", "y"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "take_screenshot",
            "description": "Captures a screenshot and returns both the file path and a Vision AI analysis of what is on screen (windows, text, UI elements).",
            "parameters": {
                "type": "object",
                "properties": {
                    "analyze": {"type": "boolean", "description": "Also describe the shot with Vision AI (default true; pass false for a fast path-only capture)"}
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "open_website",
            "description": "Opens a website URL in the user's default browser.",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "The website URL or name to open"}
                },
                "required": ["url"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "remember_fact",
            "description": "Saves a fact, user preference, or piece of context to permanent memory so you can recall it in the future.",
            "parameters": {
                "type": "object",
                "properties": {
                    "fact": {"type": "string", "description": "The explicit fact to remember (e.g. 'The user's favorite color is blue')"}
                },
                "required": ["fact"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "recall_memories",
            "description": "Reads back what is in permanent memory. Use for 'what do you remember' or 'what do you know about my sister' - never to SAVE anything.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Optional topic to search for (e.g. 'birthday'). Empty lists the newest facts."}
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "search_web",
            "description": "Searches the internet for information, news, or answers and returns a summary of the top results. Use this when you need real-time or factual knowledge.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "The search query (e.g., 'who won the super bowl 2024')"}
                },
                "required": ["query"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "read_unread_emails",
            "description": "Reads the user's latest unread emails from Gmail.",
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "description": "Number of emails to read (default 5)"}
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "Gets the live weather and temperature for a given city.",
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {"type": "string", "description": "The city name"}
                },
                "required": ["city"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "update_setting",
            "description": "Dynamically change TEJAS settings (like voice speed/volume).",
            "parameters": {
                "type": "object",
                "properties": {
                    "key": {"type": "string", "description": "The setting key, e.g. 'voice_rate' (speed) or 'voice_volume'."},
                    "value": {"type": "number", "description": "The new value (e.g. 150 for rate, or 0.5 for volume)."}
                },
                "required": ["key", "value"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "read_screen",
            "description": "Reads all visible text or a specific line from the active window or screen (such as Notepad, Word, browser, code editor). Use this when the user asks to read, inspect, or get content or lines from an open application or screen.",
            "parameters": {
                "type": "object",
                "properties": {
                    "line_number": {
                        "type": "integer",
                        "description": "Optional 1-indexed line number to read (e.g. 2 for 2nd line, 10 for 10th line). If omitted, reads all text."
                    }
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "write_to_screen_line",
            "description": "Writes, adds, or appends text onto a specific line in an open document or editor window (such as Notepad, Word, or code editor).",
            "parameters": {
                "type": "object",
                "properties": {
                    "line_number": {
                        "type": "integer",
                        "description": "The 1-indexed line number to write or append text to."
                    },
                    "text": {
                        "type": "string",
                        "description": "The text to write or add onto the line."
                    }
                },
                "required": ["line_number", "text"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "analyze_screen",
            "description": "Uses a local Vision AI to look at a screenshot and answer a question about the screen. Use this when the user asks 'what am I looking at', 'describe the image', or asks about visual layout (not just text).",
            "parameters": {
                "type": "object",
                "properties": {
                    "prompt": {"type": "string", "description": "The question to ask the Vision AI about the screen (e.g. 'What is on the screen?', 'What game is the user playing?')"}
                },
                "required": ["prompt"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "propose_new_feature",
            "description": "Adds a missing feature or tool to the project's developer roadmap (plan.md). Call this when the user asks you to do something you cannot currently do.",
            "parameters": {
                "type": "object",
                "properties": {
                    "feature_name": {"type": "string", "description": "Short name for the feature"},
                    "description": {"type": "string", "description": "Brief description of what the user wanted you to do"}
                },
                "required": ["feature_name", "description"]
            }
        }
    },
    {"type": "function", "function": {"name": "tell_date", "description": "Speaks the current date.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "mute_volume", "description": "Mutes the system volume.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "lock_laptop", "description": "Locks the computer.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "shutdown_laptop", "description": "Shuts down the computer.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "restart_laptop", "description": "Restarts the computer.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "read_notes", "description": "Reads all saved notes.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "clear_notes", "description": "Clears all saved notes.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "add_note", "description": "Saves a new note.", "parameters": {"type": "object", "properties": {"text": {"type": "string", "description": "The note text"}}, "required": ["text"]}}},
    {
        "type": "function",
        "function": {
            "name": "media_control",
            "description": "Controls global media playback in the background (play/pause, next track, previous track, stop, mute). Works with Spotify, Netflix, YouTube, and desktop players without needing window focus.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["play_pause", "play", "pause", "next", "previous", "stop", "mute"],
                        "description": "The media playback action to perform."
                    }
                },
                "required": ["action"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "snap_window",
            "description": "Snaps or repositions an application window to an organized desktop layout (left half, right half, top half, bottom half, maximize, minimize, center).",
            "parameters": {
                "type": "object",
                "properties": {
                    "app_name": {
                        "type": "string",
                        "description": "Application name or window title to snap (or 'current' for focused window)."
                    },
                    "position": {
                        "type": "string",
                        "enum": ["left", "right", "top", "bottom", "maximize", "minimize", "restore", "center"],
                        "description": "Target screen position or state."
                    }
                },
                "required": ["app_name", "position"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "organize_workspace",
            "description": "Arranges two applications side-by-side into a 50/50 split workspace layout on the primary display. Launches either app automatically if not open yet.",
            "parameters": {
                "type": "object",
                "properties": {
                    "left_app": {
                        "type": "string",
                        "description": "The application name or window title to place on the left half of the display (e.g. 'code', 'calculator', 'notepad')."
                    },
                    "right_app": {
                        "type": "string",
                        "description": "The application name or window title to place on the right half of the display (e.g. 'cmd', 'terminal', 'chrome')."
                    }
                },
                "required": ["left_app", "right_app"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "git_auto_commit_and_push",
            "description": "Analyzes git diff, generates a clean commit message, commits changes, and optionally pushes to remote.",
            "parameters": {
                "type": "object",
                "properties": {
                    "push": {"type": "boolean", "description": "Whether to run git push after committing (default False)"}
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "scaffold_code",
            "description": "Generates code based on a prompt and writes it to a file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "prompt": {"type": "string", "description": "Description of the code or module to scaffold"},
                    "filename": {"type": "string", "description": "Target filename to save the generated code"}
                },
                "required": ["prompt", "filename"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "scrape_project_ideas",
            "description": "Analyzes project repository context and suggests high-impact open source references and ideas.",
            "parameters": {
                "type": "object",
                "properties": {
                    "project_path": {"type": "string", "description": "Path to project root directory (default '.')"}
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "deep_test_project",
            "description": "Boots project dev server, launches browser, takes vision screenshots, and generates a QA report.",
            "parameters": {
                "type": "object",
                "properties": {
                    "start_command": {"type": "string", "description": "Command to boot the project, e.g. 'npm run dev'"},
                    "url": {"type": "string", "description": "URL to inspect, e.g. 'http://localhost:3000'"}
                }
            }
        }
    }
]

