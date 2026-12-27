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


class _WorkspaceStr(str):
    """String return carrying a canonical ``ActionResult`` for guard/loop/chains."""

    action_result = None


def _wrap_workspace_result(tool_name: str, raw) -> str:
    from assistant.execution_result import ActionResult, ActionStatus, Verification, from_legacy

    if hasattr(raw, "ok") and hasattr(raw, "live") and hasattr(raw, "demo") and hasattr(raw, "status") and isinstance(raw, list):
        if raw.demo and not raw.live:
            ar = ActionResult(
                ActionStatus.DRY_RUN, tool=tool_name,
                summary=str(getattr(raw, "notice", "") or f"demo {tool_name}")[:300],
                detail="demo mode: example data only, not executed against Google",
                verification=Verification.NONE,
            )
        elif not raw.ok:
            ar = from_legacy(tool_name, {
                "ok": False,
                "live": raw.live,
                "demo": raw.demo,
                "status": raw.status,
                "notice": getattr(raw, "notice", ""),
                "error": getattr(raw, "error", ""),
            })
        else:
            ar = ActionResult(
                ActionStatus.SUCCEEDED, tool=tool_name,
                summary=f"{len(raw)} item(s) returned",
                verification=Verification.REPORTED,
            )
    else:
        ar = from_legacy(tool_name, raw)

    out = _WorkspaceStr(str(raw))
    out.action_result = ar
    return out


def search_google_drive(query: str, limit: int = 5) -> str:
    return _wrap_workspace_result("search_google_drive", workspace.search_drive(query, limit=int(limit)))


def read_google_drive_file(file_id: str) -> str:
    return _wrap_workspace_result("read_google_drive_file", workspace.read_drive_file(file_id))


def upload_google_drive_file(name: str, content: str) -> str:
    return _wrap_workspace_result("upload_google_drive_file", workspace.upload_drive_file(name, content))


def sync_google_drive(full_reindex: bool = False) -> str:
    return _wrap_workspace_result("sync_google_drive", workspace.sync_drive_index(full_reindex=bool(full_reindex)))


def semantic_search_google_drive(query: str, limit: int = 5) -> str:
    return _wrap_workspace_result("semantic_search_google_drive", workspace.semantic_search_drive(query=query, limit=int(limit)))


def export_to_google_drive(name: str, content: str, mime_type: str = "text/plain") -> str:
    return _wrap_workspace_result("export_to_google_drive", workspace.export_to_drive(name=name, content=content, mime_type=mime_type))


def summarize_gmail_inbox(limit: int = 5) -> str:
    return _wrap_workspace_result("summarize_gmail_inbox", workspace.summarize_emails(limit=int(limit)))


def draft_gmail_message(to: str, subject: str, body: str) -> str:
    return _wrap_workspace_result("draft_gmail_message", workspace.draft_email(to, subject, body))


def create_google_calendar_event(summary: str, start_time_iso: str = None, duration_minutes: int = 60, description: str = None) -> str:
    return _wrap_workspace_result("create_google_calendar_event", workspace.create_calendar_event(summary, start_time_iso, int(duration_minutes), description))


def create_google_doc(title: str, content: str = "") -> str:
    return _wrap_workspace_result("create_google_doc", workspace.create_google_doc(title, content))


def create_google_slides(title: str, slides=None) -> str:
    return _wrap_workspace_result("create_google_slides", workspace.create_google_slides(title, slides))


def open_website(url: str):
    success = webbrowser.open(url)
    return "Website opened in browser. To interact with it use: browse(url) then browser_elements() then browser_click(index)." if success else "Failed to open website."


def search_google(query: str):
    url = f"https://www.google.com/search?q={urllib.parse.quote_plus(query)}"
    try:
        opened = webbrowser.open(url)
    except Exception as error:
        return f"Failed to open Google search: {error}"
    if opened is False:
        return "Failed to open Google search in browser."
    return f"Google search opened. Now call browse('{url}') to read the results and browser_click(index) to open a result."


def search_youtube(query: str):
    url = f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(query)}"
    try:
        opened = webbrowser.open(url)
    except Exception as error:
        return f"Failed to open YouTube search: {error}"
    if opened is False:
        return "Failed to open YouTube search in browser."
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
    "focus_browser_tab": system_tasks.focus_browser_tab,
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
    "ask_my_files": lambda question="": __import__("assistant.folder_knowledge", fromlist=[""]).ask_my_files(question),
    "scroll": system_tasks.scroll,
    "drag_and_drop": system_tasks.drag_and_drop,
    "read_clipboard": system_tasks.read_clipboard,
    "write_clipboard": system_tasks.write_clipboard,
    "run_terminal_command": system_tasks.run_terminal_command,
    "list_directory": system_tasks.list_directory,
    "find_local_path": system_tasks.find_local_path,
    "read_file": system_tasks.read_file,
    "analyse_file": system_tasks.analyse_file,
    "write_file": system_tasks.write_file,
    "compress_to_zip": system_tasks.compress_to_zip,
    "copy_file_to_clipboard": system_tasks.copy_file_to_clipboard,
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
    "notify_user": system_tasks.notify_user,
    "watch_app_until_done": __import__('assistant.app_watcher', fromlist=['']).watch_app_until_done,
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


# The tables the picker works from - trigger groups, semantic aliases, tool
# lists, brand-name services, app-name spellings - are pure data and live in
# assistant.tool_groups. They are re-exported here so callers and tests keep
# importing what they always did.
from assistant.tool_groups import (  # noqa: F401
    BROWSER_ONLY_TOOLS,
    COMMON_APP_STOPWORDS,
    CORE_TOOL_NAMES,
    DEFAULT_TOOL_NAMES,
    DESKTOP_ONLY_TOOLS,
    MAX_TOOLS_PER_CALL,
    SEMANTIC_TOOL_ALIASES,
    TOOL_GROUPS,
    WEB_SERVICES,
    _ANALYSIS_RE,
    _APP_NAME_ALIASES,
    _COMPILED_GROUPS,
    _NAMED_FILE_RE,
    _REMEMBER_RE,
    _trigger_regex,
)

# Windows apps that ship with the OS or are installed as ordinary programs.
# These are looked up by name and are safe to treat as present.
_WIN32_KNOWN_APPS = frozenset({
    "notepad", "calculator", "calc", "chrome", "brave", "brave browser", "vscode", "code", "paint",
    "cmd", "terminal", "powershell", "word", "excel", "powerpoint", "edge",
    "microsoft edge", "google chrome", "file explorer", "explorer",
})

_NAMED_DESKTOP_BROWSER_RE = re.compile(
    r"\b(?:brave(?:\s+browser)?|google\s+chrome|chrome|microsoft\s+edge|edge|firefox|opera)\b",
    re.IGNORECASE,
)
_OPEN_TAB_OR_PASTE_RE = re.compile(
    r"\b(?:tab\s+with|tab\s+open|open\s+tab|existing\s+tab|paste\s+(?:the\s+)?(?:zip|file)|compressed\s+zip)\b",
    re.IGNORECASE,
)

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
# Pure web services that should never trigger a synchronous PowerShell Start-menu
# scan during tool selection. Native apps with desktop/Store builds (Netflix,
# Spotify, WhatsApp, Discord, YouTube PWA, Prime Video) remain checked.
_WEB_ONLY_NO_DESKTOP = frozenset({
    "google", "gmail", "google drive", "wikipedia", "reddit",
    "amazon", "flipkart", "linkedin", "twitter", "instagram",
    "github", "gitlab", "perplexity", "chatgpt",
})

_STORE_APP_CACHE = {}
_STORE_APP_CACHE_TTL = 600
_STORE_APP_LOCK = __import__("threading").Lock()


def _store_app_installed(fragment):
    """True when a Microsoft Store package matching `fragment` is installed.

    Any failure answers False, which routes to the browser - a wrong guess
    there is recoverable, a wrong "installed" is not. Single-flight locked so
    concurrent requests never spawn duplicate PowerShell lookups.
    """
    import subprocess

    now = time.time()
    cached = _STORE_APP_CACHE.get(fragment)
    if cached and now - cached[0] < _STORE_APP_CACHE_TTL:
        return cached[1]

    with _STORE_APP_LOCK:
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

def _normalized_name(value):
    """Letters and digits only, so "Prime Video" and "primevideo" agree."""
    return "".join(ch for ch in str(value or "").lower() if ch.isalnum())


_PREFER_FAST_APP_LOOKUP = __import__("contextvars").ContextVar("_prefer_fast_app_lookup", default=False)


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
    if clean in _WEB_ONLY_NO_DESKTOP:
        return False
    wanted = _normalized_name(clean)
    try:
        from assistant import tasks_apps
        from assistant.system_tasks import (
            _find_installed_app, _get_windows_start_apps, get_os,
        )
        system = get_os()
        if system == "windows":
            if clean in _WINDOWS_STORE_APPS:
                return _store_app_installed(_WINDOWS_STORE_APPS[clean])
            if clean in _WIN32_KNOWN_APPS:
                return True
            if _PREFER_FAST_APP_LOOKUP.get() and tasks_apps._STARTAPPS_CACHE is None:
                return wanted in tasks_apps._get_windows_start_shortcuts()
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
        if not explicit_web:
            _tok = _PREFER_FAST_APP_LOOKUP.set(True)
            try:
                if _has_installed_desktop_app(owner):
                    return None
            finally:
                _PREFER_FAST_APP_LOOKUP.reset(_tok)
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
    in the browser. When the user specifically names an open desktop browser
    (Brave/Chrome/Edge) or an existing tab/file paste, steer into that open
    window rather than spawning a fresh unauthenticated Playwright browser.
    """
    lowered = str(text or "").lower()
    explicit_web = any(w in lowered for w in (
        "in browser", "on web", "website", "web page", "browser", "site",
        ".com", ".org", ".net", ".io", "http://", "https://"
    ))
    has_url = bool(re.search(r"https?://|\bwww\.|\b[a-z0-9-]+\.(?:com|org|net|io|in|co)\b", lowered))
    if _OPEN_TAB_OR_PASTE_RE.search(lowered) or (_NAMED_DESKTOP_BROWSER_RE.search(lowered) and not (explicit_web and has_url)):
        return {
            "role": "system",
            "content": (
                "OPEN DESKTOP BROWSER WINDOW: The user wants you to work inside "
                "their already-open browser window (such as Brave, Chrome, or Edge), "
                "not a fresh Playwright session. NEVER call `browse()`. First call "
                "`focus_browser_tab(tab_name='ChatGPT', browser='Brave')` or "
                "`list_windows()` and `focus_window('Brave')`. To paste/upload a "
                "file or .zip, call `copy_file_to_clipboard(file_path)` first, focus "
                "the prompt input (`find_and_click_text`), call `press_key('ctrl+v')`, "
                "`wait(1)`, `type_text(...)`, and `press_key('enter')`."
            ),
        }

    if not explicit_web:
        for name in _named_site_names(text):
            if not _has_installed_desktop_app(name):
                continue
            return {
                "role": "system",
                "content": (
                    f"DESKTOP APP ONLY: the {name} desktop app is "
                    f"installed. Drive it with `open_app('{name}')`, then "
                    f"`get_clickable_elements(window_title='{name}')` to list that window, "
                    f"`click_element(name, window_title='{name}')` to choose from that list, "
                    f"`choose_from_list(name, window_title='{name}')` when the screen is a chooser "
                    f"of similar rows (profiles, tiles, menu entries), and "
                    f"`find_and_click_text(text, window_title='{name}')` when the "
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

    # Pure conversation, negated actions, session recall, and conceptual/how-to
    # explanations receive no operational tools. Preserves full tool selection
    # (including mixed_floor) for every operational or mixed-intent request.
    from assistant.model_router import classify_conversation_mode
    if str(instruction or "").strip() and classify_conversation_mode(instruction) in (
        "pure_chat", "meta_explanation", "negated_action", "session_recall"
    ):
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

    # Determine domain intent: Native App Priority (or Open Desktop Browser Window)
    explicit_web = any(w in text.lower() for w in (
        "in browser", "on web", "website", "web page", "browser", "site",
        ".com", ".org", ".net", ".io", "http://", "https://"
    ))
    has_url = bool(re.search(r"https?://|\bwww\.|\b[a-z0-9-]+\.(?:com|org|net|io|in|co)\b", text))
    uses_existing_browser_window = bool(
        _OPEN_TAB_OR_PASTE_RE.search(text)
        or (_NAMED_DESKTOP_BROWSER_RE.search(text) and not (explicit_web and has_url))
    )
    # Service names are matched whole, never word by word: "prime video" is
    # one app, and splitting it meant a multi-word service could not count as
    # installed at all. It also stops a per-word Start-menu scan on every turn.
    _tok = _PREFER_FAST_APP_LOOKUP.set(True)
    try:
        has_installed_app_named = (not explicit_web
                                   and any(_has_installed_desktop_app(name)
                                           for name in _named_web_services(text)))
    finally:
        _PREFER_FAST_APP_LOOKUP.reset(_tok)
    is_web = (not uses_existing_browser_window) and (
        bool(_site_for(text)) or (not has_installed_app_named and any(g[1] == "web" for g in scored if g[0] > 0))
    )
    has_desktop_specifics = uses_existing_browser_window or has_installed_app_named or any(w in text for w in (
        "notepad", "calculator", "calc", "paint", "cmd", "terminal", "powershell", "brave",
        "folder", "directory", "zip", "compress", "paste", "window", "windows", "desktop",
        "volume", "battery", "screenshot", "lock laptop", "shutdown", "restart", "app", "application"
    ))
    is_desktop = has_desktop_specifics or (not is_web and any(g[1] == "computer" for g in scored if g[0] > 0))

    if has_installed_app_named or uses_existing_browser_window:
        is_desktop = True
        is_web = False
    elif explicit_web:
        is_web = True
        is_desktop = False

    desktop_primitives = (
        "open_app", "press_key", "type_text", "click_at",
        "get_clickable_elements", "focus_window", "list_windows",
        "close_window",
        "focus_browser_tab", "find_and_click_text", "click_element",
        "read_screen", "wait", "choose_from_list", "scroll",
    )
    web_core = ("browse", "browser_elements", "browser_click",
                "browser_type", "browser_press", "browser_wait_for",
                "browser_wait_for_login", "browser_read", "wait")

    # The domain's own tools go first. The budget below is small, and a tool
    # that was cut off cannot be used however willing the model is. Measured:
    # "open youtube and play lofi hip hop" was offered 16 desktop primitives
    # and not one browser tool, so it tried to drive YouTube by typing into
    # whatever window it could focus.
    # The desktop core is the set a desktop request must always have to be
    # able to act at all: the ten core primitives plus close_window, which
    # the atomic-actions route needs beside them. Order is usefulness order;
    # wait and scroll sit last because they are the two a specific intent
    # (a screenshot, a browser tab) can safely spend. Specific intent tools
    # are gated in the desktop branch below and placed ahead of this core,
    # never after the long tail, so a name the user said cannot be cut by
    # the budget. find_and_click_text is placed early for a browser tab
    # because Chromium windows expose few UIA page controls, so OCR click
    # is the reliable way in there.
    desktop_core = ("focus_window", "list_windows", "press_key", "type_text",
                    "click_at", "get_clickable_elements", "click_element",
                    "read_screen", "close_window", "wait", "scroll")

    # A file request is a file request first: without this, "read
    # build/notes.md" was offered the generic desktop primitives ahead of
    # read_file, and the small model clicked whatever window was open instead
    # of opening the file.
    _FILE_INTENT_TOOLS = ("find_local_path", "compress_to_zip",
                          "copy_file_to_clipboard", "write_file", "read_file",
                          "analyse_file", "create_spreadsheet", "list_directory",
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
        # Specific intent tools, gated so a passing mention does not spend a
        # slot a core primitive needs: focus_browser_tab only for a tab or a
        # named browser, choose_from_list only for a profile choice,
        # screenshot tools only when a screenshot was actually said, and
        # open_app only when the request opens something (or an installed
        # desktop app is the route). close_app is never a specific: it rode
        # along on every app-name alias and cut primitives off the budget.
        _tab_named = bool(re.search(r"\btab\b", text))
        _browser_named = bool(_NAMED_DESKTOP_BROWSER_RE.search(text))
        _screenshot_named = bool(re.search(r"\bscreenshots?\b", text))
        _open_named = bool(re.search(r"\b(?:open|launch|start)\b", text))
        specifics = []
        for _name in semantic_wanted:
            if _name in desktop_core or _name in file_first or _name == "close_app":
                continue
            if _name == "focus_browser_tab" and not (_tab_named or _browser_named):
                continue
            if _name == "choose_from_list" and not re.search(r"\bprofile\b", text):
                continue
            if _name in ("take_screenshot", "analyze_screen") and not _screenshot_named:
                continue
            if _name == "open_app" and not (_open_named or has_installed_app_named):
                continue
            specifics.append(_name)
        if has_installed_app_named and "open_app" not in specifics:
            specifics.insert(0, "open_app")
        # "Navigate to the Brave browser chatGPT tab" never says click, so
        # find_and_click_text is not in its semantic intent at all; the tab
        # is the intent, and OCR click is how a Chromium tab is worked.
        if _tab_named and "find_and_click_text" not in specifics:
            specifics.append("find_and_click_text")
        # A named file is the subject of the request, so its tools and the
        # rest of the named intent come before the generic window actions.
        # Keeping the core first pushed find_shared_file off the budget.
        ordered = (list(file_first) + specifics + list(desktop_core)
                   + [name for name in semantic_wanted
                      if name not in desktop_core and name not in specifics
                      and name not in file_first]
                   + clean_wanted)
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
            "press_key", "type_text", "click_at",
            "get_clickable_elements", "focus_window", "list_windows",
            "close_window",
            "click_element", "open_app", "wait", "browse", "browser_elements",
            "browser_click",
        )
        # Named intent before the generic floor: with twelve tools the
        # cut-off otherwise drops the one tool the request named. The top
        # scoring group's first two tools lead the floor for the same
        # reason: "implement a feature in this project" names the coding
        # workflow, and the floor alone used to spend every slot before
        # the group tools were reached.
        _top_group = (sorted(scored, key=lambda item: item[0], reverse=True)[0][2]
                      if scored else [])
        wanted = list(dict.fromkeys(file_first + list(semantic_wanted)
                                    + list(_top_group[:2])
                                    + list(mixed_floor)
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

    # Pure screen-inspection queries ("wht is on my screen right now ?",
    # "describe my screen") should never be handed open_app, close_window,
    # focus_window or clicking tools alongside read-only inspection tools.
    if (
        re.search(
            r"\b(?:(?:what(?:'s|\s+is)|wht\s+is|whats)\s+(?:going\s+on\s+)?on\s+(?:my\s+|the\s+)?screen"
            r"|(?:analy[sz]e|describe|read|see|check|look\s+at)\s+(?:my\s+|the\s+)?screen)\b",
            text,
        )
        and not re.search(
            r"\b(?:open|launch|start|close|click|tap|press|type|write|scroll|"
            r"drag|move|focus|switch|snap|minimi[sz]e|maximi[sz]e|organi[sz]e|"
            r"tile|send|save|edit|delete|copy|paste|select)\b",
            text,
        )
    ):
        wanted = ["analyze_screen", "read_screen", "list_windows", "take_screenshot"]

    if re.search(
        r"\b(?:(?:notify|alert|ping|tell)\s+(?:me\s+)?when\b[^\n]{0,60}?\b(?:done|finish(?:es|ed)?|ready|complete(?:s|d)?)\b"
        r"|watch\s+(?:the\s+|this\s+|my\s+)?(?:app|window|chatgpt|codex|claude|terminal|powershell|vscode|build)\b"
        r"|wait(?:ing)?\s+(?:for|until)\b[^\n]{0,60}?\b(?:response|reply|answer|output|finish|done|ready|chatgpt|codex|claude|gemini|brave)\b)",
        text,
    ):
        wanted = ["watch_app_until_done", "list_windows"]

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

