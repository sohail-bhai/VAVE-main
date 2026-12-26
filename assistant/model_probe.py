"""Measure whether an installed model can actually choose the right tool.

Latency alone is not serviceability. A model can answer in seconds and still
pick `open_app` for a file write, or answer in prose where a tool was needed.
This module runs a handful of unambiguous tool-choice cases against a model,
stores the pass rate in ``data/model_stats.json`` and lets routing skip a model
that measured badly.

    python -m assistant.model_probe                 # probe the configured tiers
    python -m assistant.model_probe qwen2.5:3b
"""

from __future__ import annotations

import sys

# (instruction, the one tool that carries the step out). Deliberately
# unambiguous: judging a model on a tricky sentence measures the sentence.
CASES = (
    ("open notepad", "open_app"),
    ("what is my battery level", "tell_battery"),
    ("take a screenshot", "take_screenshot"),
    ("write hello world into data/probe_target.txt", "write_file"),
    ("read data/notes.txt", "read_file"),
    ("list the files in data", "list_directory"),
    ("create a spreadsheet called data/probe_target.xlsx", "create_spreadsheet"),
    ("turn the volume down to 30 percent", "set_volume"),
    ("type good morning into notepad", "type_text"),
    ("press ctrl and s together", "press_key"),
    ("search the web for tomorrow's weather", "search_web"),
)

SYSTEM = ("You choose exactly one tool for the user's request. "
          "Call it; do not answer in prose.")


def _tools_for(instruction):
    from assistant import ai_brain
    return ai_brain.select_tools(instruction)


def _chosen_tool(message):
    calls = (message or {}).get("tool_calls") or []
    if not calls:
        return ""
    function = calls[0].get("function") or {}
    return str(function.get("name") or "")


def run(model, cases=None):
    """Run the probe cases against one model. Never raises for one case."""
    from assistant import ai_brain, model_selection, model_stats

    if not str(model or "").startswith("cloud:"):
        verdict = model_selection.check_local_model_eligibility(model, purpose="text")
        if not verdict["eligible"]:
            return {
                "model": model, "passed": 0, "total": 0,
                "rejected": True, "reason": verdict["reason"],
                "failures": [],
            }
    cases = tuple(cases or CASES)
    failures = []
    passed = 0
    for instruction, expected in cases:
        try:
            message = ai_brain.query_local_llm_chat(
                [{"role": "system", "content": SYSTEM},
                 {"role": "user", "content": instruction}],
                model=model, tools=_tools_for(instruction))
        except Exception as error:  # a broken probe must not break the run
            message = None
            failures.append((instruction, expected, f"error: {error}"))
            continue
        chosen = _chosen_tool(message)
        if chosen == expected:
            passed += 1
        else:
            failures.append((instruction, expected, chosen or "no tool call"))
    total = len(cases)
    model_stats.record_probe(model, passed, total)
    return {"model": model, "passed": passed, "total": total,
            "failures": failures}


def report(result):
    if result.get("rejected"):
        return f"{result['model']}: SKIPPED ({result.get('reason', 'ineligible')})"
    lines = [f"{result['model']}: {result['passed']}/{result['total']} "
             f"tool choices correct"]
    for instruction, expected, got in result["failures"]:
        lines.append(f"  - \"{instruction}\": wanted {expected}, got {got}")
    return "\n".join(lines)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv:
        models = argv
    else:
        from assistant import ai_brain
        models = [name for name in ai_brain.escalation_chain() if name]
    if not models:
        print("No models configured to probe.")
        return 1
    for model in models:
        print(report(run(model)), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
