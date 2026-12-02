import re
import logging
import webbrowser
import urllib.parse

logger = logging.getLogger(__name__)

from assistant.speech import speak, listen
from assistant.config import get_setting, update_setting
from assistant import guard
from assistant import call_context
from assistant.system_tasks import (
    open_app,
    close_app,
    tell_time,
    tell_date,
    tell_battery,
    take_screenshot,
    set_volume,
    change_volume_by,
    mute_volume,
    lock_laptop,
    shutdown_laptop,
    restart_laptop,
    get_weather,
)
from assistant.notes import add_note, read_notes, clear_notes

# ai_brain registers the full tool tiers, but it loads on first use. Register
# the destructive routes this file calls directly here too, so a voice "clear
# notes" in a fresh start is not classed sensitive (which voice allows).
for _destructive_name in ("clear_notes", "shutdown_laptop", "restart_laptop"):
    guard.register_name("destructive", _destructive_name)

# The model stack (ai_brain -> vector store) and the developer tools cost about
# a second to import between them. A dashboard start needs neither until a
# command actually reaches them, so they are imported on first use instead.


def ask_ai(*args, **kwargs):
    """Late-bound so starting the GUI does not load the model stack."""
    from assistant.ai_brain import ask_ai as _ask_ai
    return _ask_ai(*args, **kwargs)


def run_coding_workflow(goal):
    """Run the engineering-team coding workflow for a goal and speak its report.

    A direct request ("implement login for the Flask app") runs the team here
    instead of bouncing through the model fallback, which is what the README
    documents. Routed through guard.call for the audit trail and safety policy;
    the heavy workflow is stubbed by the routing and smoke harnesses.
    """
    from assistant.coding_workflow import run_coding_workflow as _run
    try:
        report = _run(goal)
    except Exception as exc:
        logger.exception("Coding workflow failed")
        report = f"The coding workflow failed: {exc}"
    speak(report)


def git_auto_commit_and_push(*args, **kwargs):
    from assistant.dev_tools import git_auto_commit_and_push as _fn
    return _fn(*args, **kwargs)


def deep_test_project(*args, **kwargs):
    from assistant.dev_tools import deep_test_project as _fn
    return _fn(*args, **kwargs)


def scrape_project_ideas(*args, **kwargs):
    from assistant.dev_tools import scrape_project_ideas as _fn
    return _fn(*args, **kwargs)


def scaffold_code(*args, **kwargs):
    from assistant.dev_tools import scaffold_code as _fn
    return _fn(*args, **kwargs)

def _record_usage(pattern_name: str, category: str = "general"):
    """Records recognized command patterns for usage frequency and personalization."""
    try:
        from assistant.control.service import get_control_plane
        plane = get_control_plane()
        if hasattr(plane, "store") and hasattr(plane.store, "record_command_usage"):
            plane.store.record_command_usage(pattern_name, category)
    except Exception:
        pass


def extract_number(command):
    match = re.search(r"\d+", command)
    if match:
        return int(match.group())
    return None

# A name change is an instruction, never a question that happens to contain
# "my name is" ("do you know what my name is?" used to rename the user).
_USER_NAME_CHANGE_PATTERN = re.compile(
    r"^(?:please\s+)?(?:change\s+my\s+name\s+to|set\s+my\s+name\s+to|my\s+name\s+is)\s+(.+)$",
    re.IGNORECASE,
)

def change_user_name(command):
    """
    Example:
    change my name to sohail
    set my name to sohail
    """
    match = _USER_NAME_CHANGE_PATTERN.match(command.strip())
    if not match:
        return False

    new_name = match.group(1).strip().title()
    if not new_name:
        return False

    update_setting("user_name", new_name)
    speak(f"Okay, I will call you {new_name}.")
    return True

# A rename is an instruction at the start of the sentence, never a question
# that mentions renaming ("can I change your name to Jarvis tomorrow?").
_ASSISTANT_NAME_CHANGE_PATTERN = re.compile(
    r"^(?:please\s+)?(?:change|set)\s+(?:assistant\s+name|your\s+name)\s+to\s+(.+)$",
    re.IGNORECASE,
)

def change_assistant_name(command):
    """
    Example:
    change assistant name to friday
    set your name to friday
    """
    match = _ASSISTANT_NAME_CHANGE_PATTERN.match(command.strip())
    if not match:
        return False

    new_name = match.group(1).strip().title()
    if not new_name:
        return False

    update_setting("assistant_name", new_name)
    speak(f"Okay, my name is now {new_name}.")
    return True

def handle_settings_command(command):
    if change_user_name(command):
        return True

    if change_assistant_name(command):
        return True

    if "what is my name" in command:
        speak(f"Your name is {get_setting('user_name', 'Sir')}.")
        return True

    if "what is your name" in command:
        speak(f"My name is {get_setting('assistant_name', 'Vave')}.")
        return True

    if "pair telegram" in command or "connect telegram" in command or "telegram pairing code" in command or "telegram pair code" in command:
        from assistant.telegram_sync import get_active_telegram_pairing_code
        code = get_active_telegram_pairing_code()
        spaced = " ".join(code)
        speak(f"Your Telegram pairing code is {spaced}. In Telegram, send slash pair {code}.")
        return True

    return False

def handle_model_switch_command(command):
    """
    Model switcher that bypasses the LLM.
    Example: 'switch to high performance', 'switch to normal mode', or
    'switch model qwen3:4b'. Three tiers - fast, smart, deep - and each one
    is the configured model, not a name baked in here: the old hardcoded
    qwen2.5:7b/14b switched users onto models they had never pulled.
    """
    def tier(key):
        return str(get_setting(key, "") or "")

    if "switch to high performance" in command or "switch to deep" in command:
        model = tier("llm_model_deep")
        if not model:
            speak("No deep model is configured yet, so I kept the current one.")
            return True
        update_setting("llm_model", model)
        speak(f"Switched to deep reasoning model ({model}).")
        return True

    if "switch to smart" in command:
        model = tier("llm_model_smart")
        if not model:
            speak("No smart model is configured yet, so I kept the current one.")
            return True
        update_setting("llm_model", model)
        speak(f"Switched to smart model ({model}).")
        return True

    if "switch to normal mode" in command or "switch to fast" in command:
        model = tier("llm_model_fast")
        if not model:
            speak("No fast model is configured yet, so I kept the current one.")
            return True
        update_setting("llm_model", model)
        speak(f"Switched to fast model ({model}).")
        return True

    if "switch to auto" in command or "auto mode" in command:
        update_setting("llm_model", "")
        speak("Auto mode enabled. I will pick the right model for each task.")
        return True

    if "switch model" in command or "change model" in command:
        command_parts = command.replace("change model to", "switch model").split("switch model")
        if len(command_parts) > 1:
            new_model = command_parts[1].strip()
            if new_model:
                update_setting("llm_model", new_model)
                speak(f"Switched to model: {new_model}")
                return True
    return False

def handle_volume_command(command):
    """
    Volume commands (anchored: a question merely mentioning volume and a
    number falls through to the AI brain instead of moving the speakers):
    - volume down            -> decrease by default step
    - volume down 20         -> decrease by 20
    - volume up              -> increase by default step
    - volume up 20           -> increase by 20
    - volume 40              -> set volume to 40
    - set volume to 40       -> set volume to 40
    - mute volume            -> mute/unmute
    """

    if "volume" not in command and "mute" not in command:
        return False

    text = str(command or "").strip()

    amount_match = re.match(
        r"^(?:please\s+)?(?:set\s+)?volume\s+(?:to\s+)?(\d{1,3})\s*[.!?]?\s*$",
        text, re.IGNORECASE)
    if amount_match:
        set_volume(int(amount_match.group(1)))
        return True

    up_match = re.match(
        r"^(?:please\s+)?(?:turn\s+(?:the\s+)?volume\s+up|"
        r"turn\s+(?:the\s+|it\s+|that\s+)?up|volume\s+up|"
        r"(?:increase|raise)\s+(?:the\s+)?volume)"
        r"(?:\s+(?:by\s+)?(\d{1,3}))?\s*[.!?]?\s*$",
        text, re.IGNORECASE)
    if up_match:
        amount = extract_number(up_match.group(0))
        default_step = int(get_setting("default_volume_step", 5))
        change_volume_by(amount if amount is not None else default_step)
        return True

    down_match = re.match(
        r"^(?:please\s+)?(?:turn\s+(?:the\s+)?volume\s+down|"
        r"turn\s+(?:the\s+|it\s+|that\s+)?down|volume\s+down|"
        r"(?:decrease|lower)\s+(?:the\s+)?volume)"
        r"(?:\s+(?:by\s+)?(\d{1,3}))?\s*[.!?]?\s*$",
        text, re.IGNORECASE)
    if down_match:
        amount = extract_number(down_match.group(0))
        default_step = int(get_setting("default_volume_step", 5))
        change_volume_by(-(amount if amount is not None else default_step))
        return True

    if re.match(r"^(?:please\s+)?(?:mute|unmute)(?:\s+(?:the\s+)?volume)?"
                r"\s*[.!?]?\s*$", text, re.IGNORECASE):
        mute_volume()
        return True

    return False

def open_website(command):
    command_lower = command.lower().strip()
    websites = get_setting("websites", {})

    for site_name, url in websites.items():
        for prefix in ["open ", "launch ", "start "]:
            if command_lower == f"{prefix}{site_name.lower()}" or command_lower == f"{prefix}{site_name.lower()} please":
                speak(f"Opening {site_name}")
                webbrowser.open(url)
                return True

    return False

def handle_app_command(command):
    """
    Handles opening desktop applications and websites via smart launcher.
    Does not intercept compound or multi-action commands.
    """
    command_lower = command.lower().strip()

    compound_markers = [" and ", " then ", " after that ", " also ", " & ", ", "]
    if any(marker in command_lower for marker in compound_markers):
        return False

    app_aliases = {
        "notepad": "notepad",
        "google chrome": "chrome",
        "chrome": "chrome",
        "calculator": "calculator",
        "calc": "calculator",
        "vs code": "vscode",
        "vscode": "vscode",
        "file explorer": "file_explorer",
        "explorer": "file_explorer",
        "command prompt": "cmd",
        "terminal": "cmd",
        "cmd": "cmd",
    }
    for alias, app_name in app_aliases.items():
        for prefix in ["open ", "launch ", "start ", "run "]:
            if command_lower == f"{prefix}{alias}" or command_lower == f"{prefix}{alias} please":
                open_app(app_name)
                return True

    # Generic "open <target>" routing through smart launcher
    # Only fires for short, simple app names (1-3 words). Longer phrases go to AI.
    if command_lower.startswith("open "):
        target = command_lower[5:].strip()
        reserved = ["notes", "my notes", "file", "the door", "link", "a", "an", "the"]
        action_words = ["read", "write", "type", "check", "find", "search", "click",
                        "tell", "summarize", "copy", "my", "a ", "an ", "the "]
        target_words = target.split()
        # Only handle if it looks like an app name: short, no sentence structure
        if (target
                and target not in reserved
                and len(target_words) <= 3
                and not any(target.startswith(w) for w in action_words)
                and not any(c in target for c in ["?", "!", ","])):
            open_app(target)
            return True


    # Generic "close <target>" or "kill <target>"
    if command_lower.startswith("close ") or command_lower.startswith("kill "):
        target = command_lower.split(" ", 1)[1].strip()
        reserved = ["notes", "my notes", "file", "the door", "switch", "all"]
        if target and target not in reserved:
            close_app(target)
            return True

    return False

def google_search(command):
    query = ""

    if command.startswith("search google for "):
        query = command[len("search google for "):].strip()
    elif command.startswith("google search "):
        query = command[len("google search "):].strip()
    elif command.startswith("search "):
        query = command[len("search "):].strip()

    if query:
        speak(f"Searching Google for {query}")
        encoded_query = urllib.parse.quote_plus(query)
        webbrowser.open(f"https://www.google.com/search?q={encoded_query}")
        return True

    return False

def youtube_search(command):
    """Only matches commands that are explicitly a YouTube search request.
    Handles: 'search youtube for X', 'youtube search X', 'search on youtube for X'.
    Does NOT match 'open youtube search for X and play ...' — that goes to the AI brain.
    """
    query = ""

    if command.startswith("youtube search "):
        query = command[len("youtube search "):].strip()
    elif command.startswith("search youtube for "):
        query = command[len("search youtube for "):].strip()
    elif command.startswith("search on youtube for "):
        query = command[len("search on youtube for "):].strip()
    elif command.startswith("search on youtube "):
        query = command[len("search on youtube "):].strip()

    if query:
        speak(f"Searching YouTube for {query}")
        encoded_query = urllib.parse.quote_plus(query)
        webbrowser.open(f"https://www.youtube.com/results?search_query={encoded_query}")
        return True

    return False

def handle_web_interact_ai_command(command):
    """
    Routes compound commands (search + interact) for Web/YouTube to the AI brain.
    Examples: 'open youtube search for hasini and play the 3rd video'
              'search google for weather and click the first link'
    The AI brain chains: search_youtube/google → wait → get_clickable_elements → click_at.
    """
    c = command.lower()
    has_web = any(w in c for w in ["youtube", "netflix", "spotify", "prime video", "hotstar", "twitch", "google", "search", "browse", "website"])
    has_interact = any(w in c for w in [
        "play", "click", "select", "pick", "choose", "watch", "open the video", "open the first",
        "open the link", "profile", "movie", "song", "track", "trailer", "channel"
    ])
    if has_web and has_interact:
        ask_ai(command, auto_confirm=True)
        return True
    return False

def confirm_action(question):
    speak(question)
    speak("Say yes to confirm or no to cancel.")

    answer = listen()

    # One affirmative list shared with the approval broker, so "confirm"
    # and "proceed" mean go no matter which asker asked.
    from assistant.confirm import is_affirmative
    if is_affirmative(answer):
        return True

    speak("Cancelled.")
    return False

def check_routines(command):
    """
    Checks if the command matches a predefined routine in config.json.
    If it does, it executes the list of commands sequentially.
    """
    routines = get_setting("routines", {})
    clean = str(command or "").strip().lower()
    
    for routine_name, commands_list in routines.items():
        r_name = routine_name.lower().strip()
        if clean == r_name or clean in (f"run {r_name}", f"start {r_name}", f"activate {r_name}", f"routine {r_name}", f"run routine {r_name}"):
            speak(f"Running routine: {routine_name.title()}")
            token = call_context.set_origin("routine")
            try:
                for cmd in commands_list:
                    if not execute_command(cmd, auto_confirm=True):
                        return False
                return True
            finally:
                call_context.reset_origin(token)
            
    return False

# Everyday desktop actions that have exactly one right answer, and the many ways
# a person says them. These are all routed without asking the model, because the
# model was measured getting them wrong in ways that damage things: asked to
# copy the screen, the 3B model called type_text with "Copy everything on this
# screen" and would have written that sentence into the user's document. There
# is no judgement to make here - "undo that" is ctrl+z on any machine - so
# guessing is strictly worse than knowing.
#
# Each entry is (regex, keystrokes, what to say afterwards). Anchored whole-
# utterance so a passing mention inside a longer request still reaches the model,
# which is where the composing belongs.
_ATOMIC_INTENTS = (
    (r"(?:please\s+)?undo(?:\s+(?:that|this|it|what\s+(?:i|you)\s+just\s+did|"
     r"the\s+last\s+(?:thing|action|change)|my\s+last\s+(?:action|change)))?",
     ["ctrl+z"], "Undone."),
    (r"redo(?:\s+(?:that|this|it))?", ["ctrl+y"], "Redone."),
    (r"(?:select|highlight)\s+(?:all|everything)(?:\s+(?:the\s+)?text)?"
     r"(?:\s+(?:here|on\s+(?:the\s+)?screen|in\s+(?:this|the)\s+window))?",
     ["ctrl+a"], "Selected everything."),
    (r"copy\s+(?:all|everything|the\s+whole\s+(?:thing|screen|page|document))"
     r"(?:\s+(?:the\s+)?text)?(?:\s+(?:here|on\s+(?:the\s+|this\s+)?screen|"
     r"in\s+(?:this|the)\s+window|on\s+(?:the\s+)?page))?",
     ["ctrl+a", "ctrl+c"], "Copied everything."),
    (r"(?:copy|copy\s+that|copy\s+this|copy\s+it)", ["ctrl+c"], "Copied."),
    (r"(?:paste|paste\s+(?:that|this|it)(?:\s+here)?)", ["ctrl+v"], "Pasted."),
    (r"cut\s+(?:that|this|it)", ["ctrl+x"], "Cut."),
    (r"(?:save(?:\s+(?:it|this|that))?|save\s+the\s+(?:file|document|changes)|"
     r"save\s+(?:my\s+)?(?:work|changes))", ["ctrl+s"], "Saved."),
    (r"(?:select|highlight)\s+all\s+and\s+delete(?:\s+it)?",
     ["ctrl+a", "delete"], "Cleared it."),
    (r"(?:find|search)\s+(?:in\s+)?(?:this|the)\s+(?:page|document|file)",
     ["ctrl+f"], "Opened find."),
    (r"(?:refresh|reload)(?:\s+(?:the\s+)?(?:page|window|tab))?",
     ["f5"], "Refreshed."),
    (r"(?:new\s+tab|open\s+a\s+new\s+tab)", ["ctrl+t"], "Opened a new tab."),
    (r"(?:switch|next)\s+(?:to\s+the\s+)?(?:next\s+)?(?:window|app)",
     ["alt+tab"], "Switched window."),
    (r"(?:print(?:\s+(?:this|it|the\s+page))?)", ["ctrl+p"], "Opened print."),
    (r"(?:zoom\s+in|make\s+(?:it|this)\s+bigger)", ["ctrl+plus"], "Zoomed in."),
    (r"(?:zoom\s+out|make\s+(?:it|this)\s+smaller)", ["ctrl+-"], "Zoomed out."),
    (r"(?:minimi[sz]e|minimi[sz]e\s+(?:this|the)\s+window)",
     ["win+down"], "Minimised."),
    (r"(?:maximi[sz]e|maximi[sz]e\s+(?:this|the)\s+window|full\s*screen)",
     ["win+up"], "Maximised."),
    # Before the close-window rules below, which would otherwise read "exit
    # fullscreen" as a window called "fullscreen" and "close the tab" as the
    # whole window. Both are keystrokes, and both would lose the user's work.
    (r"(?:exit|leave|turn\s+off|get\s+out\s+of)\s+(?:the\s+)?full\s*screen"
     r"(?:\s+mode)?", ["f11"], "Left fullscreen."),
    (r"(?:close|quit|exit)\s+(?:the\s+|this\s+)?tab", ["ctrl+w"], "Closed the tab."),
    (r"(?:escape|cancel\s+that|never\s*mind\s+that|dismiss\s+(?:this|that|it))",
     ["esc"], "Dismissed."),
)

_ATOMIC_PATTERNS = tuple(
    (re.compile(r"^\s*" + pattern + r"\s*[.!]?\s*$", re.IGNORECASE), keys, spoken)
    for pattern, keys, spoken in _ATOMIC_INTENTS
)

# Getting rid of a window, however it is phrased. The title is whatever is left
# after the phrasing is stripped; nothing left means the window in focus.
_CLOSE_PATTERNS = tuple(re.compile(pattern, re.IGNORECASE) for pattern in (
    # "close" on its own means the window in focus. The other verbs need a name:
    # bare "exit" and "quit" are how the user shuts VAVE down, and "shut down"
    # is about the machine, so none of them may default to a window. "shut" is
    # left out entirely rather than competing with shutdown.
    r"^\s*(?:please\s+)?close\b\s*"
    r"(?:the\s+|my\s+|this\s+)?(?P<title>.*?)\s*(?:window|app|program)?\s*[.!]?\s*$",
    r"^\s*(?:please\s+)?(?:quit|exit|kill)\s+"
    r"(?:the\s+|my\s+|this\s+)?(?P<title>.+?)\s*(?:window|app|program)?\s*[.!]?\s*$",
    r"^\s*(?:make|get)\s+(?:the\s+|my\s+|this\s+)?(?P<title>.*?)\s*"
    r"(?:window|app|program)?\s*(?:go\s+away|disappear|off\s+(?:my\s+)?screen)"
    r"\s*[.!]?\s*$",
    r"^\s*get\s+rid\s+of\s+(?:the\s+|my\s+|this\s+)?(?P<title>.*?)\s*"
    r"(?:window|app|program)?\s*[.!]?\s*$",
))

# Words that are the window rather than a name for one, so "close this window"
# and "close it" both mean whatever is in focus.
_FOCUSED_WINDOW_WORDS = frozenset({
    "", "it", "this", "that", "current", "active", "the current", "the active",
})


def _atomic_keystroke_intent(command):
    """The keystrokes for an unambiguous desktop request, or None."""
    for pattern, keys, spoken in _ATOMIC_PATTERNS:
        if pattern.match(command):
            return keys, spoken
    return None


# Words that turn "type X" into a request with more to it than typing. "type
# hello world into notepad and save it" used to type the words "hello world into
# notepad and save it" into whatever had focus, because everything after "type "
# was taken as the literal. Anything carrying one of these goes to the model,
# which can open Notepad, type, and then save. Falling through costs a second;
# typing the instruction into the user's document costs them their document.
_COMPOUND_TYPING_MARKERS = re.compile(
    r"\b(?:into|in\s+to|and\s+then|then\s+|and\s+(?:save|send|close|open|press|"
    r"delete|clear|submit|post|copy|paste|print|search)\b)|\bin\s+(?:notepad|"
    r"word|excel|chrome|brave|firefox|edge|the\s+(?:browser|editor|document|"
    r"file|window|address\s+bar|search\s+bar))\b", re.IGNORECASE)


def _literal_to_type(remainder):
    """The exact text to type, or "" when the request is more than typing.

    Quoting is the escape hatch: `type "save it into notepad"` types those words
    and nothing else, because the user said where the literal ends.
    """
    text = remainder.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        return text[1:-1]
    if _COMPOUND_TYPING_MARKERS.search(text):
        return ""
    return text


def _close_window_intent(command):
    """The window title to close, or None if this is not a close request.

    Returns "" for the window currently in focus. `close_window` already treats
    a missing title that way, so the two agree.
    """
    for pattern in _CLOSE_PATTERNS:
        match = pattern.match(command)
        if not match:
            continue
        title = " ".join(match.group("title").split())
        if title.lower() in _FOCUSED_WINDOW_WORDS:
            return ""
        return title
    return None


# Clicking a named thing. "click the save button" is as atomic as it gets, and
# measured, the small model answered it by calling list_windows and then asking
# which window the button was in - twice, even after being pushed to look for
# itself. There is nothing to work out here: the label is in the sentence.
#
# Anchored whole-utterance, so "click save then close the window" still goes to
# the model, which is where composing belongs.
_CLICK_PATTERNS = tuple(re.compile(pattern, re.IGNORECASE) for pattern in (
    r"^\s*(?:please\s+)?(?:click|press|hit|tap|push)\s+(?:on\s+)?"
    r"(?:the\s+|that\s+|a\s+)?(?P<name>.+?)\s*"
    r"(?:button|link|tab|menu\s*item|menu|icon|option|item)\s*[.!]?\s*$",
    r"^\s*(?:please\s+)?(?:tick|check|untick|uncheck|toggle)\s+"
    r"(?:the\s+|that\s+)?(?P<name>.+?)\s*"
    r"(?:checkbox|check\s*box|box|toggle|switch)\s*[.!]?\s*$",
    r"^\s*(?:please\s+)?(?:select|choose|open)\s+(?:the\s+)?(?P<name>.+?)\s*"
    r"(?:tab|menu)\s*[.!]?\s*$",
))

# Words that mean "whatever is under the pointer" rather than a label, plus the
# shapes of a coordinate. "click at 400, 300" and "click here" are not this.
_UNNAMED_CLICK_TARGETS = frozenset({
    "", "it", "this", "that", "there", "here", "same", "one",
})

# A real label never starts with one of these. "click the button" captures "the"
# and means nothing; stripping leaves nothing, which is the right answer.
_LEADING_DETERMINERS = ("the ", "that ", "this ", "a ", "an ", "another ",
                        "my ", "its ", "their ")


def _click_target(command):
    """The label of the control a request names, or None if it names none."""
    for pattern in _CLICK_PATTERNS:
        match = pattern.match(command)
        if not match:
            continue
        name = " ".join(match.group("name").split())
        lowered = name.lower()
        for determiner in _LEADING_DETERMINERS:
            if lowered.startswith(determiner):
                name = name[len(determiner):].strip()
                lowered = name.lower()
                break
        if lowered in _UNNAMED_CLICK_TARGETS or lowered in ("the", "a", "an"):
            return None
        # "click at 400, 300" is a coordinate click and has its own tool.
        if re.fullmatch(r"[\d\s,.:x()-]+", name) or name.lower().startswith("at "):
            return None
        return name
    return None


def handle_atomic_gui_command(command: str) -> bool:
    """Directly executes atomic GUI actions like typing or key presses without LLM overhead."""
    clean = command.strip()
    clean_lower = clean.lower()

    # The paraphrase table first: these are settled questions, and routing them
    # here is both faster and more reliable than a round trip to the model.
    keystrokes = _atomic_keystroke_intent(clean)
    if keystrokes is not None:
        from assistant.system_tasks import press_key
        keys, spoken = keystrokes
        for key in keys:
            press_key(key)
        speak(spoken)
        return True

    title = _close_window_intent(clean)
    if title is not None:
        from assistant.system_tasks import close_window
        result = close_window(title) if title else close_window()
        # "close the deal with the client" looks exactly like a close request
        # until you check, and there is no window called that. Rather than
        # reporting a failure the user did not ask about, hand the sentence on
        # to the model, which may well have a better idea what it meant.
        if title and result.lower().startswith("no open window"):
            return False
        speak(result)
        return True

    target = _click_target(clean)
    if target:
        from assistant.system_tasks import click_element
        result = click_element(target)
        # No control by that name: the sentence probably was not about a button
        # at all ("check my email", "open the fridge door"), so let the model
        # read it rather than reporting a button that was never mentioned.
        if result.lower().startswith(("nothing labelled", "could not tell")):
            return False
        speak(result)
        return True

    if clean_lower.startswith("type "):
        first_space = clean.find(" ")
        text_to_type = _literal_to_type(clean[first_space + 1:].strip())
        if text_to_type:
            from assistant.system_tasks import type_text
            type_text(text_to_type)
            speak(f"Typed {text_to_type}")
            return True

    if clean_lower.startswith("press key ") or clean_lower.startswith("press "):
        key_name = clean_lower.replace("press key", "press").split("press", 1)[1].strip()
        if key_name:
            from assistant.system_tasks import press_key
            press_key(key_name)
            speak(f"Pressed {key_name}")
            return True

    if clean_lower.startswith("scroll down"):
        from assistant.system_tasks import scroll
        scroll(-5)
        speak("Scrolled down.")
        return True

    if clean_lower.startswith("scroll up"):
        from assistant.system_tasks import scroll
        scroll(5)
        speak("Scrolled up.")
        return True

    return False

def handle_read_screen_command(command: str) -> bool:
    """
    Directly handles reading screen text or specific lines (e.g. 'read 2nd line', 'read line 10', 'read screen').
    """
    clean = command.strip().lower()

    # 1. Check for specific line number request
    line_num = None
    m1 = re.search(r"read (?:the )?(\d+)(?:st|nd|rd|th)? line", clean)
    if m1:
        line_num = int(m1.group(1))
    else:
        m2 = re.search(r"read (?:the )?line (\d+)", clean)
        if m2:
            line_num = int(m2.group(1))

    if line_num is not None:
        from assistant.system_tasks import read_screen
        res = read_screen(line_number=line_num)
        speak(res)
        return True

    # 2. Check for general screen reading request
    if clean in ("read screen", "read the screen", "read text on screen", "read document", "read the document"):
        from assistant.system_tasks import read_screen
        res = read_screen()
        speak(res)
        return True

    return False

def handle_line_write_command(command: str) -> bool:
    """
    Directly handles adding, inserting, or writing text onto a specific line in an open editor window.
    Example: 'add a hahaha on the 5th line', 'write hello on line 2'
    """
    clean = command.strip()

    # 1. 'add <text> on/to/at [the] line <N>' or '[the] <N>th line'
    m1 = re.search(r'(?:add|write|insert|type|put)\s+(?:a\s+)?(.+?)\s+(?:on|to|at|in)\s+(?:the\s+)?(?:line\s+(\d+)|(\d+)(?:st|nd|rd|th)?\s+line)', clean, re.IGNORECASE)
    if m1:
        text = m1.group(1).strip()
        line_num = int(m1.group(2) or m1.group(3))
        from assistant.system_tasks import write_to_screen_line
        write_to_screen_line(line_number=line_num, text=text)
        return True

    # 2. 'add on/to/at [the] line <N>' or '[the] <N>th line <text>'
    m2 = re.search(r'(?:add|write|insert|type|put)\s+(?:on|to|at|in)\s+(?:the\s+)?(?:line\s+(\d+)|(\d+)(?:st|nd|rd|th)?\s+line)\s+(?:a\s+)?(.+)', clean, re.IGNORECASE)
    if m2:
        line_num = int(m2.group(1) or m2.group(2))
        text = m2.group(3).strip()
        from assistant.system_tasks import write_to_screen_line
        write_to_screen_line(line_number=line_num, text=text)
        return True

    return False


_MEDIA_PATTERNS = (
    (re.compile(r"^\s*(?:please\s+)?(?:pause|resume|unpause)\s+(?:the\s+)?(?:music|playback|media|song|video)\s*[.!]?\s*$", re.IGNORECASE), "play_pause", "Paused media."),
    (re.compile(r"^\s*(?:please\s+)?(?:pause|resume|unpause)\s*[.!]?\s*$", re.IGNORECASE), "play_pause", "Paused media."),
    (re.compile(r"^\s*(?:please\s+)?(?:play|start)\s+(?:the\s+)?(?:music|playback|media)\s*[.!]?\s*$", re.IGNORECASE), "play_pause", "Resumed media."),
    (re.compile(r"^\s*(?:please\s+)?(?:next|skip)\s+(?:the\s+)?(?:song|track|music|video)\s*[.!]?\s*$", re.IGNORECASE), "next", "Skipped to next track."),
    (re.compile(r"^\s*(?:please\s+)?(?:next\s+track|skip\s+track)\s*[.!]?\s*$", re.IGNORECASE), "next", "Skipped to next track."),
    (re.compile(r"^\s*(?:please\s+)?(?:previous|prev|back)\s+(?:the\s+)?(?:song|track|music|video)\s*[.!]?\s*$", re.IGNORECASE), "previous", "Playing previous track."),
    (re.compile(r"^\s*(?:please\s+)?(?:previous\s+track|prev\s+track)\s*[.!]?\s*$", re.IGNORECASE), "previous", "Playing previous track."),
    (re.compile(r"^\s*(?:please\s+)?stop\s+(?:the\s+)?(?:music|playback|media|song)\s*[.!]?\s*$", re.IGNORECASE), "stop", "Stopped media."),
    (re.compile(r"^\s*(?:please\s+)?(?:mute|unmute)\s+(?:the\s+)?(?:audio|sound|volume|system)\s*[.!]?\s*$", re.IGNORECASE), "mute", "Toggled mute."),
)


def handle_media_command(command: str) -> bool:
    """Fast path for global multimedia playback and mute controls."""
    clean = str(command or "").strip()
    for pattern, action, spoken in _MEDIA_PATTERNS:
        if pattern.match(clean):
            from assistant.system_tasks import media_control
            media_control(action)
            speak(spoken)
            return True
    return False


_SNAP_PATTERNS = (
    re.compile(r"^\s*(?:please\s+)?snap\s+(?:the\s+)?(?P<app>.+?)\s+(?:window\s+)?(?:to\s+(?:the\s+)?)?(?P<pos>left|right|top|bottom)\s*[.!]?\s*$", re.IGNORECASE),
    re.compile(r"^\s*(?:please\s+)?snap\s+(?:the\s+)?(?:window\s+)?(?:to\s+(?:the\s+)?)?(?P<pos>left|right|top|bottom)\s*[.!]?\s*$", re.IGNORECASE),
    re.compile(r"^\s*(?:please\s+)?(?:put|move)\s+(?:the\s+)?(?P<app>.+?)\s+(?:on\s+the\s+|to\s+the\s+|to\s+)(?P<pos>left|right|top|bottom)\s*[.!]?\s*$", re.IGNORECASE),
    re.compile(r"^\s*(?:please\s+)?maximi[sz]e\s+(?:the\s+)?(?P<app>.+?)(?:\s+window)?\s*[.!]?\s*$", re.IGNORECASE),
    re.compile(r"^\s*(?:please\s+)?minimi[sz]e\s+(?:the\s+)?(?P<app>.+?)(?:\s+window)?\s*[.!]?\s*$", re.IGNORECASE),
    re.compile(r"^\s*(?:please\s+)?center\s+(?:the\s+)?(?P<app>.+?)(?:\s+window)?\s*[.!]?\s*$", re.IGNORECASE),
)


def handle_window_snap_command(command: str) -> bool:
    """Fast path for window layout, snapping and positioning."""
    clean = str(command or "").strip()
    clean_lower = clean.lower()

    if clean_lower in ("maximize", "maximize window", "maximize the window",
                       "minimize", "minimize window", "minimize the window"):
        return False

    for pattern in _SNAP_PATTERNS:
        m = pattern.match(clean)
        if not m:
            continue
        groups = m.groupdict()
        app = groups.get("app", "current")
        if "pos" in groups and groups["pos"]:
            pos = groups["pos"]
        elif "maximi" in clean_lower:
            pos = "maximize"
        elif "minimi" in clean_lower:
            pos = "minimize"
        elif "center" in clean_lower:
            pos = "center"
        else:
            pos = "left"

        if not app:
            app = "current"

        from assistant.system_tasks import snap_window
        res = snap_window(app, pos)
        if "could not find" in res.lower():
            return False
        speak(res)
        return True

    return False


_SPLIT_PATTERNS = (
    re.compile(r"^\s*(?:please\s+)?(?:split\s+screen|organize\s+workspace|tile)(?:\s+(?:between|with))?\s+(?P<left>[a-zA-Z0-9_\-\s]+?)\s+and\s+(?P<right>[a-zA-Z0-9_\-\s]+?)\s*[.!]?\s*$", re.IGNORECASE),
    re.compile(r"^\s*(?:please\s+)?put\s+(?P<left>[a-zA-Z0-9_\-\s]+?)\s+(?:on\s+the\s+|to\s+the\s+|on\s+)left\s+and\s+(?P<right>[a-zA-Z0-9_\-\s]+?)\s+(?:on\s+the\s+|to\s+the\s+|on\s+)right\s*[.!]?\s*$", re.IGNORECASE),
)


def handle_workspace_split_command(command: str) -> bool:
    """Fast path for dual-app split screen and workspace organization."""
    clean = str(command or "").strip()
    for pattern in _SPLIT_PATTERNS:
        m = pattern.match(clean)
        if not m:
            continue
        groups = m.groupdict()
        left = groups.get("left", "").strip()
        right = groups.get("right", "").strip()
        if not left or not right:
            continue
        from assistant.system_tasks import organize_workspace
        res = organize_workspace(left, right)
        speak(res)
        return True
    return False



# Shutting down is a whole-utterance decision. Matching the bare words
# "stop", "exit" or "quit" anywhere in a sentence used to end the session on
# "stop overwatch", "stop the music" and "exit fullscreen".
_QUIT_PATTERN = re.compile(
    r"^\s*(?:please\s+)?"
    r"(?:goodbye|bye|good\s*night|see\s+you|"
    r"(?:shut\s*down|close|kill|stop|exit|quit|terminate)|"
    r"(?:power|turn)\s+(?:off|down))"
    # Only an addressee that unambiguously means the assistant itself. "the app"
    # and "the window" are deliberately absent: those mean the foreground app.
    r"(?:\s+(?:yourself|jarvis|vave|the\s+assistant))?"
    r"\s*[.!]?\s*$",
    re.IGNORECASE,
)

# System query and action patterns. Structured with utterance boundaries so
# casual mentions in natural language do not misfire local OS commands.
_TIME_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:what(?:'s|\s+is)\s+(?:the\s+)?time(?:\s+now)?|"
    r"tell\s+(?:me\s+)?(?:the\s+)?time|what\s+time\s+is\s+it|"
    r"(?:get|check)\s+(?:the\s+)?time|current\s+time)\s*[.!?]?\s*$",
    re.IGNORECASE,
)

_DATE_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:what(?:'s|\s+is)\s+(?:the\s+)?(?:today'?s?\s+)?date|"
    r"tell\s+(?:me\s+)?(?:the\s+)?date|what\s+is\s+today'?s?\s+date|"
    r"today'?s?\s+date|(?:get|check)\s+(?:the\s+)?date|current\s+date|date)\s*[.!?]?\s*$",
    re.IGNORECASE,
)

_BATTERY_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:what(?:'s|\s+is)\s+(?:the\s+)?battery(?:\s+percentage|\s+level|\s+status)?|"
    r"tell\s+(?:me\s+)?(?:the\s+)?battery(?:\s+percentage|\s+level|\s+status)?|"
    r"(?:get|check)\s+(?:the\s+)?battery(?:\s+percentage|\s+level|\s+status)?|"
    r"how\s+much\s+battery(?:\s+is\s+left)?|battery(?:\s+percentage|\s+level|\s+status)?)\s*[.!?]?\s*$",
    re.IGNORECASE,
)

_SCREENSHOT_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:(?:take|capture)\s+(?:a\s+)?screen\s*shot|screen\s*shot)\s*[.!?]?\s*$",
    re.IGNORECASE,
)

_LOCK_PATTERN = re.compile(
    r"^\s*(?:please\s+)?lock\s+(?:the\s+)?(?:laptop|computer|pc|screen|workstation)\s*[.!?]?\s*$",
    re.IGNORECASE,
)

_SYSTEM_SHUTDOWN_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:shut\s*down|power\s*off)\s+(?:the\s+)?(?:laptop|computer|pc|system|machine|notebook)\s*[.!?]?\s*$",
    re.IGNORECASE,
)

_SYSTEM_RESTART_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:restart|reboot)\s+(?:the\s+)?(?:laptop|computer|pc|system|machine|notebook)\s*[.!?]?\s*$",
    re.IGNORECASE,
)

_ADD_NOTE_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:take\s+(?:a\s+)?note|take\s+note|write\s+(?:a\s+)?note|add\s+(?:a\s+)?note)\s*[.!?]?\s*$",
    re.IGNORECASE,
)

_READ_NOTES_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:read|show|list)\s+(?:all\s+)?(?:my\s+)?notes\s*[.!?]?\s*$",
    re.IGNORECASE,
)

_CLEAR_NOTES_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:clear|delete|erase|remove)\s+(?:all\s+)?(?:my\s+)?notes\s*[.!?]?\s*$",
    re.IGNORECASE,
)

_GIT_COMMIT_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:git\s+)?(?:commit\s+(?:my\s+)?(?:changes|code)|commit\s+and\s+push\s+(?:my\s+)?(?:changes|code)|push\s+(?:my\s+)?code)\s*[.!?]?\s*$",
    re.IGNORECASE,
)

_DEEP_TEST_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:deep\s+test(?:\s+the\s+project)?|run\s+deep\s+test|test\s+my\s+code)\s*[.!?]?\s*$",
    re.IGNORECASE,
)

_SCRAPE_IDEAS_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:scrape\s+for\s+ideas|project\s+ideas|find\s+templates)\s*[.!?]?\s*$",
    re.IGNORECASE,
)

_SCAFFOLD_PATTERN = re.compile(
    r"^\s*(?:please\s+)?scaffold\b",
    re.IGNORECASE,
)

_CALENDAR_READ_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:what(?:'s|\s+is)\s+)?(?:my\s+schedule|read\s+my\s+calendar|upcoming\s+events)\s*[.!?]?\s*$",
    re.IGNORECASE,
)

_CALENDAR_SCHEDULE_PATTERN = re.compile(
    r"^\s*(?:please\s+)?schedule\s+(?:a\s+)?(?:meeting|event)\b",
    re.IGNORECASE,
)

_EMAIL_SEND_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:send|write)\s+an?\s+email\b",
    re.IGNORECASE,
)

_DEEP_RESEARCH_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:deep\s+research|research\s+this\s+deeply)\b",
    re.IGNORECASE,
)

_SWARM_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:spawn\s+agents|delegate\s+to\s+swarm|start\s+swarm)\b",
    re.IGNORECASE,
)

_CODING_WORKFLOW_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:code\s+this|implement|write\s+code|add\s+feature|refactor|fix\s+tests?|write\s+tests?|coding\s+task|programming|start\s+coding)\b",
    re.IGNORECASE,
)

_CODING_AGENTS_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:list|show|what|which|name)\s+"
    r"(?:the\s+|all\s+|my\s+)?coding\s+(?:agents?|apps?|roles?|team)\s*"
    r"(?:are\s+registered|do\s+you\s+have)?\s*[.!?]?\s*$",
    re.IGNORECASE,
)

_CODING_STATS_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:coding\s+workflow\s+stats|how\s+is\s+the\s+coding\s+workflow"
    r"|how\s+many\s+coding\s+(?:runs|workflows))\s*[.!?]?\s*$",
    re.IGNORECASE,
)

_DOC_INGEST_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:ingest\s+document|read\s+textbook|read\s+pdf)\b",
    re.IGNORECASE,
)

_DOC_QUERY_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:ask\s+document|search\s+knowledge\s*base)\b",
    re.IGNORECASE,
)

_BRIEFING_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:brief\s+me|morning\s+briefing|what\s+is\s+my\s+briefing)\s*[.!?]?\s*$",
    re.IGNORECASE,
)

_WEATHER_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:what(?:'s|\s+is|\s+about)\s+(?:the\s+)?(?:current\s+)?weather\s*"
    r"(?:like\s+)?(?:in|for|at)\s+(?P<city>.+?)|"
    r"(?:how(?:'s|\s+is|\s+about)\s+(?:the\s+)?)?weather\s+(?:like\s+)?(?:in|for|at)\s+(?P<city2>.+?))\s*[.!?]?\s*$",
    re.IGNORECASE,
)

_LIST_WINDOWS_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:list|show|what|which|name)\s+"
    r"(?:the\s+|all\s+|my\s+)?(?:open\s+|running\s+)?(?:windows?|apps?|programs?)\s*"
    r"(?:\s+(?:are\s+)?(?:open|running))?"
    r"|(?:what|which)\s+(?:apps?|programs?|windows?)\s+(?:are\s+)?(?:open|running)"
    r"\s*[.!?]?\s*$",
    re.IGNORECASE,
)


def is_quit_command(command):
    """True only when the whole utterance asks VAVE itself to shut down."""
    return bool(_QUIT_PATTERN.match(str(command or "")))


# Personal voice shortcuts: "when I say X do Y". Stored in the control plane's
# SQLite store so they survive restarts and are reachable from every client.
_SHORTCUT_CREATE_PATTERN = re.compile(
    r"^\s*(?:please\s+)?when\s+(?:i|we)\s+(?:say|ask)\s+(?P<trigger>.+?)\s+"
    r"(?:do|run|execute|open|say)\s+(?P<expansion>.+?)\s*[.!]?\s*$",
    re.IGNORECASE,
)
_SHORTCUT_CREATE2_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:create|make|add)\s+(?:a\s+)?shortcut\s+(?:called\s+|named\s+)?"
    r"(?P<trigger>.+?)\s+(?:for|that\s+(?:does|runs)|to\s+(?:do|run))\s+"
    r"(?P<expansion>.+?)\s*[.!]?\s*$",
    re.IGNORECASE,
)
_SHORTCUT_DELETE_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:delete|remove|forget)\s+(?:the\s+)?shortcut\s+"
    r"(?:called\s+|named\s+)?(?P<trigger>.+?)\s*[.!]?\s*$",
    re.IGNORECASE,
)
_SHORTCUT_LIST_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:list|show)\s+(?:my\s+)?shortcuts\s*[.!]?\s*$"
    r"|^\s*(?:please\s+)?what\s+are\s+my\s+shortcuts\s*[.!]?\s*$",
    re.IGNORECASE,
)


def _shortcut_store():
    """The control plane's store when shortcut tables are reachable."""
    try:
        from assistant.control.service import get_control_plane
        plane = get_control_plane()
        if plane is not None and hasattr(plane.store, "save_command_shortcut"):
            return plane.store
    except Exception:
        pass
    return None


def _shortcut_trigger_reserved(trigger):
    """A description of the built-in a trigger may not shadow, or None."""
    checks = (
        ("the stop and goodbye words", _QUIT_PATTERN),
        ("asking for the time", _TIME_PATTERN),
        ("asking for the date", _DATE_PATTERN),
        ("the battery check", _BATTERY_PATTERN),
        ("taking a screenshot", _SCREENSHOT_PATTERN),
        ("locking the laptop", _LOCK_PATTERN),
        ("shutting down", _SYSTEM_SHUTDOWN_PATTERN),
        ("restarting", _SYSTEM_RESTART_PATTERN),
        ("adding a note", _ADD_NOTE_PATTERN),
        ("reading notes", _READ_NOTES_PATTERN),
        ("clearing notes", _CLEAR_NOTES_PATTERN),
        ("checking weather", _WEATHER_PATTERN),
        ("listing windows", _LIST_WINDOWS_PATTERN),
    )
    for description, pattern in checks:
        if pattern.match(trigger):
            return description
    for pattern, keys, spoken in _ATOMIC_PATTERNS:
        if pattern.match(trigger):
            return "a built-in desktop action"
    for pattern, name, spoken in _MEDIA_PATTERNS:
        if pattern.match(trigger):
            return "a media command"
    if "volume" in trigger or "mute" in trigger:
        return "a volume command"
    if "shortcut" in trigger:
        return "the shortcut commands"
    for routine_name in get_setting("routines", {}):
        r_name = routine_name.lower().strip()
        if trigger == r_name or trigger in (
                f"run {r_name}", f"start {r_name}", f"activate {r_name}",
                f"routine {r_name}", f"run routine {r_name}"):
            return f"the '{routine_name}' routine"
    return None


def handle_shortcut_command(command):
    """Create, delete or list personal shortcuts: 'when I say X do Y'."""
    command = str(command or "").strip()

    if _SHORTCUT_LIST_PATTERN.match(command):
        store = _shortcut_store()
        if store is None:
            speak("My shortcut store is not available right now.")
            return True
        shortcuts = store.list_command_shortcuts()
        if not shortcuts:
            speak("You have no shortcuts yet. Say: when I say something, do something.")
        else:
            names = ", ".join(s["trigger"] for s in shortcuts[:10])
            speak(f"You have {len(shortcuts)} shortcuts: {names}.")
        return True

    match = _SHORTCUT_DELETE_PATTERN.match(command)
    if match:
        store = _shortcut_store()
        if store is None:
            speak("My shortcut store is not available right now.")
            return True
        trigger = match.group("trigger").strip().lower()
        if store.delete_command_shortcut(trigger):
            speak(f"Removed the shortcut {trigger}.")
        else:
            speak(f"There is no shortcut called {trigger}.")
        return True

    match = _SHORTCUT_CREATE_PATTERN.match(command) or _SHORTCUT_CREATE2_PATTERN.match(command)
    if match:
        store = _shortcut_store()
        if store is None:
            speak("My shortcut store is not available right now.")
            return True
        trigger = match.group("trigger").strip().lower()
        expansion = match.group("expansion").strip().lower()
        if not trigger or not expansion:
            return True
        if trigger == expansion:
            speak("A shortcut has to do something different from its trigger.")
            return True
        reserved = _shortcut_trigger_reserved(trigger)
        if reserved:
            speak(f"'{trigger}' is already {reserved}, so it cannot be a shortcut.")
            return True
        if store.get_command_shortcut(expansion) is not None:
            speak("That would point one shortcut at another, so I left it alone.")
            return True
        store.save_command_shortcut(trigger, expansion)
        speak(f"Okay. From now on, saying {trigger} means {expansion}.")
        return True

    return False


def apply_shortcut(command):
    """Expand an exact shortcut match. Returns False when it is not a shortcut."""
    clean = str(command or "").strip().lower()
    if not clean:
        return False
    store = _shortcut_store()
    if store is None:
        return False
    shortcut = store.get_command_shortcut(clean)
    if shortcut is None:
        return False
    store.record_command_shortcut_use(clean)
    _record_usage(f"shortcut:{clean}", category="shortcut")
    expansion = str(shortcut.get("expansion", "")).strip()
    speak(f"Shortcut: {expansion}.")
    execute_single_command(expansion)
    return True


_EXPLAIN_PATTERNS = (
    "why did you do that",
    "why did you do this",
    "why did that happen",
    "what did you just do",
    "what have you been doing",
    "what have you done",
    "explain what you did",
    "explain your last action",
    "show your last actions",
)


def handle_explain_command(command):
    """Answer questions about VAVE's own actions from the audit ledger."""
    text = str(command or "").strip().lower().rstrip("?.!")
    if not any(text.startswith(pattern) for pattern in _EXPLAIN_PATTERNS):
        return False

    from assistant.explain import explain_last_actions
    speak(explain_last_actions())
    return True


_BRIEF_PHRASES = (
    "daily brief",
    "give me the daily brief",
    "give me my daily brief",
    "day brief",
    "today's brief",
    "today brief",
    "what happened today",
    "summarize today",
    "summarise today",
    "summary of today",
    "today summary",
)


def handle_brief_command(command):
    """The daily brief, counted from today's journal records only."""
    text = " ".join(str(command or "").lower().split()).strip(" ?.!")
    if text not in _BRIEF_PHRASES and not text.startswith("daily brief"):
        return False
    from assistant.daily_brief import build_brief
    speak(build_brief())
    return True


_FAILURE_PHRASES = (
    "why did that fail",
    "why did it fail",
    "why did you fail",
    "why did that not work",
    "why didn't that work",
    "what went wrong",
    "what failed",
)


def handle_failure_command(command):
    """Explain the last failed request from the journal, not from memory."""
    text = " ".join(str(command or "").lower().split()).strip(" ?.!")
    if text not in _FAILURE_PHRASES:
        return False
    from assistant.explain import explain_last_failure
    speak(explain_last_failure())
    return True


_UNDO_PHRASES = (
    "undo",
    "undo that",
    "undo last action",
    "undo the last action",
    "revert that",
    "revert last action",
)


def handle_undo_command(command):
    """Undo the most recent reversible action. Says so when none is left."""
    text = " ".join(str(command or "").lower().split()).strip(" ?.!")
    if text not in _UNDO_PHRASES:
        return False
    from assistant.undo import undo_last
    speak(undo_last())
    return True


_CONNECTION_PHRASES = (
    "are you online",
    "am i online",
    "check my internet",
    "do i have internet",
    "is the internet working",
    "is my internet working",
)


def handle_connection_command(command):
    """Report connectivity from a fresh probe, not a stale card."""
    text = " ".join(str(command or "").lower().split()).strip(" ?.!")
    if text not in _CONNECTION_PHRASES:
        return False
    from assistant.network import status
    state = status(refresh=True)
    if state["online"]:
        speak("Yes. This computer can reach the internet right now.")
    else:
        detail = f" ({state['detail']})" if state.get("detail") else ""
        speak(f"No. This computer cannot reach the internet right now{detail}.")
    return True


def handle_schedule_command(command):
    """Read back the opted-in scheduled routines and their next turn."""
    text = " ".join(str(command or "").lower().split()).strip(" ?.!")
    if text not in ("my routines", "scheduled routines", "list routines",
                    "what routines are scheduled", "what is scheduled"):
        return False
    from assistant.routines import next_run_text
    speak(next_run_text())
    return True


_STUCK_PHRASES = (
    "i'm stuck",
    "i am stuck",
    "im stuck",
    "this isn't working",
    "this is not working",
    "it isn't working",
    "it is not working",
    "why isn't it working",
    "help me with this",
)


def handle_stuck_command(command):
    """Offer help when the same request kept failing."""
    text = " ".join(str(command or "").lower().split()).strip(" ?.!")
    if text not in _STUCK_PHRASES:
        return False

    from assistant.stuck import forget_unhandled, suggestion_text
    hint = suggestion_text()
    if hint:
        speak(hint)
        # One offer per run of attempts, not the same nudge every time.
        forget_unhandled()
    else:
        speak("Tell me what you are trying to do and what happens instead, "
              "and I will take another run at it.")
    return True


def execute_command(command, auto_confirm=False):
    """
    Main command router for VAVE Version 1.2.
    Tries every fast-path handler first. Unknown commands fall through to the AI brain.
    """
    if is_quit_command(command):
        # "stop" is also how a running walkthrough is ended. The bare word
        # used to quit the assistant out from under a walkthrough, which is
        # a surprise in the middle of a guided procedure.
        text = str(command or "").strip().lower()
        if text in ("stop", "cancel"):
            from assistant.guidance import stop_active
            if stop_active():
                speak("Walkthrough stopped.")
                return True
        speak(f"Goodbye {get_setting('user_name', 'Sir')}.")
        return False

    return execute_single_command(command, auto_confirm=auto_confirm)


def execute_single_command(command, auto_confirm=False):
    """
    Routes an individual command to its appropriate handler or the AI brain.
    """
    if handle_model_switch_command(command):
        return True

    # Questions about VAVE's own record are answered from the ledger, so they
    # must not reach the brain, which would only guess.
    if handle_explain_command(command):
        return True

    if handle_failure_command(command):
        return True

    if handle_brief_command(command):
        return True

    if handle_undo_command(command):
        return True

    if handle_connection_command(command):
        return True

    if handle_schedule_command(command):
        return True

    if handle_stuck_command(command):
        return True

    if handle_settings_command(command):
        return True
        
    if check_routines(command):
        return True

    if handle_shortcut_command(command):
        return True

    if apply_shortcut(command):
        return True

    # Guided walkthroughs and folder knowledge are local and deterministic,
    # so they answer before the brain is asked to plan anything.
    from assistant.guidance import handle_guide_request
    if handle_guide_request(command):
        return True

    from assistant.folder_knowledge import handle_knowledge_request
    if handle_knowledge_request(command):
        return True

    if handle_workspace_split_command(command):
        return True

    if handle_media_command(command):
        return True

    if handle_window_snap_command(command):
        return True

    if handle_volume_command(command):
        return True

    # Notes: before app_command so "open notes" goes to notes, not browser
    if _ADD_NOTE_PATTERN.match(command):
        _record_usage("add_note", category="notes")
        add_note()
        return True

    if _READ_NOTES_PATTERN.match(command):
        _record_usage("read_notes", category="notes")
        read_notes()
        return True

    if _CLEAR_NOTES_PATTERN.match(command):
        _record_usage("clear_notes", category="notes")
        try: guard.call(clear_notes)
        except guard.ToolDenied: pass
        return True

    if handle_atomic_gui_command(command):
        return True

    if handle_read_screen_command(command):
        return True

    if handle_line_write_command(command):
        return True

    if handle_app_command(command):
        return True

    if open_website(command):
        return True

    if handle_web_interact_ai_command(command):
        return True

    if youtube_search(command):
        return True

    if google_search(command):
        return True

    # Developer Mode Commands
    if _GIT_COMMIT_PATTERN.match(command):
        push_code = "push" in command.lower()
        git_auto_commit_and_push(push=push_code)
        return True

    if _DEEP_TEST_PATTERN.match(command):
        deep_test_project()
        return True

    if _SCRAPE_IDEAS_PATTERN.match(command):
        scrape_project_ideas()
        return True

    if _SCAFFOLD_PATTERN.match(command):
        ask_ai(command, auto_confirm=True)
        return True

    # Calendar Commands
    if _CALENDAR_READ_PATTERN.match(command):
        from assistant.calendar_sync import get_upcoming_events
        response = get_upcoming_events()
        speak(response)
        return True

    if _CALENDAR_SCHEDULE_PATTERN.match(command):
        ask_ai(command, auto_confirm=True)
        return True

    # Email Commands
    if _EMAIL_SEND_PATTERN.match(command):
        ask_ai(command, auto_confirm=True)
        return True

    # Swarm & Deep Research Commands
    if _DEEP_RESEARCH_PATTERN.match(command):
        ask_ai(command, auto_confirm=True)
        return True

    if _SWARM_PATTERN.match(command):
        ask_ai(command, auto_confirm=True)
        return True

    # Coding workflows: route to the coding orchestrator, or answer cheap reads.
    if _CODING_AGENTS_PATTERN.match(command):
        _record_usage("coding_agents", category="system")
        from assistant.coding_workflow import list_coding_agents
        speak(list_coding_agents())
        return True

    if _CODING_STATS_PATTERN.match(command):
        _record_usage("coding_workflow_stats", category="system")
        from assistant.coding_workflow import coding_workflow_stats_text
        speak(coding_workflow_stats_text())
        return True

    if _CODING_WORKFLOW_PATTERN.match(command):
        _record_usage("coding_workflow", category="system")
        try:
            guard.call(run_coding_workflow, "run_coding_workflow", goal=command)
        except guard.ToolDenied:
            speak("The coding workflow is not allowed under the current safety settings.")
        return True

    # Document RAG Commands
    if _DOC_INGEST_PATTERN.match(command):
        ask_ai(command, auto_confirm=True)
        return True

    if _DOC_QUERY_PATTERN.match(command):
        ask_ai(command, auto_confirm=True)
        return True

    # Briefing Command
    if _BRIEFING_PATTERN.match(command):
        from assistant.system_tasks import provide_morning_briefing
        provide_morning_briefing()
        return True

    # Weather: "what is the weather in Hyderabad" -> get_weather(city)
    wm = _WEATHER_PATTERN.match(command)
    if wm:
        city = (wm.group("city") or wm.group("city2") or "").strip().rstrip(".")
        if city:
            _record_usage("weather", category="system")
            response = get_weather(city)
            speak(response)
            return True

    # List windows: "list windows", "what apps are running"
    if _LIST_WINDOWS_PATTERN.match(command):
        _record_usage("list_windows", category="system")
        from assistant.system_tasks import list_windows
        response = list_windows()
        speak(response)
        return True

    # System Queries & Fast Paths
    if _TIME_PATTERN.match(command):
        _record_usage("time", category="system")
        tell_time()
    elif _DATE_PATTERN.match(command):
        _record_usage("date", category="system")
        tell_date()
    elif _BATTERY_PATTERN.match(command):
        _record_usage("battery", category="system")
        tell_battery()
    elif _SCREENSHOT_PATTERN.match(command):
        _record_usage("screenshot", category="system")
        take_screenshot()
    elif _LOCK_PATTERN.match(command):
        _record_usage("lock", category="system")
        lock_laptop()
    elif _SYSTEM_SHUTDOWN_PATTERN.match(command):
        _record_usage("shutdown", category="system")
        try: guard.call(shutdown_laptop)
        except guard.ToolDenied: pass
    elif _SYSTEM_RESTART_PATTERN.match(command):
        _record_usage("restart", category="system")
        try: guard.call(restart_laptop)
        except guard.ToolDenied: pass
    else:
        # Route unrecognized commands to the local LLM brain. Remember the
        # phrasing too, so "I'm stuck" can spot a request that keeps coming
        # back even when it never reaches the AI (and so never hits the
        # task journal).
        _record_usage("ask_ai_fallback", category="ai")
        try:
            from assistant.stuck import note_unhandled
            note_unhandled(command)
        except Exception:
            pass
        ask_ai(command, auto_confirm=auto_confirm)

    return True
