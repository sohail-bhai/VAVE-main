"""Run a command with a guard in front and a deadline behind.

`system_tasks.run_terminal_command` has always done both: `shell_guard`
refuses a known disaster, and a timeout means a wedged command cannot hold
the assistant forever. Calls that started their own `subprocess` skipped one
or both - `dev_tools` waited forever, the Telegram transcriber waited on
`ffmpeg` forever, and the setup wizard waited on `pip` forever.

This module is the one place that decides how a command with a shell in it
runs, so a new caller gets the guard and the deadline without knowing to
ask for them. A command passed as a list runs without a shell: there is no
shell to interpret it, so `shell_guard` has nothing to refuse.
"""

from __future__ import annotations

import logging
import subprocess

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 15


class ShellRefused(Exception):
    """The guard refused this command; the message says why."""


def run(command, timeout=DEFAULT_TIMEOUT, **kwargs):
    """Run a command under the shell guard and a timeout.

    Raises :class:`ShellRefused` when the guard refuses it and
    :class:`subprocess.TimeoutExpired` when the deadline passes. Every
    other keyword argument goes to `subprocess.run`, except the ones set
    here: text output, captured, and no stdin to wait on.
    """
    options = {"capture_output": True, "text": True,
               "stdin": subprocess.DEVNULL}
    options.update(kwargs)
    if "stdout" in options or "stderr" in options:
        # A caller that names its own streams cannot also ask for captured
        # output; subprocess refuses both together.
        options.pop("capture_output", None)
    timeout = max(0.1, float(timeout))

    if isinstance(command, (str, bytes)):
        from assistant.shell_guard import check, describe_refusal
        allowed, reason = check(command)
        if not allowed:
            raise ShellRefused(describe_refusal(reason))
        options.setdefault("shell", True)

    return subprocess.run(command, timeout=timeout, **options)
