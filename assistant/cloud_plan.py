"""The cloud model writes the plan; this machine carries it out.

A free hosted model is good at deciding *what* to do and expensive to keep
running step by step: every tool round trip is another request against a small
daily budget. This asks the cloud for a short JSON plan once, then executes the
steps here through the same guard, tools and confirmations as any other task.

The plan is data, not authority. Unknown tools are refused, arguments are
coerced to the real signature, and every step passes the guard - so a bad or
hostile plan can do no more than a bad model-chosen call could.

    python -m assistant.cloud_plan "tidy the Downloads folder into folders by type"
"""

from __future__ import annotations

import json
import logging
import sys

logger = logging.getLogger(__name__)

MAX_STEPS = 5

SYSTEM = (
    "You plan desktop actions for a Windows assistant. Reply with ONLY a JSON "
    "array, no prose and no code fences. Each item is "
    '{"tool": "<tool name>", "args": {<arguments>}, "why": "<short reason>"}. '
    "Use only the tools listed. Keep the plan short and executable."
)


def available():
    from assistant import cloud_brain
    return cloud_brain.available()


def _tool_names():
    from assistant import ai_brain
    return set(ai_brain.AVAILABLE_FUNCTIONS)


def parse_detailed(text, allowed=None, max_steps=MAX_STEPS):
    """Parse and strictly validate an entire cloud plan before any step runs.

    Unlike the legacy loop that silently dropped invalid prerequisites while
    retaining later actions, any malformed entry, unknown tool, invalid
    argument mapping, or broken dependency rejects the entire plan so partial
    or out-of-order actions never execute.
    """
    allowed = set(_tool_names() if allowed is None else allowed)
    raw = str(text or "").strip()
    if raw.startswith("```"):
        lines = raw.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        raw = "\n".join(lines).strip()
    start, end = raw.find("["), raw.rfind("]")
    if start < 0 or end <= start:
        return {"ok": False, "steps": [], "rejected": [{"index": -1, "reason": "no JSON array found"}],
                "error": "cloud plan did not contain a JSON array"}
    try:
        items = json.loads(raw[start:end + 1])
    except ValueError:
        return {"ok": False, "steps": [], "rejected": [{"index": -1, "reason": "invalid JSON"}],
                "error": "cloud plan JSON could not be parsed"}
    if not isinstance(items, list) or not items:
        return {"ok": False, "steps": [], "rejected": [{"index": -1, "reason": "empty or non-list plan"}],
                "error": "cloud plan was empty or not a JSON array"}

    if max_steps is not None and int(max_steps) > 0 and len(items) > int(max_steps):
        return {
            "ok": False,
            "steps": [],
            "rejected": [{"index": int(max_steps), "reason": f"plan has {len(items)} steps (max {int(max_steps)})"}],
            "error": f"cloud plan exceeded max_steps ({len(items)} > {int(max_steps)})",
        }

    steps = []
    rejected = []
    seen_ids = {}
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            rejected.append({"index": index, "reason": "step is not a JSON object"})
            continue
        name = str(item.get("tool") or "").strip()
        args = item.get("args")
        if not name:
            rejected.append({"index": index, "reason": "missing tool name"})
            continue
        if name not in allowed:
            rejected.append({"index": index, "tool": name, "reason": "tool not allowed or unknown"})
            continue
        if not isinstance(args, dict):
            rejected.append({"index": index, "tool": name, "reason": "args must be a JSON object"})
            continue
        step = {
            "tool": name,
            "args": dict(args),
            "why": str(item.get("why") or "")[:200],
        }
        raw_id = item.get("id")
        if raw_id is not None:
            step_id = str(raw_id).strip()
            if not step_id or step_id in seen_ids:
                rejected.append({"index": index, "tool": name, "reason": f"invalid or duplicate step id {step_id!r}"})
                continue
            seen_ids[step_id] = index
            step["id"] = step_id
        if "depends_on" in item and item["depends_on"] is not None:
            deps = item["depends_on"]
            if not isinstance(deps, list):
                rejected.append({"index": index, "tool": name, "reason": "depends_on must be a list"})
                continue
            step["depends_on"] = [str(d).strip() if isinstance(d, str) else d for d in deps]
        steps.append(step)

    if rejected:
        return {
            "ok": False,
            "steps": [],
            "rejected": rejected,
            "error": f"rejected entire plan: {len(rejected)} invalid step(s)",
        }

    for index, step in enumerate(steps):
        for dep in step.get("depends_on") or ():
            if isinstance(dep, int) and not isinstance(dep, bool):
                if dep < 0 or dep >= index:
                    rejected.append({"index": index, "tool": step["tool"],
                                     "reason": f"invalid or forward dependency index {dep}"})
            elif isinstance(dep, str):
                dep_idx = seen_ids.get(dep)
                if dep_idx is None or dep_idx >= index:
                    rejected.append({"index": index, "tool": step["tool"],
                                     "reason": f"missing or forward dependency id {dep!r}"})
            else:
                rejected.append({"index": index, "tool": step["tool"],
                                 "reason": f"invalid dependency reference {dep!r}"})

    if rejected:
        return {
            "ok": False,
            "steps": [],
            "rejected": rejected,
            "error": f"rejected entire plan: {len(rejected)} invalid dependency reference(s)",
        }
    return {"ok": True, "steps": steps, "rejected": [], "error": ""}


def parse(text, allowed=None, max_steps=MAX_STEPS):
    """A strict plan from a model reply. Any invalid step rejects the whole plan."""
    parsed = parse_detailed(text, allowed=allowed, max_steps=max_steps)
    return parsed["steps"] if parsed["ok"] else []


def _scoped_tool_names(instruction):
    try:
        from assistant.tool_registry import select_tools
        scoped = select_tools(instruction)
        names = sorted({
            str(item.get("function", {}).get("name") or "")
            for item in (scoped or ())
            if isinstance(item, dict) and item.get("function", {}).get("name")
        })
        if names:
            return names
    except Exception:
        logger.debug("Scoped planning tool selection failed; using full list.", exc_info=True)
    return sorted(_tool_names())


def plan(instruction, max_steps=MAX_STEPS, *, messages=None):
    """Ask the cloud for a plan. Empty list when off, sensitive, or unusable."""
    from assistant import call_context, cloud_brain
    from assistant.model_selection import select_cloud_options

    if not cloud_brain.available():
        return []
    origin = call_context.get_origin()
    workload = "background" if origin in ("routine", "overwatch") else "foreground"
    try:
        hints = select_cloud_options(
            instruction, messages=messages, tools=False, workload=workload,
        )
    except Exception:
        logger.warning("[VAVE] sensitivity check failed in cloud_plan; failing closed to local.")
        return []
    if hints.get("local_only_sensitive"):
        logger.info("[VAVE] sensitive planning request skipped cloud_plan.")
        return []
    scoped = _scoped_tool_names(instruction)
    prompt = (f"Tools: {', '.join(scoped)}\n"
              f"Goal: {instruction}\n"
              f"At most {max_steps} steps.")
    with call_context.orchestration_scope("cloud_plan"):
        reply = cloud_brain.complete(
            [{"role": "system", "content": SYSTEM},
             {"role": "user", "content": prompt}],
            tools=False,
            tier=max(2, int(hints.get("tier", 2))),
            task_type="planning",
            privacy_sensitive=bool(hints.get("privacy_sensitive")),
            local_only_sensitive=bool(hints.get("local_only_sensitive")),
            workload=workload,
            max_tokens=1024,
        )
    allowed = set(scoped) if scoped else None
    return parse((reply or {}).get("content", ""), allowed=allowed, max_steps=max_steps)


def _dependency_ready(step, index, prior_results, id_to_index):
    deps = step.get("depends_on") or ()
    for dep in deps:
        if isinstance(dep, int) and not isinstance(dep, bool):
            dep_idx = dep
        elif isinstance(dep, str):
            dep_idx = id_to_index.get(dep)
        else:
            return False, f"invalid dependency {dep!r}"
        if dep_idx is None or dep_idx < 0 or dep_idx >= index or dep_idx >= len(prior_results):
            return False, f"missing dependency {dep!r}"
        if not prior_results[dep_idx].get("ok"):
            return False, f"prerequisite {dep!r} did not succeed ({prior_results[dep_idx].get('status')})"
    return True, ""


def _validate_plan(steps):
    """Validate every step's tool existence, arg shape, and dependencies upfront."""
    from assistant import ai_brain, guard

    if not isinstance(steps, list) or not steps:
        return False, [], [{"tool": "", "ok": False, "status": "failed",
                            "verification": "none", "result": "empty or invalid plan"}]
    prepared = []
    id_to_index = {}
    for index, step in enumerate(steps):
        if not isinstance(step, dict):
            return False, [], [{"tool": "", "ok": False, "status": "failed",
                                "verification": "none",
                                "result": f"step {index} is not a mapping"}]
        name = str(step.get("tool") or "").strip()
        raw_args = step.get("args")
        if raw_args is None:
            raw_args = {}
        if not isinstance(raw_args, dict):
            return False, [], [{"tool": name, "ok": False, "status": "failed",
                                "verification": "none",
                                "result": f"invalid args for {name}: expected mapping"}]
        function = ai_brain.AVAILABLE_FUNCTIONS.get(name)
        if function is None:
            return False, [], [{"tool": name, "ok": False, "status": "unsupported",
                                "verification": "none", "result": "unknown tool"}]
        step_id = step.get("id")
        if step_id is not None:
            sid = str(step_id).strip()
            if not sid or sid in id_to_index:
                return False, [], [{"tool": name, "ok": False, "status": "failed",
                                    "verification": "none",
                                    "result": f"invalid or duplicate step id {sid!r}"}]
            id_to_index[sid] = index
        try:
            coerced = guard.coerce_args(function, dict(raw_args))
            if callable(function):
                import inspect
                sig = inspect.signature(function)
                sig.bind(**coerced)
                for pname, param in sig.parameters.items():
                    if pname not in coerced:
                        continue
                    ann = param.annotation
                    val = coerced[pname]
                    if ann in (int, "int") and (isinstance(val, bool) or not isinstance(val, int)):
                        raise ValueError(f"parameter {pname!r} must be an integer, got {val!r}")
        except Exception as error:
            return False, [], [{"tool": name, "ok": False, "status": "failed",
                                "verification": "none",
                                "result": f"invalid arguments: {str(error)[:240]}"}]
        prepared.append({"step": step, "name": name, "function": function, "coerced": coerced})

    for index, entry in enumerate(prepared):
        for dep in entry["step"].get("depends_on") or ():
            if isinstance(dep, int) and not isinstance(dep, bool):
                if dep < 0 or dep >= index:
                    return False, [], [{"tool": entry["name"], "ok": False,
                                        "status": "missing_dependency",
                                        "verification": "none",
                                        "result": f"missing or forward dependency {dep!r}"}]
            elif isinstance(dep, str):
                dep_idx = id_to_index.get(dep)
                if dep_idx is None or dep_idx >= index:
                    return False, [], [{"tool": entry["name"], "ok": False,
                                        "status": "missing_dependency",
                                        "verification": "none",
                                        "result": f"missing or forward dependency {dep!r}"}]
            else:
                return False, [], [{"tool": entry["name"], "ok": False,
                                    "status": "missing_dependency",
                                    "verification": "none",
                                    "result": f"invalid dependency {dep!r}"}]
    return True, prepared, id_to_index


def execute(steps, *, should_continue=None):
    """Run a validated plan through the guard using canonical ActionResult semantics.

    Stops immediately at the first non-succeeded step (failure, denial,
    approval_required, cancellation, uncertain effect, unsupported, missing
    dependency, or dry_run) and marks all remaining steps ``not_attempted``.
    Never retries an uncertain side effect.
    """
    from assistant import call_context, execution_result, guard
    from assistant.execution_result import ActionStatus, Verification

    ok, prepared, meta = _validate_plan(steps)
    if not ok:
        return meta
    id_to_index = meta

    results = []
    stop_reason = ""
    for index, entry in enumerate(prepared):
        step = entry["step"]
        name = entry["name"]
        if stop_reason:
            results.append({
                "tool": name,
                "ok": False,
                "status": ActionStatus.NOT_ATTEMPTED.value,
                "verification": Verification.NONE.value,
                "result": f"not attempted: {stop_reason}",
            })
            continue
        try:
            call_context.check_cancelled()
            if should_continue is not None and not should_continue():
                raise call_context.Cancelled("cancelled before step execution")
        except call_context.Cancelled as error:
            results.append({
                "tool": name,
                "ok": False,
                "status": ActionStatus.CANCELLED.value,
                "verification": Verification.NONE.value,
                "result": str(error)[:300] or "cancelled",
            })
            stop_reason = f"cancelled at {name}"
            continue

        dep_ok, dep_err = _dependency_ready(step, index, results, id_to_index)
        if not dep_ok:
            results.append({
                "tool": name,
                "ok": False,
                "status": "missing_dependency",
                "verification": Verification.NONE.value,
                "result": dep_err,
            })
            stop_reason = dep_err
            continue

        try:
            outcome = guard.call(entry["function"], _tool_name=name, **entry["coerced"])
            action = execution_result.from_legacy(
                name, outcome, dry_run=guard.dry_run_active(),
            )
            step_ok = action.status is ActionStatus.SUCCEEDED
            summary = action.summary or (str(outcome)[:300] if outcome is not None else "")
            if not step_ok and not summary:
                summary = action.detail or action.status.value
            results.append({
                "tool": name,
                "ok": step_ok,
                "status": action.status.value,
                "verification": action.verification.value,
                "result": summary[:300],
            })
            if not step_ok:
                stop_reason = f"stopped after {name} ({action.status.value})"
        except guard.ToolDenied as error:
            msg = str(error)[:260]
            low = msg.lower()
            is_approval = "approval" in low or "confirm" in low or "person" in low
            status = ActionStatus.APPROVAL_REQUIRED.value if is_approval else ActionStatus.BLOCKED.value
            results.append({
                "tool": name,
                "ok": False,
                "status": status,
                "verification": Verification.NONE.value,
                "result": f"needs approval: {msg}" if is_approval else f"blocked: {msg}",
            })
            stop_reason = f"stopped at {name} ({status})"
        except call_context.Cancelled as error:
            results.append({
                "tool": name,
                "ok": False,
                "status": ActionStatus.CANCELLED.value,
                "verification": Verification.NONE.value,
                "result": str(error)[:300] or "cancelled",
            })
            stop_reason = f"cancelled at {name}"
        except Exception as error:
            action = execution_result.from_exception(name, error)
            results.append({
                "tool": name,
                "ok": False,
                "status": action.status.value,
                "verification": action.verification.value,
                "result": (action.summary or str(error))[:300],
            })
            stop_reason = f"stopped at {name} ({action.status.value})"
    return results


def _plan_status(results):
    if not results:
        return "failed"
    statuses = [str(row.get("status") or "") for row in results]
    if all(row.get("ok") for row in results):
        return "succeeded"
    succeeded = sum(1 for row in results if row.get("ok"))
    terminal = next((s for s in statuses if s not in ("succeeded", "not_attempted")), "failed")
    if succeeded > 0 and terminal in ("failed", "uncertain", "cancelled", "blocked",
                                      "approval_required", "unsupported", "missing_dependency"):
        return "partial"
    return terminal


def run(instruction, max_steps=MAX_STEPS, *, messages=None):
    """Plan in the cloud, execute here. Report honestly when nothing ran."""
    steps = plan(instruction, max_steps, messages=messages)
    if not steps:
        return {"ok": False, "status": "failed", "steps": 0, "attempted_steps": 0,
                "verified_steps": 0, "results": [],
                "error": "the cloud brain produced no usable plan"}
    results = execute(steps)
    attempted = sum(1 for row in results if row.get("status") != "not_attempted")
    verified = sum(1 for row in results if row.get("ok") and row.get("verification") == "verified")
    status = _plan_status(results)
    err = "" if status == "succeeded" else next(
        (str(row.get("result") or "") for row in results if not row.get("ok")),
        "plan did not complete cleanly",
    )
    return {
        "ok": status == "succeeded",
        "status": status,
        "steps": len(results),
        "attempted_steps": attempted,
        "verified_steps": verified,
        "results": results,
        "error": err,
    }


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    instruction = " ".join(argv).strip()
    if not instruction:
        print('Usage: python -m assistant.cloud_plan "what you want done"')
        return 2
    outcome = run(instruction)
    print(json.dumps(outcome, indent=2))
    return 0 if outcome["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
