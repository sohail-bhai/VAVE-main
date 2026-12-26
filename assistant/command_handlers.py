"""The phrase handlers: names, settings, volume, apps and the web.

Moved out of commands.py as-is: what one line does when it is about this
machine or the settings rather than a task. Everything they reach back for -
the settings, the speakers, the volume controls, the browser, the app
launchers, the number reader - goes through the commands namespace at call
time, so tests patching assistant.commands.<name> see exactly the calls they
always did; commands re-exports every name here so its callers do not change
at all.
"""
from __future__ import annotations

import logging
logger = logging.getLogger(__name__)

import re
import urllib.parse

# commands re-exports these names at the bottom of its module, so the
# import must be lazy (deferred to first attribute access) to avoid a
# circular dependency at module load time. Calls into it go through this
# namespace at call time, so tests patching assistant.commands.<name> keep
# working.
class _LazyModule:
    def __init__(self, module_name):
        self._module_name = module_name
        self._mod = None
    def __getattr__(self, name):
        if self._mod is None:
            import importlib
            self._mod = importlib.import_module(self._module_name)
        return getattr(self._mod, name)


commands = _LazyModule("assistant.commands")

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

    commands.update_setting("user_name", new_name)
    commands.speak(f"Okay, I will call you {new_name}.")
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

    commands.update_setting("assistant_name", new_name)
    commands.speak(f"Okay, my name is now {new_name}.")
    return True

def handle_settings_command(command):
    if change_user_name(command):
        return True

    if change_assistant_name(command):
        return True

    if "what is my name" in command:
        commands.speak(f"Your name is {commands.get_setting('user_name', 'Sir')}.")
        return True

    if "what is your name" in command:
        commands.speak(f"My name is {commands.get_setting('assistant_name')}.")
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
        return str(commands.get_setting(key, "") or "")

    def _guard_switch(candidate):
        from assistant import cloud_brain
        from assistant.model_selection import check_local_model_eligibility
        if cloud_brain.is_cloud_model(candidate):
            return True, ""
        verdict = check_local_model_eligibility(candidate, purpose="text")
        return bool(verdict["eligible"]), str(verdict.get("reason") or "")

    if "switch to high performance" in command or "switch to deep" in command:
        model = tier("llm_model_deep")
        if not model:
            commands.speak("No deep model is configured yet, so I kept the current one.")
            return True
        ok, why = _guard_switch(model)
        if not ok:
            commands.speak(f"I cannot switch to {model}: {why}.")
            return True
        commands.update_setting("llm_model", model)
        commands.speak(f"Switched to deep reasoning model ({model}).")
        return True

    if "switch to smart" in command:
        model = tier("llm_model_smart")
        if not model:
            commands.speak("No smart model is configured yet, so I kept the current one.")
            return True
        ok, why = _guard_switch(model)
        if not ok:
            commands.speak(f"I cannot switch to {model}: {why}.")
            return True
        commands.update_setting("llm_model", model)
        commands.speak(f"Switched to smart model ({model}).")
        return True

    if "switch to normal mode" in command or "switch to fast" in command:
        model = tier("llm_model_fast")
        if not model:
            commands.speak("No fast model is configured yet, so I kept the current one.")
            return True
        ok, why = _guard_switch(model)
        if not ok:
            commands.speak(f"I cannot switch to {model}: {why}.")
            return True
        commands.update_setting("llm_model", model)
        commands.speak(f"Switched to fast model ({model}).")
        return True

    if "switch to auto" in command or "auto mode" in command:
        commands.update_setting("llm_model", "")
        commands.speak("Auto mode enabled. I will pick the right model for each task.")
        return True

    if "switch model" in command or "change model" in command:
        command_parts = command.replace("change model to", "switch model").split("switch model")
        if len(command_parts) > 1:
            new_model = command_parts[1].strip()
            if new_model:
                ok, why = _guard_switch(new_model)
                if not ok:
                    commands.speak(f"I cannot switch to {new_model}: {why}.")
                    return True
                commands.update_setting("llm_model", new_model)
                commands.speak(f"Switched to model: {new_model}")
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
        commands.set_volume(int(amount_match.group(1)))
        return True

    up_match = re.match(
        r"^(?:please\s+)?(?:turn\s+(?:the\s+)?volume\s+up|"
        r"turn\s+(?:the\s+|it\s+|that\s+)?up|volume\s+up|"
        r"(?:increase|raise)\s+(?:the\s+)?volume)"
        r"(?:\s+(?:by\s+)?(\d{1,3}))?\s*[.!?]?\s*$",
        text, re.IGNORECASE)
    if up_match:
        amount = commands.extract_number(up_match.group(0))
        default_step = int(commands.get_setting("default_volume_step", 5))
        commands.change_volume_by(amount if amount is not None else default_step)
        return True

    down_match = re.match(
        r"^(?:please\s+)?(?:turn\s+(?:the\s+)?volume\s+down|"
        r"turn\s+(?:the\s+|it\s+|that\s+)?down|volume\s+down|"
        r"(?:decrease|lower)\s+(?:the\s+)?volume)"
        r"(?:\s+(?:by\s+)?(\d{1,3}))?\s*[.!?]?\s*$",
        text, re.IGNORECASE)
    if down_match:
        amount = commands.extract_number(down_match.group(0))
        default_step = int(commands.get_setting("default_volume_step", 5))
        commands.change_volume_by(-(amount if amount is not None else default_step))
        return True

    if re.match(r"^(?:please\s+)?(?:mute|unmute)(?:\s+(?:the\s+)?volume)?"
                r"\s*[.!?]?\s*$", text, re.IGNORECASE):
        commands.mute_volume()
        return True

    return False

def _open_url_safely(url, label):
    """Open URL through webbrowser without falsely reporting success on failure."""
    try:
        opened = commands.webbrowser.open(url)
    except Exception as error:
        logger.warning("Failed to open %s (%s): %s", label, url, error)
        commands.speak(f"I couldn't open {label}.")
        return False
    if opened is False:
        commands.speak(f"I couldn't open {label}.")
        return False
    return True


def open_website(command):
    command_lower = command.lower().strip()
    websites = commands.get_setting("websites", {})

    for site_name, url in websites.items():
        for prefix in ["open ", "launch ", "start "]:
            if command_lower == f"{prefix}{site_name.lower()}" or command_lower == f"{prefix}{site_name.lower()} please":
                if _open_url_safely(url, site_name):
                    commands.speak(f"Opening {site_name}")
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
                commands.open_app(app_name)
                return True

    # Generic "open <target>" routing through smart launcher
    # Only fires for short, simple app names (1-3 words). Longer phrases go to AI.
    if command_lower.startswith("open "):
        target = command_lower[5:].strip()
        reserved = {
            "notes", "my notes", "file", "the door", "link", "a", "an", "the",
            "it", "that", "this", "them", "those", "same", "other", "previous",
        }
        action_words = (
            "read", "write", "type", "check", "find", "search", "click",
            "tell", "summarize", "copy", "my", "a ", "an ", "the ",
            "that ", "this ", "previous ", "other ",
        )
        target_words = target.split()
        # Only handle if it looks like an app name: short, no sentence structure
        if (target
                and target not in reserved
                and len(target_words) <= 3
                and not any(target.startswith(w) for w in action_words)
                and not any(c in target for c in ["?", "!", ","])):
            commands.open_app(target)
            return True


    # Generic "close <target>" or "kill <target>"
    if command_lower.startswith("close ") or command_lower.startswith("kill "):
        target = command_lower.split(" ", 1)[1].strip()
        reserved = {
            "notes", "my notes", "file", "the door", "switch", "all",
            "it", "that", "this", "them", "those", "previous", "other",
        }
        if target and target not in reserved and not target.startswith(("the previous ", "the other ", "that ", "this ")):
            commands.close_app(target)
            return True

    return False

_LOCAL_SEARCH_HINT = re.compile(
    r"\b(?:my\s+)?(?:files?|folders?|director(?:y|ies)|downloads?|documents?|"
    r"drive|emails?|gmail|inbox|notes?|clipboard|memory|memories|projects?|"
    r"codebase|repo|local|computer|pc|laptop)\b",
    re.IGNORECASE,
)


def google_search(command):
    query = ""

    if command.startswith("search google for "):
        query = command[len("search google for "):].strip()
    elif command.startswith("google search "):
        query = command[len("google search "):].strip()
    elif command.startswith("search "):
        candidate = command[len("search "):].strip()
        # Avoid hijacking local/personal searches ("search my files for notes")
        # to a public web search engine.
        if candidate and not _LOCAL_SEARCH_HINT.search(candidate):
            query = candidate

    if query:
        encoded_query = urllib.parse.quote_plus(query)
        if _open_url_safely(f"https://www.google.com/search?q={encoded_query}", f"Google search for {query}"):
            commands.speak(f"Searching Google for {query}")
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
        encoded_query = urllib.parse.quote_plus(query)
        if _open_url_safely(f"https://www.youtube.com/results?search_query={encoded_query}", f"YouTube search for {query}"):
            commands.speak(f"Searching YouTube for {query}")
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
        commands.ask_ai(command, auto_confirm=True)
        return True
    return False

def confirm_action(question):
    commands.speak(question)
    commands.speak("Say yes to confirm or no to cancel.")

    answer = commands.listen()

    # One affirmative list shared with the approval broker, so "confirm"
    # and "proceed" mean go no matter which asker asked.
    from assistant.confirm import is_affirmative
    if is_affirmative(answer):
        return True

    commands.speak("Cancelled.")
    return False
