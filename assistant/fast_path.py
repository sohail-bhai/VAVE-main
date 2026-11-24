"""Desktop requests answered without waiting for a model.

"Open notepad" does not need a 3B model to decide anything: the phrasing names
the tool outright, and a model round trip is a second of latency plus a chance
to pick `open_app` for something else. These rules are deliberately few and
exact. Anything that could mean two things falls through to the brain, which is
where judgement belongs.

The app rule is an allowlist, not a pattern. `open <anything>` used to match
any short phrase, so "open my project folder" became `open_app("my project
folder")` - a confident wrong answer produced faster than the model could make
it. Only names the launcher already resolves, and websites configured in
`websites`, are answered here; an unknown name is the model's job.

Only `safe` tools are reachable here, and every call still goes through
`guard.call`, so the policy, audit trail and kill switch apply exactly as they
do to a model-chosen call.
"""

from __future__ import annotations

import re

_OPEN = re.compile(
    r"^(?:please\s+)?(?:open|launch|start)\s+(?P<app>[a-z0-9][a-z0-9 .+#_-]{1,40})$",
    re.IGNORECASE,
)
_SCREENSHOT = re.compile(
    r"^(?:please\s+)?(?:take\s+)?(?:a\s+)?screenshot(?:\s+of\s+(?:the\s+)?screen)?$",
    re.IGNORECASE,
)
_BATTERY = re.compile(
    r"^(?:please\s+)?(?:what(?:'s| is)\s+)?(?:my\s+)?battery(?:\s+(?:level|percentage|status))?$",
    re.IGNORECASE,
)

# The aliases `system_tasks.open_app` resolves without searching the disk. Kept
# here as an explicit list on purpose: sharing the launcher's internal dict
# would couple two modules and still leave the guessing problem in place.
KNOWN_APPS = frozenset({
    "notepad", "calculator", "calc", "paint", "task manager", "taskmgr",
    "file explorer", "explorer", "settings", "cmd", "terminal",
    "command prompt", "powershell", "chrome", "google chrome", "edge",
    "microsoft edge", "code", "vs code", "vscode", "word", "excel",
    "powerpoint", "spotify", "netflix", "whatsapp", "discord",
})

SAFE_TOOLS = ("open_app", "take_screenshot", "tell_battery")


def _known(app):
    if app in KNOWN_APPS:
        return True
    try:
        from assistant.config import get_setting
        websites = get_setting("websites", {}) or {}
        return app in {str(key).strip().lower() for key in websites}
    except Exception:
        return False


def enabled():
    from assistant.config import get_setting
    return bool(get_setting("fast_path_enabled", True))


def match(instruction):
    """(tool, args) for an exact, unambiguous request, else None."""
    text = " ".join(str(instruction or "").split()).strip().rstrip(".!?")
    if not text:
        return None

    opened = _OPEN.match(text)
    if opened:
        app = " ".join(opened.group("app").lower().split())
        return ("open_app", {"app_name": app}) if _known(app) else None

    if _SCREENSHOT.match(text):
        return "take_screenshot", {}
    if _BATTERY.match(text):
        return "tell_battery", {}
    return None


def run(instruction):
    """Carry out a matched request. None means: let the model handle it."""
    if not enabled():
        return None
    found = match(instruction)
    if not found:
        return None
    tool, args = found
    if tool not in SAFE_TOOLS:
        return None

    from assistant import ai_brain, guard

    function = ai_brain.AVAILABLE_FUNCTIONS.get(tool)
    if function is None:
        return None
    try:
        if guard.tier_of(tool) != "safe":
            return None
        result = guard.call(function, _tool_name=tool, **args)
    except guard.ToolDenied:
        return None
    except Exception:
        return None
    text = str(result or "").strip()
    return text or None
