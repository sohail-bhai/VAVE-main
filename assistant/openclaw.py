"""Optional OpenClaw worker bridge.

OpenClaw is a worker, not the core: VAVE has to stay useful without it
(CLAUDE.md section 12), so everything here answers "not installed" instead of
raising. What it adds is delegation - a second agent with its own sessions and
tools, for work that is too long or too parallel to hold in the main loop.

The CLI lives outside this project (E:\\programs\\openclaw by default) and is
found by configuration, then by that install path, then by PATH. Local Ollama
needs a marker rather than a real key, so the bridge supplies one: without it
the CLI reports the provider as unconfigured and every run fails.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

logger = logging.getLogger(__name__)

DEFAULT_INSTALL_DIR = Path(r"E:\programs\openclaw")
DEFAULT_TIMEOUT = 300
MAX_REPLY_CHARS = 4000

# OpenClaw accepts this marker for a loopback Ollama host instead of a real
# credential. It is not a secret, and it is what makes the local model usable.
LOCAL_OLLAMA_MARKER = "ollama-local"

INSTALL_HINT = ("npm install -g openclaw --prefix "
                "E:\\programs\\openclaw")


def find_cli():
    """The OpenClaw launcher on this machine, or None when it is not installed."""
    try:
        from assistant.config import get_setting

        configured = str(get_setting("openclaw_path", "") or "").strip()
    except Exception:  # a broken config must not break tool selection
        configured = ""

    candidates = []
    if configured:
        given = Path(configured)
        candidates += [given, given / "openclaw.cmd", given / "openclaw"]
    candidates += [
        DEFAULT_INSTALL_DIR / "openclaw.cmd",
        DEFAULT_INSTALL_DIR / "openclaw",
        DEFAULT_INSTALL_DIR / "openclaw.ps1",
    ]
    for candidate in candidates:
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            continue

    on_path = shutil.which("openclaw")
    return Path(on_path) if on_path else None


def available():
    """True when the OpenClaw CLI can be run."""
    return find_cli() is not None


def _no_window():
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _kill_tree(pid):
    """Kill a process and its children; the CLI wrapper is a .cmd.

    Best effort by contract: a kill that fails must never reach the caller,
    because run_task promises to report, not raise.
    """
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                           capture_output=True, timeout=15,
                           creationflags=_no_window())
        else:
            os.kill(pid, 9)
    except Exception:  # noqa: BLE001 - the kill is a courtesy, not the result
        logger.debug("Best-effort step failed; continuing.", exc_info=True)


def _env():
    """The environment a delegated run needs.

    OLLAMA_API_KEY is the local-Ollama marker: OpenClaw only offers local
    models once a provider is "authenticated", and a loopback host needs no
    real credential for that.
    """
    env = dict(os.environ)
    if not env.get("OLLAMA_API_KEY"):
        env["OLLAMA_API_KEY"] = LOCAL_OLLAMA_MARKER
    env.setdefault("NO_COLOR", "1")
    return env


def version(timeout=25):
    """The CLI version, e.g. "2026.11.7", or "" when it cannot be read."""
    cli = find_cli()
    if cli is None:
        return ""
    try:
        completed = subprocess.run(
            [str(cli), "--version"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout, env=_env(), creationflags=_no_window(),
        )
    except (OSError, subprocess.SubprocessError) as error:
        logger.debug(f"[openclaw] version check failed: {error}")
        return ""

    lines = (completed.stdout or "").strip().splitlines()
    for line in lines:
        text = line.strip()
        if not text:
            continue
        if text.lower().startswith("openclaw "):
            text = text.split(None, 1)[1]
        return text.split()[0] if text else ""
    return ""


def _find_first(node, key):
    """Depth-first search for a key in a decoded JSON envelope."""
    if isinstance(node, dict):
        if key in node and not isinstance(node[key], (dict, list)):
            return node[key]
        for value in node.values():
            found = _find_first(value, key)
            if found is not None:
                return found
    elif isinstance(node, list):
        for value in node:
            found = _find_first(value, key)
            if found is not None:
                return found
    return None


def _parse_envelope(text):
    """The JSON envelope in CLI output, ignoring log lines around it."""
    text = (text or "").strip()
    if not text:
        return None
    try:
        payload = json.loads(text)
        if isinstance(payload, dict):
            return payload
    except ValueError:
        pass

    decoder = json.JSONDecoder()
    for index, character in enumerate(text):
        if character != "{":
            continue
        try:
            payload, _ = decoder.raw_decode(text[index:])
        except ValueError:
            continue
        if isinstance(payload, dict) and ("ok" in payload or "result" in payload):
            return payload
    return None


def _final_text(payload):
    """The assistant's reply inside an agent-exec envelope."""
    for key in ("finalAssistantMessageRawText", "finalAssistantMessage",
                "assistantText", "final", "text"):
        found = _find_first(payload, key)
        if isinstance(found, str) and found.strip():
            return found.strip()
    return ""


def default_model():
    """The model OpenClaw should run, taken from VAVE's own Ollama setting.

    Without one, OpenClaw falls back to whatever provider it was configured
    with at install time - a hosted key that may be dead - and the run fails
    after a minute of waiting. The local model VAVE already uses is the right
    default.
    """
    try:
        from assistant.config import get_setting

        configured = str(get_setting("llm_model", "") or "").strip()
    except Exception:
        configured = ""
    return f"ollama/{configured}" if configured else ""


def run_task(prompt, model=None, timeout=DEFAULT_TIMEOUT):
    """Run one embedded OpenClaw agent turn.

    Returns {"ok": bool, "output": str} or {"ok": False, "error": str}. Never
    raises: a delegation failure is reported, not propagated, because the
    caller is a conversation that has to say something useful either way.
    """
    task = str(prompt or "").strip()
    if not task:
        return {"ok": False, "error": "OpenClaw was given no task."}

    cli = find_cli()
    if cli is None:
        return {"ok": False,
                "error": f"OpenClaw is not installed. Install it with: {INSTALL_HINT}"}

    chosen_model = model or default_model()

    # One isolated headless turn: no shared session, no ambient config, no
    # gateway database. The lean tool surface keeps local-model runs focused;
    # agent file writes land in the scratch dir and are removed with it.
    # Output goes to files, not pipes: a timeout kills the CLI wrapper, but
    # its grandchild (node) can outlive the kill and keep the pipe handles.
    with tempfile.TemporaryDirectory(prefix="vave-openclaw-",
                                     ignore_cleanup_errors=True) as scratch:
        prompt_path = Path(scratch) / "prompt.txt"
        prompt_path.write_text(task, encoding="utf-8")
        out_path = Path(scratch) / "stdout.txt"
        err_path = Path(scratch) / "stderr.txt"
        command = [str(cli), "agent", "exec",
                   "--isolated", "--local-model-lean",
                   "--thinking", "off", "--json",
                   "--cwd", scratch,
                   "--message-file", str(prompt_path)]
        if chosen_model:
            command += ["--model", str(chosen_model)]
        try:
            command += ["--timeout", str(max(1, int(timeout) - 5))]
        except (TypeError, ValueError):
            pass
        try:
            with open(out_path, "w", encoding="utf-8", errors="replace") as out, \
                    open(err_path, "w", encoding="utf-8",
                         errors="replace") as err:
                process = subprocess.Popen(
                    command, stdout=out, stderr=err, env=_env(),
                    cwd=scratch, creationflags=_no_window())
                try:
                    process.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    _kill_tree(process.pid)
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        pass
                    return {"ok": False, "error":
                            f"OpenClaw did not finish within {int(timeout)}s."}
        except (OSError, subprocess.SubprocessError) as error:
            return {"ok": False,
                    "error": f"OpenClaw could not be started: {error}"}
        stdout_text = out_path.read_text(encoding="utf-8", errors="replace")
        stderr_text = err_path.read_text(encoding="utf-8", errors="replace")

    payload = _parse_envelope(stdout_text)
    if payload is not None and payload.get("ok") is False:
        error = payload.get("error")
        message = ""
        if isinstance(error, dict):
            message = str(error.get("message") or "")
        elif error:
            message = str(error)
        return {"ok": False,
                "error": message or "OpenClaw reported a failed run."}

    reply = _final_text(payload or {})
    if reply:
        return {"ok": True, "output": reply[:MAX_REPLY_CHARS]}

    detail = (stderr_text or stdout_text).strip().splitlines()
    tail = " ".join(line.strip() for line in detail[-6:] if line.strip())
    return {"ok": False,
            "error": tail[:800] or "OpenClaw returned no reply."}


def start_background(task, model=None, timeout=DEFAULT_TIMEOUT):
    """Start one delegated task on a daemon thread and record how it ended.

    A real OpenClaw turn measured about 100 seconds - longer than a spoken
    conversation can sit silent. The request returns at once; the outcome goes
    into the task journal, where the Journal view and the weekly failure
    summary already look. Nothing here blocks or raises.
    """
    task_text = str(task or "").strip()
    if not task_text:
        return {"started": False, "error": "OpenClaw was given no task."}
    if find_cli() is None:
        return {"started": False,
                "error": f"OpenClaw is not installed. Install it with: {INSTALL_HINT}"}

    chosen_model = model or default_model()

    def _work():
        result = run_task(task_text, model=chosen_model, timeout=timeout)
        outcome = "completed" if result.get("ok") else "error"
        try:
            from assistant import task_journal
            task_journal.record_task_attempt(
                request=task_text,
                origin="openclaw",
                model=chosen_model,
                tools_run=["ask_openclaw"],
                outcome=outcome,
                reason="" if result.get("ok") else str(result.get("error") or ""),
            )
        except Exception as error:  # a journal failure must not kill the worker
            logger.debug(f"[openclaw] could not record the background result: {error}")
        logger.info(f"[openclaw] background task {outcome}.")
        _announce(outcome, result)

    thread = threading.Thread(target=_work, name="openclaw-task", daemon=True)
    thread.start()
    return {"started": True}


def _announce(outcome, result):
    """A desktop notification when a background job ends.

    A result that only reaches the journal is invisible unless the user opens
    the Journal, and a job that finishes ten minutes later is exactly the case
    where they will not. Best effort: notification support varies by machine.
    """
    try:
        from assistant.config import get_setting
        if not get_setting("openclaw_notify_background", True):
            return
    except Exception:
        return
    try:
        from assistant.system_tasks import notify_user
        if outcome == "completed":
            detail = str(result.get("output") or "").strip()
            notify_user("OpenClaw finished", detail[:180] or "The task finished.")
        else:
            detail = str(result.get("error") or "The task did not finish.").strip()
            notify_user("OpenClaw failed", detail[:180])
    except Exception as error:
        logger.debug(f"[openclaw] background notification skipped: {error}")


def ask_openclaw(task, model=None, background=False):
    """Tool entry point: hand a task to OpenClaw and report what came back.

    Returns prose so the model can speak it, and starts with FAILED when the
    run did not happen, which is what the loop treats as a failed action. A
    long job can be sent to the background instead of holding the turn open.
    """
    if background:
        started = start_background(task, model=model)
        if started.get("started"):
            return ("OpenClaw is working on that in the background. "
                    "The result will be in the task journal when it finishes.")
        return f"FAILED: {started.get('error') or 'the job did not start.'}"

    result = run_task(task, model=model)
    if result.get("ok"):
        return f"OpenClaw finished: {result['output']}"
    return f"FAILED: {result.get('error') or 'OpenClaw did not answer.'}"


def status():
    """A read-only summary for the doctor: installed, where, which version."""
    cli = find_cli()
    info = {"installed": cli is not None, "path": str(cli or ""), "version": ""}
    if info["installed"]:
        info["version"] = version()
    return info
