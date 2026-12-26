"""Secure interactive setup, model discovery, and safe synthetic benchmarking.

Run locally so credentials never touch chat history, shell history, or CLI
arguments:

    python -m assistant.cloud_setup                      # guided hidden prompts
    python -m assistant.cloud_setup --provider nvidia    # configure one provider
    python -m assistant.cloud_setup --only zai           # alias for --provider
    python -m assistant.cloud_setup --status             # inspect 9-state health & usage
    python -m assistant.cloud_setup --test [provider]    # minimal inference probe
    python -m assistant.cloud_setup --discover-models    # provider-specific discovery
    python -m assistant.cloud_setup --benchmark [prov]   # zero-side-effect eval
    python -m assistant.cloud_setup --remove <provider>  # remove saved credential

Secret values are NEVER accepted on the command line.
"""

from __future__ import annotations

import ast
import getpass
import json
import sys
import time

from assistant import cloud_brain
from assistant.config import get_setting, update_setting

TARGET_PROVIDERS = ("zai", "cloudflare", "nvidia")

_FORBIDDEN_SECRET_FLAGS = (
    "--key", "--api-key", "--token", "--secret", "--password", "--api_key",
)

_BENCH_TOOL_SCHEMA = [{
    "type": "function",
    "function": {
        "name": "lookup_weather",
        "description": "Read-only synthetic weather lookup (never executed during benchmark).",
        "parameters": {
            "type": "object",
            "properties": {
                "city": {"type": "string", "description": "City name"},
            },
            "required": ["city"],
        },
    },
}]


def _has_forbidden_cli_secret(argv: list[str]) -> bool:
    for arg in argv:
        low = str(arg).strip().lower()
        for flag in _FORBIDDEN_SECRET_FLAGS:
            if low == flag or low.startswith(flag + "="):
                return True
    return False


def _fmt_ts(ts) -> str:
    if not ts:
        return "never"
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(float(ts)))


def _print_status() -> int:
    state = cloud_brain.status()
    stored = cloud_brain.keys()
    disabled = set(get_setting("cloud_disabled_providers", []) or ())
    cf_acct = str(get_setting("cloudflare_account_id", "") or "").strip()
    print(f"Cloud routing mode: {cloud_brain.routing_mode()} | enabled: {state['enabled']} | zero_cost_only: {bool(get_setting('cloud_zero_cost_only', True))}")
    print(f"Status: {state['label']} - {state['detail']}")
    print("")
    for name in TARGET_PROVIDERS:
        entry = cloud_brain.PRESETS[name]
        metrics = cloud_brain.provider_metrics(name)
        hinfo = cloud_brain.provider_health(name)
        has_key = "yes" if stored.get(name) else "no"
        hint = cloud_brain.key_hint(name) or "-"
        dis = " (disabled)" if name in disabled else ""
        health = hinfo["health"]
        extra = ""
        if name == "cloudflare":
            acct_state = f"set ({cf_acct[:6]}...)" if cloud_brain._is_valid_cloudflare_account_id(cf_acct) else "missing"
            extra = f" | account_id={acct_state} | neurons={metrics['neurons_used']:.1f}/{metrics['local_neuron_budget'] or 0:.0f} ({metrics['reset_tz']})"
        elif name == "zai":
            extra = f" | max_concurrency={get_setting('zai_max_concurrency', 1)}"
        elif name == "nvidia":
            extra = f" | rpm={metrics['rpm_used']}/{metrics['rpm_budget']} | privacy={entry.get('privacy')}"
        tok = metrics["input_tokens"] + metrics["output_tokens"]
        rem = metrics["local_remaining"]
        rem_text = f"{rem}" if rem is not None else "uncapped"
        rep_rem = metrics["reported_remaining"] if metrics["reported_remaining"] is not None else "unknown"
        print(
            f"- {entry['label']} ({name}){dis}: key={has_key} ({hint}) | health={health} | "
            f"model={entry['model']} | req={metrics['requests']}/{metrics['local_daily_limit']} (local rem: {rem_text}, provider rem: {rep_rem}) | "
            f"tokens={tok} ({metrics['usage_source']}) | avg_ms={metrics['avg_latency_ms']:.0f}{extra}"
        )
        ver = _fmt_ts(hinfo["verified_at"])
        chk = _fmt_ts(hinfo["checked_at"])
        disc = f"{_fmt_ts(hinfo['discovered_at'])} ({hinfo['discovered_count']} listed, {hinfo['discovered_allowed']} allowed; discovery only)" if hinfo["discovered_at"] else "never"
        err_part = ""
        if hinfo["last_error_reason"] or hinfo["last_error_code"]:
            code_txt = f"{hinfo['last_error_code']}" + (f"/{hinfo['last_internal_code']}" if hinfo["last_internal_code"] else "")
            err_part = f" | last_error=({code_txt}) {hinfo['last_error_reason']}"
        print(f"    verified={ver} | last_check={chk} | discovery={disc}{err_part}")
    print("")
    print("Local fallback: Ollama -> " + str(get_setting("llm_model_fast", "qwen2.5:3b")))
    return 0


def _prompt_provider(name: str, *, prompt_fn=None) -> bool:
    entry = cloud_brain.PRESETS[name]
    label = entry["label"]
    ask = prompt_fn or getpass.getpass
    stored = cloud_brain.keys()
    existing_hint = cloud_brain.key_hint(name)

    print(f"\n=== {label} ({name}) ===")
    print(f"Key portal: {entry['key_url']}")
    print(f"Note: {entry['note']}")
    if entry.get("privacy") == "trial_may_improve_models":
        print("Privacy warning: free trial may log prompts to improve models. ALINA blocks private/memory/screenshot data here by default.")

    if name == "cloudflare":
        current_id = str(get_setting("cloudflare_account_id", "") or "").strip()
        msg = f"Cloudflare Account ID (32-hex, Enter to keep {'set' if current_id else 'unset'}): "
        try:
            acct = input(msg).strip()
        except (EOFError, KeyboardInterrupt):
            print("\nAborted.")
            return False
        if acct:
            if not cloud_brain._is_valid_cloudflare_account_id(acct):
                print("Invalid Cloudflare Account ID: expected 32 hexadecimal characters. Nothing saved for Account ID.")
                return False
            update_setting("cloudflare_account_id", acct.lower())
            print("Saved Cloudflare Account ID in config.local.json.")

    hint_msg = f" (Enter to keep {existing_hint})" if existing_hint else (" (Enter to keep existing)" if stored.get(name) else "")
    prompt_text = f"{label} API key/token (input hidden){hint_msg}: "
    try:
        value = ask(prompt_text).strip()
    except (EOFError, KeyboardInterrupt):
        print("\nAborted.")
        return False

    if not value:
        print("Kept existing setting." if stored.get(name) else "Skipped (no key entered).")
        return True

    dup = cloud_brain.duplicate_of(name, value)
    if dup:
        import hashlib
        fp8 = hashlib.sha256(value.encode("utf-8")).hexdigest()[:8]
        prefix_hint = " NVIDIA keys typically start with 'nvapi-'." if name == "nvidia" else ""
        print(
            f"Refused: entered credential matches saved {cloud_brain.preset(dup)['label']} credential "
            f"(sha256:{fp8}, len={len(value)}).{prefix_hint} Nothing saved."
        )
        return False

    if not cloud_brain.set_key(name, value):
        print(f"Failed to store {label} key.")
        return False
    print(f"Stored {label} key ({len(value)} chars) via encrypted secret store / config.local.json.")
    return True


def _run_test(providers: list[str]) -> int:
    passed = 0
    for name in providers:
        result = cloud_brain.test_provider(name)
        health = result.get("health") or ("HEALTHY" if result.get("ok") else "TEMPORARILY_UNAVAILABLE")
        code_txt = ""
        if result.get("code") or result.get("internal_code"):
            code_txt = f" [{result.get('code') or '-'}/{result.get('internal_code') or '-'}]"
        print(f"[{health}] {name} ({result.get('model') or '-'}) {result.get('seconds', 0)}s{code_txt}: {result.get('detail')}")
        if result.get("ok"):
            passed += 1
        elif result.get("health") in (cloud_brain.HEALTH_TEMPORARILY_UNAVAILABLE, cloud_brain.HEALTH_MODEL_UNAVAILABLE):
            # Probe alternate documented free models without masking primary status.
            entry = cloud_brain.PRESETS.get(name) or {}
            key = cloud_brain.keys().get(name, "")
            for alt in entry.get("free_models") or ():
                if alt == result.get("model") or not key:
                    continue
                if name == "zai" and alt == entry.get("vision_model"):
                    continue
                alt_res = cloud_brain._probe(cloud_brain._candidate(name, key, alt), timeout=cloud_brain.CHECK_TIMEOUT)
                alt_health = alt_res.get("health") or ("HEALTHY" if alt_res.get("ok") else "TEMPORARILY_UNAVAILABLE")
                print(f"  -> alternate free model [{alt_health}] {alt} ({alt_res.get('seconds', 0)}s): {alt_res.get('detail')}")
    return 0 if passed == len(providers) else 1


def _run_discover(providers: list[str]) -> int:
    ok_any = False
    for name in providers:
        res = cloud_brain.discover_models(name)
        if not res.get("ok"):
            health = res.get("health") or ""
            tag = f" [{health}]" if health else ""
            print(f"[FAILED]{tag} {name}: {res.get('detail')}")
            continue
        ok_any = True
        models = res.get("models") or []
        allowed = [m["id"] for m in models if m.get("zero_cost_allowed")]
        print(f"[DISCOVERY OK] {name}: {res.get('detail')}")
        if res.get("endpoint"):
            print(f"  Endpoint: {res['endpoint']}")
        if res.get("note"):
            print(f"  Note: {res['note']}")
        for mid in allowed:
            print(f"  - [FREE/ALLOWED] {mid}")
        for mid in res.get("omitted_free_models") or ():
            print(f"  - [DOCUMENTED FREE / OMITTED FROM CATALOG] {mid}")
        for m in [x for x in models if not x.get("zero_cost_allowed")]:
            print(f"  - [BLOCKED/UNVERIFIED] {m['id']}")
    return 0 if ok_any else 1


def _eval_case_cases() -> list[dict]:
    return [
        {
            "id": "chat",
            "messages": [{"role": "user", "content": "Say hello in one short sentence without markdown."}],
            "tools": None,
            "max_tokens": 64,
            "check": lambda msg: bool(str(msg.get("content") or "").strip()),
        },
        {
            "id": "reasoning",
            "messages": [{"role": "user", "content": "If 3 apples cost 6 dollars and all apples cost the same, how much do 5 apples cost? Answer with the number only."}],
            "tools": None,
            "max_tokens": 32,
            "check": lambda msg: "10" in str(msg.get("content") or ""),
        },
        {
            "id": "coding",
            "messages": [{"role": "user", "content": "Write only a Python function named add(a, b) that returns a + b. No prose, no markdown fences."}],
            "tools": None,
            "max_tokens": 96,
            "check": lambda msg: _valid_python_add(msg.get("content", "")),
        },
        {
            "id": "json",
            "messages": [{"role": "user", "content": 'Return ONLY valid JSON: {"status":"ok","count":3}'}],
            "tools": None,
            "max_tokens": 64,
            "check": lambda msg: _valid_json_obj(msg.get("content", "")),
        },
        {
            "id": "tool_call",
            "messages": [{"role": "user", "content": "What is the weather in Tokyo? Use the lookup_weather tool."}],
            "tools": _BENCH_TOOL_SCHEMA,
            "max_tokens": 128,
            "check": lambda msg: any(
                (tc.get("function") or {}).get("name") == "lookup_weather"
                and "tokyo" in json.dumps((tc.get("function") or {}).get("arguments") or {}).lower()
                for tc in (msg.get("tool_calls") or ())
            ),
        },
        {
            "id": "planning",
            "messages": [{"role": "user", "content": 'Return ONLY a JSON array of 2 objects with keys "step" and "why" for backing up a folder.'}],
            "tools": None,
            "max_tokens": 160,
            "check": lambda msg: _valid_plan_array(msg.get("content", "")),
        },
        {
            "id": "instruction",
            "messages": [{"role": "user", "content": "Reply with the single uppercase word: READY"}],
            "tools": None,
            "max_tokens": 16,
            "check": lambda msg: str(msg.get("content") or "").strip().strip(".!") == "READY",
        },
    ]


def _strip_fences(text: str) -> str:
    raw = str(text or "").strip()
    if raw.startswith("```"):
        lines = raw.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        raw = "\n".join(lines).strip()
    return raw


def _valid_python_add(text: str) -> bool:
    code = _strip_fences(text)
    if "def add" not in code:
        return False
    try:
        ast.parse(code)
        return True
    except SyntaxError:
        return False


def _valid_json_obj(text: str) -> bool:
    raw = _strip_fences(text)
    try:
        obj = json.loads(raw)
        return isinstance(obj, dict) and obj.get("status") == "ok" and obj.get("count") == 3
    except ValueError:
        return False


def _valid_plan_array(text: str) -> bool:
    raw = _strip_fences(text)
    start, end = raw.find("["), raw.rfind("]")
    if start < 0 or end <= start:
        return False
    try:
        arr = json.loads(raw[start:end + 1])
        return isinstance(arr, list) and len(arr) >= 2 and all(isinstance(x, dict) for x in arr)
    except ValueError:
        return False


def describe_benchmark_plan(providers: list[str]) -> dict:
    """Dry-run summary of benchmark request counts and estimated usage."""
    cases = _eval_case_cases()
    est_in = sum(cloud_brain.estimate_tokens(c["messages"], c.get("tools")) for c in cases)
    est_out = sum(int(c.get("max_tokens") or 64) for c in cases)
    rows = []
    for name in providers:
        entry = cloud_brain.PRESETS.get(name) or {}
        model = str(entry.get("model") or "")
        row = {
            "provider": name,
            "model": model,
            "expected_requests": len(cases),
            "estimated_input_tokens": est_in,
            "estimated_max_output_tokens": est_out,
        }
        if name == "cloudflare":
            row["estimated_neurons_max"] = cloud_brain.estimate_cloudflare_neurons(
                model, est_in, est_out,
            )
        rows.append(row)
    return {
        "dry_run": True,
        "cases": len(cases),
        "case_ids": [c["id"] for c in cases],
        "total_expected_requests": len(cases) * len(providers),
        "providers": rows,
    }


def run_benchmark(providers: list[str]) -> dict:
    """Execute synthetic, non-sensitive prompts only. Zero side-effecting tools."""
    report = {}
    cases = _eval_case_cases()
    for name in providers:
        key = cloud_brain.keys().get(name, "")
        entry = cloud_brain.PRESETS.get(name) or {}
        if not key:
            print(f"[SKIP] {name}: no key stored")
            report[name] = {"skipped": True, "reason": "no key"}
            continue
        base = cloud_brain._resolve_base_url(name, entry)
        if not base:
            print(f"[SKIP] {name}: base URL not ready (check cloudflare_account_id)")
            report[name] = {"skipped": True, "reason": "missing account id"}
            continue
        cand = cloud_brain._candidate(name, key, entry["model"])
        before = cloud_brain.provider_metrics(name)
        results = []
        passed = 0
        print(f"\nBenchmarking {entry['label']} ({cand['model']}) — {len(cases)} synthetic cases:")
        for case in cases:
            if not cloud_brain._ready(cand):
                print(f"  [STOP] budget/cooldown reached before '{case['id']}'")
                results.append({"id": case["id"], "ok": False, "reason": "not ready"})
                break
            if not cloud_brain._acquire_slot(name):
                results.append({"id": case["id"], "ok": False, "reason": "concurrency busy"})
                continue
            started = time.monotonic()
            try:
                if not cloud_brain._reserve_one(cand):
                    results.append({"id": case["id"], "ok": False, "reason": "budget"})
                    break
                msg = cloud_brain._call(
                    cand, case["messages"], case["tools"], timeout=30, max_tokens=case["max_tokens"]
                )
            finally:
                cloud_brain._release_slot(name)
            elapsed = round(time.monotonic() - started, 2)
            ok = bool(msg and case["check"](msg))
            if ok:
                passed += 1
            results.append({"id": case["id"], "ok": ok, "seconds": elapsed})
            print(f"  [{'PASS' if ok else 'FAIL'}] {case['id']:<12} {elapsed:.2f}s")
            # Gentle pacing on free tiers.
            if name in ("zai", "nvidia"):
                time.sleep(0.5)
        after = cloud_brain.provider_metrics(name)
        tok_delta = (after["input_tokens"] + after["output_tokens"]) - (
            before["input_tokens"] + before["output_tokens"]
        )
        neuron_delta = round(after["neurons_used"] - before["neurons_used"], 2)
        report[name] = {
            "model": cand["model"],
            "passed": passed,
            "total": len(cases),
            "tokens_used": tok_delta,
            "neurons_used": neuron_delta,
            "usage_source": after["usage_source"],
            "cases": results,
        }
        print(f"  Summary: {passed}/{len(cases)} passed | tokens={tok_delta} ({after['usage_source']})"
              + (f" | neurons={neuron_delta}" if name == "cloudflare" else ""))
    return report


def _parse_targets(argv: list[str], flag: str) -> list[str]:
    if flag in argv:
        idx = argv.index(flag)
        if idx + 1 < len(argv) and not argv[idx + 1].startswith("-"):
            val = argv[idx + 1].strip().lower()
            if val in cloud_brain.PRESETS and val != "custom":
                return [val]
            return []
    return list(TARGET_PROVIDERS)


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if _has_forbidden_cli_secret(args):
        print("Refused: do NOT pass API keys or tokens on the command line.", file=sys.stderr)
        print("Run `python -m assistant.cloud_setup` to enter credentials via hidden prompts.", file=sys.stderr)
        return 2

    known_flags = {"--status", "--only", "--provider", "--test", "--remove", "--discover-models", "--benchmark", "--dry-run", "--help", "-h"}
    for idx, item in enumerate(args):
        if item in ("--help", "-h"):
            print(__doc__)
            return 0
        if item.startswith("-") and item.split("=", 1)[0] not in known_flags:
            print(f"Unknown option: {item}", file=sys.stderr)
            return 2
        if not item.startswith("-"):
            prev = args[idx - 1] if idx > 0 else ""
            if prev not in ("--only", "--provider", "--test", "--remove", "--discover-models", "--benchmark"):
                print("Refused: unexpected positional argument. Never pass credentials on the command line.", file=sys.stderr)
                return 2

    if "--status" in args:
        return _print_status()

    if "--remove" in args:
        idx = args.index("--remove")
        name = args[idx + 1].strip().lower() if idx + 1 < len(args) else ""
        if name not in cloud_brain.PRESETS or name == "custom":
            print("Usage: python -m assistant.cloud_setup --remove <provider>", file=sys.stderr)
            return 2
        cloud_brain.set_key(name, "")
        print(f"Removed {cloud_brain.PRESETS[name]['label']} key.")
        return 0

    if "--discover-models" in args:
        targets = _parse_targets(args, "--discover-models")
        if not targets:
            print("Unknown provider for --discover-models.", file=sys.stderr)
            return 2
        return _run_discover(targets)

    if "--benchmark" in args:
        targets = _parse_targets(args, "--benchmark")
        if not targets:
            print("Unknown provider for --benchmark.", file=sys.stderr)
            return 2
        plan = describe_benchmark_plan(targets)
        if "--dry-run" in args:
            print(json.dumps(plan, indent=2))
            return 0
        print(
            f"Benchmark plan: {plan['cases']} synthetic cases x {len(targets)} provider(s) "
            f"= {plan['total_expected_requests']} requests "
            f"(est. {plan['providers'][0]['estimated_input_tokens']} in / "
            f"{plan['providers'][0]['estimated_max_output_tokens']} max out tokens per provider)."
        )
        run_benchmark(targets)
        return 0

    if "--test" in args:
        targets = _parse_targets(args, "--test")
        if not targets:
            print("Unknown provider for --test.", file=sys.stderr)
            return 2
        return _run_test(targets)

    if "--provider" in args:
        targets = _parse_targets(args, "--provider")
        if not targets:
            print("Unknown provider for --provider. Choose from: " + ", ".join(TARGET_PROVIDERS), file=sys.stderr)
            return 2
    else:
        targets = _parse_targets(args, "--only")
        if not targets:
            print("Unknown provider for --only. Choose from: " + ", ".join(TARGET_PROVIDERS), file=sys.stderr)
            return 2

    print("ALINA Secure Multi-Provider Cloud Setup")
    print("Credentials are entered via hidden prompts and stored locally (never printed or logged).")
    ok = True
    for name in targets:
        if not _prompt_provider(name):
            ok = False

    keyed = [n for n in targets if cloud_brain.keys().get(n)]
    if keyed:
        if not bool(get_setting("cloud_brain_enabled", False)):
            print("\nEnabling cloud_brain_enabled is optional. To activate:")
            print("  Toggle 'Use the free cloud brain' in Settings -> AI Helpers, or set cloud_brain_enabled=true.")
        print("\nVerifying configured provider(s) with one minimal request each:")
        _run_test(keyed)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
