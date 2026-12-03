"""Release notes from git history (R-b).

    python scripts/release_notes.py             # since the latest v* tag
    python scripts/release_notes.py --since v1.7.0

Prints the commits since the tag, grouped by the commit-subject prefix
(`fix:`, `hunt(api):`, ...), followed by the last run line from the run log
in docs/execution-plan.md section 7, so the measured numbers travel with the
notes. Read-only: it runs `git log` and reads one file.
"""

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "docs" / "execution-plan.md"

# Printed in this order; any other prefix lands under "other".
GROUP_ORDER = ["feat", "fix", "resilience", "hunt", "guard", "harness",
               "memory", "docs", "tests", "scripts"]

_PREFIX = re.compile(r"^([a-z]+)(\([^)]*\))?!?:\s*(.*)$")


def group_commits(subjects):
    """Map each commit subject to its prefix group, keeping git's order."""
    groups = {}
    for subject in subjects:
        match = _PREFIX.match(subject.strip())
        if match and match.group(1) in GROUP_ORDER:
            group, text = match.group(1), match.group(3)
        else:
            group, text = "other", subject.strip()
        groups.setdefault(group, []).append(text)
    return groups


def _git(*args):
    # A read-only report must not hang on a held index.lock.
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True,
                          text=True, encoding="utf-8", check=False,
                          timeout=30)


def latest_tag():
    result = _git("describe", "--tags", "--abbrev=0", "--match", "v*")
    return result.stdout.strip() if result.returncode == 0 else None


def commit_subjects(since):
    rng = f"{since}..HEAD" if since else "HEAD"
    result = _git("log", "--reverse", "--format=%s", rng)
    if result.returncode != 0:
        raise SystemExit(f"git log failed for {rng}: {result.stderr.strip()}")
    return [line for line in result.stdout.splitlines() if line.strip()]


def last_run_line(plan_text):
    """The newest `- <date> ...` line in section 7 of the plan, or None."""
    section = plan_text.split("## 7. Run log", 1)
    if len(section) < 2:
        return None
    body = section[1].split("\n## ", 1)[0]
    runs = [line for line in body.splitlines() if line.startswith("- 20")]
    return runs[-1][2:] if runs else None


def render(since, groups, last_run):
    lines = [f"# Release notes since {since or 'the first commit'}", ""]
    for group in GROUP_ORDER + ["other"]:
        items = groups.get(group)
        if not items:
            continue
        lines.append(f"## {group}")
        lines.extend(f"- {item}" for item in items)
        lines.append("")
    if last_run:
        lines.extend(["## Measured", f"- {last_run}", ""])
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--since", help="tag or commit to start after "
                                        "(default: latest v* tag)")
    args = parser.parse_args(argv)
    since = args.since or latest_tag()
    subjects = commit_subjects(since)
    plan_text = PLAN.read_text(encoding="utf-8") if PLAN.exists() else ""
    print(render(since, group_commits(subjects), last_run_line(plan_text)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
