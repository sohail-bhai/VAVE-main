"""Tasks: a goal and its steps, from creation to done, failed or cancelled.

One of the domain halves of `ControlPlane`; `service.py` mixes these
methods into it. Nothing here runs on its own.
"""

import logging
from assistant.control.models import (
    EventType,
    StepStatus,
    Task,
    TaskStatus,
    TaskStep,
    now,
)


class TaskMethods:
    """Tasks: the lifecycle of a goal and every step along the way."""

    def create_task(self, goal, steps=None, capability=None, device_id="",
                    origin=""):
        """Accept a goal and lay out the steps the user will see.

        ``origin`` is the channel that asked - "desktop" for the dashboard,
        empty for the API/phone. The executor reads it back when it decides
        which safety policy a step runs under.
        """
        if self._stopped:
            raise RuntimeError("ALINA is stopped. Reset before starting new work.")

        goal = str(goal or "").strip()
        if not goal:
            raise ValueError("A task needs a goal.")
        self._validate_steps(steps)

        task = Task(goal=goal, status=TaskStatus.PENDING,
                    device_id=device_id or self.local_device.id,
                    origin=str(origin or ""))

        helper = self.find_helper_for(capability) if capability else None
        if helper is not None:
            task.helper_id = helper.id

        self.store.save_task(task)

        for position, entry in enumerate(steps or []):
            self.store.save_step(self._build_step(task.id, position, entry))

        self.record(f"Started working on: {goal}", EventType.TASK_CREATED, task_id=task.id)

        if helper is not None:
            self.record(f"Asked {helper.name} to help.", EventType.HELPER_SELECTED,
                        task_id=task.id)

        return task

    @staticmethod
    def _validate_steps(steps):
        """Reject a step graph that could never run, before saving anything.

        A dependency must name an earlier step. That one rule makes a cycle
        unrepresentable: what used to return 201 and then die hours later in
        the runner with 'depend on work that never finished' is refused up
        front, and so is a forward or unknown reference.
        """
        for position, entry in enumerate(steps or []):
            if isinstance(entry, str):
                continue
            if not isinstance(entry, dict):
                raise ValueError(
                    f"Step {position} is not a step description.")
            for value in entry.get("depends_on", []) or []:
                if isinstance(value, bool):
                    raise ValueError(
                        f"Step {position} depends on {value!r}, which is not "
                        "a step number.")
                try:
                    dependency = int(value)
                except (TypeError, ValueError):
                    raise ValueError(
                        f"Step {position} depends on {value!r}, which is not "
                        "a step number.")
                if not 0 <= dependency < position:
                    raise ValueError(
                        f"Step {position} depends on step {dependency}, which "
                        "does not run before it. Steps may only depend on "
                        "earlier steps.")

    @staticmethod
    def _build_step(task_id, position, entry):
        """A step is either a label or a dict describing the graph node.

        A plain list of labels is a sequence, which is what a caller listing
        steps means. Only a caller (or the planner) that says `depends_on`
        opts into steps running at the same time.
        """
        if isinstance(entry, str):
            return TaskStep(task_id=task_id, position=position, label=entry,
                            depends_on=[position - 1] if position else [])

        fallback = entry.get("fallback_label") or entry.get("fallback_step") or ""
        return TaskStep(task_id=task_id, position=position,
                        label=entry.get("label", ""),
                        depends_on=[int(value) for value in
                                    entry.get("depends_on", []) or []],
                        agent_id=entry.get("agent_id", ""),
                        capability=entry.get("capability", ""),
                        fallback_label=str(fallback or ""),
                        fallback_capability=str(entry.get("fallback_capability", "") or ""))

    def get_task(self, task_id):
        return self.store.get_task(task_id)

    def list_tasks(self, limit=50, active_only=False):
        return self.store.list_tasks(limit=limit, active_only=active_only)

    def task_detail(self, task_id):
        """A task with its steps and progress, ready for a client to render."""
        task = self.store.get_task(task_id)
        if task is None:
            return None

        steps = self.store.list_steps(task_id)
        done = sum(1 for step in steps if step.status == StepStatus.DONE)

        detail = task.to_dict()
        detail["steps"] = [step.to_dict() for step in steps]
        detail["progress"] = round(done / len(steps), 2) if steps else 0.0
        detail["current_step"] = next(
            (step.label for step in steps if step.status == StepStatus.ACTIVE), "")
        return detail

    def start_step(self, task_id, position, exclusive=True):
        """Mark a step as the one being worked on now.

        `exclusive` closes out any other active step first. Parallel steps pass
        False: a step still running must not be recorded as done.
        """
        steps = self.store.list_steps(task_id)
        target = next((step for step in steps if step.position == position), None)
        if target is None:
            return None

        task = self.store.get_task(task_id)
        if task is not None and task.status.is_terminal:
            # The task already ended (a cancellation may have just landed):
            # no step may start after that.
            return None

        for step in steps:
            if exclusive and step.status == StepStatus.ACTIVE:
                step.status = StepStatus.DONE
                self.store.save_step(step)

        target.status = StepStatus.ACTIVE
        self.store.save_step(target)

        if task and task.status == TaskStatus.PENDING:
            self._set_task_status(task, TaskStatus.RUNNING)
            self.record(f"Started: {task.goal}", EventType.TASK_STARTED,
                        task_id=task_id, agent_id=task.helper_id)

        self.record(target.label, EventType.STEP_STARTED, task_id=task_id,
                    agent_id=target.agent_id, capability=target.capability,
                    metadata={"position": target.position})
        return target

    def delegate(self, task_id, label, capability="", agent_id="", after=None):
        """Hand part of a task to another agent, under the same task.

        The new step joins the graph rather than starting a second task, so
        one goal keeps one timeline, one set of approvals and one summary.
        """
        if self._stopped:
            raise RuntimeError("ALINA is stopped. Reset before delegating work.")
        task = self.store.get_task(task_id)
        if task is None:
            return None
        if task.status.is_terminal:
            raise ValueError("Cannot delegate work onto a finished task.")

        steps = self.store.list_steps(task_id)
        position = max((step.position for step in steps), default=-1) + 1
        existing_positions = {step.position for step in steps}

        if after is not None:
            validated_after = []
            for value in after:
                if isinstance(value, bool):
                    raise ValueError(f"Delegated dependency {value!r} is not a step number.")
                try:
                    dep = int(value)
                except (TypeError, ValueError):
                    raise ValueError(f"Delegated dependency {value!r} is not a step number.")
                if dep not in existing_positions or dep >= position:
                    raise ValueError(
                        f"Delegated step depends on unknown or non-earlier step {dep}."
                    )
                validated_after.append(dep)
            after = sorted(set(validated_after))

        if agent_id and capability:
            explicit = self.store.get_helper(agent_id)
            if explicit is None or not explicit.is_available or not explicit.can(capability):
                self.record(
                    f"Agent is not authorised for '{capability}'.",
                    EventType.CAPABILITY_DENIED,
                    task_id=task_id,
                    agent_id=agent_id,
                    capability=capability,
                    result="denied",
                )
                return None

        if not agent_id and capability:
            helper = self.find_helper_for(capability)
            if helper is None:
                self.record(f"Nobody available to {label.lower()}.", EventType.NOTE,
                            task_id=task_id)
                return None
            agent_id = helper.id

        depends_on = ([int(value) for value in after] if after is not None
                      else [step.position for step in steps if not step.is_finished])

        step = TaskStep(task_id=task_id, position=position, label=label,
                        depends_on=depends_on, agent_id=agent_id,
                        capability=capability)
        self.store.save_step(step)

        helper = self.store.get_helper(agent_id) if agent_id else None
        self.record(f"Asked {helper.name if helper else 'another agent'} to {label.lower()}.",
                    EventType.HELPER_SELECTED, task_id=task_id,
                    metadata={"agent_id": agent_id, "position": position})
        return step

    def record_attempt(self, task_id, position):
        """Count one try at a step, so retries are visible rather than hidden."""
        steps = self.store.list_steps(task_id)
        target = next((step for step in steps if step.position == position), None)
        if target is None:
            return None
        target.attempts += 1
        self.store.save_step(target)
        return target

    def finish_step(self, task_id, position, detail="", failed=False,
                    artifacts=None):
        task = self.store.get_task(task_id)
        if task is not None:
            if task.status == TaskStatus.COMPLETED:
                # Completed task history is immutable; reject late step writes.
                return None
            if not failed and task.status in (TaskStatus.CANCELLED, TaskStatus.FAILED):
                # Never record a step as succeeded after the task was cancelled or failed.
                return None
        steps = self.store.list_steps(task_id)
        target = next((step for step in steps if step.position == position), None)
        if target is None:
            return None

        target.status = StepStatus.FAILED if failed else StepStatus.DONE
        target.detail = detail
        if artifacts:
            target.artifacts = list(artifacts)
        self.store.save_step(target)

        self.record(detail or f"Finished: {target.label}",
                    EventType.STEP_FINISHED, task_id=task_id,
                    agent_id=target.agent_id, capability=target.capability,
                    result="failed" if failed else "ok",
                    metadata={"position": target.position,
                              "attempts": target.attempts})
        return target

    def complete_task(self, task_id, summary=""):
        task = self.store.get_task(task_id)
        if task is None:
            return None

        if not self._set_task_status(task, TaskStatus.COMPLETED, summary):
            # A cancellation or failure already ended this task. Its status,
            # summary and its one terminal event stand: the losing writer
            # must not replace them or tidy the steps behind them.
            return self.store.get_task(task_id)

        for step in self.store.list_steps(task_id):
            if step.status in (StepStatus.PENDING, StepStatus.ACTIVE):
                step.status = StepStatus.DONE
                self.store.save_step(step)

        self._release_task_permissions(task_id, "the task finished")
        if task.helper_id:
            self.set_helper_idle(task.helper_id)
        self.record(summary or "Done.", EventType.TASK_COMPLETED, task_id=task_id,
                    agent_id=task.helper_id, result="ok")
        return task

    def fail_task(self, task_id, reason=""):
        """Record an honest failure. Never dress this up as success."""
        task = self.store.get_task(task_id)
        if task is None:
            return None

        if not self._set_task_status(task, TaskStatus.FAILED, reason):
            return self.store.get_task(task_id)

        self._release_task_permissions(task_id, "the task stopped")
        if task.helper_id:
            self.set_helper_idle(task.helper_id)
        self.record(reason or "Couldn't finish this step.",
                    EventType.TASK_FAILED, task_id=task_id,
                    agent_id=task.helper_id, result="failed")
        return task

    def cancel_task(self, task_id, reason="You stopped this."):
        task = self.store.get_task(task_id)
        if task is None:
            return task

        if not self._set_task_status(task, TaskStatus.CANCELLED):
            # Already ended: completed or failed is the recorded truth.
            return self.store.get_task(task_id)

        self._release_task_permissions(task_id, "the task was stopped")
        if task.helper_id:
            self.set_helper_idle(task.helper_id)
        self.record(reason, EventType.TASK_CANCELLED, task_id=task_id,
                    agent_id=task.helper_id, result="cancelled")
        return task

    def interrupted_tasks(self):
        """Tasks that were still running when the process last stopped.

        Nothing marks these as failed on the way down - the process may have
        been killed - so they are found on the way back up instead. Tasks
        waiting on an approval count too: the user may answer it this time.
        """
        return [task for task in self.store.list_tasks(limit=500, active_only=True)
                if task.status in (TaskStatus.RUNNING, TaskStatus.PENDING,
                                   TaskStatus.WAITING_APPROVAL)]

    # -- task claims ----------------------------------------------------------

    def claim_task(self, task_id, owner, lease_seconds):
        """Become the one process working this task. False if another holds it."""
        return self.store.claim_task(task_id, owner, now() + lease_seconds, now())

    def renew_claim(self, task_id, owner, lease_seconds):
        return self.store.renew_task_claim(task_id, owner, now() + lease_seconds)

    def release_claim(self, task_id, owner):
        self.store.release_task_claim(task_id, owner)

    def save_checkpoint(self, task_id, checkpoint):
        """Persist enough state to resume this task after an interruption."""
        task = self.store.get_task(task_id)
        if task is None:
            return None
        task.checkpoint = checkpoint
        task.updated_at = now()
        # Status is never part of a checkpoint write: a worker busy in one
        # process must not resurrect a task another connection cancelled.
        self.store.save_task_checkpoint(task_id, checkpoint)
        return task

    def _set_task_status(self, task, status, summary=None):
        """Move a task's status. False when it already reached an ending."""
        if not self.store.transition_task(task.id, status, summary):
            return False
        task.status = status
        if summary is not None:
            task.summary = summary
        task.updated_at = now()
        return True
