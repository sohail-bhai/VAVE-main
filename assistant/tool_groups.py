"""What the tool picker decides with: trigger words, aliases and lists, as data.

``tool_registry`` picks the tools a request plausibly needs; the tables it
picks from - trigger groups, semantic aliases, the default and core lists,
services people name by brand, app-name spellings - live here, so changing
one of them is a change to one table and nothing else. Everything is
re-exported from ``assistant.tool_registry``, so callers import where they
always did.
"""

import re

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
         "web_api_get", "web_api_call", "search_web", "open_website"),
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
        ("summarize_gmail_inbox", "read_unread_emails", "get_schedule",
         "search_google_drive", "semantic_search_google_drive", "read_google_drive_file",
         "draft_gmail_message", "create_google_doc", "create_google_slides",
         "sync_google_drive", "upload_google_drive_file", "export_to_google_drive",
         "send_email", "schedule_meeting", "create_google_calendar_event"),
    ),
    "computer": (
        ("open ", "launch", "start ", "app", "notepad", "calculator", "calc",
         "terminal", "cmd", "command prompt", "powershell", "paint", "code", "vscode",
         "brave", "file explorer", "explorer",
         "volume", "sound", "mute", "unmute", "screenshot", "screenshots", "screen", "click", "type",
         "write", "press", "key", "battery", "charge", "time", "clock", "date", "today",
         "lock", "shutdown", "restart", "file", "folder", "directory", "zip", "compress",
         "clipboard", "paste", "window", "windows",
         "scroll", "scroll down", "scroll up", "double click", "right click", "drag", "drop", "find text",
         "spreadsheet", "excel", "csv", "worksheet"),
        ("open_app", "close_app", "tell_battery", "tell_time", "tell_date",
         "set_volume", "mute_volume", "take_screenshot",
         "type_text", "press_key", "press_hotkey",
         "focus_window", "focus_browser_tab", "list_windows", "close_window",
         "read_screen", "analyze_screen", "get_clickable_elements", "click_element",
         "scroll", "double_click_at", "right_click_at", "move_mouse", "drag_and_drop", "find_and_click_text",
         "write_to_screen_line", "wait", "find_local_path", "compress_to_zip", "copy_file_to_clipboard",
         "list_directory", "read_file", "write_file",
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
         "upload", "send me", "where did i put", "shared", "phone", "zip", "compress", "archive", "paste"),
        (         "find_local_path", "compress_to_zip", "copy_file_to_clipboard",
         "shared_folders", "list_shared_files", "find_shared_file", "read_file",
         "write_file", "list_directory", "ask_my_files"),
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
         "propose_new_feature", "scrape_project_ideas",
         "run_swarm_dag", "run_actor_critic", "deep_test_project"),
    ),
    "overwatch": (
        ("overwatch", "auto-click", "auto click"),
        ("start_overwatch", "stop_overwatch"),
    ),
    "settings": (
        ("update setting", "change setting", "set setting", "voice output", "voice input",
         "disable speech", "enable speech", "mute microphone", "unmute microphone",
         "mute mic", "unmute mic", "turn off speech", "turn on speech", "morning briefing"),
        ("update_setting", "disable_speech_output", "enable_speech_output",
         "disable_voice_input", "enable_voice_input", "provide_morning_briefing"),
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
    (re.compile(r"\b(?:propose|suggest|design)\s+(?:a\s+)?(?:new\s+)?feature\b|\bfeature\s+proposal\b"),
     ("propose_new_feature", "record_capability_gap", "list_capability_gaps")),
    (re.compile(r"\b(?:scrape|find|fetch)\s+(?:new\s+)?project\s+ideas\b"),
     ("scrape_project_ideas",)),
    # Terminal command execution must appear ahead of generic desktop_core primitives.
    (re.compile(r"\b(?:run|execute)\s+(?:a\s+|the\s+)?(?:terminal|shell|cmd|powershell|command\s+prompt|bash)\s+command\b"
                r"|\brun\s+(?:in|on)\s+(?:a\s+|the\s+)?terminal\b"
                r"|\bterminal\s+command\b"
                r"|\bopen\s+(?:a\s+)?terminal\s+and\s+run\b"
                r"|\bexecute\s+command\b"),
     ("run_terminal_command",)),
    # Overwatch start/stop.
    (re.compile(r"\b(?:start|enable|turn\s+on|launch)\s+overwatch\b"),
     ("start_overwatch", "stop_overwatch")),
    (re.compile(r"\b(?:stop|disable|turn\s+off|end)\s+overwatch\b"),
     ("stop_overwatch", "start_overwatch")),
    # Runtime voice/speech toggles placed BEFORE generic mute/volume aliases.
    (re.compile(r"\b(?:turn|switch)\s+off\s+(?:speech|voice\s+output|tts|talking|speaking)\b"
                r"|\bdisable\s+(?:speech|voice\s+output|tts)\b"
                r"|\bmute\s+(?:speech|voice\s+output|tts|yourself)\b"),
     ("disable_speech_output",)),
    (re.compile(r"\b(?:turn|switch)\s+on\s+(?:speech|voice\s+output|tts|talking|speaking)\b"
                r"|\benable\s+(?:speech|voice\s+output|tts)\b"
                r"|\bunmute\s+(?:speech|voice\s+output|tts|yourself)\b"),
     ("enable_speech_output",)),
    (re.compile(r"\b(?:mute|disable|turn\s+off|switch\s+off)\s+(?:the\s+|my\s+)?(?:mic|microphone|voice\s+input|listening)\b"),
     ("disable_voice_input",)),
    (re.compile(r"\b(?:unmute|enable|turn\s+on|switch\s+on)\s+(?:the\s+|my\s+)?(?:mic|microphone|voice\s+input|listening)\b"),
     ("enable_voice_input",)),
    (re.compile(r"\b(?:update|change|set)\s+(?:a\s+|the\s+)?setting\b"),
     ("update_setting",)),
    (re.compile(r"\b(?:move|hover|position)\s+(?:the\s+)?(?:mouse|cursor|pointer)\b"),
     ("move_mouse",)),
    (re.compile(r"\b(?:write|display|overlay|show)\b[^\n]{0,60}\b(?:to|on)\s+(?:the\s+)?screen\s+line\b"
                r"|\bscreen\s+line\s+\d+\b"),
     ("write_to_screen_line",)),
    (re.compile(r"\bopen\s+(?:the\s+|a\s+)?(?:website|webpage|site|url)\b"),
     ("open_website", "browse")),
    (re.compile(r"\bsync\s+(?:my\s+)?(?:google\s+)?drive\b|\breindex\s+(?:my\s+)?(?:google\s+)?drive\b"),
     ("sync_google_drive",)),
    (re.compile(r"\bexport\b[^\n]{0,40}\b(?:to\s+)?(?:google\s+)?drive\b"),
     ("export_to_google_drive",)),
    (re.compile(r"\bsemantic\s+search\b[^\n]{0,40}\bdrive\b"
                r"|\bsearch\s+(?:my\s+)?(?:google\s+)?drive\s+semantically\b"),
     ("semantic_search_google_drive", "search_google_drive")),
    (re.compile(r"\b(?:list|show|find|browse|search|what(?:'s| are)?|get)\b[^\n]{0,35}\b(?:google\s+)?drive\b"
                r"|\b(?:google\s+)?drive\s+files?\b"),
     ("search_google_drive", "semantic_search_google_drive", "read_google_drive_file")),
    (re.compile(r"\bdraft\b[^\n]{0,25}\b(?:emails?|mails?|messages?|gmail)\b"),
     ("draft_gmail_message",)),
    (re.compile(r"\b(?:send|reply|forward)\b[^\n]{0,30}\b(?:emails?|mails?|gmail)\b"),
     ("send_email",)),
    (re.compile(r"\b(?:summarize|summary|unread|check|read|what|list|show)\b[^\n]{0,30}\b(?:emails?|mails?|gmail|inbox)\b"
                r"|\binbox\b"),
     ("summarize_gmail_inbox", "read_unread_emails")),
    (re.compile(r"\b(?:schedule|book|create|add|set\s+up)\b[^\n]{0,30}\b(?:meeting|calendar|event|call)\b"),
     ("schedule_meeting", "create_google_calendar_event", "get_schedule")),
    (re.compile(r"\b(?:upcoming\s+events?|what(?:'s| is)\s+on\s+my\s+calendar|check\s+(?:my\s+)?(?:calendar|schedule)"
                r"|show\s+(?:my\s+)?(?:calendar|schedule|meetings?|events?)|do\s+i\s+have\s+(?:any\s+)?(?:meetings?|events?)"
                r"|meetings?\s+(?:today|tomorrow|this\s+week))\b"),
     ("get_schedule",)),
    (re.compile(r"\b(?:morning\s+brief(?:ing)?|daily\s+brief(?:ing)?)\b"),
     ("provide_morning_briefing", "daily_digest")),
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
    (re.compile(r"\b(notepad|calculator|calc|paint|cmd|terminal|explorer|brave|launch|open app)\b"), ("open_app", "close_app", "focus_window")),
    (re.compile(r"\b(click|press button|tap|select)\b"), ("click_element", "find_and_click_text", "choose_from_list", "click_at", "get_clickable_elements")),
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
    # Compressing a folder/file into a zip archive or pasting a local file into an open app.
    (re.compile(r"\b(?:compress|zip|archive)\b"),
     ("compress_to_zip", "find_local_path", "list_directory", "copy_file_to_clipboard")),
    (re.compile(
        r"\b(?:paste|attach|upload)\b[^\n]{0,60}?\b(?:zip|file|archive|folder)\b"
        r"|\bcopy\b[^\n]{0,40}?\bfile\b[^\n]{0,30}?\bclipboard\b"
    ),
     ("copy_file_to_clipboard", "compress_to_zip", "find_local_path", "focus_window", "press_key", "type_text", "find_and_click_text")),
    # Finding a file by name is a file-tool job, not a click-through-the-Start-
    # menu job. Without this the model opened File Explorer and clicked menus.
    # It comes before the spreadsheet alias on purpose: "find the file named
    # budget.xlsx" names a file to open, not a sheet to create.
    (re.compile(r"\b(?:find|locate|search for|where did i put|look for)\b[^.\n]*?"
                r"\b(?:file|document|folder|directory|pdf|photo|picture|zip)\b"
                r"|\b(?:file|document|folder|directory)\s+(?:named|called)\b"),
     ("find_local_path", "find_shared_file", "list_shared_files", "shared_folders",
      "list_directory")),
    # "send me the report file from my desktop" is a file handoff to the phone.
    # Only the generic file group matched it, so the share tools never reached
    # the front: "desktop" sent the request down the desktop branch, whose floor
    # of window clicks filled the 16-tool budget, and the model never saw
    # find_shared_file.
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
                r"\b(?:files|folders|folder|directory|directories)\b(?!.{0,15}\bdrive\b)"),
     ("list_directory",)),
    (re.compile(r"\b(search|google for|look up online|find online)\b"), ("search_web", "browse")),
    (re.compile(r"\b(window|windows|switch window|minimize|tab)\b"), ("focus_browser_tab", "list_windows", "focus_window", "close_window")),
    (re.compile(r"\b(emails?|mails?|inbox|gmail)\b"), ("summarize_gmail_inbox", "read_unread_emails")),
    (re.compile(r"\b(calendar|meetings?|schedule|upcoming\s+events?)\b"), ("get_schedule",)),
    (re.compile(r"\b(screenshots?|screen|read screen|see screen|analyze screen|what is on my screen|wht is on my screen|describe screen|look at screen)\b"), ("analyze_screen", "read_screen", "list_windows", "take_screenshot")),
    (re.compile(
        r"\b(?:notify|alert|ping|tell)\s+(?:me\s+)?when\b"
        r"|\bwatch\s+(?:the\s+|this\s+|my\s+)?(?:app|window|chatgpt|codex|claude|terminal|powershell|vscode|build|brave)\b"
        r"|\bwait(?:ing)?\s+(?:for|until)\b[^\n]{0,60}?\b(?:response|reply|answer|output|finish|done|ready|chatgpt|codex|claude|gemini|brave)\b"
    ), ("watch_app_until_done", "list_windows")),
    (re.compile(r"\b(notify|notification|alert me|show a notification)\b"), ("notify_user", "watch_app_until_done")),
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
    "open_app", "close_app", "focus_window", "focus_browser_tab", "list_windows", "close_window",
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

# A tight ceiling on tools per call (12 tools max): a small model picks the
# right tool more often from a short list, and prompt prefill stays small.
# Twelve is the smallest cap that keeps every invariant the suite pins at
# once: the ten core desktop primitives, ``open_app`` beside them for an
# "open notepad and type hello" request, and ``find_and_click_text`` for a
# browser-tab request. Ten cannot hold all three (Phase 0 baseline,
# 2026-12-15), so the cap-10 experiment was raised rather than dropping a
# primitive or the app opener.
MAX_TOOLS_PER_CALL = 12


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

# Spellings people use for an app whose real name differs. Each value is the
# name Windows itself uses, because matching is against Start-menu names: an
# alias that normalises to a different token ("vscode" for "Visual Studio
# Code") can never match anything and makes the app look uninstalled.
_APP_NAME_ALIASES = {
    "vs code": "visual studio code",
    "ms edge": "microsoft edge",
    "word document": "word",
}


