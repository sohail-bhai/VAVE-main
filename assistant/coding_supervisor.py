"""Project Manager: one small coding workflow in a disposable repository.

This is section 5 of docs/stability-plan.md. The supervisor drives a coding
worker through one small workflow: read the failing check, take a complete-file
fix proposal, prove the proposal in a sandbox copy, and apply the change only
after an approval. It reconciles with the release implementation by living on
the control plane - the same policy, approvals and journal everything else
uses - and by treating OpenClaw as optional (pptcontext.md section 12): a
missing worker is reported in the journal, never raised.

Deliberate boundaries:

- Proposals are complete new file contents, not diffs (the same convention as
  the github/gitlab agents).
- The consequential step is "apply" - it writes into the repository - and it
  sits behind the `repo.apply` capability, so it blocks on an approval exactly
  like every other consequential action.
- The fix is verified in a sandbox copy of the repository first, so a bad
  proposal can be rejected without touching the repository at all.
- Every write is confined to the repository this module created; a proposal
  that names a path outside it is refused.
- Cancellation is cooperative and lands at step boundaries. It never leaves a
  half-applied change: apply is a single file write plus a best-effort commit.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

logger = logging.getLogger(__name__)

CAPABILITY = "repo.apply"
DEFAULT_AGENT_ID = "project-manager"


def _remove_tree(path):
    """rmtree that refuses to lose to a read-only file (git copies have them)."""
    def _force(func, name, _exc):
        try:
            os.chmod(name, 0o700)
            func(name)
        except OSError:
            pass
    shutil.rmtree(path, onexc=_force)

# The seeded project: deliberately broken, so the workflow has a real failing
# check to find and fix.
_SEED_CALC = '''\
def add(a, b):
    return a - b
'''

_SEED_TEST = '''\
import unittest

from calc import add


class AddTests(unittest.TestCase):
    def test_addition(self):
        self.assertEqual(4, add(2, 2))


if __name__ == "__main__":
    unittest.main()
'''


def make_disposable_repo(root, broken=True):
    """Seed a tiny project in `root` and return the path.

    With `broken=True` its checks fail - the workflow's starting point.
    """
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    (root / "calc.py").write_text(
        _SEED_CALC if broken else "def add(a, b):\n    return a + b\n",
        encoding="utf-8")
    (root / "test_calc.py").write_text(_SEED_TEST, encoding="utf-8")
    try:
        subprocess.run(["git", "init", "-q"], cwd=str(root),
                       capture_output=True, timeout=30)
        subprocess.run(["git", "add", "."], cwd=str(root),
                       capture_output=True, timeout=30)
        subprocess.run(
            ["git", "-c", "user.email=vave@localhost",
             "-c", "user.name=VAVE", "commit", "-qm", "seed"],
            cwd=str(root), capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        pass  # git is nice-to-have here; the checks do not need it
    return root


def run_checks(repo, command=None):
    """Run the repository's checks. Returns (ok, output_tail).

    Stale bytecode is dropped first: a copied ``__pycache__`` can make a
    fixed file run the old code when the rewrite lands in the same
    second and keeps the same size (a one-character fix), which would
    make the checks lie about the fix.
    """
    repo = Path(repo)
    shutil.rmtree(repo / "__pycache__", ignore_errors=True)
    command = list(command) if command else [sys.executable, "test_calc.py"]
    try:
        completed = subprocess.run(
            command, cwd=str(repo), capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=180)
    except subprocess.TimeoutExpired:
        return False, "checks timed out"
    except (OSError, subprocess.SubprocessError) as error:
        return False, f"checks could not run: {error}"
    output = ((completed.stdout or "") + (completed.stderr or "")).strip()
    tail = "\n".join(output.splitlines()[-12:])
    return completed.returncode == 0, tail


class ScriptedRunner:
    """A worker that returns canned proposals. Tests and the offline proof."""

    def __init__(self, proposals):
        self._proposals = list(proposals)

    def propose(self, goal, name, content, evidence):
        if not self._proposals:
            return {"ok": False, "error": "no proposal left"}
        return self._proposals.pop(0)


def _proposal_prompt(goal, name, content, evidence):
    return (
        f"Goal: {goal}. The file {name} contains:\n{content}\n"
        f"The checks failed with: {' '.join(evidence.split())[:400]}. "
        f"Fix the file so the checks pass. Reply with the complete new "
        f"content of {name} between the markers BEGIN_FILE and END_FILE "
        f"and nothing else."
    )


def _file_proposal(name, text):
    """Extract one complete file from a worker reply, or explain its absence."""
    body = ""
    if "BEGIN_FILE" in text and "END_FILE" in text:
        body = text.split("BEGIN_FILE", 1)[1].split("END_FILE", 1)[0]
    elif "```" in text:
        # Some workers answer in markdown despite the markers; take the first
        # fenced block as the complete file.
        fenced = text.split("```", 2)
        if len(fenced) >= 3:
            body = fenced[1]
            if "\n" in body:
                body = body.split("\n", 1)[1]  # drop the language tag
    body = body.strip("\n")
    if body.startswith("```") and body.endswith("```"):
        body = "\n".join(body.splitlines()[1:-1]).strip("\n")
    if body:
        return {"ok": True, "file": name, "content": body + "\n"}
    return {"ok": False, "error": "the proposal had no file content",
            "raw": text[:400]}


class OllamaRunner:
    """The default worker: one direct local-model turn, no agent framework.

    VAVE already uses Ollama for ordinary requests. A small complete-file fix
    needs that same short prompt, not OpenClaw's persistent session, gateway
    database and multi-tool system prompt. There are no worker-side tools or
    writes; the proposal still has to pass the sandbox and approval below.
    """

    def __init__(self, model=None):
        self.model = model

    def propose(self, goal, name, content, evidence):
        from assistant import ai_brain, cloud_brain
        from assistant.config import get_setting
        from assistant.model_selection import check_local_model_eligibility

        model = self.model or str(get_setting("llm_model", "") or "").strip() or str(get_setting("llm_model_fast", "qwen2.5:3b") or "qwen2.5:3b")
        model = str(model).removeprefix("ollama/")
        if not cloud_brain.is_cloud_model(model):
            verdict = check_local_model_eligibility(model, purpose="text")
            if not verdict["eligible"]:
                return {"ok": False, "error": f"local model '{model}' rejected by <=3B policy: {verdict['reason']}"}
        try:
            message = ai_brain.query_local_llm_chat(
                [{"role": "user", "content":
                  _proposal_prompt(goal, name, content, evidence)}],
                model=model, tools=False)
        except Exception as error:
            return {"ok": False, "error": f"local model failed: {error}"}
        if not message or not str(message.get("content", "")).strip():
            return {"ok": False,
                    "error": f"local model {model or 'default'} returned no reply"}
        return _file_proposal(name, str(message.get("content", "")))


class OpenClawRunner:
    """Explicit opt-in delegation to OpenClaw for a complete-file proposal.

    `model` is the worker model (for example "ollama/qwen3.5:9b"); None uses
    VAVE's configured smart model. OpenClaw's larger prompt and tool loop earn
    their cost only on harder jobs. Missing, broken or slow answers become
    {"ok": False, ...}; nothing raises.
    """

    def __init__(self, timeout=300, model=None):
        self.timeout = timeout
        self.model = model

    def propose(self, goal, name, content, evidence):
        from assistant import openclaw
        if not openclaw.available():
            return {"ok": False,
                    "error": f"OpenClaw is not installed. {openclaw.INSTALL_HINT}"}
        prompt = _proposal_prompt(goal, name, content, evidence)
        # A proposal is a pure read: it changes nothing, so one retry after a
        # flaky worker turn is safe (no side effect can replay). A timeout is
        # not flakiness though - retrying would only double the wait.
        last = {"ok": False, "error": "no reply"}
        for _attempt in (1, 2):
            result = openclaw.run_task(prompt, model=self.model,
                                       timeout=self.timeout)
            if not result.get("ok"):
                last = {"ok": False,
                        "error": result.get("error", "no reply")}
                if "did not finish" in last["error"]:
                    return last
                continue
            text = result.get("output", "")
            proposal = _file_proposal(name, text)
            if proposal.get("ok"):
                return proposal
            last = proposal
        return last


class Workflow:
    """One coding workflow: check, fix, re-check in a sandbox, apply on approval."""

    def __init__(self, repo, goal, target_file="calc.py", check_command=None,
                 runner=None, plane=None, agent_id=DEFAULT_AGENT_ID,
                 on_event=None):
        self.repo = Path(repo)
        self.goal = str(goal)
        self.target_file = str(target_file)
        self.check_command = check_command
        self.runner = runner if runner is not None else OllamaRunner()
        self.plane = plane
        self.agent_id = str(agent_id)
        self.on_event = on_event
        self.journal = []
        self._stop = threading.Event()

    def cancel(self):
        """Ask the workflow to stop. It lands at the next step boundary."""
        self._stop.set()

    def plan(self):
        return ["check", "fix", "check", "apply"]

    # -- internals --------------------------------------------------------

    def _emit(self, event):
        self.journal.append(event)
        if self.on_event:
            try:
                self.on_event(event)
            except Exception:  # a listener must not break the workflow
                logger.debug("workflow listener failed", exc_info=True)

    def _cancelled(self):
        return self._stop.is_set()

    def _in_repo(self, name):
        """Resolve a proposal's file name, refusing anything outside the repo."""
        target = (self.repo / name).resolve()
        if not target.is_relative_to(self.repo.resolve()):
            raise ValueError(f"the proposal names a file outside the repo: {name}")
        return target

    def _read_target(self):
        target = self._in_repo(self.target_file)
        return target.read_text(encoding="utf-8")

    def _verify_in_sandbox(self, name, content):
        """Apply the proposal in a throwaway copy and run the checks there."""
        sandbox = Path(tempfile.mkdtemp(prefix="vave-pm-sandbox-"))
        try:
            shutil.copytree(self.repo, sandbox, dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns("__pycache__"))
            (sandbox / name).write_text(content, encoding="utf-8")
            return run_checks(sandbox, self.check_command)
        finally:
            _remove_tree(sandbox)

    def _apply_decision(self):
        """The consequential step asks the control plane, like everything else."""
        if self.plane is None:
            return {"status": "granted", "approval": None}
        resource = str(self.repo)
        if self.plane.has_capability(CAPABILITY, resource=resource):
            return {"status": "granted", "approval": None}
        return self.plane.request_capability(
            CAPABILITY, agent_id=self.agent_id, resource=resource,
            seconds=600, reason="Project Manager wants to apply a verified fix.")

    # -- the run ----------------------------------------------------------

    def run(self):
        """Run the workflow. Returns a plain dict; never raises."""
        result = {"status": "failed", "journal": self.journal,
                  "failed_checks": [], "approval_id": None}

        try:
            ok, output = run_checks(self.repo, self.check_command)
        except Exception as error:  # defensive: run_checks already reports
            logger.debug("check crashed: %s", error, exc_info=True)
            ok, output = False, str(error)
        self._emit({"step": "check", "ok": ok, "output": output})
        if ok:
            result["status"] = "already_passing"
            return result
        result["failed_checks"].append(output)

        if self._cancelled():
            result["status"] = "cancelled"
            self._emit({"step": "cancelled"})
            return result

        try:
            content = self._read_target()
            proposal = self.runner.propose(self.goal, self.target_file,
                                           content, output)
        except Exception as error:  # a worker failure is reported, not raised
            logger.debug("worker crashed: %s", error, exc_info=True)
            proposal = {"ok": False, "error": str(error)}
        self._emit({"step": "fix", "ok": bool(proposal.get("ok")),
                    "error": proposal.get("error", "")})
        if not proposal.get("ok"):
            result["status"] = "worker_failed"
            result["error"] = proposal.get("error", "")
            result["raw"] = proposal.get("raw", "")
            return result

        name = str(proposal.get("file") or self.target_file)
        new_content = proposal.get("content", "")
        try:
            self._in_repo(name)
        except ValueError as error:
            result["status"] = "unsafe_proposal"
            result["error"] = str(error)
            self._emit({"step": "refused", "error": str(error)})
            return result

        if self._cancelled():
            result["status"] = "cancelled"
            self._emit({"step": "cancelled"})
            return result

        ok, output = self._verify_in_sandbox(name, new_content)
        self._emit({"step": "check", "ok": ok, "output": output})
        if not ok:
            result["failed_checks"].append(output)
            result["status"] = "checks_failed"
            return result

        if self._cancelled():
            result["status"] = "cancelled"
            self._emit({"step": "cancelled"})
            return result

        decision = self._apply_decision()
        status = decision.get("status")
        approval = decision.get("approval") or {}
        self._emit({"step": "apply", "status": status,
                    "approval_id": approval.get("id", "")})
        if status == "waiting":
            result["status"] = "blocked"
            result["approval_id"] = approval.get("id", "")
            return result
        if status != "granted":
            result["status"] = "denied"
            return result

        target = self._in_repo(name)
        target.write_text(new_content, encoding="utf-8")
        try:
            subprocess.run(["git", "add", "."], cwd=str(self.repo),
                           capture_output=True, timeout=30)
            subprocess.run(
                ["git", "-c", "user.email=vave@localhost",
                 "-c", "user.name=VAVE", "commit", "-qm", self.goal[:72]],
                cwd=str(self.repo), capture_output=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            pass  # the change is applied even when git is unavailable
        result["status"] = "applied"
        self._emit({"step": "done", "status": "applied"})
        return result


def status():
    """What the doctor needs to know: is the coding worker usable."""
    try:
        from assistant import openclaw
    except Exception as error:  # pragma: no cover - import of a sibling
        return {"ready": False, "detail": str(error)}
    if not openclaw.available():
        return {"ready": False,
                "detail": f"OpenClaw not installed ({openclaw.INSTALL_HINT})"}
    version = openclaw.version() or "unknown version"
    return {"ready": True, "detail": f"OpenClaw {version}"}
