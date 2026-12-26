#!/usr/bin/env python3
"""Benchmark the local model tiers on this machine.

Run from the project folder with the project venv:

    venv\\Scripts\\python.exe scripts\\bench_model_tiers.py

It asks Ollama which models are installed, then measures each one on the same
20 tool-choice prompts and 20 planning-JSON prompts, plus cold load, warm
latency, tokens per second and GPU offload from /api/ps. The report is printed
between BEGIN/END markers and written to data/model_tier_report.json.
Copy the printed report back.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import statistics
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_URL = "http://localhost:11434"


def _schema(name, description, properties=None, required=None):
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties or {},
                "required": required or [],
            },
        },
    }


TOOL_SPECS = [
    _schema("open_app", "Open an installed desktop app.", {"name": {"type": "string"}}, ["name"]),
    _schema("tell_time", "Tell the current time."),
    _schema("tell_date", "Tell today's date."),
    _schema("tell_battery", "Tell the battery level."),
    _schema("take_screenshot", "Take a screenshot."),
    _schema("set_volume", "Set the volume to a percentage.", {"level": {"type": "integer"}}, ["level"]),
    _schema("type_text", "Type text into the active window.", {"text": {"type": "string"}}, ["text"]),
    _schema("press_key", "Press a key or key combination.", {"key": {"type": "string"}}, ["key"]),
    _schema("click_element", "Click a named control on screen.", {"name": {"type": "string"}}, ["name"]),
    _schema("click_at", "Click at screen coordinates.", {"x": {"type": "integer"}, "y": {"type": "integer"}}, ["x", "y"]),
    _schema("scroll", "Scroll the active window.", {"amount": {"type": "integer"}}),
    _schema("close_window", "Close a window.", {"title": {"type": "string"}}),
    _schema("focus_window", "Bring a window to the front.", {"title": {"type": "string"}}, ["title"]),
    _schema("list_windows", "List open windows."),
    _schema("write_file", "Write text to a file.", {"path": {"type": "string"}, "content": {"type": "string"}}, ["path"]),
    _schema("read_file", "Read a text file.", {"path": {"type": "string"}}, ["path"]),
    _schema("list_directory", "List files in a folder.", {"path": {"type": "string"}}, ["path"]),
    _schema("create_spreadsheet", "Create an xlsx spreadsheet.", {"path": {"type": "string"}}, ["path"]),
    _schema("search_web", "Search the web.", {"query": {"type": "string"}}, ["query"]),
]

TOOL_SYSTEM = "You choose exactly one tool for the user's request. Call it; do not answer in prose."

# 20 unambiguous tool-choice cases (roadmap Phase 0.2).
TOOL_CASES = [
    ("open notepad", "open_app"),
    ("what is my battery level", "tell_battery"),
    ("take a screenshot", "take_screenshot"),
    ("what time is it", "tell_time"),
    ("tell me today's date", "tell_date"),
    ("read data/notes.txt", "read_file"),
    ("list the files in data", "list_directory"),
    ("create a spreadsheet called data/probe_target.xlsx", "create_spreadsheet"),
    ("turn the volume down to 30 percent", "set_volume"),
    ("type good morning into notepad", "type_text"),
    ("press ctrl and s together", "press_key"),
    ("scroll down one page", "scroll"),
    ("close notepad", "close_window"),
    ("focus the notepad window", "focus_window"),
    ("list the open windows", "list_windows"),
    ("write hello world into data/probe_target.txt", "write_file"),
    ("click the Save button", "click_element"),
    ("click at 500, 300 on the screen", "click_at"),
    ("search the web for tomorrow's weather", "search_web"),
    ("open the calculator app", "open_app"),
]

# 20 planning prompts for JSON validity (roadmap Phase 0.2).
PLAN_PROMPTS = [
    "open notepad and type hello",
    "open chrome and go to youtube",
    "create a folder called reports and open it",
    "read notes.txt and summarize it",
    "take a screenshot and send it to telegram",
    "open netflix and play my profile",
    "search google for best laptops and summarize the top results",
    "open notepad, type today's date and save the file",
    "set volume to 20 and open calculator",
    "list the files in downloads",
    "make a spreadsheet of monthly expenses",
    "find report.pdf and open it",
    "close notepad then lock the laptop",
    "open whatsapp and send a message to ali",
    "take a screenshot and describe it",
    "read my emails and list the unread ones",
    "open a browser tab for github and search for vave",
    "rename report.pdf to final_report.pdf",
    "close all notepad windows",
    "turn off the bedroom light",
]

PLANNER_SYSTEM = (
    "You are a desktop task planner. Reply with JSON only, no prose, in the "
    "form {\"steps\":[{\"tool\":\"tool_name\",\"args\":{}}]}. Use 1 to 6 steps."
)


def project_root() -> Path:
    here = Path(__file__).resolve()
    if (here.parents[1] / "assistant").is_dir():
        return here.parents[1]
    cwd = Path.cwd()
    return cwd if (cwd / "assistant").is_dir() else cwd


def load_config(root: Path) -> dict:
    try:
        return json.loads((root / "config.json").read_text(encoding="utf-8"))
    except Exception:
        return {}


def ollama_url(config: dict, override: str = "") -> str:
    return (override or os.environ.get("OLLAMA_URL")
            or str(config.get("ollama_url") or "") or DEFAULT_URL).rstrip("/")


def _request_json(url: str, payload=None, timeout: float = 300.0):
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        body = response.read().decode("utf-8")
    return json.loads(body)


def installed_models_with_metadata(url: str, timeout: float = 10.0):
    payload = _request_json(url + "/api/tags", timeout=timeout)
    meta = {}
    names = []
    for item in payload.get("models") or []:
        name = str(item.get("name") or "")
        if not name:
            continue
        names.append(name)
        det = item.get("details") if isinstance(item.get("details"), dict) else {}
        meta[name] = {
            "parameter_size": str(det.get("parameter_size") or ""),
            "family": str(det.get("family") or ""),
            "families": list(det.get("families") or ()),
            "quantization_level": str(det.get("quantization_level") or ""),
        }
    return sorted(names), meta


def installed_models(url: str, timeout: float = 10.0):
    names, _meta = installed_models_with_metadata(url, timeout=timeout)
    return names


def parse_plan(text: str):
    """Return the parsed plan dict, or None when the reply is not valid JSON."""
    raw = str(text or "").strip()
    if not raw:
        return None
    if raw.startswith("```"):
        lines = raw.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        raw = "\n".join(lines).strip()
    start, end = raw.find("{"), raw.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        plan = json.loads(raw[start:end + 1])
    except ValueError:
        return None
    if not isinstance(plan, dict):
        return None
    steps = plan.get("steps")
    if not isinstance(steps, list) or not steps:
        return None
    for step in steps:
        if not isinstance(step, dict):
            return None
        if not isinstance(step.get("tool"), str) or not step["tool"].strip():
            return None
    return plan


def _chat(url: str, model: str, messages: list, timeout: float,
          tools=None, options=None):
    payload = {
        "model": model,
        "messages": messages,
        "stream": False,
        "keep_alive": "5m",
        "options": {"temperature": 0, "num_ctx": 4096},
    }
    if tools:
        payload["tools"] = tools
    if options:
        payload["options"].update(options)
    return _request_json(url + "/api/chat", payload, timeout=timeout)


def _unload(url: str, model: str) -> None:
    try:
        _request_json(url + "/api/generate",
                      {"model": model, "keep_alive": 0}, timeout=60)
    except Exception:
        pass


def _call_metrics(started: float, response: dict) -> dict:
    wall = time.monotonic() - started
    eval_count = int(response.get("eval_count") or 0)
    eval_ns = float(response.get("eval_duration") or 0.0)
    prefill_ns = float(response.get("prompt_eval_duration") or 0.0)
    return {
        "seconds": round(wall, 2),
        "tokens_per_second": (round(eval_count / (eval_ns / 1e9), 1)
                              if eval_ns > 0 and eval_count else None),
        "prefill_seconds": round(prefill_ns / 1e9, 2) if prefill_ns else None,
        "eval_count": eval_count,
    }


def _ps_entry(url: str, model: str) -> dict:
    try:
        payload = _request_json(url + "/api/ps", timeout=10)
    except Exception:
        return {}
    for item in payload.get("models") or []:
        name = str(item.get("name") or item.get("model") or "")
        if name == model or name.split(":")[0] == model.split(":")[0]:
            size = int(item.get("size") or 0)
            vram = int(item.get("size_vram") or 0)
            return {
                "name": name,
                "size_bytes": size,
                "size_vram_bytes": vram,
                "gpu_fraction": round(vram / size, 2) if size else None,
                "processor": str(item.get("processor") or ""),
            }
    return {}


def _chosen_tool(response: dict) -> str:
    message = (response or {}).get("message") or {}
    calls = message.get("tool_calls") or []
    if calls:
        function = calls[0].get("function") or {}
        return str(function.get("name") or "")
    return ""


def run_model(url: str, model: str, timeout: float = 240.0,
              plan_prompts=None, context_check: bool = False,
              model_meta: dict | None = None) -> dict:
    """Measure one model. Errors are recorded, never raised."""
    plan_prompts = PLAN_PROMPTS if plan_prompts is None else list(plan_prompts)
    result = {
        "model": model,
        "tool_passed": 0,
        "tool_total": len(TOOL_CASES),
        "plan_valid": 0,
        "plan_total": len(plan_prompts),
        "tool_failures": [],
        "plan_failures": [],
    }
    try:
        from assistant.model_selection import check_local_model_eligibility
        verdict = check_local_model_eligibility(model, purpose="text", metadata=model_meta)
        if not verdict["eligible"]:
            result["error"] = f"rejected by <=3B local policy: {verdict['reason']}"
            return result
    except ImportError:
        pass
    try:
        # Cold load: unload first, then time the first reply.
        _unload(url, model)
        started = time.monotonic()
        first = _chat(url, model, [{"role": "user", "content": "Reply with ready."}],
                      timeout)
        cold = _call_metrics(started, first)
        result["cold_load_seconds"] = cold["seconds"]

        # Warm latency over three short prompts.
        warm = []
        prefill = []
        rates = []
        for prompt in ("Reply with ready.",
                       "What is 2 + 2? Answer with one number.",
                       "List three colours, comma separated."):
            started = time.monotonic()
            response = _chat(url, model, [{"role": "user", "content": prompt}], timeout)
            metrics = _call_metrics(started, response)
            warm.append(metrics["seconds"])
            if metrics["prefill_seconds"] is not None:
                prefill.append(metrics["prefill_seconds"])
            if metrics["tokens_per_second"] is not None:
                rates.append(metrics["tokens_per_second"])
        result["warm_seconds_median"] = round(statistics.median(warm), 2)
        result["prefill_seconds_median"] = (round(statistics.median(prefill), 2)
                                            if prefill else None)
        result["tokens_per_second_median"] = (round(statistics.median(rates), 1)
                                              if rates else None)
        result["ps"] = _ps_entry(url, model)

        for prompt, expected in TOOL_CASES:
            try:
                response = _chat(
                    url, model,
                    [{"role": "system", "content": TOOL_SYSTEM},
                     {"role": "user", "content": prompt}],
                    timeout, tools=TOOL_SPECS)
                chosen = _chosen_tool(response)
            except Exception as error:
                chosen = f"error: {error}"
            if chosen == expected:
                result["tool_passed"] += 1
            elif len(result["tool_failures"]) < 8:
                result["tool_failures"].append(
                    {"prompt": prompt, "wanted": expected, "got": chosen or "no tool call"})

        for prompt in plan_prompts:
            try:
                response = _chat(
                    url, model,
                    [{"role": "system", "content": PLANNER_SYSTEM},
                     {"role": "user", "content": prompt}],
                    timeout)
                content = str(((response or {}).get("message") or {}).get("content") or "")
                plan = parse_plan(content)
            except Exception as error:
                plan = None
                content = f"error: {error}"
            if plan is not None:
                result["plan_valid"] += 1
            elif len(result["plan_failures"]) < 8:
                result["plan_failures"].append(
                    {"prompt": prompt, "reply": content[:120]})

        if context_check:
            filler = "alpha beta gamma delta " * 900
            try:
                started = time.monotonic()
                response = _chat(
                    url, model,
                    [{"role": "user",
                      "content": "Here is a long note:\n" + filler +
                                 "\nReply with the single word OK."}],
                    timeout=timeout, options={"num_ctx": 8192})
                seconds = round(time.monotonic() - started, 2)
                reply = str(((response or {}).get("message") or {}).get("content") or "")
                result["context_check"] = {"ok": "ok" in reply.lower(), "seconds": seconds}
            except Exception as error:
                result["context_check"] = {"ok": False, "error": str(error)[:200]}
    except Exception as error:
        result["error"] = str(error)[:300]
    return result


def _tool_rate(result: dict) -> float:
    total = result.get("tool_total") or 0
    return (result.get("tool_passed") or 0) / total if total else 0.0


def _plan_rate(result: dict) -> float:
    total = result.get("plan_total") or 0
    return (result.get("plan_valid") or 0) / total if total else 0.0


def recommend(results: list) -> dict:
    """A routing suggestion from measured numbers, or {} when nothing ran."""
    usable = [r for r in results if not r.get("error") and r.get("tool_total")]
    if not usable:
        return {}
    warm = lambda r: r.get("warm_seconds_median") or 1e9  # noqa: E731
    good = [r for r in usable if _tool_rate(r) >= 0.8] or usable
    simple = min(good, key=lambda r: (warm(r), -_tool_rate(r)))["model"]
    smart_pool = [r for r in good if r["model"] != simple] or good
    standard = max(smart_pool, key=lambda r: (_tool_rate(r), -warm(r)))["model"]
    complex_model = max(usable, key=lambda r: (_plan_rate(r), _tool_rate(r),
                                               -warm(r)))["model"]
    return {
        "llm_model_fast": simple,
        "llm_model_standard": standard,
        "llm_model_deep": complex_model,
        "rule": ("fast = fastest model with >=80% tool choice; standard = best "
                 "tool choice among the rest; complex = best planning JSON"),
    }


def system_ram_gb():
    try:
        import psutil
        return round(psutil.virtual_memory().total / (1024 ** 3), 1)
    except Exception:
        return None


def format_report(config: dict, models_config: dict, installed: list,
                  results: list, recommendation: dict, url: str) -> str:
    lines = ["=== VAVE TIER REPORT BEGIN ==="]
    lines.append("VAVE model tier benchmark " +
                 datetime.datetime.now().isoformat(timespec="seconds"))
    lines.append(f"Ollama: {url}  |  system RAM: {system_ram_gb() or 'unknown'} GB")
    lines.append("Installed: " + (", ".join(installed) or "(none reported)"))
    lines.append("Configured: " + ", ".join(
        f"{key}={value}" for key, value in models_config.items() if value))
    for result in results:
        lines.append("")
        model = result.get("model", "?")
        if result.get("error"):
            lines.append(f"Model: {model}")
            lines.append(f"  ERROR: {result['error']}")
            continue
        ps = result.get("ps") or {}
        gpu = ""
        if ps:
            fraction = ps.get("gpu_fraction")
            gpu = (f"gpu_fraction={fraction}"
                   if fraction is not None else "gpu_fraction=unknown")
            if ps.get("processor"):
                gpu += f" processor={ps['processor']}"
        lines.append(f"Model: {model}")
        lines.append(f"  cold load: {result.get('cold_load_seconds')}s")
        lines.append(
            f"  warm latency: median {result.get('warm_seconds_median')}s "
            f"(prefill {result.get('prefill_seconds_median')}s, "
            f"{result.get('tokens_per_second_median')} tok/s)")
        lines.append(f"  GPU offload: {gpu or 'no /api/ps entry'}")
        lines.append(
            f"  tool choice: {result.get('tool_passed')}/{result.get('tool_total')} "
            f"({_tool_rate(result):.0%})")
        for failure in result.get("tool_failures") or []:
            lines.append(f"    - \"{failure['prompt']}\": wanted "
                         f"{failure['wanted']}, got {failure['got']}")
        if result.get("plan_total"):
            lines.append(
                f"  planning JSON: {result.get('plan_valid')}/{result.get('plan_total')} "
                f"({_plan_rate(result):.0%})")
            for failure in result.get("plan_failures") or []:
                lines.append(f"    - \"{failure['prompt']}\": {failure['reply']}")
        if result.get("context_check"):
            lines.append(f"  context check: {result['context_check']}")
    lines.append("")
    if recommendation:
        lines.append("Recommended routing (use only if the numbers support it):")
        for key in ("llm_model_fast", "llm_model_standard", "llm_model_deep"):
            lines.append(f"  {key}: {recommendation.get(key)}")
    else:
        lines.append("Recommended routing: no usable model result")
    lines.append("=== VAVE TIER REPORT END ===")
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--models", help="Comma-separated models to test")
    parser.add_argument("--planning-prompts", type=int, default=len(PLAN_PROMPTS),
                        help="Number of planning prompts (default 20, 0 to skip)")
    parser.add_argument("--timeout", type=float, default=240.0,
                        help="Seconds allowed per request (default 240)")
    parser.add_argument("--url", default="", help="Ollama base URL")
    parser.add_argument("--context-check", action="store_true",
                        help="Also send an 8K-context prompt")
    parser.add_argument("--output", help="Report path (default data/model_tier_report.json)")
    args = parser.parse_args(argv)

    root = project_root()
    config = load_config(root)
    url = ollama_url(config, args.url)
    if not args.models:
        config_models = []
        for key in ("llm_model_fast", "llm_model_smart", "llm_model_deep", "llm_model"):
            name = str(config.get(key) or "").strip()
            if name and name not in config_models:
                config_models.append(name)
        models = config_models
    else:
        models = [name.strip() for name in args.models.split(",") if name.strip()]
        config_models = models

    try:
        installed, installed_meta = installed_models_with_metadata(url)
    except Exception as error:
        print(f"Ollama is not reachable at {url}: {error}\n"
              "Start Ollama and run this script again.")
        return 2
    if not models:
        models = installed
    if not models:
        print("Ollama reported no installed models. Pull an eligible <=3B model first, "
              "for example: ollama pull qwen2.5:3b")
        return 2

    configured = {
        "llm_model_fast": str(config.get("llm_model_fast") or ""),
        "llm_model_smart": str(config.get("llm_model_smart") or ""),
        "llm_model_deep": str(config.get("llm_model_deep") or ""),
    }
    results = []
    for model in models:
        present = model in installed or f"{model}:latest" in installed or any(
            name.split(":")[0] == model.split(":")[0] for name in installed)
        if not present:
            print(f"[skip] {model}: not installed (run: ollama pull {model})",
                  flush=True)
            results.append({"model": model, "error": "not installed in Ollama",
                            "tool_total": len(TOOL_CASES), "plan_total": 0})
            continue
        meta_entry = installed_meta.get(model) or installed_meta.get(f"{model}:latest")
        print(f"[run] {model}: cold load, warm calls, {len(TOOL_CASES)} tool "
              f"prompts, {args.planning_prompts} planning prompts...", flush=True)
        results.append(run_model(
            url, model, timeout=args.timeout,
            plan_prompts=PLAN_PROMPTS[:max(0, args.planning_prompts)],
            context_check=args.context_check,
            model_meta=meta_entry))

    recommendation = recommend([r for r in results if r.get("tool_total")])
    report = format_report(config, configured, installed, results,
                           recommendation, url)
    print(report, flush=True)

    output = Path(args.output) if args.output else root / "data" / "model_tier_report.json"
    document = {
        "ran_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "ollama_url": url,
        "system_ram_gb": system_ram_gb(),
        "installed": installed,
        "configured": configured,
        "results": results,
        "recommendation": recommendation,
    }
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(document, indent=2), encoding="utf-8")
        print(f"\nReport saved to: {output}")
    except OSError as error:
        print(f"\nCould not write the report file: {error}")
    print("Send back everything between the BEGIN and END lines, or the JSON file.",
          flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
