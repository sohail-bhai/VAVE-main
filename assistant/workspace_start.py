"""Start a whole workspace from one phrase: "start work".

A workspace is a named set of steps in config.json (``workspaces``):
the app, the project folder, the notes file and any browser tabs to open.
Every step runs through ``guard.call`` under its own tool name, so the
safety policy still decides what is allowed. One failed step says why and
the remaining steps still run. Each step runs at most once per request.
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
import webbrowser
from pathlib import Path

from assistant import guard
from assistant.config import get_setting

logger = logging.getLogger(__name__)

# App names the dispatcher already opens with "start <app>". A workspace
# with one of these names would steal that command.
_APP_NAMES = frozenset({
    "notepad", "google chrome", "chrome", "calculator", "calc", "vs code",
    "vscode", "file explorer", "explorer", "command prompt", "terminal", "cmd",
})

_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9 _-]*$")


def workspaces() -> dict:
    """Configured workspaces as {lowercase name: spec dict}, malformed skipped."""
    raw = get_setting("workspaces", {}) or {}
    if not isinstance(raw, dict):
        return {}
    clean = {}
    for name, spec in raw.items():
        key = str(name or "").strip().lower()
        if key and isinstance(spec, dict):
            clean[key] = spec
    return clean


def phrase_for(name: str) -> str:
    return f"start {str(name or '').strip().lower()}"


def validate_workspace_name(name: str) -> str:
    """Return the clean name, or raise ValueError when its phrase is taken."""
    clean = str(name or "").strip().lower()
    if not clean:
        raise ValueError("A workspace needs a name.")
    if not _NAME_RE.match(clean):
        raise ValueError(
            "Use letters, numbers, spaces, - or _ for the workspace name.")
    if clean in _APP_NAMES:
        raise ValueError(
            f"'start {clean}' is already an app command, so it cannot start "
            "a workspace.")
    from assistant import command_shortcuts

    reserved = command_shortcuts._shortcut_trigger_reserved(
        phrase_for(clean), ignore_workspace=clean)
    if reserved:
        raise ValueError(
            f"'{phrase_for(clean)}' is already {reserved}, so it cannot "
            "start a workspace.")
    return clean


def _resolve_path(raw) -> Path:
    path = Path(os.path.expandvars(os.path.expanduser(str(raw).strip())))
    if not path.is_absolute():
        path = Path(__file__).resolve().parent.parent / path
    return path


def _open_app(name):
    from assistant import system_tasks

    return system_tasks.open_app(name)


def _open_path(path):
    target = str(path)
    if os.name == "nt":
        os.startfile(target)  # noqa: S606 - opening a user-configured path
    elif sys.platform == "darwin":
        subprocess.Popen(["open", target])
    else:
        subprocess.Popen(["xdg-open", target])
    return target


def _open_tab(url):
    if webbrowser.open(url) is False:
        raise RuntimeError("the browser did not open")
    return url


def _workspace_steps(spec: dict) -> list:
    """[(label, tool_name, callable)] in the order the steps run."""
    steps = []
    app = str(spec.get("app") or "").strip()
    if app:
        steps.append(("the app", "open_app", lambda value=app: _open_app(value)))
    folder = str(spec.get("folder") or "").strip()
    if folder:
        target = _resolve_path(folder)
        steps.append(("the folder", "open_workspace_path",
                      lambda value=target: _open_path(value)))
    notes = str(spec.get("notes") or "").strip()
    if notes:
        target = _resolve_path(notes)
        steps.append(("the notes", "open_workspace_path",
                      lambda value=target: _open_path(value)))
    tabs = spec.get("tabs", spec.get("urls", [])) or []
    if isinstance(tabs, str):
        tabs = [tabs]
    seen = set()
    for url in tabs:
        text = str(url or "").strip()
        if not text or text.lower() in seen:
            continue
        seen.add(text.lower())
        steps.append((f"tab {text}", "open_website",
                      lambda value=text: _open_tab(value)))
    return steps


def run_workspace(name: str) -> list:
    """Run every configured step once through the guard, collecting outcomes."""
    key = str(name or "").strip().lower()
    spec = workspaces().get(key)
    if spec is None:
        return []
    results = []
    for label, tool_name, action in _workspace_steps(spec):
        try:
            guard.call(action, _tool_name=tool_name)
            results.append({"step": label, "ok": True, "detail": ""})
        except guard.ToolDenied:
            logger.info("[Workspace] %s refused for %s", label, key)
            results.append({"step": label, "ok": False,
                            "detail": "not allowed by the current safety settings"})
        except Exception as error:
            logger.info("[Workspace] %s failed for %s: %s", label, key, error)
            results.append({"step": label, "ok": False,
                            "detail": str(error)[:160] or type(error).__name__})
    return results


def summarize(name: str, results: list) -> str:
    done = [row["step"] for row in results if row["ok"]]
    failed = [f"{row['step']} failed: {row['detail']}"
              for row in results if not row["ok"]]
    if not results:
        return f"Workspace {name} has no steps configured."
    if done:
        text = f"Workspace {name}: opened {', '.join(done)}."
    else:
        text = f"Workspace {name}: nothing opened."
    if failed:
        text += " " + "; ".join(failed) + "."
    return text


def handle_workspace_command(command) -> bool:
    """Voice/text route for 'start <workspace>'. True when it handled it."""
    text = " ".join(str(command or "").lower().split()).strip(" .!?")
    if not text:
        return False
    for name in workspaces():
        if text != phrase_for(name):
            continue
        try:
            validate_workspace_name(name)
        except ValueError as error:
            logger.warning("[Workspace] Skipped %r: %s", name, error)
            continue
        results = run_workspace(name)
        from assistant.speech import speak
        speak(summarize(name, results))
        return True
    return False
