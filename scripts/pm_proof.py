"""Section 5 proof: one small coding workflow in a disposable repository.

docs/stability-plan.md asks for exactly three phenomena before mobile
controls are connected: cancellation, failed checks, and a blocked approval.
This script runs the Project Manager supervisor against a throwaway
repository and shows each one against the real control plane and policy:

  1. failed checks  - the seeded repo fails its checks, and a bad proposal
                      is refused with the checks still failing,
  2. cancellation   - a cancelled run stops before it applies anything,
  3. blocked approval - `apply` waits on the repo.approval and only lands
                      after the approval is answered.

Usage:
    python scripts/pm_proof.py                    # scripted worker (deterministic)
    python scripts/pm_proof.py --live             # direct local model (fast)
    python scripts/pm_proof.py --live --openclaw  # OpenClaw delegation

The exit code is 0 only when all three phenomena were observed.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from assistant import coding_supervisor as pm  # noqa: E402
from assistant.control.service import ControlPlane  # noqa: E402
from assistant.control.store import ControlStore  # noqa: E402

FIXED = "def add(a, b):\n    return a + b\n"
STILL_BROKEN = "def add(a, b):\n    return 0\n"


def _banner(title):
    print(f"\n== {title} " + "=" * max(0, 60 - len(title)))


def main(argv=None):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true",
                        help="Ask OpenClaw for the fix proposal.")
    parser.add_argument("--openclaw", action="store_true",
                        help="Delegate the live proposal to OpenClaw.")
    parser.add_argument("--model", default="",
                        help="Worker model, e.g. ollama/qwen3.5:9b.")
    args = parser.parse_args(argv)

    tmp = Path(tempfile.mkdtemp(prefix="vave-pm-proof-"))
    seen = {"failed_checks": False, "cancelled": False, "blocked": False}
    try:
        repo = pm.make_disposable_repo(tmp / "repo")
        with ControlStore(db_path=tmp / "control.db") as store:
            plane = ControlPlane(store=store)

            _banner("1. failed checks are seen and a bad fix is refused")
            workflow = pm.Workflow(
                repo, "fix the failing addition",
                runner=pm.ScriptedRunner(
                    [{"ok": True, "file": "calc.py", "content": STILL_BROKEN}]),
                plane=plane)
            result = workflow.run()
            print("status      :", result["status"])
            print("first check :", "FAILED" if result["failed_checks"] else "?")
            print("journal     :", " -> ".join(e["step"] for e in result["journal"]))
            seen["failed_checks"] = bool(result["failed_checks"]) and \
                result["status"] == "checks_failed"

            _banner("2. cancellation stops before anything is applied")
            holder = {}

            def cancel_at_fix(event):
                if event["step"] == "fix":
                    holder["w"].cancel()

            workflow = pm.Workflow(
                repo, "fix the failing addition",
                runner=pm.ScriptedRunner(
                    [{"ok": True, "file": "calc.py", "content": FIXED}]),
                plane=plane, on_event=cancel_at_fix)
            holder["w"] = workflow
            result = workflow.run()
            print("status      :", result["status"])
            print("journal     :", " -> ".join(e["step"] for e in result["journal"]))
            seen["cancelled"] = result["status"] == "cancelled"

            _banner("3. apply blocks on an approval, then lands after it")
            if args.live:
                runner = (pm.OpenClawRunner(timeout=900,
                                            model=args.model or None)
                          if args.openclaw
                          else pm.OllamaRunner(model=args.model or None))
            else:
                runner = pm.ScriptedRunner([
                    {"ok": True, "file": "calc.py", "content": FIXED},
                    {"ok": True, "file": "calc.py", "content": FIXED},
                ])
            workflow = pm.Workflow(repo, "fix the failing addition",
                                   runner=runner, plane=plane)
            result = workflow.run()
            print("status      :", result["status"])
            print("journal     :", " -> ".join(e["step"] for e in result["journal"]))
            if result.get("error"):
                print("worker error:", result["error"],
                      (result.get("raw") or "")[:200])
            if result["status"] == "blocked":
                seen["blocked"] = True
                approval_id = result["approval_id"]
                print("blocked on  :", approval_id)
                answered = plane.resolve_approval(approval_id, True)
                print("approved    :", answered.status.value)

                workflow = pm.Workflow(repo, "fix the failing addition",
                                       runner=runner, plane=plane)
                result = workflow.run()
                print("after approval:", result["status"])
                log = subprocess.run(["git", "log", "--oneline", "-1"],
                                     cwd=str(repo), capture_output=True,
                                     text=True, timeout=30).stdout.strip()
                print("commit      :", log or "(no git)")
            elif result["status"] == "applied":
                # An existing live grant can short-circuit the approval; the
                # RealPolicy tests pin the blocking default.
                print("applied with an existing grant")

            _banner("result")
            checks_ok, checks_out = pm.run_checks(repo)
            print("repo checks :", "pass" if checks_ok else "fail")
            print("calc.py     :",
                  (repo / "calc.py").read_text(encoding="utf-8").strip().replace("\n", " "))
            print("phenomena   :", ", ".join(
                f"{name}={'seen' if ok else 'MISSING'}"
                for name, ok in seen.items()))
            return 0 if all(seen.values()) else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
