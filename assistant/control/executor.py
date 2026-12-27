"""Executes control plane tasks by running their steps through the AI brain.

The control plane records what should happen; this is the piece that makes it
happen. It walks a task's steps in order, hands each one to the VAVE agent
loop, and writes the outcome back so every client - desktop, mobile or the
activity stream - sees real progress rather than a plan nobody is working on.

The runner is injectable, so the coordination logic here is testable without a
local model, and so a future remote helper can be plugged in without touching
the control plane.
"""

import contextvars
import logging
import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from assistant.control.adapters import AdapterRegistry, NativeAdapter
from assistant.control.capabilities import capability_for_tool, risk_for
from assistant.control.models import RiskLevel, StepResult, StepStatus, TaskStatus
from assistant.control.planner import Planner
from assistant.control.service import get_control_plane
from assistant import call_context
from assistant.call_context import Cancelled

logger = logging.getLogger(__name__)


class _AmbiguousStepError(RuntimeError):
    """Raised/returned when a step fails or cancels after possible side effects."""

    def __init__(self, message, effects=(), *, cancelled=False):
        super().__init__(message)
        self.effects = tuple(effects)
        self.cancelled = bool(cancelled)

# How long a step may wait on a user decision before we give up on it.
DEFAULT_APPROVAL_TIMEOUT = 15 * 60

# How often we look for a decision or a stop while waiting.
POLL_SECONDS = 0.1

# Steps carry their predecessors' outcomes forward, but not without limit.
MAX_CONTEXT_CHARS = 2000

# How many independent steps may run at once. Small on purpose: these steps
# drive one computer, and a local model is the bottleneck anyway.
MAX_PARALLEL_STEPS = 3

# A step that fails is tried again: most failures here are a busy model or a
# flaky network, not a wrong plan.
MAX_ATTEMPTS = 3
RETRY_BACKOFF_SECONDS = 0.5

# How many times one task may be picked back up after a crash. Re-running an
# interrupted step is not free: its tool call may already have happened, so a
# task that keeps killing the process must stop instead of looping forever.
MAX_RESUME_ATTEMPTS = 2

# What an interrupted task gets when it is picked up again.
RESUME_NOTE = ("Picking this back up where it stopped. Steps already finished "
               "are kept; the one that was running is tried once more.")

# A task is owned by one process at a time. The owner renews its lease while it
# works; if the process dies the lease runs out and another process may take
# the task. Renewing every third of the lease tolerates a slow write.
CLAIM_LEASE_SECONDS = 30

# Capabilities whose tools leave nothing behind that a second run could
# double: notifications, media keys, window placement, page loads, searches.
# Anything else is a possible side effect and is never replayed blindly.
_REPLAYABLE = frozenset({
    "browser.navigate", "system.notify", "system.action",
    "system.window.manage", "system.window.watch", "web.search",
})


def _origin_of(task):
    """The channel a task came from, defaulting to the API.

    Only a real string counts: a stand-in object in a test, or an older row
    with no origin, must fall back to the conservative answer rather than
    becoming a truthy non-origin that no policy matches.
    """
    origin = getattr(task, "origin", "")
    if isinstance(origin, str) and origin.strip():
        return origin.strip()
    return "mobile"


class CancelToken:
    """A flag a running step checks so it can stop between tool calls."""

    def __init__(self):
        self._event = threading.Event()

    def cancel(self):
        self._event.set()

    @property
    def cancelled(self):
        return self._event.is_set()

    def check(self):
        if self._event.is_set():
            raise Cancelled("Stopped part-way.")

    def __bool__(self):
        return not self._event.is_set()


class TaskExecutor:
    """Runs tasks step by step and keeps the control plane honest about it."""

    def __init__(self, plane=None, runner=None,
                 approval_timeout=DEFAULT_APPROVAL_TIMEOUT, adapters=None,
                 planner=None, max_parallel=MAX_PARALLEL_STEPS,
                 max_attempts=MAX_ATTEMPTS, backoff=RETRY_BACKOFF_SECONDS,
                 lease_seconds=CLAIM_LEASE_SECONDS):
        self.plane = plane or get_control_plane()
        self._runner = runner
        self.adapters = adapters or AdapterRegistry(
            default=NativeAdapter(runner=runner))
        self.planner = planner or Planner()
        self.max_parallel = max(1, max_parallel)
        self.max_attempts = max(1, max_attempts)
        self.backoff = backoff
        self.approval_timeout = approval_timeout
        self._threads = {}
        self._tokens = {}
        self._lock = threading.RLock()
        self.lease_seconds = lease_seconds
        # Identifies this executor in the task claims, across processes.
        self.owner = f"{os.getpid()}:{uuid.uuid4().hex[:12]}"
        if callable(getattr(self.plane, "register_cleanup", None)):
            self.plane.register_cleanup(self.shutdown)

    # -- running ------------------------------------------------------------

    def submit(self, task_id):
        """Start a task in the background. Returns the task, or None if unknown."""
        task = self.plane.get_task(task_id)
        if task is None:
            return None

        with self._lock:
            existing = self._threads.get(task_id)
            if existing is not None and existing.is_alive():
                return task

            # Run was explicitly requested for this task. Recovery reads this:
            # a draft created with `run: false` must stay dormant across
            # restarts, while started work may be picked back up.
            self._mark_run_intent(task_id)

            # Propagate only orchestration bounds across a durable submission.
            # Origin and grants must be rebuilt from the persisted task.
            parent = call_context.current_budget()
            stack = call_context.orchestration_stack()

            def run_bound():
                try:
                    with call_context.inherit_budget(parent, stack):
                        self._run_quietly(task_id)
                finally:
                    lifecycle.unregister(resource, threading.current_thread())
                    with self._lock:
                        if self._threads.get(task_id) is threading.current_thread():
                            self._threads.pop(task_id, None)

            thread = threading.Thread(target=run_bound,
                                      name=f"task-{task_id[:8]}", daemon=True)
            self._threads[task_id] = thread
            # Started under the lock, so a second caller sees a live thread
            # rather than one registered but not yet running.
            from assistant.reliability import lifecycle
            resource = f"executor:{id(self)}:{task_id}"
            try:
                lifecycle.start_thread(resource, thread, lambda: self.stop(task_id, "Runtime shutdown"))
            except BaseException:
                self._threads.pop(task_id, None)
                raise
        return task

    def _mark_run_intent(self, task_id):
        """Record that this task was explicitly started (not left as a draft)."""
        task = self.plane.get_task(task_id)
        if task is None:
            return
        checkpoint = dict(getattr(task, "checkpoint", None) or {})
        if checkpoint.get("intent") == "run":
            return
        checkpoint["intent"] = "run"
        self.plane.save_checkpoint(task_id, checkpoint)

    def start(self, goal, steps=None, capability=None, plan=None):
        """Create a task and immediately begin working it.

        With no steps given, the planner turns the goal into steps first, so a
        caller can hand over a sentence and still get observable progress.
        """
        if steps is None and (plan or (plan is None and self.planner is not None)):
            steps = self.planner.plan(goal)

        task = self.plane.create_task(goal, steps=steps, capability=capability)
        self.submit(task.id)
        return task

    def resume_interrupted(self):
        """Pick up tasks that were running when the process last stopped.

        Finished steps are never redone: the graph already records what was
        done, so resuming starts at the first step that is not.
        """
        resumed = []
        for task in self.plane.interrupted_tasks():
            checkpoint = dict(getattr(task, "checkpoint", None) or {})
            if (task.status == TaskStatus.PENDING
                    and checkpoint.get("intent") != "run"):
                # A draft. It was created but Run was never requested, so a
                # restart must not start it.
                continue

            steps = self.plane.store.list_steps(task.id)
            if not steps or all(step.is_finished for step in steps):
                continue

            try:
                attempts = int(checkpoint.get("resume_count", 0) or 0)
            except (TypeError, ValueError):
                attempts = 0
            if attempts >= MAX_RESUME_ATTEMPTS:
                # It was resumed this many times and stopped this way each
                # time. Repeating it would keep re-running the same step - and
                # whatever side effect it already had - forever.
                self.plane.fail_task(
                    task.id,
                    "This stopped while it was running each time it was "
                    "resumed, so it was not started again. Check the journal "
                    "for what it did last, then ask for it again if needed.")
                continue

            unsafe = self._unsafe_interrupted_step(steps)
            if unsafe is not None:
                # It may already have changed something, and running it again
                # could repeat that. A person checks it instead.
                self.plane.finish_step(
                    task.id, unsafe.position, failed=True,
                    detail="Stopped while it was running, so it was not run again.")
                self.plane.fail_task(
                    task.id,
                    f"'{unsafe.label}' was running when ALINA stopped. It may "
                    "already have changed something, so it was not run again. "
                    "Check what it did, then ask again if you still want it.")
                continue
            for step in steps:
                if step.status == StepStatus.ACTIVE:
                    # No access needed, or only low-risk access: safe to retry.
                    step.status = StepStatus.PENDING
                    self.plane.store.save_step(step)

            checkpoint["resume_count"] = attempts + 1
            self.plane.save_checkpoint(task.id, checkpoint)
            self.plane.record(RESUME_NOTE, task_id=task.id)
            self.submit(task.id)
            resumed.append(task)
        return resumed

    @staticmethod
    def _unsafe_interrupted_step(steps):
        """The first step that was running and must not be replayed, or None.

        A step still ACTIVE was started and never finished, so its side effect
        may or may not have happened. Only steps with no access or low-risk
        access are replayed; anything riskier waits for a person.
        """
        for step in steps:
            if step.status != StepStatus.ACTIVE:
                continue
            if step.capability and risk_for(step.capability) != RiskLevel.LOW:
                return step
        return None

    def _keep_claim(self, task_id, token):
        """Renew this task's lease while it runs. Set the returned event to stop.

        If the lease can no longer be renewed, another process has taken the
        task. This run is cancelled rather than duplicated.
        """
        done = threading.Event()

        def renew():
            while not done.wait(self.lease_seconds / 3):
                try:
                    if not self.plane.renew_claim(task_id, self.owner,
                                                  self.lease_seconds):
                        token.cancel()
                        return
                except Exception:
                    logger.exception("Could not renew the claim on task %s", task_id)

        worker = threading.Thread(target=renew, name=f"lease-{task_id[:8]}", daemon=True)
        worker.start()
        return done, worker

    def stop(self, task_id, reason="You stopped this."):
        """Stop a running task now, without waiting for the current step."""
        with self._lock:
            token = self._tokens.get(task_id)
        if token is not None:
            token.cancel()
        return self.plane.cancel_task(task_id, reason)

    def shutdown(self, timeout=5.0):
        """Cancel active task tokens and join running worker threads."""
        with self._lock:
            tokens = list(self._tokens.values())
            threads = [
                thread for thread in self._threads.values()
                if thread is not threading.current_thread()
            ]
        for token in tokens:
            token.cancel()
        deadline = time.monotonic() + max(0.0, float(timeout))
        for thread in threads:
            if not thread.is_alive():
                continue
            remaining = max(0.0, deadline - time.monotonic())
            thread.join(timeout=remaining)
        return not any(thread.is_alive() for thread in threads)

    def wait(self, task_id, timeout=60):
        """Block until a submitted task's thread finishes. Returns the task."""
        with self._lock:
            thread = self._threads.get(task_id)
        if thread is not None:
            thread.join(timeout)
        return self.plane.get_task(task_id)

    def _run_quietly(self, task_id):
        try:
            self.run(task_id)  # budget-scoped; BudgetExceeded fails the task
        except Exception:
            # A background thread must not die silently, and it must not take
            # the process with it either.
            logger.exception("Task %s crashed", task_id)
            self.plane.fail_task(task_id, "Something went wrong while working on this.")

    def run(self, task_id):
        """Budget-scoped entry (Phase 2E, ADR-0003): a planned task run is
        an orchestrator kind sharing one root budget across its graph;
        refusal fails the task honestly instead of raising."""
        try:
            with call_context.orchestration_scope("executor"):
                return self._run_inner(task_id)
        except call_context.BudgetExceeded as error:
            logger.warning(
                "Task %s refused by orchestration budget: %s", task_id, error)
            return self.plane.fail_task(
                task_id, f"Orchestration budget: {error}")

    def _run_inner(self, task_id):
        """Work a task to completion on the calling thread.

        Steps form a graph: everything whose dependencies are done runs, up to
        `max_parallel` at a time. Every exit path is recorded - completion with
        a summary, an honest failure with the real reason, or cancellation when
        the user or an emergency stop says so.
        """
        task = self.plane.get_task(task_id)
        if task is None:
            return None
        if task.status.is_terminal:
            return task

        if self.plane.is_stopped:
            return self.plane.cancel_task(task_id, "ALINA is stopped.")

        token = CancelToken()
        with self._lock:
            if task_id in self._tokens:
                # Already being worked in this process.
                return task
            if not self.plane.claim_task(task_id, self.owner, self.lease_seconds):
                # Another process holds a live lease on it.
                return self.plane.get_task(task_id)
            self._tokens[task_id] = token
        lease = None
        try:
            lease = self._keep_claim(task_id, token)
            steps = self.plane.store.list_steps(task_id)
            if not steps:
                # A goal with no plan is still work: treat the goal as the step.
                return self._run_single(task, token)
            return self._run_graph(task, steps, token)
        finally:
            if lease is not None:
                done, worker = lease
                done.set()
                worker.join(timeout=2)
                if worker.is_alive():
                    logger.warning("Lease renewal still stopping")
            with self._lock:
                self._tokens.pop(task_id, None)
            self.plane.release_claim(task_id, self.owner)

    def _run_graph(self, task, steps, token):
        """Run the step graph, widest first, until it finishes or stops."""
        task_id = task.id
        outcomes = []
        done = {step.position for step in steps if step.is_finished}

        # A resumed task brings its earlier outputs back from the checkpoint
        # so later steps still see what was already done. Finished flags come
        # from the database, never from here: only context is restored.
        checkpoint = getattr(task, "checkpoint", None) or {}
        try:
            resume_count = int(checkpoint.get("resume_count", 0) or 0) \
                if isinstance(checkpoint, dict) else 0
        except (TypeError, ValueError):
            resume_count = 0
        if isinstance(checkpoint, dict):
            seen_labels = set()
            for item in checkpoint.get("outcomes", []) or []:
                if not isinstance(item, dict):
                    continue
                label, text = item.get("step", ""), item.get("outcome", "")
                if label and label not in seen_labels:
                    outcomes.append((label, text))
                    seen_labels.add(label)
        remaining = [step for step in steps if not step.is_finished]

        with ThreadPoolExecutor(max_workers=self.max_parallel,
                                thread_name_prefix=f"step-{task_id[:6]}") as pool:
            while remaining:
                halted = self._halt_reason(task_id)
                if halted:
                    token.cancel()
                    return self.plane.cancel_task(task_id, halted)

                if not self._wait_for_approvals(task_id, token):
                    return self.plane.get_task(task_id)

                ready = [step for step in remaining
                         if all(position in done for position in step.depends_on)]
                if not ready:
                    # Every remaining step waits on something that never ran.
                    return self.plane.fail_task(
                        task_id, "These steps depend on work that never finished.")

                batch = ready[:self.max_parallel]
                origin = _origin_of(task)
                # Phase 2E: ThreadPoolExecutor threads do not inherit
                # contextvars. Each step runs in its own copy of this
                # thread's context, so origin, taint and the shared
                # orchestration budget/stack reach the worker (and a
                # step's own sets never leak into siblings).
                base_ctx = contextvars.copy_context()

                def _run_one(step):
                    return base_ctx.copy().run(
                        self._run_step, task_id, step, outcomes, token, origin)

                results = list(pool.map(_run_one, batch))

                for step, (ok, outcome) in zip(batch, results):
                    if not ok:
                        token.cancel()
                        if isinstance(outcome, Cancelled):
                            return self.plane.get_task(task_id)
                        return self.plane.fail_task(
                            task_id, f"Stopped at '{step.label}'. {outcome}")

                    done.add(step.position)
                    outcomes.append((step.label, outcome))

                # Re-read the graph: a step may have delegated work into it.
                remaining = [step for step in self.plane.store.list_steps(task_id)
                             if not step.is_finished and step.position not in done]
                state = {
                    "completed": sorted(done),
                    "outcomes": [{"step": label, "outcome": text}
                                 for label, text in outcomes],
                }
                if resume_count:
                    # Keep the resume budget: this write must not reset it.
                    state["resume_count"] = resume_count
                state["intent"] = "run"
                self.plane.save_checkpoint(task_id, state)

        return self.plane.complete_task(task_id, outcomes[-1][1] if outcomes else "Done.")

    def _run_step(self, task_id, step, outcomes, token, origin="mobile"):
        """Run one step, retrying a failure. Returns (ok, outcome or error).

        Exceptions are returned rather than raised so one failing step cannot
        take the thread pool, or the rest of the task's bookkeeping, with it.
        """
        agent = self._agent_for(task_id, step)
        self.plane.start_step(task_id, step.position, exclusive=False)
        if agent is not None:
            self.plane.set_helper_working(agent.id, task_id)
        last_error = None
        # The task knows where it came from: a goal typed into the dashboard
        # is "desktop", one sent through the API or the phone is "mobile".
        # Without an origin of its own a step inherited the "voice" default,
        # which allows sensitive tools - more than either channel grants.
        origin_token = call_context.set_origin(origin)

        try:
            for attempt in range(1, self.max_attempts + 1):
                started = time.monotonic()
                self.plane.record_attempt(task_id, step.position)
                # Tools this attempt really ran that change something. If the
                # attempt then fails, the change may already have happened:
                # replaying could do it twice (three notes from one request),
                # so the step stops with an honest ambiguity instead.
                effects = []

                try:
                    token.check()
                    _budget = call_context.current_budget()
                    if _budget is not None:
                        _budget.check_deadline()
                    result = StepResult.of(self._call_runner(
                        step.label, self._context(outcomes), agent=agent,
                        token=token, task_id=task_id, record=effects))
                except Cancelled as stopped:
                    detail = (
                        f"Stopped part-way after possible side effects ({', '.join(dict.fromkeys(effects))})."
                        if effects else "Stopped part-way."
                    )
                    self.plane.finish_step(task_id, step.position,
                                           detail=detail, failed=True)
                    return False, (
                        _AmbiguousStepError(detail, tuple(dict.fromkeys(effects)), cancelled=True)
                        if effects else stopped
                    )
                except call_context.BudgetExceeded as error:
                    # A deadline is not retryable: stop the step (and, via
                    # the graph, the task) with the real reason.
                    self.plane.finish_step(
                        task_id, step.position,
                        detail=f"Stopped: {error}", failed=True)
                    return False, RuntimeError(
                        f"Orchestration budget: {error}")
                except Exception as error:
                    logger.warning("Step %s of task %s failed on attempt %s: %s",
                                   step.position, task_id, attempt, error)
                    self._report_health(agent, started, ok=False)
                    last_error = error
                    if effects:
                        return self._ambiguous_failure(task_id, step, effects)
                    # Remote/HTTP timeouts may have mutated external state even
                    # though no local tool ran in this process: do not replay
                    # consequential capabilities blindly on timeout.
                    err_low = str(error or "").lower()
                    is_remote_timeout = (
                        agent is not None
                        and str(getattr(agent, "framework", "") or "").lower() == "http"
                        and (isinstance(error, TimeoutError) or "timed out" in err_low or "timeout" in err_low)
                        and self._changes_things(step.capability)
                    )
                    if is_remote_timeout:
                        return self._ambiguous_failure(task_id, step, (f"remote:{agent.id}",))
                    if attempt < self.max_attempts and not token.cancelled:
                        if not call_context.consume("retries"):
                            break
                        self.plane.record(
                            f"That didn't work. Trying '{step.label}' again.",
                            task_id=task_id)
                        time.sleep(self.backoff * (2 ** (attempt - 1)))
                        continue
                    break

                if not result.ok:
                    # The agent answered, but said it could not do the work.
                    last_error = RuntimeError(result.error or "The agent could not do this.")
                    self._report_health(agent, started, ok=False)
                    if effects:
                        return self._ambiguous_failure(task_id, step, effects)
                    if attempt < self.max_attempts and not token.cancelled:
                        if not call_context.consume("retries"):
                            break
                        time.sleep(self.backoff * (2 ** (attempt - 1)))
                        continue
                    break

                self._report_health(agent, started, ok=True)
                self.plane.finish_step(task_id, step.position, detail=result.output,
                                       artifacts=result.artifacts)
                return True, result.output

            fb_ok, fb_out = self._try_fallback_branch(
                task_id, step, outcomes, agent, token,
            )
            if fb_ok is not None:
                if fb_ok:
                    return True, fb_out
                if isinstance(fb_out, _AmbiguousStepError):
                    return False, fb_out
                last_error = fb_out

            self.plane.finish_step(task_id, step.position,
                                   detail=f"Couldn't do this: {last_error}", failed=True)
            return False, last_error
        finally:
            if agent is not None:
                self.plane.set_helper_idle(agent.id)
            # Taint belongs to the step that read untrusted content. Pool
            # workers are reused, so without this a later step - possibly of
            # another task - inherits confirmations it never earned. (Matches
            # ask_ai/run_task_step, which also scope taint per request.)
            call_context.clear_taint()
            call_context.reset_origin(origin_token)

    def _try_fallback_branch(self, task_id, step, outcomes, primary_agent, token):
        """Execute an alternate step branch once when primary retries exhaust cleanly."""
        fallback_label = str(getattr(step, "fallback_label", "") or "").strip()
        if not fallback_label or token.cancelled:
            return None, None

        fb_cap = str(getattr(step, "fallback_capability", "") or "").strip()
        fb_agent = primary_agent
        if fb_cap and (fb_agent is None or not fb_agent.can(fb_cap)):
            fb_agent = self.plane.find_helper_for(fb_cap) or fb_agent
        fb_agent_id = fb_agent.id if fb_agent is not None else ""

        if fb_cap and not self.plane.has_capability(fb_cap, task_id=task_id):
            cap_res = self.plane.request_capability(
                fb_cap, agent_id=fb_agent_id, task_id=task_id,
                reason=f"Fallback step '{fallback_label}' requires {fb_cap}.")
            status = cap_res.get("status")
            if status == "waiting":
                if not self._wait_for_approvals(task_id, token=token) or not self.plane.has_capability(fb_cap, task_id=task_id):
                    return False, PermissionError(f"Fallback capability '{fb_cap}' was not approved.")
            elif status != "granted":
                reason = cap_res.get("judgement", {}).get("reason", "")
                return False, PermissionError(f"Fallback capability '{fb_cap}' denied. {reason}".strip())

        self.plane.record(
            f"'{step.label}' failed; trying fallback branch '{fallback_label}'.",
            task_id=task_id, agent_id=fb_agent_id, capability=fb_cap)
        step.used_fallback = True
        self.plane.store.save_step(step)

        started = time.monotonic()
        fb_effects = []
        try:
            token.check()
            res = StepResult.of(self._call_runner(
                fallback_label, self._context(outcomes), agent=fb_agent,
                token=token, task_id=task_id, record=fb_effects))
        except Cancelled as stopped:
            if fb_effects:
                return self._ambiguous_failure(task_id, step, fb_effects, cancelled=True)
            return False, stopped
        except Exception as err:
            self._report_health(fb_agent, started, ok=False)
            if fb_effects:
                return self._ambiguous_failure(task_id, step, fb_effects)
            return False, err

        if not res.ok:
            self._report_health(fb_agent, started, ok=False)
            if fb_effects:
                return self._ambiguous_failure(task_id, step, fb_effects)
            return False, RuntimeError(res.error or "Fallback step failed.")

        self._report_health(fb_agent, started, ok=True)
        self.plane.finish_step(task_id, step.position, detail=res.output,
                               artifacts=res.artifacts)
        return True, res.output

    @staticmethod
    def _changes_things(capability):
        """True when running a tool behind this capability may change state.

        Reads are replayable; anything else - a write, a click, a send - may
        already have happened when an attempt fails, and must not be replayed
        blindly.
        """
        capability = str(capability or "")
        return not (capability.endswith(".read") or capability in _REPLAYABLE)

    @staticmethod
    def _note_effect(record, tool_name, capability):
        """Remember that this tool really ran before it was allowed to."""
        if record is None:
            return
        if TaskExecutor._changes_things(capability):
            record.append(str(tool_name))

    def _ambiguous_failure(self, task_id, step, effects, *, cancelled=False):
        """Stop honestly when a failed attempt may already have changed things.

        The alternative - running the step again - could repeat a write the
        first attempt already made. The step is failed with what may have
        happened, and a person decides whether to ask again.
        """
        unique_effects = tuple(dict.fromkeys(effects))
        tools = ", ".join(unique_effects)
        prefix = "Cancelled after " if cancelled else ""
        message = (
            f"{prefix}'{step.label}' may already have changed something ({tools}) "
            "before the problem, so it was not run again. Check what it did, "
            "then ask again if you still want it.")
        self.plane.record(message, task_id=task_id)
        self.plane.finish_step(task_id, step.position, detail=message,
                               failed=True)
        return False, _AmbiguousStepError(message, unique_effects, cancelled=cancelled)

    def _agent_for(self, task_id, step):
        """The agent that should do this step: the step's own, or the task's."""
        if step.agent_id:
            return self.plane.get_helper(step.agent_id)
        task = self.plane.get_task(task_id)
        if task is not None and task.helper_id:
            return self.plane.get_helper(task.helper_id)
        return None

    def _run_single(self, task, token):
        """Work a task whose goal was never broken into steps."""
        agent = self.plane.get_helper(task.helper_id) if task.helper_id else None
        if agent is not None:
            self.plane.set_helper_working(agent.id, task.id)
        started = time.monotonic()
        # Same reason as _run_step: the channel that asked decides the policy,
        # not the voice default. A task with no origin is API work.
        origin_token = call_context.set_origin(_origin_of(task))
        try:
            try:
                outcome = self._call_runner(task.goal, "", agent=agent, token=token,
                                            task_id=task.id)
            except Cancelled:
                return self.plane.cancel_task(task.id, "Stopped part-way.")
            except Exception as error:
                logger.exception("Task %s failed", task.id)
                self._report_health(agent, started, ok=False)
                return self.plane.fail_task(task.id, str(error))

            self._report_health(agent, started, ok=True)
            return self.plane.complete_task(task.id, outcome)
        finally:
            call_context.reset_origin(origin_token)
            if agent is not None:
                self.plane.set_helper_idle(agent.id)

    # -- collaborators ------------------------------------------------------

    def _call_runner(self, instruction, context, agent=None, token=None,
                     task_id="", record=None):
        """Hand one step to whichever adapter can drive this agent."""
        adapter = self.adapters.for_agent(agent)

        def has_grant(capability):
            return self.plane.has_capability(capability, task_id=task_id)

        import inspect as _inspect
        kwargs = {
            "context": context,
            "agent": agent,
            "token": token,
            "authorize": self._authorizer(task_id, agent, token, record),
            "resolve_secrets": self.plane.secrets.resolve,
        }
        try:
            sig = _inspect.signature(adapter.run_step)
            accepts_var_kw = any(
                p.kind == _inspect.Parameter.VAR_KEYWORD
                for p in sig.parameters.values()
            )
            if not accepts_var_kw:
                kwargs = {k: v for k, v in kwargs.items() if k in sig.parameters}
        except (TypeError, ValueError):
            kwargs = {"context": context, "agent": agent}

        with call_context.task_grant_scope(has_grant):
            return adapter.run_step(instruction, **kwargs)

    def _authorizer(self, task_id, agent, token=None, record=None):
        """Decides, per tool, whether the running step may use it.

        This is where a brokered capability stops being advice: a tool whose
        capability was never granted is refused at the moment it is called.
        """
        agent_id = agent.id if agent is not None else ""

        def authorize(tool_name):
            capability = capability_for_tool(tool_name)
            if not capability:
                # Deny by default: an unmapped tool skips policy evaluation,
                # approval gates and the audit trail entirely. Every registered
                # tool must be mapped in TOOL_CAPABILITIES (there is a test
                # pinning that); anything else is not a tool at all.
                return False, (f"{tool_name} is not a registered tool, so it "
                               "cannot run inside a task.")

            if self.plane.has_capability(capability, task_id=task_id):
                self._note_effect(record, tool_name, capability)
                return True, ""

            result = self.plane.request_capability(
                capability, agent_id=agent_id, task_id=task_id,
                reason="A running step needs this.")

            if result["status"] == "granted":
                self._note_effect(record, tool_name, capability)
                return True, ""
            if result["status"] == "waiting":
                # Stay in this turn while the user decides. Ending the turn
                # here marks the step finished, and the later approval would
                # release a grant nobody is left to use.
                if self._wait_for_approvals(task_id, token=token):
                    if self.plane.has_capability(capability, task_id=task_id):
                        self._note_effect(record, tool_name, capability)
                        return True, ""
                    return False, f"{capability} was not approved."
                return False, (f"{capability} needs your approval first. "
                               "Ask again once it is approved.")
            return False, f"{capability} is not allowed. {result['judgement']['reason']}"

        return authorize

    def _report_health(self, agent, started, ok):
        """Health comes from work that actually ran, not from guesses."""
        if agent is None:
            return
        latency_ms = int((time.monotonic() - started) * 1000)
        self.plane.heartbeat(agent.id, latency_ms=latency_ms, ok=ok)

    def _context(self, outcomes):
        """What earlier steps produced, trimmed so the model's context survives."""
        if not outcomes:
            return ""
        text = "\n".join(f"- {label}: {outcome}" for label, outcome in outcomes)
        if len(text) > MAX_CONTEXT_CHARS:
            text = "..." + text[-MAX_CONTEXT_CHARS:]
        return text

    # -- interruptions ------------------------------------------------------

    def cancel_token(self, task_id):
        """The token for a running task, if one is running."""
        with self._lock:
            return self._tokens.get(task_id)

    def _halt_reason(self, task_id):
        """Why this task should stop now, or an empty string to keep going."""
        if self.plane.is_stopped:
            return "ALINA is stopped."

        task = self.plane.get_task(task_id)
        if task is None:
            return "This task no longer exists."
        if task.status == TaskStatus.CANCELLED:
            return "You stopped this."
        if task.status.is_terminal:
            return "This task already finished."
        return ""

    def _wait_for_approvals(self, task_id, token=None):
        """Hold while the user decides. False means the task must not continue.

        The control plane already moved the task to `waiting_approval` when the
        approval was requested, so this only has to respect that decision.
        """
        deadline = time.monotonic() + self.approval_timeout

        while True:
            if token is not None and token.cancelled:
                return False
            task = self.plane.get_task(task_id)
            if task is None or task.status.is_terminal:
                return False
            if self.plane.is_stopped:
                self.plane.cancel_task(task_id, "ALINA is stopped.")
                return False
            if task.status != TaskStatus.WAITING_APPROVAL:
                return True

            if time.monotonic() >= deadline:
                self.plane.cancel_task(
                    task_id, "Nobody answered the approval request, so this stopped.")
                return False

            time.sleep(POLL_SECONDS)


_executor = None
_executor_lock = threading.Lock()


def get_executor(plane=None, runner=None):
    """Shared executor used by the desktop app and the API."""
    global _executor
    with _executor_lock:
        if _executor is None:
            _executor = TaskExecutor(plane=plane, runner=runner)
        return _executor


def reset_executor():
    """Shut down and drop the shared executor. Used by shutdown/tests."""
    global _executor
    with _executor_lock:
        current, _executor = _executor, None
    if current is not None:
        current.shutdown()
