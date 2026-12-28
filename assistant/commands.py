import re
import logging
import webbrowser
import urllib.parse

logger = logging.getLogger(__name__)

_last_command = ""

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


_DRY_RUN_ENABLE_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:enable|turn\s+on|start)\s+(?:dry[ -]?run|rehearsal)\s+mode\s*[.!?]?\s*$",
    re.IGNORECASE,
)
_DRY_RUN_DISABLE_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:disable|turn\s+off|stop)\s+(?:dry[ -]?run|rehearsal)\s+mode\s*[.!?]?\s*$",
    re.IGNORECASE,
)
_DRY_RUN_STATUS_PATTERN = re.compile(
    r"^\s*(?:is\s+)?(?:dry[ -]?run|rehearsal)\s+mode(?:\s+enabled|\s+on)?\s*[.!?]?\s*$",
    re.IGNORECASE,
)
_DRY_RUN_REQUEST_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:rehearse|dry[ -]?run|simulate|preview)\s+(.+?)\s*$",
    re.IGNORECASE,
)


_NEGATED_OR_META_VOICE = re.compile(
    r"^\s*(?:don['’]?t|do\s+not|never|how\s+do\s+i|how\s+to|how\s+can\s+i|"
    r"explain|what\s+happens|why\s+would|if\s+i|can\s+you\s+explain)\b",
    re.IGNORECASE,
)
_VOICE_INTERRUPT_PATTERN = re.compile(
    r"^\s*(?:stop\s+(?:speaking|talking)(?:\s+for\s+now)?|be\s+silent|hush|shush)\s*[.!?]?\s*$",
    re.IGNORECASE,
)
_SPEECH_OFF_PATTERN = re.compile(
    r"^\s*(?:(?:disable|turn\s+off|mute)\s+(?:your\s+)?(?:speech(?:\s+output)?|voice(?:\s+(?:output|replies|responses))?)"
    r"|reply\s+in\s+text\s+only|text\s+only(?:\s+mode)?"
    r"|keep\s+listening\s+(?:but\s+)?(?:don['’]?t|do\s+not)\s+(?:speak|talk)"
    r"|(?:stop\s+(?:talking|speaking)|don['’]?t\s+(?:speak|talk))\s+(?:but\s+)?keep\s+listening)\s*[.!?]?\s*$",
    re.IGNORECASE,
)
_SPEECH_ON_PATTERN = re.compile(
    r"^\s*(?:(?:enable|turn\s+on|unmute)\s+(?:your\s+)?(?:speech(?:\s+output)?|voice(?:\s+(?:output|replies|responses))?)"
    r"|turn\s+(?:your\s+)?voice\s+back\s+on)\s*[.!?]?\s*$",
    re.IGNORECASE,
)
_MIC_OFF_PATTERN = re.compile(
    r"^\s*(?:(?:mute|disable|turn\s+off)\s+(?:(?:the|your)\s+)?(?:mic|microphone|voice\s+input)"
    r"|stop\s+listening)\s*[.!?]?\s*$",
    re.IGNORECASE,
)
_MIC_ON_PATTERN = re.compile(
    r"^\s*(?:(?:unmute|enable|turn\s+on)\s+(?:(?:the|your)\s+)?(?:mic|microphone|voice\s+input)"
    r"|start\s+listening\s+again)\s*[.!?]?\s*$",
    re.IGNORECASE,
)
_BOTH_VOICE_OFF_PATTERN = re.compile(
    r"^\s*(?:disable|turn\s+off|mute)\s+(?:both\s+)?(?:(?:your\s+)?(?:mic|microphone|voice\s+input)\s+and\s+(?:your\s+)?(?:speech(?:\s+output)?|voice(?:\s+output)?)"
    r"|(?:your\s+)?(?:speech(?:\s+output)?|voice(?:\s+output)?)\s+and\s+(?:your\s+)?(?:mic|microphone|voice\s+input))\s*[.!?]?\s*$",
    re.IGNORECASE,
)
_BOTH_VOICE_ON_PATTERN = re.compile(
    r"^\s*(?:enable|turn\s+on|unmute)\s+(?:both\s+)?(?:(?:your\s+)?(?:mic|microphone|voice\s+input)\s+and\s+(?:your\s+)?(?:speech(?:\s+output)?|voice(?:\s+output)?)"
    r"|(?:your\s+)?(?:speech(?:\s+output)?|voice(?:\s+output)?)\s+and\s+(?:your\s+)?(?:mic|microphone|voice\s+input))\s*[.!?]?\s*$",
    re.IGNORECASE,
)
_VOICE_STATUS_PATTERN = re.compile(
    r"^\s*(?:(?:are\s+you\s+listening|is\s+(?:the|your)\s+(?:mic|microphone)\s+(?:on|enabled|muted)|"
    r"are\s+(?:voice|speech)\s+(?:responses|replies|output)\s+(?:on|enabled|off)|"
    r"is\s+(?:speech|voice(?:\s+output)?)\s+(?:on|enabled|off))"
    r"|(?:don['’]?t\s+change\s+anything[.!]?\s+)?(?:tell\s+me|show|what\s+are)\s+(?:the\s+|my\s+)?current\s+settings)\s*[.!?]?\s*$",
    re.IGNORECASE,
)
_SPEAK_NORMAL_PATTERN = re.compile(
    r"^\s*(?:speak|talk)\s+normally(?:\s+again)?\s*[.!?]?\s*$",
    re.IGNORECASE,
)


def _current_voice_settings_reply() -> str:
    mic_muted = get_setting("microphone_muted", False) is True
    speech_on = get_setting("speech_enabled", True) is not False
    from assistant import personality
    style, _serious = personality.preferences()
    mic_txt = "off (muted)" if mic_muted else "enabled"
    speech_txt = "on" if speech_on else "off"
    note = " (temporary quiet mode active)" if style == "quiet" and speech_on else ""
    return f"Microphone is {mic_txt}. Voice replies are {speech_txt}{note}. Conversation style is {style}."


def _handle_voice_speech_control(command):
    """Classify local voice/speech runtime controls without conflating system volume."""
    text = str(command or "").strip()
    if not text:
        return None
    if _VOICE_STATUS_PATTERN.match(text):
        return ("status", _current_voice_settings_reply())
    if _NEGATED_OR_META_VOICE.match(text):
        return None
    if _BOTH_VOICE_OFF_PATTERN.match(text):
        return ("both", ("disable_speech_output", "disable_voice_input"))
    if _BOTH_VOICE_ON_PATTERN.match(text):
        return ("both", ("enable_voice_input", "enable_speech_output"))
    if _SPEECH_OFF_PATTERN.match(text):
        return ("tool", "disable_speech_output")
    if _SPEECH_ON_PATTERN.match(text):
        return ("tool", "enable_speech_output")
    if _MIC_OFF_PATTERN.match(text):
        return ("tool", "disable_voice_input")
    if _MIC_ON_PATTERN.match(text):
        return ("tool", "enable_voice_input")
    return None


def _handle_dry_run_control(command):
    """Handle persistent toggle/status commands. None means not a control."""
    if _DRY_RUN_ENABLE_PATTERN.match(command):
        update_setting("dry_run_enabled", True)
        speak("Dry run mode enabled. Consequential actions will be simulated.")
        return True
    if _DRY_RUN_DISABLE_PATTERN.match(command):
        update_setting("dry_run_enabled", False)
        speak("Dry run mode disabled. Normal guarded execution is restored.")
        return True
    if _DRY_RUN_STATUS_PATTERN.match(command):
        enabled = guard.dry_run_active()
        speak(f"Dry run mode is {'enabled' if enabled else 'disabled'}.")
        return True
    return None

def _record_usage(pattern_name: str, category: str = "general"):
    """Records recognized command patterns for usage frequency and personalization."""
    try:
        from assistant.control.service import get_control_plane
        plane = get_control_plane()
        if hasattr(plane, "store") and hasattr(plane.store, "record_command_usage"):
            plane.store.record_command_usage(pattern_name, category)
    except Exception:
        logger.debug("Best-effort step failed; continuing.", exc_info=True)


def extract_number(command):
    match = re.search(r"\d+", command)
    if match:
        return int(match.group())
    return None

# A name change is an instruction, never a question that happens to contain
# "my name is" ("do you know what my name is?" used to rename the user).
from assistant.commands_desktop import (  # noqa: E402, F401
    _ATOMIC_INTENTS,
    _ATOMIC_PATTERNS,
    _CLICK_PATTERNS,
    _CLOSE_PATTERNS,
    _COMPOUND_TYPING_MARKERS,
    _FOCUSED_WINDOW_WORDS,
    _LEADING_DETERMINERS,
    _MEDIA_PATTERNS,
    _SNAP_PATTERNS,
    _SPLIT_PATTERNS,
    _UNNAMED_CLICK_TARGETS,
    _atomic_keystroke_intent,
    _click_target,
    _close_window_intent,
    _literal_to_type,
    handle_atomic_gui_command,
    handle_line_write_command,
    handle_media_command,
    handle_netflix_profile_command,
    handle_read_screen_command,
    handle_window_snap_command,
    handle_workspace_split_command,
)
from assistant.commands_system import (  # noqa: E402, F401
    _BRIEF_PHRASES,
    _CONNECTION_PHRASES,
    _DIGEST_PHRASES,
    _EXPLAIN_PATTERNS,
    _FAILURE_PHRASES,
    _STUCK_PHRASES,
    _UNDO_PHRASES,
    handle_brief_command,
    handle_clipboard_history_command,
    handle_connection_command,
    handle_explain_command,
    handle_failure_command,
    handle_focus_command,
    handle_schedule_command,
    handle_stuck_command,
    handle_undo_command,
)

__all__ = [
    "_ATOMIC_INTENTS",
    "_ATOMIC_PATTERNS",
    "_BRIEF_PHRASES",
    "_CLICK_PATTERNS",
    "_CLOSE_PATTERNS",
    "_COMPOUND_TYPING_MARKERS",
    "_CONNECTION_PHRASES",
    "_DIGEST_PHRASES",
    "_EXPLAIN_PATTERNS",
    "_FAILURE_PHRASES",
    "_FOCUSED_WINDOW_WORDS",
    "_LEADING_DETERMINERS",
    "_MEDIA_PATTERNS",
    "_SNAP_PATTERNS",
    "_SPLIT_PATTERNS",
    "_STUCK_PHRASES",
    "_UNDO_PHRASES",
    "_UNNAMED_CLICK_TARGETS",
    "_atomic_keystroke_intent",
    "_click_target",
    "_close_window_intent",
    "_literal_to_type",
    "apply_shortcut",
    "ask_ai",
    "change_assistant_name",
    "change_user_name",
    "check_routines",
    "confirm_action",
    "deep_test_project",
    "execute_command",
    "execute_single_command",
    "extract_number",
    "git_auto_commit_and_push",
    "google_search",
    "handle_app_command",
    "handle_atomic_gui_command",
    "handle_brief_command",
    "handle_clipboard_history_command",
    "handle_connection_command",
    "handle_explain_command",
    "handle_failure_command",
    "handle_focus_command",
    "handle_line_write_command",
    "handle_media_command",
    "handle_model_switch_command",
    "handle_read_screen_command",
    "handle_schedule_command",
    "handle_settings_command",
    "handle_shortcut_command",
    "handle_stuck_command",
    "handle_undo_command",
    "handle_volume_command",
    "handle_web_interact_ai_command",
    "handle_window_snap_command",
    "handle_workspace_split_command",
    "is_quit_command",
    "open_website",
    "run_coding_workflow",
    "scaffold_code",
    "scrape_project_ideas",
    "youtube_search",
]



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
    r"(?:\s+(?:yourself|alina|jarvis|vave|the\s+assistant))?"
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
from assistant.model_router import FILLER_WORDS as _FILLER_WORDS

# The same words the complexity classifier refuses to count as steps, seen
# from the other side: stripped off the front of what was said so the phrase
# patterns below - all anchored at the start - can hear the request under
# the conversation around it. Typed "what time is it" answered instantly
# while the same question said as "hey, wait, what time is it?" sat through
# a model turn; the filler was the whole difference.
_FILLER_LEAD = re.compile(
    r"^(?:(?:%s)[\s,.:;!?\"'-]+)+" % "|".join(_FILLER_WORDS),
    re.IGNORECASE)


def _trim_request(command):
    """The request under the conversation around it.

    Only the front is touched, and only words that carry no meaning of
    their own - and when the trim would leave nothing, nothing is trimmed:
    "thanks" on its own is still a sentence. The model fallthrough keeps
    the words as the user said them, so a request like "wait 5 minutes"
    loses nothing even though "wait" is on the list.
    """
    text = str(command or "").strip()
    trimmed = _FILLER_LEAD.sub("", text).strip()
    return trimmed or text


def _aggregate_actions(actions, handled: bool):
    """Collapse one step's guard-recorded tool outcomes into its effect.

    The first stopping status (failed/blocked/approval/cancelled/
    uncertain/unsupported) decides the step; otherwise the step is a
    reported success — verified only if some action was independently
    confirmed. No recorded actions means the handler acted outside the
    guard path: handled, but evidence-free (None here, synthesised by
    ``CommandOutcome.effective_result``).
    """
    from assistant.execution_result import (
        ActionResult, ActionStatus, STOP_STATUSES, Verification)

    if not actions:
        return None
    for action in actions:
        if action.status in STOP_STATUSES:
            return action
    if any(a.status is ActionStatus.DRY_RUN for a in actions) and not any(
            a.status is ActionStatus.SUCCEEDED for a in actions):
        # Rehearsal only: nothing executed, so nothing succeeded.
        return next(a for a in actions
                    if a.status is ActionStatus.DRY_RUN)
    last = actions[-1]
    verification = (Verification.VERIFIED
                    if any(a.verification is Verification.VERIFIED for a in actions)
                    else Verification.REPORTED)
    return ActionResult(ActionStatus.SUCCEEDED, tool=last.tool,
                        summary=last.summary, detail=last.detail,
                        verification=verification)


def execute_single_command_detailed(command, auto_confirm=False, as_said=None):
    """``execute_single_command`` plus its canonical effect outcome.

    Runs the identical routing; additionally captures the guard action
    sink so callers can tell a failed/blocked/cancelled effect from a
    merely handled command (Phase 2C WP3). Exceptions propagate
    exactly as before (the controller owns them).
    """
    from assistant.execution_result import ActionResult, ActionStatus, CommandOutcome

    try:
        with call_context.action_sink_scope() as sink:
            handled = execute_single_command(
                command, auto_confirm=auto_confirm, as_said=as_said)
            actions = list(sink)
    except _QuitRoutine:
        # A routine step quit the conversation; the legacy boolean used to
        # swallow this (returning "not handled"), Phase 2C closure honors it.
        return CommandOutcome(
            handled=True, should_continue=False,
            result=ActionResult(ActionStatus.SUCCEEDED, tool="quit",
                                summary="routine step quit by user"))
    return CommandOutcome(handled=bool(handled),
                          result=_aggregate_actions(actions, bool(handled)))


def execute_command_detailed(command, auto_confirm=False):
    """Main command router (Phase 2C WP3/WP4).

    Same recognition, same spoken replies, same branches as the legacy
    ``execute_command``. What changes is outcome honesty:

    - ``handled`` (recognition) is reported separately from effect.
    - ``should_continue`` is the controller lifecycle flag and is set
      False ONLY by an explicit quit command — a failed chain no longer
      masquerades as "stop listening" (it never did in practice, since
      steps returned True; now that guarantee is structural).
    - Dependent chains (``split_chain`` semantics: "then"/"and then"/";")
      stop at the first step whose effect is failed, blocked,
      approval-held, cancelled, uncertain, or unsupported; remaining
      steps are NOT_ATTEMPTED and never run. There is no independent-step
      form in ``split_chain``, so no continuation exception exists.
    - Learned-routine recording still happens here (WP5 gates it on
      recorded effect success).
    """
    from assistant.execution_result import (
        ActionResult, ActionStatus, CommandOutcome, STOP_STATUSES,
        chain_outcome)

    global _last_command
    as_said = str(command or "").strip()
    from assistant.identity import addressed_request
    request = addressed_request(as_said)
    if as_said and not request:
        speak("I'm listening.")
        return CommandOutcome(handled=True)
    command = _trim_request(request)

    controlled = _handle_dry_run_control(command)
    if controlled is not None:
        return CommandOutcome(handled=True)

    rehearsal = _DRY_RUN_REQUEST_PATTERN.match(command)
    if rehearsal:
        request = rehearsal.group(1).strip()
        if request.lower() in ("that", "this", "the last command"):
            request = _last_command
        if not request:
            speak("There is no earlier command to rehearse yet.")
            return CommandOutcome(handled=True)
        token = call_context.set_dry_run(True)
        try:
            speak("Dry run. I will plan this without taking consequential action.")
            return execute_single_command_detailed(request, auto_confirm=True)
        finally:
            call_context.reset_dry_run(token)

    if _VOICE_INTERRUPT_PATTERN.match(command):
        from assistant.speech import interrupt_speech
        interrupt_speech()
        return CommandOutcome(handled=True)

    if _SPEAK_NORMAL_PATTERN.match(command):
        from assistant import personality
        if not guard.dry_run_active():
            reply = personality.switch("talk normally") or "Back to your usual style."
            if get_setting("speech_enabled", True) is False:
                reply = f"{reply} Voice replies are still off — say 'enable speech output' to turn them back on."
            speak(reply)
            return CommandOutcome(handled=True)

    from assistant import personality
    if not guard.dry_run_active():
        reply = personality.switch(command)
        if reply:
            if personality.preferences()[0] == "quiet":
                from assistant.speech import interrupt_speech
                interrupt_speech()
            speak(reply)
            return CommandOutcome(handled=True)

    if is_quit_command(command):
        # "stop" / "cancel" can end a walkthrough or cancel a live paused task.
        # Ending the entire assistant session while one is waiting surprises the user.
        text = str(command or "").strip().lower()
        if text in ("stop", "cancel"):
            from assistant.guidance import stop_active
            if stop_active():
                speak("Walkthrough stopped.")
                return CommandOutcome(handled=True)
            from assistant.netflix_task import handle_cancel, paused_tasks
            if any(not row.get("expired") for row in paused_tasks()):
                if handle_cancel("cancel the paused task", speak):
                    return CommandOutcome(handled=True)
        speak(f"Goodbye {get_setting('user_name', 'Sir')}.")
        return CommandOutcome(
            handled=True, should_continue=False,
            result=ActionResult(ActionStatus.SUCCEEDED, tool="quit",
                                summary="conversation ended by user"))

    # A scenario describes the entire chain. Splitting it would turn the
    # clause after "then" into an independently executable command.
    if re.match(r"^(?:imagine|suppose)\b", command, re.I):
        ask_ai(command, auto_confirm=auto_confirm)
        return CommandOutcome(handled=True)

    _last_command = command
    from assistant.command_chain import split_chain
    steps = split_chain(command)
    if len(steps) > 1:
        # A compound Netflix request ("open Netflix and open my profile and
        # then play a new movie") is one verified task, not a chain: split
        # on "then" and the playback half reaches the model alone. Matching
        # is side-effect free; the handler re-checks origin and platform.
        from assistant.netflix_task import profile_command_match
        if profile_command_match(command) is not None:
            steps = [command]
    if len(steps) > 1:
        # A sentence that asks for two actions: run each step through the
        # normal router so a step with a fast path never reaches the model.
        # Dependent-step policy (WP4): stop at the first non-success
        # effect; the rest are NOT_ATTEMPTED, never executed.
        effects = []
        quit_seen = False
        for step in steps:
            outcome = execute_single_command_detailed(
                step, auto_confirm=auto_confirm)
            effects.append(outcome.effective_result)
            if not outcome.should_continue:
                quit_seen = True
                break
            if outcome.effective_result.status in STOP_STATUSES:
                break
        while len(effects) < len(steps):
            effects.append(ActionResult(ActionStatus.NOT_ATTEMPTED,
                                        tool=steps[len(effects)]))
        outcome = chain_outcome(effects)
        if quit_seen:
            outcome = CommandOutcome(handled=outcome.handled,
                                     result=outcome.result,
                                     steps=outcome.steps,
                                     should_continue=False)
        if outcome.ok:
            try:
                from assistant import learned_routines
                if learned_routines.record(as_said or command, steps,
                                           outcomes=effects):
                    speak("You run that sequence often. Say 'save this routine' "
                          "to make it one command.")
            except Exception:
                logger.debug("Learned routine check skipped", exc_info=True)
        return outcome
    return execute_single_command_detailed(command, auto_confirm=auto_confirm,
                                           as_said=as_said)


def handle_reminder_command(command: str) -> bool:
    """Deterministic local reminder commands: create, list, cancel (WP-3F.3, 3F.3-04)."""
    import re
    import time
    from assistant import reminders

    raw = str(command or "").strip()
    if not raw:
        return False
    low = raw.lower().rstrip(".!?")

    if low in ("list reminders", "show reminders", "my reminders", "/reminders", "reminders"):
        items = reminders.pending("local")
        if not items:
            speak("You have no upcoming local reminders.")
            return True
        lines = []
        for item in items[:10]:
            stamp = time.strftime("%a %H:%M", time.localtime(float(item.get("fire_at", 0))))
            daily = " (daily)" if item.get("repeat") == "daily" else ""
            lines.append(f"[{item['id']}] {stamp}{daily}: {item.get('text', '')}")
        speak("Upcoming reminders: " + "; ".join(lines))
        return True

    cancel_match = re.match(r"^(?:cancel|delete|remove)\s+reminder\s+(\S+)$", raw, flags=re.IGNORECASE)
    if not cancel_match:
        cancel_match = re.match(r"^/remind\s+cancel\s+(\S+)$", raw, flags=re.IGNORECASE)
    if cancel_match:
        rid = cancel_match.group(1).strip()
        removed = reminders.cancel(rid, chat_id="local")
        if removed is None:
            speak(f"Could not cancel reminder {rid} (not found or store unavailable).")
        else:
            speak(f"Cancelled reminder {rid}: {removed.get('text', '')}")
        return True

    if low.startswith("/remind ") or low.startswith("remind me"):
        body = (raw.split(" ", 1)[1].strip()
                if low.startswith("/remind ")
                else re.sub(r"^remind me (to |that )?", "", raw, flags=re.IGNORECASE).strip())
        when, what = reminders.parse_when(body)
        if when is None or not what:
            speak("Tell me when and what, like: remind me in 20 minutes stretch.")
            return True
        entry = reminders.add("local", what, when, source="local")
        if entry is None:
            speak("I could not save that reminder right now.")
            return True
        stamp = time.strftime("%a %H:%M", time.localtime(float(entry["fire_at"])))
        daily = " every day" if entry.get("repeat") == "daily" else ""
        speak(f"Reminder set for {stamp}{daily}: {entry['text']} (id {entry['id']}).")
        return True

    return False


def execute_command(command, auto_confirm=False):
    """
    Main command router for VAVE Version 1.2.
    Tries every fast-path handler first. Unknown commands fall through to the AI brain.

    Return contract (unchanged): True means "keep the conversation
    going"; False means the user explicitly quit. Effect success is
    available via ``execute_command_detailed`` — it is NOT encoded in
    this boolean (Phase 2C).
    """
    return execute_command_detailed(command, auto_confirm=auto_confirm).should_continue


def execute_single_command(command, auto_confirm=False, as_said=None):
    """
    Routes an individual command to its appropriate handler or the AI brain.

    `as_said` is the request as the user spoke it, for the model fallthrough:
    the trim is for the patterns, and a request like "wait 5 minutes" must
    reach the brain whole.
    """
    original = command if as_said is None else as_said
    command = _trim_request(command)

    from assistant.file_summary import summary_source

    if summary_source(original) or summary_source(command):
        from assistant.ai_brain import run_task_step

        result = run_task_step(original if summary_source(original) else command)
        speak(result["output"] if isinstance(result, dict) else result)
        return True

    if guard.dry_run_active():
        ask_ai(command, auto_confirm=True)
        return True

    voice_control = _handle_voice_speech_control(command)
    if voice_control:
        kind, payload = voice_control
        if kind == "status":
            speak(payload)
            return True
        from assistant import system_tasks
        tools = payload if kind == "both" else (payload,)
        replies = []
        for tool_name in tools:
            try:
                replies.append(str(guard.call(getattr(system_tasks, tool_name), tool_name)))
            except guard.ToolDenied:
                replies.append("That voice setting was not changed.")
        speak(" ".join(r for r in replies if r))
        return True

    # While teaching, commands are part of the demonstration.
    from assistant.walkthrough_teach import handle_teach_command
    if handle_teach_command(command):
        return True

    from assistant.point_choice import answer_point_choice
    if answer_point_choice(command):
        return True

    from assistant.guidance import active_session, handle_guide_request, handle_point_request
    if command.casefold().rstrip(".!?") == "continue" and active_session() is not None:
        if handle_guide_request(command):
            return True

    from assistant.netflix_task import handle_cancel, handle_continue
    if handle_continue(command, speak) or handle_cancel(command, speak):
        return True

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

    if handle_reminder_command(command):
        return True

    if handle_stuck_command(command):
        return True

    if handle_settings_command(command):
        return True

    from assistant.workspace_start import handle_workspace_command
    if handle_workspace_command(command):
        return True
        
    if check_routines(command):
        return True

    if handle_shortcut_command(command):
        return True

    if apply_shortcut(command):
        return True

    if handle_focus_command(command):
        return True

    if handle_clipboard_history_command(command):
        return True

    # A how-to that names an app VAVE can open itself is asked about first:
    # "how do i open notepad" should not start a loosely matched walkthrough
    # or a model plan before the person has chosen point-it-out or do-it.
    from assistant.point_choice import offer_point_choice
    if offer_point_choice(command):
        return True

    # Guided walkthroughs and folder knowledge are local and deterministic,
    # so they answer before the brain is asked to plan anything.
    if handle_point_request(command) or handle_guide_request(command):
        return True

    from assistant.folder_knowledge import handle_knowledge_request
    if handle_knowledge_request(command):
        return True

    from assistant.downloads_inbox import handle_downloads_command
    if handle_downloads_command(command):
        return True

    if handle_workspace_split_command(command):
        return True

    if handle_media_command(command):
        return True

    if handle_window_snap_command(command):
        return True

    if handle_volume_command(command):
        return True

    if handle_netflix_profile_command(command):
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
        except guard.ToolDenied:
            # Silence here looked like a command that was never heard. The
            # person needs to know VAVE understood and the policy said no.
            speak("Clearing your notes is not allowed under the current "
                  "safety settings.")
        return True

    if handle_atomic_gui_command(command):
        return True

    if handle_read_screen_command(command):
        return True

    if handle_line_write_command(command):
        return True

    if open_website(command):
        return True

    if handle_app_command(command):
        return True

    if handle_web_interact_ai_command(command):
        return True

    if youtube_search(command):
        return True

    if google_search(command):
        return True

    # Developer Mode Commands (routed through guard.call so unattended origins
    # such as routine/mobile cannot bypass safety policy).
    if _GIT_COMMIT_PATTERN.match(command):
        push_code = "push" in command.lower()
        try:
            guard.call(git_auto_commit_and_push, "git_auto_commit_and_push", push=push_code)
        except guard.ToolDenied:
            speak("Git commit and push is not allowed under the current safety settings.")
        return True

    if _DEEP_TEST_PATTERN.match(command):
        try:
            guard.call(deep_test_project, "deep_test_project")
        except guard.ToolDenied:
            speak("Running the deep test workflow is not allowed under the current safety settings.")
        return True

    if _SCRAPE_IDEAS_PATTERN.match(command):
        try:
            guard.call(scrape_project_ideas, "scrape_project_ideas")
        except guard.ToolDenied:
            speak("Scraping project ideas is not allowed under the current safety settings.")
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
        try:
            guard.call(take_screenshot, "take_screenshot")
        except guard.ToolDenied:
            speak("Taking a screenshot is not allowed under the current safety settings.")
    elif _LOCK_PATTERN.match(command):
        _record_usage("lock", category="system")
        try:
            guard.call(lock_laptop, "lock_laptop")
        except guard.ToolDenied:
            speak("Locking the laptop is not allowed under the current safety settings.")
    elif _SYSTEM_SHUTDOWN_PATTERN.match(command):
        _record_usage("shutdown", category="system")
        try: guard.call(shutdown_laptop)
        except guard.ToolDenied:
            speak("Shutting down is not allowed under the current safety "
                  "settings.")
    elif _SYSTEM_RESTART_PATTERN.match(command):
        _record_usage("restart", category="system")
        try: guard.call(restart_laptop)
        except guard.ToolDenied:
            speak("Restarting is not allowed under the current safety "
                  "settings.")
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
            logger.debug("Best-effort step failed; continuing.", exc_info=True)
        # The model hears the request as it was said - filler and all - since
        # nothing here matched it; the trim is for the patterns, not for it.
        ask_ai(original, auto_confirm=auto_confirm)

    return True


# --- Re-exports ----------------------------------------------------------
# The handlers, the routines and the shortcuts live in their own modules now
# (moved out as-is). Every name below still resolves from here, and those
# modules reach back through this namespace at call time for the settings,
# the speakers and the dispatcher, so tests patching assistant.commands.<name>
# see exactly the calls they always did.
from assistant.command_handlers import (  # noqa: E402,F401
    _ASSISTANT_NAME_CHANGE_PATTERN,
    _USER_NAME_CHANGE_PATTERN,
    change_assistant_name,
    change_user_name,
    confirm_action,
    google_search,
    handle_app_command,
    handle_model_switch_command,
    handle_settings_command,
    handle_volume_command,
    handle_web_interact_ai_command,
    open_website,
    youtube_search,
)
from assistant.command_routines import _QuitRoutine, check_routines  # noqa: E402,F401
from assistant.command_shortcuts import (  # noqa: E402,F401
    _SHORTCUT_CREATE2_PATTERN,
    _SHORTCUT_CREATE_PATTERN,
    _SHORTCUT_DELETE_PATTERN,
    _SHORTCUT_LIST_PATTERN,
    _shortcut_store,
    _shortcut_trigger_reserved,
    apply_shortcut,
    handle_shortcut_command,
)
