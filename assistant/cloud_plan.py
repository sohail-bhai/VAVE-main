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


def parse(text, allowed=None):
    """A strict plan from a model reply. Anything unreadable is an empty plan."""
    allowed = set(_tool_names() if allowed is None else allowed)
    raw = str(text or "").strip()
    if raw.startswith("```"):
        raw = raw.strip("`")
        if raw.lower().startswith("json"):
            raw = raw[4:]
    start, end = raw.find("["), raw.rfind("]")
    if start < 0 or end <= start:
        return []
    try:
        items = json.loads(raw[start:end + 1])
    except ValueError:
        return []
    if not isinstance(items, list):
        return []

    steps = []
    for item in items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("tool") or "").strip()
        args = item.get("args")
        if name not in allowed or not isinstance(args, dict):
            continue
        steps.append({"tool": name, "args": args,
                      "why": str(item.get("why") or "")[:200]})
    return steps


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


def plan(instruction, max_steps=MAX_STEPS):
    """Ask the cloud for a plan. Empty list when it is off or unusable."""
    from assistant import call_context, cloud_brain
    from assistant.model_selection import select_cloud_options

    if not cloud_brain.available():
        return []
    origin = call_context.get_origin()
    workload = "background" if origin in ("routine", "overwatch") else "foreground"
    hints = select_cloud_options(instruction, tools=False, workload=workload)
    if hints.get("local_only_sensitive"):
        logger.info("[VAVE] sensitive planning request skipped cloud_plan.")
        return []
    prompt = (f"Tools: {', '.join(_scoped_tool_names(instruction))}\n"
              f"Goal: {instruction}\n"
              f"At most {max_steps} steps.")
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
    return parse((reply or {}).get("content", ""))[:max_steps]


def execute(steps):
    """Run a plan through the guard. Stops at the first refusal or failure."""
    from assistant import ai_brain, guard

    results = []
    for step in steps:
        name = step.get("tool")
        args = dict(step.get("args") or {})
        function = ai_brain.AVAILABLE_FUNCTIONS.get(name)
        if function is None:
            results.append({"tool": name, "ok": False,
                            "result": "unknown tool"})
            break
        try:
            coerced = guard.coerce_args(function, args)
            outcome = guard.call(function, _tool_name=name, **coerced)
            results.append({"tool": name, "ok": True,
                            "result": str(outcome)[:300]})
        except guard.ToolDenied as error:
            results.append({"tool": name, "ok": False,
                            "result": f"needs approval: {error}"})
            break
        except Exception as error:
            results.append({"tool": name, "ok": False,
                            "result": str(error)[:300]})
            break
    return results


def run(instruction, max_steps=MAX_STEPS):
    """Plan in the cloud, execute here. Report honestly when nothing ran."""
    steps = plan(instruction, max_steps)
    if not steps:
        return {"ok": False, "steps": 0, "results": [],
                "error": "the cloud brain produced no usable plan"}
    results = execute(steps)
    return {"ok": bool(results) and all(row["ok"] for row in results),
            "steps": len(results), "results": results, "error": ""}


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
