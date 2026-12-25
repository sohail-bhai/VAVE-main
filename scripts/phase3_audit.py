"""Read-only Phase 3A reconciliation inventory.

Compares the 457-row feature registry (docs/feature-registry-2026-12-15.md)
with the current source tree: tools, API routes, config keys, scripts, GUI
modules, tests, and registry sections. Prints a report and optional JSON.

Read-only: no writes, no network, no desktop actions. Uses a temporary
VAVE_STATE_ROOT when none is set so imports cannot touch owner data.

    python scripts/phase3_audit.py
    python scripts/phase3_audit.py --json
"""

from __future__ import annotations

import ast
from contextlib import contextmanager
import json
import os
import re
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REGISTRY = ROOT / "docs" / "feature-registry-2026-12-15.md"

SECTIONS = {
    "T": "Tools",
    "V": "Voice/text commands",
    "A": "API endpoints",
    "G": "GUI surfaces",
    "C": "CLI entry points",
    "S": "Scripts",
    "B": "Background services",
    "I": "Integrations",
    "P": "Internal platforms",
    "M": "Mobile & companion",
}

# Registry status vocabulary -> Phase 3 health vocabulary.
STATUS_MAP = {
    "Verified": "VERIFIED WORKING",
    "Unstable": "UNVERIFIED",
    "Partial": "PARTIALLY WORKING",
    "Unverified": "UNVERIFIED",
    "Duplicate": "PARTIALLY WORKING",
    "Experimental": "UNVERIFIED",
    "Decommissioned": "DECOMMISSIONED",
}


@contextmanager
def _audit_env():
    """Temporarily isolate phase3_audit state and always restore caller env."""
    prev_state_root = os.environ.get("VAVE_STATE_ROOT")
    prev_disable = os.environ.get("VAVE_DISABLE_SELF_MODIFICATION")
    prev_bytecode = sys.dont_write_bytecode
    root_str = str(ROOT)
    added_root = root_str not in sys.path
    tmp_dir = None
    try:
        if added_root:
            sys.path.insert(0, root_str)
        if not prev_state_root:
            tmp_dir = tempfile.TemporaryDirectory(
                prefix="vave-phase3-audit-", ignore_cleanup_errors=True
            )
            os.environ["VAVE_STATE_ROOT"] = tmp_dir.name
        os.environ.setdefault("VAVE_DISABLE_SELF_MODIFICATION", "1")
        sys.dont_write_bytecode = True
        yield
    finally:
        if prev_disable is None:
            os.environ.pop("VAVE_DISABLE_SELF_MODIFICATION", None)
        else:
            os.environ["VAVE_DISABLE_SELF_MODIFICATION"] = prev_disable
        if prev_state_root is None:
            os.environ.pop("VAVE_STATE_ROOT", None)
        else:
            os.environ["VAVE_STATE_ROOT"] = prev_state_root
        sys.dont_write_bytecode = prev_bytecode
        if added_root:
            try:
                sys.path.remove(root_str)
            except ValueError:
                pass
        if tmp_dir is not None:
            tmp_dir.cleanup()


def parse_registry():
    rows = []
    by_section = defaultdict(list)
    pattern = re.compile(r"^\|\s*([TVAGCSBIPM])-(\d{2,3})\s*\|")
    for line in REGISTRY.read_text(encoding="utf-8").splitlines():
        m = pattern.match(line)
        if not m:
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        row = {"id": f"{m.group(1)}-{m.group(2)}", "section": m.group(1),
               "cells": cells}
        rows.append(row)
        by_section[m.group(1)].append(row)
    return rows, by_section


def status_of(row):
    # Status column is the second to last for most sections, last-1 for tools.
    cells = row["cells"]
    for cell in reversed(cells):
        token = cell.split("—")[0].strip().split(":")[0].strip()
        if token in STATUS_MAP:
            return token
    return "?"


def test_mentions():
    tests = sorted((ROOT / "tests").glob("test_*.py"))
    texts = {p.name: p.read_text(encoding="utf-8", errors="ignore")
             for p in tests}
    return tests, texts


def mention_count(name, texts):
    pattern = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(name) + r"(?![A-Za-z0-9_])")
    return sum(1 for text in texts.values() if pattern.search(text))


def current_tools():
    from assistant import tool_schemas
    from assistant import tool_registry
    from assistant.control.capabilities import TOOL_CAPABILITIES, CATALOG
    from assistant.tool_tiers import DESTRUCTIVE_TOOLS, SENSITIVE_TOOLS, SAFE_TOOLS
    from assistant import tool_groups

    schema_names = [t["function"]["name"] for t in tool_schemas.LLM_TOOLS]
    dispatch_names = sorted(tool_registry.AVAILABLE_FUNCTIONS.keys())
    cap_names = sorted(TOOL_CAPABILITIES.keys())
    schema = set(schema_names)
    dispatch = set(dispatch_names)
    caps = set(cap_names)
    registry_only_caps = sorted(caps - schema)
    return {
        "schema": schema_names,
        "dispatch": dispatch_names,
        "caps": cap_names,
        "schema_only": sorted(schema - dispatch),
        "dispatch_only": sorted(dispatch - schema),
        "caps_without_schema": registry_only_caps,
        "catalog": sorted(CATALOG.keys()),
        "tiers": {"destructive": sorted(DESTRUCTIVE_TOOLS),
                  "sensitive": sorted(SENSITIVE_TOOLS),
                  "safe": sorted(SAFE_TOOLS)},
        "groups": {k: v for k, v in tool_groups.TOOL_GROUPS.items()},
        "max_tools": tool_groups.MAX_TOOLS_PER_CALL,
    }


def current_routes():
    path = ROOT / "tests" / "test_api_route_surface.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    routes = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(
                getattr(t, "id", "") == "ROUTE_INVENTORY" for t in node.targets):
            for elt in node.value.elts:
                if isinstance(elt, ast.Tuple) and len(elt.elts) == 2:
                    method = ast.literal_eval(elt.elts[0])
                    route = ast.literal_eval(elt.elts[1])
                    routes.append((method, route))
    decorators = []
    for p in sorted((ROOT / "assistant" / "api").glob("*.py")):
        src = p.read_text(encoding="utf-8")
        t = ast.parse(src)
        for node in ast.walk(t):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for dec in node.decorator_list:
                    if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute):
                        if dec.func.attr in ("get", "post", "put", "delete", "patch", "websocket"):
                            if dec.args and isinstance(dec.args[0], ast.Constant):
                                decorators.append((dec.func.attr.upper(),
                                                   str(dec.args[0].value), p.name))
    return routes, decorators


def parse_registry_config_keys():
    text = REGISTRY.read_text(encoding="utf-8")
    start = text.find("## 12. Configuration keys")
    end = text.find("## 13.", start)
    block = text[start:end]
    keys = []
    for line in block.splitlines():
        if not line.startswith("|") or "---" in line:
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 3:
            continue
        if not cells[1].isdigit():
            continue
        raw = cells[2]
        raw = re.sub(r"\([^)]*\)", "", raw)
        for k in raw.split(","):
            k = k.strip()
            if re.fullmatch(r"[a-z][a-z0-9_]*", k or ""):
                keys.append(k)
    return keys


def current_config():
    from assistant.config_defaults import DEFAULT_CONFIG
    return sorted(DEFAULT_CONFIG.keys())


def file_inventory():
    def rels(pattern, base=ROOT):
        return sorted(str(p.relative_to(base)).replace("\\", "/") for p in base.glob(pattern))

    gui_pages = rels("gui/pages/*.py")
    gui_widgets = rels("gui/widgets/*.py")
    scripts = rels("scripts/*.py") + rels("scripts/*.sh") + rels("scripts/*.ps1")
    assistant_modules = rels("assistant/*.py")
    tests = rels("tests/test_*.py")
    mobile = rels("mobile/app/**/*.tsx") + rels("mobile/src/**/*.ts") + rels("mobile/pwa/*")
    docs = rels("docs/**/*.md")
    return {
        "gui_pages": gui_pages, "gui_widgets": gui_widgets,
        "scripts": scripts, "assistant_modules": assistant_modules,
        "tests": tests, "mobile": mobile, "docs": docs,
    }


def build_report():
    rows, by_section = parse_registry()
    tests, texts = test_mentions()
    tools = current_tools()
    routes, decorators = current_routes()
    reg_cfg = parse_registry_config_keys()
    cur_cfg = current_config()
    files = file_inventory()

    reg_tool_names = []
    for r in by_section["T"]:
        cells = r["cells"]
        if len(cells) > 1 and r["id"] != "T-000":
            name = cells[1].split("(")[0].strip().strip("*").strip()
            name = name.replace("— tool groups / selection (not a tool) —", "").strip()
            if name and name != "—":
                reg_tool_names.append((r["id"], name))

    schema_set = set(tools["schema"])
    registry_tool_names = {n for _, n in reg_tool_names}
    zero_tests = []
    for name in tools["schema"]:
        count = mention_count(name, texts)
        if count == 0:
            zero_tests.append(name)

    status_counts = Counter()
    for r in rows:
        status_counts[status_of(r)] += 1

    sec_summary = {}
    for key, label in SECTIONS.items():
        sec = by_section.get(key, [])
        c = Counter(status_of(r) for r in sec)
        sec_summary[key] = {
            "label": label, "total": len(sec), "statuses": dict(c),
            "ids": [r["id"] for r in sec],
        }

    test_map = {name: mention_count(name, texts) for name in tools["schema"]}

    reg_routes = set()
    for r in by_section.get("A", []):
        cells = r["cells"]
        if len(cells) > 1:
            parts = cells[1].split()
            if len(parts) >= 2:
                reg_routes.add(f"{parts[0].upper()} {parts[1]}")
    inv_routes = set(f"{m} {p}" for m, p in routes)

    return {
        "registry": {
            "total_rows": len(rows),
            "sections": sec_summary,
            "statuses": dict(status_counts),
            "routes_not_in_registry": sorted(inv_routes - reg_routes),
            "registry_routes_not_live": sorted(reg_routes - inv_routes),
        },
        "tools": {
            "schema_count": len(tools["schema"]),
            "dispatch_count": len(tools["dispatch"]),
            "capability_count": len(tools["caps"]),
            "catalog_count": len(tools["catalog"]),
            "schema_only": tools["schema_only"],
            "dispatch_only": tools["dispatch_only"],
            "caps_without_schema": tools["caps_without_schema"],
            "registry_names_not_in_schema": sorted(registry_tool_names - schema_set),
            "schema_not_in_registry": sorted(schema_set - registry_tool_names),
            "zero_test_mentions": sorted(zero_tests),
            "test_mentions": test_map,
            "tier_counts": {k: len(v) for k, v in tools["tiers"].items()},
            "groups": tools["groups"],
            "max_tools_per_call": tools["max_tools"],
        },
        "routes": {
            "inventory_count": len(routes),
            "decorator_count": len([d for d in decorators if d[0] != "WEBSOCKET"]),
            "websocket_count": len([d for d in decorators if d[0] == "WEBSOCKET"]),
            "inventory": sorted(f"{m} {p}" for m, p in routes),
        },
        "config": {
            "current_count": len(cur_cfg),
            "registry_count": len(reg_cfg),
            "added_since_registry": sorted(set(cur_cfg) - set(reg_cfg)),
            "missing_since_registry": sorted(set(reg_cfg) - set(cur_cfg)),
        },
        "files": {
            "counts": {k: len(v) for k, v in files.items()},
            "assistant_modules": files["assistant_modules"],
            "gui_pages": files["gui_pages"],
            "gui_widgets": files["gui_widgets"],
            "scripts": files["scripts"],
            "tests": files["tests"],
        },
    }


def print_report(rep):
    reg = rep["registry"]
    tools = rep["tools"]
    routes = rep["routes"]
    cfg = rep["config"]
    print("=== REGISTRY ===")
    print(f"total rows: {reg['total_rows']}")
    for key, sec in reg["sections"].items():
        mix = ", ".join(f"{k}={v}" for k, v in sorted(sec["statuses"].items()))
        print(f"  {key} {sec['label']}: {sec['total']} ({mix})")
    print(f"status totals: {reg['statuses']}")
    print("\n=== TOOLS ===")
    print(f"schema={tools['schema_count']} dispatch={tools['dispatch_count']} "
          f"capabilities={tools['capability_count']} catalog={tools['catalog_count']}")
    print(f"schema_only={tools['schema_only']}")
    print(f"dispatch_only={tools['dispatch_only']}")
    print(f"caps_without_schema={tools['caps_without_schema']}")
    print(f"registry_names_not_in_schema={tools['registry_names_not_in_schema']}")
    print(f"schema_not_in_registry={tools['schema_not_in_registry']}")
    print(f"tier_counts={tools['tier_counts']} max_tools={tools['max_tools_per_call']}")
    print(f"zero_test_mentions ({len(tools['zero_test_mentions'])}): {tools['zero_test_mentions']}")
    print("\n=== ROUTES ===")
    print(f"inventory={routes['inventory_count']} decorators(non-ws)={routes['decorator_count']} "
          f"websockets={routes['websocket_count']}")
    print("\n=== CONFIG ===")
    print(f"current={cfg['current_count']} registry={cfg['registry_count']}")
    print(f"added_since_registry={cfg['added_since_registry']}")
    print(f"missing_since_registry={cfg['missing_since_registry']}")
    print("\n=== FILES ===")
    print(rep["files"]["counts"])


def main(argv=None):
    args = list(argv if argv is not None else sys.argv[1:])
    if "--check" in args:
        return run_checks()
    with _audit_env():
        report = build_report()
        if "--json" in args:
            print(json.dumps(report, indent=2, sort_keys=True))
        else:
            print_report(report)
    return 0




# ---------------------------------------------------------------------------
# Phase 3A.1 deterministic consistency checks (--check)
# ---------------------------------------------------------------------------

MATRIX = ROOT / "docs" / "phase3" / "FEATURE_HEALTH_MATRIX.md"
CAP_MATRIX = ROOT / "docs" / "phase3" / "CAPABILITY_HEALTH_MATRIX.md"
DEFECT_DOC = ROOT / "docs" / "phase3" / "ROOT_CAUSE_REGISTER.md"
STATUSES = {"VERIFIED WORKING", "PARTIALLY WORKING", "BROKEN", "UNVERIFIED",
            "BLOCKED BY ENVIRONMENT", "BLOCKED BY OWNER ACTION", "DECOMMISSIONED"}
LEVELS = {"E0", "E1", "E2", "E3", "E4"}
WP_RE = re.compile(r"^WP-3[B-H]\.\d+[A-Z]?$")
LEGACY_DEFECT_RE = re.compile(r"^(F|D|2H)-\d+$")
DEFECT_RE = re.compile(r"^DEF-\d{2}$")


def _cells(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def parse_matrix(path=MATRIX):
    """Return matrix rows as dicts. A malformed row raises ValueError."""
    rows = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if re.match(r"^\| (?:T|V|A|G|C|S|B|I|P|M)-", line):
            c = _cells(line)
            if len(c) != 12:
                raise ValueError(f"matrix row has {len(c)} columns, want 12: {c[0] if c else '?'}")
            rows.append(dict(zip(
                ["id", "name", "type", "impl", "evidence", "ev", "scope",
                 "status", "remaining", "defects", "priority", "wp"], c)))
    return rows


def validate_matrix(rows, defect_ids=None, schema_tools=None):
    """Mechanical invariants. Returns {check: [problems]}; empty list = pass."""
    problems = defaultdict(list)
    seen = Counter(r["id"] for r in rows)
    for rid, n in seen.items():
        if n > 1:
            problems["unique_ids"].append(f"{rid} appears {n} times")
    for r in rows:
        rid = r["id"]
        if r["status"] not in STATUSES:
            problems["status_values"].append(f"{rid}: {r['status']!r}")
        if r["ev"] not in LEVELS:
            problems["evidence_levels"].append(f"{rid}: {r['ev']!r}")
        if r["status"] == "VERIFIED WORKING" and r["ev"] in {"E0", "E1"}:
            problems["status_evidence"].append(f"{rid}: {r['status']} with {r['ev']}")
        if r["ev"] in {"E2", "E3", "E4"} and not re.search(r"\btest_[a-z0-9_]+", r["evidence"].lower()):
            problems["unsupported_evidence"].append(f"{rid}: {r['ev']} but no named test in evidence")
        if not WP_RE.match(r["wp"]):
            problems["work_package"].append(f"{rid}: {r['wp']!r}")
        for d in re.split(r",\s*", r["defects"]):
            d = d.strip()
            if not d or d in ("—", "-"):
                continue
            if DEFECT_RE.match(d) and defect_ids is not None and d not in defect_ids:
                problems["defect_refs"].append(f"{rid}: unknown {d}")
            elif not DEFECT_RE.match(d) and not LEGACY_DEFECT_RE.match(d):
                problems["defect_refs"].append(f"{rid}: malformed {d!r}")
    if schema_tools is not None:
        names = {r["name"].split(" \u2014 ")[0].strip() for r in rows if r["id"].startswith("T-")}
        for tool in schema_tools:
            if tool not in names:
                problems["registry_entries"].append(f"tool {tool} has no T- row")
    return problems


def validate_capabilities(rows, cap_path=CAP_MATRIX):
    problems = defaultdict(list)
    if not Path(cap_path).exists():
        problems["capability_matrix"].append("missing file")
        return problems
    caps = []
    for line in Path(cap_path).read_text(encoding="utf-8").splitlines():
        if line.startswith("| CAP-"):
            caps.append(_cells(line))
    if len(caps) != 96:
        problems["capability_matrix"].append(f"expected 96 capability rows, found {len(caps)}")
    ids = [c[0] for c in caps]
    if len(set(ids)) != len(ids):
        problems["capability_matrix"].append("duplicate capability IDs")
    known = {r["id"] for r in rows}
    for c in caps:
        for token in re.findall(r"\b[TVAGCSBIPM]-\d{2,3}\b", c[3]):
            if token not in known:
                problems["capability_refs"].append(f"{c[0]}: unknown row {token}")
    return problems


def validate_totals(rows):
    """The totals table and distribution line must equal the actual rows."""
    problems = defaultdict(list)
    text = MATRIX.read_text(encoding="utf-8")
    actual = Counter(r["status"] for r in rows)
    if "Health distribution:" not in text:
        problems["totals"].append("no health distribution line")
        return problems
    block = text.split("Health distribution:", 1)[1].split("\n\n", 1)[0]
    for status, count in actual.items():
        found = re.search(re.escape(status) + r"=(\d+)", block)
        if not found or int(found.group(1)) != count:
            problems["totals"].append(f"{status}: table {found.group(1) if found else '?'} != actual {count}")
    try:
        section = text.split("## 3. Corrected totals", 1)[1].split("## 4.", 1)[0]
    except IndexError:
        problems["totals"].append("no totals section")
        return problems
    tm = re.search(r"\| \*\*Total\*\* \| \*\*(\d+)\*\*", section)
    if not tm or int(tm.group(1)) != len(rows):
        problems["totals"].append(f"total row {tm.group(1) if tm else '?'} != {len(rows)}")
    return problems


def _defect_ids():
    text = DEFECT_DOC.read_text(encoding="utf-8")
    return set(re.findall(r"\|\s*(DEF-\d{2})\s*\|", text))


def validate_tracker(rows, tracked):
    fields = dict(id="id", type="type", status="status", ev="evidence_level",
                  scope="scope", remaining="remaining_verification",
                  defects="defects", wp="work_package")
    expected = [{dst: row[src] for src, dst in fields.items()} for row in rows]
    return [] if expected == tracked else ["tracker rows differ from matrix"]


def check_tool_reachability(tools=None):
    """Verify tool schema/dispatch parity, selector coverage, and signatures."""
    import inspect as _inspect
    from assistant import tool_groups, tool_registry

    problems = defaultdict(list)
    schemas = tool_registry.LLM_TOOLS
    dispatch = tool_registry.AVAILABLE_FUNCTIONS
    schema_names = [s["function"]["name"] for s in schemas]
    counts = Counter(schema_names)
    for name, n in sorted(counts.items()):
        if n > 1:
            problems["tool_duplicates"].append(f"{name} appears {n} times")

    schema_set = set(schema_names)
    dispatch_set = set(dispatch.keys())
    for name in sorted(schema_set - dispatch_set):
        problems["tool_parity"].append(f"schema without dispatch: {name}")
    for name in sorted(dispatch_set - schema_set):
        problems["tool_parity"].append(f"dispatch without schema: {name}")

    in_groups = {n for _p, names in tool_groups.TOOL_GROUPS.values() for n in names}
    in_semantic = {n for _p, names in tool_groups.SEMANTIC_TOOL_ALIASES for n in names}
    static_all = (
        in_groups
        | in_semantic
        | set(tool_groups.DEFAULT_TOOL_NAMES)
        | set(tool_groups.CORE_TOOL_NAMES)
    )
    for name in sorted(schema_set - static_all):
        problems["tool_selector_drift"].append(f"not in static selector: {name}")

    for s in schemas:
        name = s["function"]["name"]
        fn = dispatch.get(name)
        if fn is None:
            continue
        props = set((s["function"].get("parameters") or {}).get("properties", {}).keys())
        req = set((s["function"].get("parameters") or {}).get("required", []))
        try:
            sig = _inspect.signature(fn)
        except (TypeError, ValueError):
            continue
        params = sig.parameters
        has_var_kw = any(p.kind == _inspect.Parameter.VAR_KEYWORD for p in params.values())
        fn_params = {
            k for k, p in params.items()
            if p.kind not in (_inspect.Parameter.VAR_POSITIONAL, _inspect.Parameter.VAR_KEYWORD)
        }
        fn_req = {
            k for k, p in params.items()
            if p.default is _inspect.Parameter.empty
            and p.kind not in (_inspect.Parameter.VAR_POSITIONAL, _inspect.Parameter.VAR_KEYWORD)
        }
        extra_schema = sorted(props - fn_params) if not has_var_kw else []
        missing_req = sorted(fn_req - props)
        bad_req = sorted(req - fn_params) if not has_var_kw else []
        if extra_schema or missing_req or bad_req:
            problems["tool_signature_mismatch"].append(
                f"{name}: extra={extra_schema} missing_req={missing_req} bad_req={bad_req}"
            )
    return problems


def run_checks():
    with _audit_env():
        rows = parse_matrix()
        tools = current_tools()
        report = build_report()
        problems = defaultdict(list)
        problems.update(validate_matrix(rows, _defect_ids(), tools["schema"]))
        problems.update(validate_capabilities(rows))
        problems.update(validate_totals(rows))
        problems.update(check_tool_reachability(tools))

        tracker = MATRIX.with_name("evidence_tracker.json")
        problems["tracker"] = validate_tracker(
            rows, json.loads(tracker.read_text(encoding="utf-8"))["rows"])
        # Post-registry additions documented in the Phase 3 audit.
        expected = Counter(r["id"] for r in parse_registry()[0])
        expected.update(["T-146", "S-22", "P-27", "P-28"])
        if expected != Counter(r["id"] for r in rows):
            problems["registry_ids"].append("matrix differs from registry plus additions")

        # Route drift: every live route must have an A row.
        a_names = {r["name"].split(" — ")[0] for r in rows if r["id"].startswith("A-")}
        for entry in report["routes"]["inventory"]:
            method, _, path = entry.partition(" ")
            if path in {"/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json", "/m"}:
                continue
            verb = "WEBSOCKET" if method == "WS" else method
            if f"{verb} {path}" not in a_names:
                problems["route_drift"].append(f"{entry} has no A- row")

        # Capability mappings: one per schema tool where mapping exists.
        missing_caps = [t for t in tools["schema"] if t not in tools["caps"]]
        if missing_caps:
            problems["capability_drift"].append(f"no capability mapping: {missing_caps}")

        counts = Counter(r["status"] for r in rows)
        evs = Counter(r["ev"] for r in rows)
        print(f"rows={len(rows)} evidence={dict(sorted(evs.items()))}")
        print(f"status={dict(sorted(counts.items()))}")
        failures = {k: v for k, v in problems.items() if v}
        if failures:
            print("CHECK FAILED")
            for k, items in failures.items():
                print(f"  {k}: {len(items)}")
                for item in items[:10]:
                    print(f"    - {item}")
            return 1
        print("CHECK OK: matrix, capability map, totals, registry, routes and mappings agree")
        return 0

if __name__ == "__main__":
    raise SystemExit(main())
