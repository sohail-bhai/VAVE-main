"""The "what can VAVE do" sheet, generated instead of hand-written.

README prose about 60-odd tools drifts the moment a tool is added. The
catalog and the tool map are the source of truth here, so the sheet is
rendered from them:

    python -m assistant.capability_sheet            # print
    python -m assistant.capability_sheet --write    # write docs/capabilities.md

``doctor`` compares the committed file against a fresh render, so a new tool
that was never documented is a warning rather than an omission nobody notices.
"""

from __future__ import annotations

from pathlib import Path

SHEET_PATH = Path(__file__).resolve().parent.parent / "docs" / "capabilities.md"

HEADER = """# What ALINA can do

Generated from `assistant/control/capabilities.py` by
`python -m assistant.capability_sheet --write`. Do not edit by hand: the
doctor warns when this file no longer matches the catalog.

Risk decides how much friction a request meets: `low` runs, `medium` and
`high` ask through the policy engine, `critical` always needs a fresh
approval.

## Capabilities

| Capability | Risk | What it means |
|---|---|---|
"""


def _catalog_rows() -> list:
    from assistant.control.capabilities import CATALOG

    return [(name, risk.value, description)
            for name, (risk, description) in sorted(CATALOG.items())]


def _tool_rows() -> list:
    """(tool, capability, risk) for every tool the model can call.

    An unmapped capability is shown as `unmapped`, not hidden: the catalog is
    what approvals are keyed on, and a gap here is exactly what the doctor and
    the security tests want visible.
    """
    from assistant.control import capabilities

    rows = []
    for tool in sorted(capabilities.TOOL_CAPABILITIES):
        capability = capabilities.TOOL_CAPABILITIES.get(tool, "")
        risk = capabilities.risk_for(capability).value if capability else "none"
        if capability and not capabilities.is_known(capability):
            risk = f"{risk} (unmapped)"
        rows.append((tool, capability or "-", risk))
    return rows


def render() -> str:
    """The whole sheet as markdown, deterministic so it can be diffed."""
    lines = [HEADER.rstrip("\n")]
    for name, risk, description in _catalog_rows():
        lines.append(f"| `{name}` | {risk} | {description} |")

    lines.append("")
    lines.append("## Tools")
    lines.append("")
    lines.append("| Tool | Capability | Risk |")
    lines.append("|---|---|---|")
    for tool, capability, risk in _tool_rows():
        shown = f"`{capability}`" if capability != "-" else "none"
        lines.append(f"| `{tool}` | {shown} | {risk} |")

    lines.append("")
    lines.append(f"{len(_catalog_rows())} capabilities, "
                 f"{len(_tool_rows())} tools.")
    return "\n".join(lines) + "\n"


def write(path=None) -> Path:
    target = Path(path) if path else SHEET_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render(), encoding="utf-8")
    return target


def is_current(path=None) -> bool:
    target = Path(path) if path else SHEET_PATH
    try:
        return target.read_text(encoding="utf-8") == render()
    except OSError:
        return False


def main(argv=None) -> int:
    import sys

    arguments = sys.argv[1:] if argv is None else list(argv)
    if "--write" in arguments:
        target = write()
        print(f"wrote {target}")
    elif "--check" in arguments:
        current = is_current()
        print("current" if current else "stale: run --write")
        return 0 if current else 1
    else:
        print(render(), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
