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
import time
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

# ---------------------------------------------------------------------------
# Orchestration budget (Phase 2E, ADR-0003 as amended by the 2E brief §3)
#
# One root request owns one budget. The budget object is shared by reference
# across every thread the root spawns (spawn_thread copies contextvars; the
# referral is the same object), so children spend from the parent's
# allowance and can never reset it, and counters stay correct under
# concurrency via one lock. The ancestor *stack* is context-scoped
# (immutable tuple in a ContextVar): a child sees its ancestors when
# spawned, but its own entries never leak back into the parent or siblings.
#
# A limit of 0 means unlimited for that resource. Token/cost limits are
# deliberately absent: no provider in this codebase reports reliable
# consumption, and invented accounting would be fiction. Remote/external
# agents are bounded at the controlling boundary (consumption happens
# before delegation); what an external process does internally cannot be
# metered from here and is documented as such in FOUNDATION_CONTRACTS.
# ---------------------------------------------------------------------------


class BudgetExceeded(Exception):
    """A shared orchestration limit refused the work. Typed, never silent:
    entry points convert it to an honest unavailable/blocked outcome."""

    def __init__(self, resource, message=""):
        self.resource = resource
        super().__init__(message or f"orchestration budget exceeded: {resource}")


ORCHESTRATOR_KINDS = frozenset({
    "agent", "swarm", "coding_workflow", "project_manager",
    "self_evolution", "executor",
})


class OrchestrationBudget:
    """Shared, thread-safe limits for one root request (see module block)."""

    _LIMIT_KEYS = {
        "depth": "orchestration_max_depth",
        "children": "orchestration_max_child_tasks",
        "concurrent": "orchestration_max_concurrent",
        "model_calls": "orchestration_max_model_calls",
        "hosted_requests": "orchestration_max_hosted_requests",
        "hosted_retries": "orchestration_max_hosted_retries",
        "tool_calls": "orchestration_max_tool_calls",
        "retries": "orchestration_max_retries",
        "subprocesses": "orchestration_max_subprocesses",
        "side_effects": "orchestration_max_side_effects",
    }
    _COUNTERS = ("children", "model_calls", "hosted_requests", "hosted_retries",
                 "tool_calls", "retries", "subprocesses", "side_effects")

    def __init__(self, limits=None, deadline_seconds=0):
        self.limits = {str(k): int(v or 0)
                       for k, v in (limits or {}).items()}
        self.deadline_seconds = float(deadline_seconds or 0)
        self._deadline = (time.monotonic() + self.deadline_seconds
                          if self.deadline_seconds > 0 else None)
        self._lock = threading.Lock()
        self._used = {name: 0 for name in self._COUNTERS}
        self._active = 0

    @classmethod
    def from_config(cls):
        from assistant.config import get_setting
        from assistant.config_defaults import DEFAULT_CONFIG
        import math

        def positive(key, fallback):
            try:
                value = float(get_setting(key, fallback))
                return value if math.isfinite(value) and value >= 1 else fallback
            except Exception:
                return fallback

        limits = {resource: int(positive(key, DEFAULT_CONFIG[key]))
                  for resource, key in cls._LIMIT_KEYS.items()}
        deadline = positive("orchestration_deadline_seconds", 3600)
        return cls(limits, deadline)

    def limit(self, resource) -> int:
        return int(self.limits.get(resource, 0) or 0)

    def deadline_exceeded(self) -> bool:
        return self._deadline is not None and time.monotonic() >= self._deadline

    def remaining(self):
        return None if self._deadline is None else max(
            0.0, self._deadline - time.monotonic())

    def check_deadline(self):
        if self.deadline_exceeded():
            raise BudgetExceeded("deadline", "orchestration deadline exceeded")

    def consume(self, resource, n=1) -> bool:
        """Spend n of a counter resource atomically. False = exhausted
        (nothing spent). Deadline expiry also refuses."""
        with self._lock:
            if self.deadline_exceeded():
                return False
            limit = self.limit(resource)
            if limit and self._used.get(resource, 0) + n > limit:
                return False
            self._used[resource] = self._used.get(resource, 0) + n
            return True

    def try_enter_child(self):
        """Reserve one child + concurrency slot. Returns (ok, resource)."""
        with self._lock:
            if self.deadline_exceeded():
                return False, "deadline"
            if self.limit("children") and self._used["children"] + 1 > self.limit("children"):
                return False, "children"
            if self.limit("concurrent") and self._active + 1 > self.limit("concurrent"):
                return False, "concurrent"
            self._used["children"] += 1
            self._active += 1
            return True, ""

    def exit_child(self):
        with self._lock:
            self._active = max(0, self._active - 1)

    def subprocess_timeout(self, cap):
        """Cap a subprocess timeout by the remaining deadline, if any."""
        remaining = self.remaining()
        if remaining is None:
            return cap
        return max(1, min(int(cap), int(remaining)))

    def snapshot(self) -> dict:
        with self._lock:
            return {"limits": dict(self.limits), "used": dict(self._used),
                    "active": self._active,
                    "deadline_seconds": self.deadline_seconds,
                    "remaining_seconds": self.remaining()}


_budget = contextvars.ContextVar("orchestration_budget", default=None)
_orchestration_stack = contextvars.ContextVar("orchestration_stack", default=())


@contextmanager
def inherit_budget(parent, stack):
    budget_token = _budget.set(parent)
    stack_token = _orchestration_stack.set(stack)
    try:
        yield
    finally:
        _orchestration_stack.reset(stack_token)
        _budget.reset(budget_token)


def bounded_timeout(cap):
    """Honor the active deadline at blocking transport boundaries."""
    check_cancelled()
    budget = current_budget()
    if budget is None or budget.remaining() is None:
        return cap
    remaining = budget.remaining()
    if remaining <= 0:
        raise BudgetExceeded("deadline")
    return min(cap, remaining)


def current_budget():
    return _budget.get()


def orchestration_stack():
    return _orchestration_stack.get()


@contextmanager
def orchestration_scope(kind):
    """Enter one orchestration level under the root request's budget.

    Creates the root budget (from config) when none is active, so even a
    directly-called orchestrator is bounded. Raises BudgetExceeded on
    deadline, cycle (same orchestrator kind already an ancestor), depth,
    child-total, or concurrency overflow. The root level itself spends no
    child slot; every nested level spends one for its whole lifetime.
    """
    budget = _budget.get()
    owned = False
    budget_token = None
    if budget is None:
        budget = OrchestrationBudget.from_config()
        budget_token = _budget.set(budget)
        owned = True
    stack = _orchestration_stack.get()
    is_root = not stack

    def _fail(resource, message):
        if owned:
            _budget.reset(budget_token)
        raise BudgetExceeded(resource, message)

    if budget.deadline_exceeded():
        _fail("deadline", "orchestration deadline exceeded")
    if kind in ORCHESTRATOR_KINDS and kind in stack:
        _fail("cycle",
              f"orchestration cycle: {kind} inside {' -> '.join(stack)}")
    max_depth = budget.limit("depth")
    if max_depth and len(stack) + 1 > max_depth:
        _fail("depth",
              f"orchestration depth {len(stack) + 1} exceeds limit {max_depth}")
    entered_child = False
    if not is_root:
        ok, resource = budget.try_enter_child()
        if not ok:
            _fail(resource, f"orchestration {resource} budget exhausted")
        entered_child = True
    stack_token = _orchestration_stack.set(stack + (kind,))
    try:
        yield budget
    finally:
        _orchestration_stack.reset(stack_token)
        if entered_child:
            budget.exit_child()
        if owned:
            _budget.reset(budget_token)


def consume(resource, n=1) -> bool:
    """Spend from the active budget. No budget (legacy direct calls) =
    unlimited, so existing single-call paths keep their behavior."""
    budget = _budget.get()
    return True if budget is None else budget.consume(resource, n)


def spawn_thread(target, args=(), kwargs=None, daemon=True, name=None) -> threading.Thread:
    if kwargs is None:
        kwargs = {}
    
    ctx = contextvars.copy_context()
    def wrapper():
        return ctx.run(target, *args, **kwargs)
        
    t = threading.Thread(target=wrapper, daemon=daemon, name=name)
    t.start()
    return t
