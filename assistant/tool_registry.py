"""The tool registry: what the model may call, and what it is offered.

Moved out of ai_brain as-is (roadmap R4.1): the tool implementations that
live nowhere else, `AVAILABLE_FUNCTIONS`, `select_tools` with its keyword
groups and semantic aliases, and the tool schema, which now lives in
`tool_schemas` (roadmap R4.4) and is re-exported here.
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

# These are heavy module chains (system_tasks -> tasks_windows -> uia, etc.).
# Loading them at import time costs ~2.5s. Lazy proxies defer to first use.
class _LazyModule:
    def __init__(self, module_name: str):
        self._module_name = module_name
        self._mod = None
    def __getattr__(self, name):
        if self._mod is None:
            import importlib
            self._mod = importlib.import_module(self._module_name)
        return getattr(self._mod, name)


system_tasks = _LazyModule("assistant.system_tasks")
notes = _LazyModule("assistant.notes")
openclaw_worker = _LazyModule("assistant.openclaw")
memory = _LazyModule("assistant.memory")
email_tasks = _LazyModule("assistant.email_tasks")
dev_tools = _LazyModule("assistant.dev_tools")
calendar_sync = _LazyModule("assistant.calendar_sync")
browser = _LazyModule("assistant.browser")
gitlab_agent = _LazyModule("assistant.gitlab_agent")
github_agent = _LazyModule("assistant.github_agent")
home_agent = _LazyModule("assistant.home")
web_api = _LazyModule("assistant.web_api")
shared_files = _LazyModule("assistant.files")
focus_mode = _LazyModule("assistant.focus_mode")
clipboard_history = _LazyModule("assistant.clipboard_history")
daily_brief = _LazyModule("assistant.daily_brief")
workspace = _LazyModule("assistant.workspace")
from assistant.config import get_setting, update_setting

# The tool schemas live in their own module now (roadmap R4.4); these
# re-exports keep ai_brain, agent_loop and every other caller unchanged.
from assistant.tool_schemas import LLM_TOOLS, WEB_TOOLS  # noqa: F401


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
_AVAILABLE_FUNCTIONS = None


def _build_available_functions():
    global _AVAILABLE_FUNCTIONS
    if _AVAILABLE_FUNCTIONS is not None:
        return _AVAILABLE_FUNCTIONS
    _AVAILABLE_FUNCTIONS = {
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
    "run_coding_workflow": __import__('assistant.coding_workflow', fromlist=['']).run_coding_workflow,
    "manage_coding_project": __import__('assistant.project_manager', fromlist=['']).manage_coding_project,
    "list_coding_agents": __import__('assistant.coding_workflow', fromlist=['']).list_coding_agents,
    "coding_workflow_stats": __import__('assistant.coding_workflow', fromlist=['']).coding_workflow_stats_text,
    "run_opencode_task": __import__('assistant.integrations', fromlist=['']).run_opencode_task,
    "list_opencode_models": __import__('assistant.integrations', fromlist=['']).list_opencode_models_tool,
    "run_openclaw_command": __import__('assistant.integrations', fromlist=['']).run_openclaw_command,
    "record_capability_gap": __import__('assistant.self_evolution', fromlist=['']).record_capability_gap_tool,
    "list_capability_gaps": __import__('assistant.self_evolution', fromlist=['']).list_capability_gaps_tool,
    "approve_and_implement_gap": __import__('assistant.self_evolution', fromlist=['']).approve_and_implement_gap_tool,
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

    # Productivity Round 2 tools: Focus mode, non-secret clipboard recall, daily digest.
    "start_focus_mode": focus_mode.start_focus_mode,
    "stop_focus_mode": focus_mode.stop_focus_mode,
    "recall_clipboard_history": clipboard_history.format_clipboard_recall,
    "daily_digest": daily_brief.build_digest,

    }
    return _AVAILABLE_FUNCTIONS


def __getattr__(name):
    """Lazy AVAILABLE_FUNCTIONS: heavy module imports deferred to first use."""
    if name == 'AVAILABLE_FUNCTIONS':
        return _build_available_functions()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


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
    "coding": (
        ("code", "implement", "write code", "add feature", "refactor",
         "fix bug", "fix tests", "write tests", "debug", "coding task",
         "programming", "develop", "build", "scaffold", "generate code",
         "code review", "test driven", "tdd", "coding agent", "coding workflow"),
        ("manage_coding_project", "run_coding_workflow", "list_coding_agents",
         "coding_workflow_stats", "run_opencode_task", "list_opencode_models",
         "run_openclaw_command", "record_capability_gap", "list_capability_gaps",
         "approve_and_implement_gap", "scaffold_code", "write_file", "read_file",
         "run_terminal_command", "git_auto_commit_and_push",
         "run_swarm_dag", "run_actor_critic", "deep_test_project"),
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
    (re.compile(r"\b(capability gaps?|missing capabilities|self[ -]evolution)\b"),
     ("list_capability_gaps", "record_capability_gap", "approve_and_implement_gap")),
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
    (re.compile(r"\b(focus mode|do not disturb|dnd)\b"), ("start_focus_mode", "stop_focus_mode")),
    (re.compile(r"\b(clipboard history|copied earlier|what did i copy)\b"), ("recall_clipboard_history",)),
    (re.compile(r"\b(daily digest|day digest|what did you do today)\b"), ("daily_digest",)),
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

