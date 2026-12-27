"""Task routes: listing, creating, running and steering one plan.

Moved out of app.py's create_app as-is. The handlers close over the control
plane and the step runner, now parameters of register_task_routes rather than
the factory frame; the request bodies live here with them and app.py
re-exports every name so its callers do not change at all.
"""
from __future__ import annotations

from fastapi import HTTPException, Request
from pydantic import BaseModel, Field


class PlannedStep(BaseModel):
    label: str = Field(..., min_length=1, description="What ALINA will do.")
    depends_on: list[int] = Field(default_factory=list,
                                  description="Positions that must finish first.")
    agent_id: str = Field("", description="Which agent should do it.")
    capability: str = Field("", description="Access this step needs.")
    fallback_label: str = Field("", description="Optional fallback step if primary fails cleanly.")
    fallback_capability: str = Field("", description="Capability needed by the fallback step.")

class CreateTaskRequest(BaseModel):
    goal: str = Field(..., min_length=1, description="What the user asked for.")
    steps: list[str] = Field(default_factory=list,
                             description="Observable steps, run in order.")
    plan: list[PlannedStep] = Field(
        default_factory=list,
        description="Steps as a graph. Steps with no dependencies run together.")
    capability: str = Field("", description="Capability needed, e.g. 'research'.")
    run: bool = Field(False,
                      description="Start working the steps immediately.")
    autoplan: bool = Field(False,
                           description="Break the goal into steps.")

class StepUpdateRequest(BaseModel):
    position: int
    detail: str = ""
    failed: bool = False

class DelegateRequest(BaseModel):
    label: str = Field(..., min_length=1, description="What the other agent should do.")
    capability: str = Field("", description="Capability the work needs.")
    agent_id: str = Field("", description="A specific agent, if it matters.")
    after: list[int] | None = Field(
        None, description="Positions this must wait for. Defaults to the unfinished ones.")

def register_task_routes(app, plane, runner):
    @app.get("/api/tasks", tags=["tasks"])
    def list_tasks(limit: int = 50, active_only: bool = False):
        return [task.to_dict()
                for task in plane.list_tasks(limit=limit, active_only=active_only)]

    @app.post("/api/tasks", status_code=201, tags=["tasks"])
    def create_task(body: CreateTaskRequest, request: Request):
        steps = [step.model_dump() for step in body.plan] or body.steps
        if not steps and body.autoplan:
            steps = runner.planner.plan(body.goal)

        try:
            caller = getattr(getattr(request, "state", None), "device", None)
            authenticated_agent = getattr(getattr(request, "state", None), "agent", None)
            if authenticated_agent is not None:
                from assistant.control.models import matches_pattern

                agent_caps = list(authenticated_agent.get("capabilities") or [])
                requested_caps = []
                if body.capability.strip():
                    requested_caps.append(body.capability.strip())
                for step in steps or []:
                    if isinstance(step, dict):
                        for key in ("capability", "fallback_capability"):
                            cap = str(step.get(key) or "").strip()
                            if cap:
                                requested_caps.append(cap)
                for cap in requested_caps:
                    if not any(matches_pattern(pat, cap) for pat in agent_caps):
                        raise HTTPException(
                            status_code=403,
                            detail=f"Agent credential does not authorize capability '{cap}'.",
                        )
            caller_id = (
                getattr(caller, "id", "")
                or (f"agent:{authenticated_agent['agent_id']}" if authenticated_agent else "")
            )
            task = plane.create_task(
                body.goal, steps=steps,
                capability=body.capability or None,
                device_id=caller_id)
        except RuntimeError as error:
            # Raised while an emergency stop is latched.
            raise HTTPException(status_code=409, detail=str(error))
        except ValueError as error:
            # A blank goal or a step graph that could never run: rejected
            # before anything is persisted, and answered with 422.
            raise HTTPException(status_code=422, detail=str(error))

        if body.run:
            runner.submit(task.id)

        return plane.task_detail(task.id)

    @app.get("/api/tasks/{task_id}", tags=["tasks"])
    def get_task(task_id: str):
        detail = plane.task_detail(task_id)
        if detail is None:
            raise HTTPException(status_code=404, detail="No such task.")
        return detail

    @app.post("/api/tasks/{task_id}/run", status_code=202, tags=["tasks"])
    def run_task(task_id: str):
        """Hand the task's steps to the AI brain and work them in order.

        This returns as soon as the work starts. Progress arrives over
        /ws/activity, or by polling the task.
        """
        if plane.is_stopped:
            raise HTTPException(status_code=409,
                                detail="ALINA is stopped. Resume before starting work.")

        task = plane.get_task(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="No such task.")
        if task.status.is_terminal:
            raise HTTPException(status_code=409, detail="This task already finished.")

        runner.submit(task_id)
        return plane.task_detail(task_id)

    @app.post("/api/tasks/{task_id}/steps/start", tags=["tasks"])
    def start_step(task_id: str, request: StepUpdateRequest):
        step = plane.start_step(task_id, request.position)
        if step is None:
            raise HTTPException(status_code=404, detail="No such step.")
        return step.to_dict()

    @app.post("/api/tasks/{task_id}/steps/finish", tags=["tasks"])
    def finish_step(task_id: str, request: StepUpdateRequest):
        task = plane.get_task(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="No such task.")
        if task.status.value == "completed":
            raise HTTPException(status_code=409, detail="Cannot modify a step on an already completed task.")
        if not request.failed and task.status.value in ("cancelled", "failed"):
            raise HTTPException(status_code=409, detail="Cannot finish a step as done on a cancelled or failed task.")
        step = plane.finish_step(task_id, request.position,
                                 detail=request.detail, failed=request.failed)
        if step is None:
            raise HTTPException(status_code=404, detail="No such step.")
        return step.to_dict()

    @app.post("/api/tasks/{task_id}/complete", tags=["tasks"])
    def complete_task(task_id: str, summary: str = ""):
        task = plane.complete_task(task_id, summary=summary)
        if task is None:
            raise HTTPException(status_code=404, detail="No such task.")
        return plane.task_detail(task_id)

    @app.post("/api/tasks/{task_id}/cancel", tags=["tasks"])
    def cancel_task(task_id: str):
        """Stop a task. A step already running is interrupted, not waited on."""
        if plane.get_task(task_id) is None:
            raise HTTPException(status_code=404, detail="No such task.")
        runner.stop(task_id)
        return plane.task_detail(task_id)

    @app.post("/api/tasks/{task_id}/delegate", status_code=201, tags=["tasks"])
    def delegate_step(task_id: str, request: DelegateRequest, http_request: Request):
        """Hand part of this task to another agent, under the same task."""
        if plane.get_task(task_id) is None:
            raise HTTPException(status_code=404, detail="No such task.")

        authenticated_agent = getattr(getattr(http_request, "state", None), "agent", None)
        if authenticated_agent is not None and request.capability.strip():
            from assistant.control.models import matches_pattern
            agent_caps = list(authenticated_agent.get("capabilities") or [])
            cap = request.capability.strip()
            if not any(matches_pattern(pat, cap) for pat in agent_caps):
                raise HTTPException(
                    status_code=403,
                    detail=f"Agent credential does not authorize capability '{cap}'.",
                )

        try:
            step = plane.delegate(task_id, request.label, capability=request.capability,
                                  agent_id=request.agent_id, after=request.after)
        except RuntimeError as error:
            raise HTTPException(status_code=409, detail=str(error))
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error))
        if step is None:
            raise HTTPException(
                status_code=409,
                detail="No agent is available with that capability.")
        return step.to_dict()

    @app.post("/api/tasks/resume", tags=["tasks"])
    def resume_interrupted():
        """Pick up tasks that were running when VAVE last stopped."""
        return [task.to_dict() for task in runner.resume_interrupted()]

    @app.post("/api/tasks/plan", tags=["tasks"])
    def plan_goal(request: CreateTaskRequest):
        """Break a goal into steps without committing to running them."""
        if not request.goal.strip():
            raise HTTPException(status_code=422,
                                detail="A task needs a goal.")
        return {"goal": request.goal, "steps": runner.planner.plan(request.goal)}
