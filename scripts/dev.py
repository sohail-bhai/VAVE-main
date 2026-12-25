#!/usr/bin/env python3
"""Unified, zero-dependency static development helper for ALINA.

Never imports application modules (zero runtime side effects), never reads
credentials, redacts secret-like patterns in output, and stores its incremental
AST index outside the repository under the OS temp directory.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
INDEX_SCHEMA = 1
SCAN_DIRS = ("assistant", "gui", "scripts", "tests")
ROOT_PY_FILES = ("main.py", "vave_gui.py")

_SECRET_PATTERNS = (
    (re.compile(r"sk-[A-Za-z0-9]{20,}"), "[REDACTED_KEY]"),
    (re.compile(r"nvapi-[A-Za-z0-9_-]{16,}"), "[REDACTED_NVAPI]"),
    (re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"), "[REDACTED_GH_TOKEN]"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "[REDACTED_AWS_KEY]"),
    (re.compile(r"\bAC[0-9a-f]{32}\b"), "[REDACTED_SID]"),
    (re.compile(r"(?i)(api[_-]?key|token|secret|password|authorization)\s*[:=]\s*[^\s,'\"]+"), r"\1=[REDACTED]"),
)

_CROSS_CUTTING_TESTS = {
    "assistant/config.py": ["tests.test_config", "tests.test_config_contract", "tests.test_config_reliability"],
    "assistant/config_defaults.py": ["tests.test_config_contract", "tests.test_wp3b3_config_controls"],
    "assistant/guard.py": ["tests.test_safety_hardening", "tests.test_origin_isolation", "tests.test_security"],
    "assistant/settings_transfer.py": ["tests.test_round2_features", "tests.test_wp3b3_config_controls"],
    "assistant/self_evolution/auto_implementer.py": ["tests.test_self_evolution", "tests.test_wp3b3_config_controls"],
    "assistant/tool_groups.py": ["tests.test_wp3b1_reachability"],
    "assistant/tool_schemas/google.py": ["tests.test_wp3b1_reachability"],
    "assistant/web_api.py": ["tests.test_redirect_credentials", "tests.test_report_security"],
    "assistant/speech.py": ["tests.test_alina", "tests.test_speech_lifecycle", "tests.test_wp3b3_config_controls"],
    "assistant/system_tasks.py": ["tests.test_wp3b3_config_controls", "tests.test_alina"],
    "assistant/commands.py": ["tests.test_command_routing", "tests.test_wp3b3_config_controls"],
}


def redact(text: str) -> str:
    out = text
    for pat, repl in _SECRET_PATTERNS:
        out = pat.sub(repl, out)
    return out


def _git(*args: str, strip: bool = True) -> str:
    try:
        res = subprocess.run(
            ["git", *args],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
        )
        if res.returncode != 0:
            return ""
        return res.stdout.strip() if strip else res.stdout.rstrip("\r\n")
    except Exception:
        return ""


def _index_path() -> Path:
    digest = hashlib.sha1(str(REPO_ROOT.resolve()).encode("utf-8")).hexdigest()[:12]
    return Path(tempfile.gettempdir()) / f"alina_dev_index_{digest}.json"


def _module_name(rel_path: str) -> str:
    p = rel_path.replace("\\", "/")
    if p.endswith("/__init__.py"):
        p = p[:-12]
    elif p.endswith(".py"):
        p = p[:-3]
    return p.replace("/", ".")


def _iter_py_files() -> list[Path]:
    files: list[Path] = []
    for name in ROOT_PY_FILES:
        p = REPO_ROOT / name
        if p.is_file():
            files.append(p)
    for folder in SCAN_DIRS:
        base = REPO_ROOT / folder
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*.py")):
            if "__pycache__" in p.parts:
                continue
            files.append(p)
    return files


def _parse_file(path: Path) -> dict[str, Any]:
    rel = path.relative_to(REPO_ROOT).as_posix()
    st = path.stat()
    info: dict[str, Any] = {
        "path": rel,
        "module": _module_name(rel),
        "mtime": st.st_mtime_ns,
        "size": st.st_size,
        "imports": [],
        "symbols": [],
        "config_keys": [],
    }
    try:
        source = path.read_text(encoding="utf-8", errors="replace")
        tree = ast.parse(source, filename=rel)
    except Exception:
        return info

    imports: set[str] = set()
    symbols: list[dict[str, Any]] = []
    cfg_keys: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if node.level == 0 and mod:
                imports.add(mod)
                for alias in node.names:
                    if alias.name != "*":
                        imports.add(f"{mod}.{alias.name}")
        elif isinstance(node, ast.Call):
            fn = node.func
            name = fn.id if isinstance(fn, ast.Name) else (fn.attr if isinstance(fn, ast.Attribute) else "")
            if name in ("get_setting", "get_int_setting", "get_float_setting", "update_setting") and node.args:
                arg0 = node.args[0]
                if isinstance(arg0, ast.Constant) and isinstance(arg0.value, str):
                    cfg_keys.add(arg0.value)

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            kind = "class" if isinstance(node, ast.ClassDef) else "def"
            symbols.append({
                "name": node.name,
                "kind": kind,
                "line": node.lineno,
                "end_line": getattr(node, "end_lineno", node.lineno),
            })

    info["imports"] = sorted(imports)
    info["symbols"] = symbols
    info["config_keys"] = sorted(cfg_keys)
    return info


def load_index(force: bool = False) -> dict[str, Any]:
    branch = _git("branch", "--show-current")
    head = _git("rev-parse", "--short", "HEAD")
    idx_file = _index_path()
    cached: dict[str, Any] = {}
    if not force and idx_file.is_file():
        try:
            loaded = json.loads(idx_file.read_text(encoding="utf-8"))
            if (
                loaded.get("schema") == INDEX_SCHEMA
                and loaded.get("root") == str(REPO_ROOT.resolve())
                and loaded.get("branch") == branch
                and loaded.get("head") == head
            ):
                cached = loaded.get("files", {})
        except Exception:
            cached = {}

    files: dict[str, Any] = {}
    dirty = False
    current_paths = set()
    for p in _iter_py_files():
        rel = p.relative_to(REPO_ROOT).as_posix()
        current_paths.add(rel)
        st = p.stat()
        prev = cached.get(rel)
        if prev and prev.get("mtime") == st.st_mtime_ns and prev.get("size") == st.st_size:
            files[rel] = prev
        else:
            files[rel] = _parse_file(p)
            dirty = True

    if set(cached.keys()) != current_paths:
        dirty = True

    index = {
        "schema": INDEX_SCHEMA,
        "root": str(REPO_ROOT.resolve()),
        "branch": branch,
        "head": head,
        "files": files,
    }
    if dirty or not idx_file.is_file():
        try:
            tmp = idx_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(index), encoding="utf-8")
            os.replace(tmp, idx_file)
        except Exception:
            pass
    return index


def _status_entries() -> list[tuple[str, str]]:
    out = _git("status", "--porcelain", strip=False)
    items: list[tuple[str, str]] = []
    for line in out.splitlines():
        if len(line) >= 4:
            items.append((line[:2], line[3:].strip().strip('"')))
    return items


def _find_related_tests(rel_path: str, index: dict[str, Any]) -> list[str]:
    mod = _module_name(rel_path)
    stem = Path(rel_path).stem
    hits: set[str] = set(_CROSS_CUTTING_TESTS.get(rel_path, []))
    if rel_path.startswith("tests/test_") and rel_path.endswith(".py"):
        hits.add(mod)
        return sorted(hits)
    for path, meta in index["files"].items():
        if not path.startswith("tests/test_"):
            continue
        if stem and len(stem) >= 4 and stem in Path(path).stem:
            hits.add(meta["module"])
            continue
        for imp in meta["imports"]:
            if imp == mod or imp.startswith(mod + "."):
                hits.add(meta["module"])
                break
    return sorted(hits)


def _reverse_deps(target_mod: str, index: dict[str, Any]) -> list[str]:
    rev = []
    for path, meta in sorted(index["files"].items()):
        if meta["module"] == target_mod:
            continue
        if any(i == target_mod or i.startswith(target_mod + ".") for i in meta["imports"]):
            rev.append(path)
    return rev


def cmd_context(_args: argparse.Namespace) -> int:
    branch = _git("branch", "--show-current")
    head = _git("rev-parse", "--short", "HEAD")
    rc1 = _git("rev-parse", "--short", "origin/feature/cloud-intelligence-rc1") or "unknown"
    rc2 = _git("rev-parse", "--short", "origin/feature/alina-stabilization-rc2") or "unknown"
    entries = _status_entries()
    cfg_exists = (REPO_ROOT / "config.json").is_file()
    print(f"repo: {REPO_ROOT.name}")
    print(f"branch: {branch} @ {head} (RC1={rc1}, RC2={rc2})")
    print(f"dirty: {len(entries)} entries | config.json present: {cfg_exists}")
    print("entrypoints: main.py, vave_gui.py, assistant/commands.py, assistant/ai_brain.py, assistant/control/, assistant/api/")
    print("authoritative: docs/IDE_HANDOFF.md, docs/phase3/PHASE_3_TODO.md, docs/phase3/ROOT_CAUSE_REGISTER.md, docs/ALINA_REPORT.md")
    print("gates: python scripts/phase3_audit.py --check | python -m assistant.capability_sheet --check | python scripts/run_tests.py --strict-warnings")
    return 0


def cmd_changes(_args: argparse.Namespace) -> int:
    entries = _status_entries()
    if not entries:
        print("working tree clean")
        return 0
    groups: dict[str, list[str]] = defaultdict(list)
    for code, rel in entries:
        pkg = rel.split("/", 1)[0] if "/" in rel else "(root)"
        groups[pkg].append(f"{code} {rel}")
    print(f"total changed/untracked: {len(entries)}")
    for pkg in sorted(groups):
        print(f"  [{pkg}] ({len(groups[pkg])})")
        for item in groups[pkg][:30]:
            print(f"    {item}")
        if len(groups[pkg]) > 30:
            print(f"    ... (+{len(groups[pkg]) - 30} more)")
    return 0


def cmd_map(_args: argparse.Namespace) -> int:
    idx = load_index()
    counts: Counter[str] = Counter()
    syms: Counter[str] = Counter()
    for rel, meta in idx["files"].items():
        pkg = rel.split("/", 1)[0] if "/" in rel else "(root)"
        counts[pkg] += 1
        syms[pkg] += len(meta["symbols"])
    print(f"indexed python files: {len(idx['files'])} (branch={idx['branch']} @ {idx['head']})")
    for pkg, n in sorted(counts.items()):
        print(f"  {pkg:<14} {n:>4} files, {syms[pkg]:>4} top-level symbols")
    print("core flows: main.py/vave_gui.py -> controller -> commands/fast_path -> guard -> system_tasks/ai_brain")
    return 0


def cmd_dependencies(args: argparse.Namespace) -> int:
    idx = load_index()
    target = args.module.replace("\\", "/").removesuffix(".py").replace("/", ".")
    if not target.startswith(("assistant", "gui", "scripts", "tests", "main", "vave_gui")):
        matches = [m["path"] for m in idx["files"].values() if m["module"].endswith("." + target) or m["module"] == target]
        if matches:
            target = _module_name(matches[0])
    rel = next((p for p, m in idx["files"].items() if m["module"] == target), None)
    if rel is None:
        print(f"module not found in static index: {args.module}")
        return 1
    meta = idx["files"][rel]
    rev = _reverse_deps(target, idx)
    tests = _find_related_tests(rel, idx)
    print(f"module: {target} ({rel})")
    print(f"direct imports ({len(meta['imports'])}): {', '.join(meta['imports'][:25]) or '(none)'}")
    print(f"reverse dependents ({len(rev)}): {', '.join(rev[:20]) or '(none)'}")
    print(f"related tests ({len(tests)}): {', '.join(tests[:20]) or '(none)'}")
    if meta["config_keys"]:
        print(f"config keys ({len(meta['config_keys'])}): {', '.join(meta['config_keys'][:20])}")
    print("note: static AST only; dynamic importlib/getattr/runtime registration not resolved.")
    return 0


def cmd_impact(_args: argparse.Namespace) -> int:
    idx = load_index()
    entries = _status_entries()
    py_changed = [rel for _c, rel in entries if rel.endswith(".py") and rel in idx["files"]]
    if not py_changed:
        print("no indexed Python changes")
        return 0
    rev_all: set[str] = set()
    tests_all: set[str] = set()
    for rel in py_changed:
        rev_all.update(_reverse_deps(_module_name(rel), idx))
        tests_all.update(_find_related_tests(rel, idx))
    print(f"changed py files ({len(py_changed)}): {', '.join(py_changed[:20])}")
    print(f"static reverse dependents ({len(rev_all)}): {', '.join(sorted(rev_all)[:20]) or '(none)'}")
    print(f"impacted test modules ({len(tests_all)}): {', '.join(sorted(tests_all)[:25]) or '(none)'}")
    return 0


def cmd_inspect(args: argparse.Namespace) -> int:
    idx = load_index()
    needle = args.symbol
    hits = []
    for rel, meta in sorted(idx["files"].items()):
        for sym in meta["symbols"]:
            if sym["name"] == needle or needle.lower() in sym["name"].lower():
                hits.append((sym["name"] != needle, rel, sym))
    hits.sort(key=lambda x: (x[0], x[1], x[2]["line"], x[2]["name"]))
    if not hits:
        print(f"symbol not found: {needle}")
        return 1
    limit = 10 if args.expand else 3
    for _exact, rel, sym in hits[:limit]:
        p = REPO_ROOT / rel
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        start = max(1, sym["line"])
        end = sym["end_line"] if args.expand else min(sym["end_line"], start + 18)
        snippet = "\n".join(f"  {ln:>4}: {lines[ln - 1]}" for ln in range(start, min(end, len(lines)) + 1))
        print(f"{sym['kind']} {sym['name']} — {rel}:{sym['line']}-{sym['end_line']}")
        print(redact(snippet))
        tests = _find_related_tests(rel, idx)
        if tests:
            print(f"  tests: {', '.join(tests[:8])}")
    if len(hits) > limit:
        print(f"... ({len(hits) - limit} more matches; pass --expand to see more)")
    return 0


def cmd_tests(args: argparse.Namespace) -> int:
    idx = load_index()
    if not args.changed:
        print("usage: python scripts/dev.py tests --changed")
        return 2
    entries = _status_entries()
    selected: set[str] = set()
    for _c, rel in entries:
        if rel.endswith(".py"):
            selected.update(_find_related_tests(rel, idx))
    mods = sorted(selected)
    if not mods:
        print("no targeted test modules matched current changes")
        return 0
    print(f"targeted modules ({len(mods)}):")
    if len(mods) <= 20:
        for m in mods:
            print(f"  {m}")
    print("command: python -m unittest " + " ".join(mods))
    print("note: targeted tests do not replace the isolated full --strict-warnings gate.")
    return 0


def cmd_failures(args: argparse.Namespace) -> int:
    log_path = Path(args.log)
    if not log_path.is_file():
        print(f"log not found: {log_path}")
        return 1
    text = log_path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    failures: list[str] = []
    tb_frames: Counter[str] = Counter()
    summary = ""
    warnings_count = 0
    for i, line in enumerate(lines):
        if line.startswith(("FAIL:", "ERROR:")):
            failures.append(line.strip())
            for nxt in lines[i + 1 : i + 25]:
                if nxt.startswith("====") or nxt.startswith("----"):
                    break
                if any(k in nxt for k in ("AssertionError:", "Error:", "Exception:")):
                    tb_frames[redact(nxt.strip()[:140])] += 1
        elif line.startswith(("Ran ", "OK", "FAILED")):
            summary = line.strip()
        elif "Warning:" in line:
            warnings_count += 1
    print(f"log: {log_path} ({len(lines)} lines, {len(text)} bytes)")
    print(f"summary: {summary or '(no unittest summary line found)'} | warnings lines: {warnings_count}")
    print(f"failures/errors ({len(failures)}):")
    for item in failures[:25]:
        print(f"  - {redact(item)}")
    if tb_frames:
        print("top error lines (collapsed):")
        for msg, n in tb_frames.most_common(10):
            print(f"  ({n}x) {msg}")
    return 0


def cmd_phase(args: argparse.Namespace) -> int:
    todo = REPO_ROOT / "docs" / "phase3" / "PHASE_3_TODO.md"
    if not todo.is_file():
        print("PHASE_3_TODO.md not found")
        return 1
    lines = todo.read_text(encoding="utf-8", errors="replace").splitlines()
    sections = []
    cur = None
    for line in lines:
        if line.startswith("### WP-"):
            if cur:
                sections.append(cur)
            cur = {"title": line[4:].strip(), "done": 0, "open": 0, "items": []}
        elif cur and line.lstrip().startswith(("- [x]", "- [ ]")):
            is_done = line.lstrip().startswith("- [x]")
            cur["done" if is_done else "open"] += 1
            if not is_done and len(cur["items"]) < 3:
                cur["items"].append(line.strip()[:120])
    if cur:
        sections.append(cur)
    print(f"work packages in PHASE_3_TODO.md: {len(sections)}")
    shown = [s for s in sections if s["open"] > 0][: (5 if args.current else len(sections))]
    for s in shown:
        print(f"  {s['title']}  [done={s['done']}, open={s['open']}]")
        for it in s["items"]:
            print(f"    {it}")
    return 0


def cmd_health(_args: argparse.Namespace) -> int:
    skills_dir = REPO_ROOT / ".agents" / "skills"
    skills = sorted(p.parent.name for p in skills_dir.glob("*/SKILL.md")) if skills_dir.is_dir() else []
    bad_skills = []
    for name in skills:
        content = (skills_dir / name / "SKILL.md").read_text(encoding="utf-8", errors="replace")
        if not content.startswith("---\n") or "description:" not in content[:600]:
            bad_skills.append(name)
    idx_file = _index_path()
    cfg = REPO_ROOT / "config.json"
    print(f"branch: {_git('branch', '--show-current')} @ {_git('rev-parse', '--short', 'HEAD')}")
    print(f"config.json exists: {cfg.is_file()} (never printed)")
    print(f"workspace skills: {len(skills)} valid={len(skills) - len(bad_skills)} invalid={bad_skills}")
    print(f"index cache: {idx_file} (exists={idx_file.is_file()})")
    print(f"dirty entries: {len(_status_entries())}")
    return 1 if bad_skills else 0


def cmd_handoff(_args: argparse.Namespace) -> int:
    branch = _git("branch", "--show-current")
    head = _git("rev-parse", "HEAD")
    rc1 = _git("rev-parse", "--short", "origin/feature/cloud-intelligence-rc1") or "unknown"
    rc2 = _git("rev-parse", "--short", "origin/feature/alina-stabilization-rc2") or "unknown"
    entries = _status_entries()
    print("# ALINA Compact Handoff")
    print(f"- branch: `{branch}` @ `{head[:12]}`")
    print(f"- checkpoints: RC1=`{rc1}`, RC2=`{rc2}`")
    print(f"- dirty entries: {len(entries)} (`config.json` excluded from commits)")
    print("- open blockers: `F-07` (`DEF-01`/`DEF-02`, P0 rotation), `DEF-16` owner default-off patch, `DESTRUCTIVE_TOOLS` mute tier review")
    print("- read next: `docs/IDE_HANDOFF.md`, `docs/phase3/PHASE_3_TODO.md`, `docs/phase3/WP3B3_CONFIGURATION_MAP.md`")
    print("- next WP: `WP-3B.4` (execution contracts), then `WP-3B.2` (command routing/chains)")
    print("- verify: `python scripts/dev.py context && python scripts/phase3_audit.py --check`")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ALINA static dev helper (zero side effects).")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("context").set_defaults(func=cmd_context)
    sub.add_parser("changes").set_defaults(func=cmd_changes)
    sub.add_parser("map").set_defaults(func=cmd_map)
    p_dep = sub.add_parser("dependencies")
    p_dep.add_argument("module")
    p_dep.set_defaults(func=cmd_dependencies)
    sub.add_parser("impact").set_defaults(func=cmd_impact)
    p_ins = sub.add_parser("inspect")
    p_ins.add_argument("symbol")
    p_ins.add_argument("--expand", action="store_true")
    p_ins.set_defaults(func=cmd_inspect)
    p_tst = sub.add_parser("tests")
    p_tst.add_argument("--changed", action="store_true")
    p_tst.set_defaults(func=cmd_tests)
    p_fail = sub.add_parser("failures")
    p_fail.add_argument("log")
    p_fail.set_defaults(func=cmd_failures)
    p_ph = sub.add_parser("phase")
    p_ph.add_argument("--current", action="store_true")
    p_ph.set_defaults(func=cmd_phase)
    sub.add_parser("health").set_defaults(func=cmd_health)
    sub.add_parser("handoff").set_defaults(func=cmd_handoff)
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
