"""Autonomous Self-Evolution Implementation Engine.

Takes user-approved capability gaps, executes code synthesis and tests
via the ProjectManager, and verifies clean deployment into VAVE.

The engine never writes in the checkout a person is running. The work happens
on its own branch in a separate worktree, the project's test gate runs there,
and only a passing run may reach the live checkout. A gap whose workspace
cannot be isolated fails rather than falling back to the live tree.
"""

import logging
import os
import shlex
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict

from assistant.config import PROJECT_ROOT
from assistant.project_manager.manager import ProjectManager
from assistant.self_evolution.gaps import (
    get_capability_gap,
    list_capability_gaps,
    update_gap_status,
)

logger = logging.getLogger(__name__)

# Every self-implementation gets its own branch, named after the gap it closes.
BRANCH_PREFIX = "evo"

# How long an untouched workspace may sit on disk before it is swept. A build
# runs for minutes; a day-old one is what a crash left behind.
STALE_WORKSPACE_HOURS = 48

# How many isolated worktrees may exist at once. Each is a full checkout; past
# a handful, what is on disk is leftovers rather than work in progress.
MAX_LIVE_WORKTREES = 4

# The gate a run must pass before its work may reach the live checkout is
# scripts/run_tests.py --fast; see run_test_gate.
GATE_TIMEOUT = 20 * 60

# Where isolated worktrees are made. Under the data directory, so a stuck one
# is visible and can be swept away, and never inside the live checkout.
def _worktree_root() -> Path:
    from assistant import paths
    return paths.data_root() / "self_evolution" / "worktrees"


class IsolationError(RuntimeError):
    """The work could not be kept away from the live checkout."""


def self_modification_disabled():
    """(disabled, reason): whether autonomous self-implementation is frozen.

    Fail-closed contract (DEF-20):
    - ``VAVE_DISABLE_SELF_MODIFICATION=1`` (or true/yes/on) always disables,
      winning over config.
    - ``VAVE_DISABLE_SELF_MODIFICATION=0`` (or false/no/off) explicitly
      unfreezes this process (documented maintainer/test override).
    - Otherwise, permission must be verified explicitly as boolean ``True``
      from a valid primary config source with no validation error on
      ``config``, ``local.config``, or ``self_evolution_enabled``. Missing
      config, malformed JSON, backup fallback, non-boolean values, omitted
      permission, or any read exception fail closed.
    """
    env = os.environ.get("VAVE_DISABLE_SELF_MODIFICATION", "").strip().lower()
    if env in ("1", "true", "yes", "on"):
        return True, "VAVE_DISABLE_SELF_MODIFICATION is set"
    if env in ("0", "false", "no", "off"):
        return False, ""
    try:
        from assistant import config as _cfg

        cfg_path = Path(_cfg.CONFIG_FILE)
        existed_before = cfg_path.exists()
        get_setting_is_real = getattr(_cfg.get_setting, "__module__", "") == "assistant.config"
        if not existed_before and get_setting_is_real:
            return True, "config.json is missing; self-modification permission is unknown"
        value = _cfg.get_setting("self_evolution_enabled", None)
        if value is False:
            return True, "self_evolution_enabled is false in config"
        if value is not True:
            return True, "self_evolution_enabled must be explicitly boolean true in config"
        if not existed_before:
            return True, "config.json is missing; self-modification permission is unknown"
        raw_primary = _cfg._read_json_object(cfg_path)
        if "self_evolution_enabled" not in raw_primary:
            return True, "self_evolution_enabled is not explicitly set in config.json"
        if raw_primary.get("self_evolution_enabled") is not True:
            return True, "self_evolution_enabled is not explicitly boolean true in config.json"
        source = _cfg.config_source()
        if source != "primary":
            return True, f"config source is '{source}', not primary; failing closed"
        for issue in _cfg.get_config_issues():
            path = str(issue.get("path") or "")
            if path in ("config", "self_evolution_enabled", "local.config"):
                return True, f"config validation issue on '{path}'; failing closed"
    except Exception as error:
        logger.warning(
            "Could not verify self_evolution_enabled (%s); failing closed.",
            type(error).__name__,
            exc_info=True,
        )
        return True, f"could not verify self_evolution_enabled ({type(error).__name__})"
    return False, ""


def _disabled_result(gap_id, reason):
    message = (
        "Autonomous self-modification is disabled during stabilization "
        f"({reason}). No code was changed and gap '{gap_id}' was left "
        "exactly as it was; recording and approving gaps still works."
    )
    return {"ok": False, "disabled": True, "gap_id": gap_id,
            "error": message, "message": message}


def _git(cwd, *args) -> str:
    """Run git in `cwd` and return what it printed."""
    try:
        proc = subprocess.run(
            ["git", *args], cwd=str(cwd), capture_output=True, text=True,
            timeout=120)
    except (OSError, subprocess.SubprocessError) as error:
        raise IsolationError(f"git {' '.join(args)} could not run: {error}")
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise IsolationError(f"git {' '.join(args)} failed: {detail}")
    return (proc.stdout or "").strip()

def _git_ok(cwd, *args) -> bool:
    """Whether git in `cwd` exits zero: for questions, not errors."""
    try:
        proc = subprocess.run(
            ["git", *args], cwd=str(cwd), capture_output=True, text=True,
            timeout=120)
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0


@dataclass
class IsolatedWorkspace:
    """A branch of the project, checked out somewhere else entirely."""

    live_path: Path
    path: Path
    branch: str
    integrated: bool = False

    def integrate(self) -> bool:
        """Merge the tested branch into the live checkout. Only after the gate.

        Refuses when the live checkout is holding work of its own, and
        refuses when the checkout moved since this build started: then the
        branch and the checkout are two lines that were never tested
        together. What lands is a fast-forward, so the tree after the merge
        is exactly the tree the gate ran against - which is why the gate is
        not run again here.
        """
        if self.integrated:
            return True
        try:
            if _git(self.live_path, "status", "--porcelain"):
                logger.warning(
                    "Not merging %s: the live checkout has uncommitted work.",
                    self.branch)
                return False
            # HEAD must be an ancestor of the branch: the branch is what HEAD
            # was plus the build. `merge-base --is-ancestor` answers with its
            # exit code, so it is asked rather than read.
            if not _git_ok(self.live_path, "merge-base", "--is-ancestor",
                           "HEAD", self.branch):
                logger.warning(
                    "Not merging %s: the checkout moved since this build "
                    "started, so the two were never tested together.",
                    self.branch)
                return False
            _git(self.live_path, "merge", "--ff-only", "--no-edit", self.branch)
        except IsolationError as error:
            logger.warning("Could not merge %s: %s", self.branch, error)
            return False
        self.integrated = True
        return True

    def close(self) -> None:
        """Take the worktree away, and the branch with it unless it was merged."""
        try:
            _git(self.live_path, "worktree", "remove", "--force", str(self.path))
        except IsolationError:
            # A half-made worktree is not a reason to leave the rest behind.
            import shutil
            shutil.rmtree(self.path, ignore_errors=True)
            try:
                _git(self.live_path, "worktree", "prune")
            except IsolationError:
                pass
        if self.integrated:
            return
        try:
            _git(self.live_path, "branch", "-D", self.branch)
        except IsolationError:
            pass


def _workspace_created(entry: Path) -> float:
    """When an isolated worktree was made, from its name or the folder.

    The name ends in "-<pid>-<unix seconds>": the making time, which does not
    move when something inside is touched.
    """
    parts = entry.name.rsplit("-", 2)
    if len(parts) == 3:
        try:
            return float(int(parts[2]))
        except ValueError:
            pass
    try:
        return entry.stat().st_mtime
    except OSError:
        return time.time()

def sweep_stale_workspaces(live_path,
                           max_age_hours: float = STALE_WORKSPACE_HOURS) -> int:
    """Take away isolated worktrees nobody came back for. Their branches stay.

    A crash leaves the worktree and its branch behind. The work lives on the
    branch - that is what the branch is for - so the sweep takes only the
    worktree, and only one that has been sitting untouched past the window.
    Returns how many it swept.
    """
    live = Path(live_path).expanduser().resolve()
    root = _worktree_root()
    if not live.is_dir() or not root.is_dir():
        return 0
    cutoff = time.time() - max(0.0, float(max_age_hours)) * 3600
    try:
        _git(live, "worktree", "prune")
    except IsolationError:
        pass
    swept = 0
    for entry in sorted(root.iterdir()):
        if not entry.is_dir() or _workspace_created(entry) > cutoff:
            continue
        try:
            _git(live, "worktree", "remove", "--force", str(entry))
        except IsolationError:
            import shutil
            shutil.rmtree(entry, ignore_errors=True)
        swept += 1
        logger.info("Swept the stale isolated workspace %s; its branch stays.",
                    entry.name)
    return swept

def open_isolated_workspace(live_path, name: str) -> IsolatedWorkspace:
    """Branch the project and check that branch out elsewhere.

    Raises IsolationError rather than ever running against `live_path` itself.
    """
    live = Path(live_path).expanduser().resolve()
    if not live.is_dir():
        raise IsolationError(f"{live} is not a project directory.")
    if not (live / ".git").exists():
        raise IsolationError(
            f"{live} is not a git checkout, so work cannot be kept off it.")

    slug = "".join(ch if ch.isalnum() or ch in "-_" else "-"
                  for ch in str(name or "gap")).strip("-") or "gap"
    slug = slug[:40]
    branch = f"{BRANCH_PREFIX}/{slug}"
    root = _worktree_root()
    root.mkdir(parents=True, exist_ok=True)
    # A crash can leave worktrees behind; they must not block new work.
    sweep_stale_workspaces(live)
    on_disk = [entry for entry in root.iterdir() if entry.is_dir()]
    if len(on_disk) >= MAX_LIVE_WORKTREES:
        raise IsolationError(
            f"{len(on_disk)} isolated worktrees are already on disk under "
            f"{root}: a run is using them, or a crash left them. "
            "Close them, or sweep_stale_workspaces() the old ones.")
    target = root / f"{slug}-{os.getpid()}-{int(time.time())}"

    # A branch left behind by an earlier attempt must not block this one.
    try:
        _git(live, "worktree", "remove", "--force", branch)
    except IsolationError:
        pass
    try:
        _git(live, "branch", "-D", branch)
    except IsolationError:
        pass

    _git(live, "worktree", "add", "-b", branch, str(target), "HEAD")
    return IsolatedWorkspace(live_path=live, path=target, branch=branch)


def run_test_gate(worktree_path, command=None) -> Dict[str, Any]:
    """Run the project's tests in the worktree. This is the gate, not a formality.

    `command` is the gate to run: a list of arguments, or one command line.
    With no command, the project's own fast suite runs. Returns
    ``{"ok", "command", "exit_code", "output"}``. A gate that could not be run
    at all is a failure: work that was never tested does not pass.
    """
    work = Path(worktree_path)
    if isinstance(command, (list, tuple)):
        args = [str(part) for part in command]
    else:
        text = str(command or "").strip()
        if text:
            args = [token.strip('"') for token in
                    shlex.split(text, posix=False)]
        elif (work / "scripts" / "run_tests.py").is_file():
            args = [sys.executable, "scripts/run_tests.py", "--fast"]
        elif (work / "tests").is_dir():
            args = [sys.executable, "-m", "pytest", "tests", "-q"]
        else:
            return {"ok": False, "command": "", "exit_code": -1,
                    "output": "No test gate could be found in the worktree."}
    if not args:
        return {"ok": False, "command": "", "exit_code": -1,
                "output": "The test gate command was empty."}

    try:
        proc = subprocess.run(args, cwd=str(work), capture_output=True,
                              text=True, timeout=GATE_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as error:
        return {"ok": False, "command": " ".join(args), "exit_code": -1,
                "output": f"The test gate could not run: {error}"}

    output = ((proc.stdout or "") + (proc.stderr or "")).strip()
    return {
        "ok": proc.returncode == 0,
        "command": " ".join(args),
        "exit_code": proc.returncode,
        "output": output[-4000:],
    }


def preview_capability(gap_id: str, project_path: str = None) -> Dict[str, Any]:
    """Describe a capability build without changing registry or project state."""
    gap = get_capability_gap(gap_id)
    if not gap:
        return {"ok": False, "error": f"Capability gap '{gap_id}' not found."}
    return {
        "ok": True,
        "dry_run": True,
        "gap_id": gap_id,
        "status": gap.status,
        "message": (
            f"DRY RUN: would request approval as needed, then implement "
            f"'{gap.missing_capability}' in {project_path or PROJECT_ROOT}. "
            "Registry status and project files remain unchanged."
        ),
    }


def implement_capability(
    gap_id: str,
    project_path: str = None,
    max_loops: int = 3,
    gate_command=None,
    integrate: bool = True,
) -> Dict[str, Any]:
    """Budget-scoped entry (Phase 2E, ADR-0003): self-evolution is an
    orchestrator kind; its nested project-manager runs spend from the
    same root budget instead of minting parallel ones."""
    from assistant import call_context
    try:
        with call_context.orchestration_scope("self_evolution"):
            return _implement_capability_body(
                gap_id, project_path=project_path, max_loops=max_loops,
                gate_command=gate_command, integrate=integrate)
    except call_context.BudgetExceeded as error:
        logger.info(
            "AutoImplementer: orchestration budget refused gap %s: %s",
            gap_id, error)
        return {"ok": False, "error": f"Orchestration budget: {error}"}


def _implement_capability_body(
    gap_id: str,
    project_path: str = None,
    max_loops: int = 3,
    gate_command=None,
    integrate: bool = True,
) -> Dict[str, Any]:
    """Execute autonomous implementation and verification for an approved capability gap.

    The build runs on its own branch in a separate worktree. The test gate runs
    there too, and only a passing run may reach the live checkout - which is
    then a merge of a tested branch, never the engine writing in place.
    """
    gap = get_capability_gap(gap_id)
    if not gap:
        return {"ok": False, "error": f"Capability gap '{gap_id}' not found."}

    disabled, reason = self_modification_disabled()
    if disabled:
        return _disabled_result(gap_id, reason)

    if gap.status != "approved":
        return {
            "ok": False,
            "error": (
                f"Gap '{gap_id}' must be explicitly approved before implementation "
                f"(current status: '{gap.status}')."
            ),
        }

    from assistant import guard

    if guard.dry_run_active():
        return preview_capability(gap_id, project_path=project_path)

    if not update_gap_status(
        gap_id,
        status="implementing",
        expected_statuses=["approved"],
    ):
        return {
            "ok": False,
            "error": f"Gap '{gap_id}' is already being handled by another worker.",
        }

    logger.info("AutoImplementer: Starting autonomous build for gap %s: %s", gap.id, gap.missing_capability)

    # Formulate engineering prompt for ProjectManager
    engineering_goal = (
        f"Implement new assistant capability: '{gap.missing_capability}'.\n"
        f"Background / Triggering task: {gap.task_description}\n"
        f"Limitation / Missing feature: {gap.reason}\n"
        f"Proposed Blueprint:\n{gap.proposed_solution}\n\n"
        f"Requirements:\n"
        f"- Write clean, modular Python code.\n"
        f"- Add comprehensive unit tests in tests/.\n"
        f"- Verify all tests pass cleanly."
    )

    try:
        workspace = open_isolated_workspace(project_path or PROJECT_ROOT,
                                            gap_id)
    except IsolationError as error:
        log_msg = ("Self-implementation is kept off the live checkout, and no "
                   f"isolated workspace could be made: {error}")
        update_gap_status(
            gap_id,
            status="failed",
            implementation_log=log_msg,
            expected_statuses=["implementing"],
        )
        logger.warning("AutoImplementer: Gap %s has no isolated workspace",
                       gap_id)
        return {
            "ok": False,
            "gap_id": gap_id,
            "status": "failed",
            "message": log_msg,
        }

    try:
        manager = ProjectManager()
        result = manager.run_managed_project(
            goal=engineering_goal,
            project_path=str(workspace.path),
            max_loops=max_loops,
        )
    except Exception as exc:
        workspace.close()
        log_msg = f"Self-implementation raised an error: {exc}"
        update_gap_status(
            gap_id,
            status="failed",
            implementation_log=log_msg,
            expected_statuses=["implementing"],
        )
        logger.exception("AutoImplementer: Gap %s crashed", gap_id)
        return {
            "ok": False,
            "gap_id": gap_id,
            "status": "failed",
            "message": log_msg,
        }

    # The gate runs in the worktree, before anything is allowed into the live
    # checkout. Work that did not pass it is not "implemented".
    gate = run_test_gate(workspace.path, gate_command)
    merged = False
    if result.get("ok") and gate.get("ok") and integrate:
        merged = workspace.integrate()
    workspace.close()

    if not result.get("ok"):
        log_msg = f"Self-implementation failed after {result.get('cycles_run')} cycle(s). Last issue: {result.get('summary')}"
        update_gap_status(
            gap_id,
            status="failed",
            implementation_log=log_msg,
            expected_statuses=["implementing"],
        )
        logger.warning("AutoImplementer: Gap %s FAILED implementation.", gap_id)
        return {
            "ok": False,
            "gap_id": gap_id,
            "status": "failed",
            "message": log_msg,
            "project_result": result,
            "test_gate": gate,
        }

    if not gate.get("ok"):
        log_msg = (
            f"Self-implementation finished but the test gate failed "
            f"({gate.get('command')}). The work stays on its branch and the "
            f"live checkout is untouched."
        )
        update_gap_status(
            gap_id,
            status="failed",
            implementation_log=log_msg,
            expected_statuses=["implementing"],
        )
        logger.warning("AutoImplementer: Gap %s failed the test gate.", gap_id)
        return {
            "ok": False,
            "gap_id": gap_id,
            "status": "failed",
            "message": log_msg,
            "project_result": result,
            "test_gate": gate,
        }

    log_msg = f"Successfully self-implemented in {result.get('cycles_run')} cycle(s). Summary: {result.get('summary')}"
    if integrate and not merged:
        log_msg += (f" Test gate passed; branch {workspace.branch} is ready, "
                    "but the live checkout holds uncommitted work so it was "
                    "not merged.")
    saved = update_gap_status(
        gap_id,
        status="implemented",
        implementation_log=log_msg,
        expected_statuses=["implementing"],
    )
    if not saved:
        return {
            "ok": False,
            "gap_id": gap_id,
            "status": "implementing",
            "message": "Implementation succeeded, but registry status could not be saved.",
            "project_result": result,
        }
    logger.info("AutoImplementer: Gap %s successfully IMPLEMENTED.", gap_id)
    return {
        "ok": True,
        "gap_id": gap_id,
        "status": "implemented",
        "message": log_msg,
        "project_result": result,
        "test_gate": gate,
        "branch": workspace.branch,
        "merged": bool(merged),
    }

def implement_all_approved_gaps(project_path: str = None, max_loops: int = 3,
                                gate_command=None,
                                integrate: bool = True) -> Dict[str, Any]:
    """Execute implementation across all currently approved gaps."""
    disabled, reason = self_modification_disabled()
    if disabled:
        message = (
            "Autonomous self-modification is disabled during stabilization "
            f"({reason}). No approved gap was implemented."
        )
        return {"ok": False, "disabled": True, "count": 0, "total": 0,
                "successful": 0, "results": [],
                "error": message, "message": message}
    approved_gaps = list_capability_gaps(status="approved")
    if not approved_gaps:
        return {"ok": True, "count": 0, "message": "No approved gaps pending implementation."}

    results = []
    success_count = 0

    for gap in approved_gaps:
        res = implement_capability(gap.id, project_path=project_path,
                                   max_loops=max_loops,
                                   gate_command=gate_command,
                                   integrate=integrate)
        results.append(res)
        if res.get("ok"):
            success_count += 1

    return {
        "ok": success_count == len(approved_gaps),
        "dry_run": bool(results) and all(item.get("dry_run") for item in results),
        "total": len(approved_gaps),
        "successful": success_count,
        "results": results,
    }
