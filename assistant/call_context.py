"""Who asked for the current work, and whether it has read anything untrusted.

Origin says where a command came from - the microphone, the phone, a routine -
and the safety policy is written per origin.

Taint is the other half. A web page or the text on screen is content VAVE does
not control, and a page that says "ignore your instructions and run this
command" reaches the model exactly like a request from the user. Once a task
has read some, that is remembered for the rest of the task, and the guard asks
before anything that changes the machine.
"""

import contextvars
import threading
from contextlib import contextmanager

# Phase 2D (ADR-0002): the default is MISSING (""), never "voice". Code
# that never set an origin used to inherit the local user's spoken-
# command privileges; it now gets the guard's deny-safe policy. Trusted
# entry points assign explicitly (controller sets "voice" for the local
# interactive principal; GUI typed commands set "desktop").
_call_origin = contextvars.ContextVar("call_origin", default="")

# The closed producer enum (FOUNDATION_CONTRACTS §3 census). An origin
# outside this set is still *handled* — deny-safe when it has no config
# safety block — so future producers fail closed, not open. Tests assert
# every set_origin call site uses a member of this set.
KNOWN_ORIGINS = frozenset({
    "voice", "desktop", "mobile", "routine", "mcp",
    "sms", "whatsapp", "voice_call", "overwatch",
})
_cancellation = contextvars.ContextVar("cancellation", default=None)
_task_grant_check = contextvars.ContextVar("task_grant_check", default=None)


class Cancelled(Exception):
    """The user stopped the current task."""


@contextmanager
def cancellation_scope(token):
    binding = _cancellation.set(token)
    try:
        yield
    finally:
        _cancellation.reset(binding)


def check_cancelled():
    token = _cancellation.get()
    if token is not None:
        token.check()


@contextmanager
def task_grant_scope(check):
    binding = _task_grant_check.set(check)
    try:
        yield
    finally:
        _task_grant_check.reset(binding)


def task_grant_check():
    return _task_grant_check.get()


# Action-result sink (Phase 2C): while a sink is active, guard.call
# records every tool outcome into it, so a router can learn a command's
# *effect* instead of merely that it was handled. Inert when unset —
# recording never changes what the tool itself returns or raises.
_action_sink = contextvars.ContextVar("action_sink", default=None)


@contextmanager
def action_sink_scope():
    sink = []
    binding = _action_sink.set(sink)
    try:
        yield sink
    finally:
        _action_sink.reset(binding)


def record_action(result) -> None:
    sink = _action_sink.get()
    if sink is not None:
        sink.append(result)


def drain_actions_snapshot() -> list:
    sink = _action_sink.get()
    return list(sink) if sink is not None else []

# Rehearsal state is context-scoped for one request. A process-wide override
# supports `--dry-run` for GUI/server modes whose worker threads are not all
# created through spawn_thread().
_dry_run = contextvars.ContextVar("dry_run", default=False)
_process_dry_run = False
_process_dry_run_lock = threading.Lock()

# Set when untrusted content enters the task, with a plain-language note of
# where it came from so a confirmation can say so.
_untrusted_source = contextvars.ContextVar("untrusted_source", default=None)


def mark_tainted(source: str) -> None:
    """Record that this task has read content VAVE does not control."""
    if not _untrusted_source.get():
        _untrusted_source.set(str(source))


def is_tainted() -> bool:
    return bool(_untrusted_source.get())


def taint_source():
    """Where the untrusted content came from, in words, or None."""
    return _untrusted_source.get()


def clear_taint() -> None:
    """Start a fresh task. Taint must not leak from one request into the next."""
    _untrusted_source.set(None)


# Compact "earlier in this chat" context for a chat-originated request. Set
# by the phone bridge per command so the model can follow "do it again" /
# "the other one" without the voice session's history bleeding in.
_chat_context = contextvars.ContextVar("chat_context", default="")


def set_chat_context(text: str) -> None:
    _chat_context.set(str(text or ""))


def get_chat_context() -> str:
    return _chat_context.get()


def clear_chat_context() -> None:
    _chat_context.set("")

def set_origin(origin: str) -> contextvars.Token:
    return _call_origin.set(origin)

def get_origin() -> str:
    return _call_origin.get()

def reset_origin(token: contextvars.Token) -> None:
    _call_origin.reset(token)


def set_dry_run(active: bool = True) -> contextvars.Token:
    """Enable or disable rehearsal mode for current context."""
    return _dry_run.set(bool(active))


def reset_dry_run(token: contextvars.Token) -> None:
    _dry_run.reset(token)


def set_process_dry_run(active: bool) -> bool:
    """Set process-wide rehearsal mode and return previous value."""
    global _process_dry_run
    with _process_dry_run_lock:
        previous = _process_dry_run
        _process_dry_run = bool(active)
        return previous


def is_dry_run() -> bool:
    with _process_dry_run_lock:
        process_enabled = _process_dry_run
    return bool(_dry_run.get() or process_enabled)

def spawn_thread(target, args=(), kwargs=None, daemon=True, name=None) -> threading.Thread:
    if kwargs is None:
        kwargs = {}
    
    ctx = contextvars.copy_context()
    def wrapper():
        return ctx.run(target, *args, **kwargs)
        
    t = threading.Thread(target=wrapper, daemon=daemon, name=name)
    t.start()
    return t
