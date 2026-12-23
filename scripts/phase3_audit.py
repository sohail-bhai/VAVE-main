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
    with _audit_env():
        report = build_report()
        if "--json" in args:
            print(json.dumps(report, indent=2, sort_keys=True))
        else:
            print_report(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
