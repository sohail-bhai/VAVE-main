"""The routines check: what the owner said they wanted to be reminded of.

Moved out of commands.py as-is. The settings, the speaker and the dispatcher
are reached through the commands namespace at call time, so tests patching
assistant.commands.<name> see exactly the calls they always did; commands
re-exports every name here so its callers do not change at all.
"""
from __future__ import annotations

import contextvars
import logging
logger = logging.getLogger(__name__)


class _QuitRoutine(Exception):
    """A routine step quit the conversation. Caught in
    ``commands.execute_single_command_detailed`` and turned into the
    canonical should_continue=False outcome (Phase 2C closure)."""


# A routine step may itself name another routine. Bound the nesting so a
# pair of routines that invoke each other terminates instead of recursing
# (and re-running side effects) forever.
_replay_depth = contextvars.ContextVar("vave_routine_replay_depth", default=0)
MAX_REPLAY_DEPTH = 3

# commands re-exports these names at the bottom of its module, so the
# import must be lazy (deferred to first attribute access) to avoid a
# circular dependency at module load time. Calls into it go through this
# namespace at call time, so tests patching assistant.commands.<name> keep
# working.
class _LazyModule:
    def __init__(self, module_name):
        self._module_name = module_name
        self._mod = None
    def __getattr__(self, name):
        if self._mod is None:
            import importlib
            self._mod = importlib.import_module(self._module_name)
        return getattr(self._mod, name)


commands = _LazyModule("assistant.commands")

def check_routines(command):
    """
    Checks if the command matches a predefined routine in config.json.
    If it does, it executes the list of commands sequentially.
    """
    clean = str(command or "").strip().lower()

    # Suggestion-first routine mining: the router offers to save a chain after
    # three repeats, and these phrases answer that offer. Nothing is saved
    # without the person saying yes.
    if clean in ("save this routine", "save that routine", "save routine",
                 "save the routine", "yes save routine"):
        from assistant import learned_routines
        name = learned_routines.save_pending()
        if name:
            commands.speak(f"Saved. Say '{name}' to run those steps again.")
        else:
            commands.speak("There is no repeated routine waiting to be saved.")
        return True
    if clean in ("don't save this routine", "do not save this routine",
                 "dismiss this routine", "no routine"):
        from assistant import learned_routines
        if learned_routines.dismiss_pending():
            commands.speak("Okay. I will not suggest that routine again.")
        return True

    routines = commands.get_setting("routines", {})

    for routine_name, commands_list in routines.items():
        r_name = routine_name.lower().strip()
        if clean == r_name or clean in (f"run {r_name}", f"start {r_name}", f"activate {r_name}", f"routine {r_name}", f"run routine {r_name}"):
            if _replay_depth.get() >= MAX_REPLAY_DEPTH:
                commands.speak("That routine calls routines that call routines. "
                               "I stopped instead of looping.")
                return True
            commands.speak(f"Running routine: {routine_name.title()}")
            ambient_origin = commands.call_context.get_origin()
            # Only local interactive origins (or an already-entered routine)
            # may transition into the "routine" policy block. Remote, mobile,
            # mcp, background, or unset origins preserve their stricter origin
            # so a permissive safety.routine block cannot escalate authority.
            enter_routine_origin = ambient_origin in ("voice", "desktop", "routine")
            token = (
                commands.call_context.set_origin("routine")
                if enter_routine_origin
                else None
            )
            depth_token = _replay_depth.set(_replay_depth.get() + 1)
            try:
                # Phase 2C closure: replay consumes canonical outcomes, not
                # the legacy handled-boolean. Steps are a dependent
                # sequence (the owner uttered them together), so the first
                # failed/blocked/approval-held/cancelled/uncertain/
                # unsupported or unrecognized step stops the replay; later
                # steps never run, so their effects cannot duplicate or
                # cascade from a broken prerequisite. A quit step raises
                # _QuitRoutine so the controller lifecycle flag survives.
                from assistant.execution_result import ActionResult, ActionStatus, STOP_STATUSES
                for cmd in commands_list:
                    try:
                        commands.call_context.check_cancelled()
                    except Exception:
                        commands.call_context.record_action(
                            ActionResult(ActionStatus.CANCELLED, tool="routine",
                                         summary="cancelled mid-routine"))
                        commands.speak("Routine cancelled. Remaining steps were not run.")
                        return True
                    # Note: auto_confirm is conversational only (Phase 2D, F-08).
                    # Actual authorization is enforced by guard.call() using
                    # call_context.get_origin(), which stays pinned to the
                    # stricter outer origin when invoked remotely/untrusted.
                    outcome = commands.execute_command_detailed(
                        cmd, auto_confirm=True)
                    if not outcome.should_continue:
                        raise _QuitRoutine()
                    effect = outcome.effective_result
                    if not outcome.handled or effect.status in STOP_STATUSES:
                        commands.speak(
                            f"Routine stopped: '{cmd}' did not complete"
                            + (f" - {effect.summary}" if effect.summary else "")
                            + ". Remaining steps were not run.")
                        return True
                return True
            finally:
                _replay_depth.reset(depth_token)
                if token is not None:
                    commands.call_context.reset_origin(token)
            
    return False

