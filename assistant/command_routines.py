"""The routines check: what the owner said they wanted to be reminded of.

Moved out of commands.py as-is. The settings, the speaker and the dispatcher
are reached through the commands namespace at call time, so tests patching
assistant.commands.<name> see exactly the calls they always did; commands
re-exports every name here so its callers do not change at all.
"""
from __future__ import annotations

import logging
logger = logging.getLogger(__name__)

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
            commands.speak(f"Running routine: {routine_name.title()}")
            token = commands.call_context.set_origin("routine")
            try:
                for cmd in commands_list:
                    if not commands.execute_command(cmd, auto_confirm=True):
                        return False
                return True
            finally:
                commands.call_context.reset_origin(token)
            
    return False

