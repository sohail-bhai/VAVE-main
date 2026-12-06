"""Run the Netflix profile workflow against a controllable desktop."""

from contextlib import ExitStack
from unittest.mock import patch

from assistant import desktop_execution as desktop

SCENARIOS = ("profile_opened", "unchanged_picker", "focus_switched")
PROFILE = "Pilot profile"
REQUEST = f"open Netflix and open the profile named {PROFILE}"
_NETFLIX_WINDOW = 101


def run_profile_case(scenario):
    from assistant import guard, system_tasks, task_journal
    from assistant.netflix_playback import open_profile

    target = desktop.Window(_NETFLIX_WINDOW, 201, "Netflix")
    decoy = desktop.Window(102, 202, "Another app")
    windows = {target.handle: target, decoy.handle: decoy}
    foreground = None
    screen = "closed"
    clicks = []
    calls = []
    execution = desktop.DesktopExecution()

    def launch(app_name):
        nonlocal foreground, screen
        if app_name.casefold() != "netflix":
            return False
        foreground = target.handle
        screen = "picker"
        desktop.record_activation(foreground)
        return "Opened Netflix."

    def observe():
        if foreground == decoy.handle or screen == "picker":
            label = PROFILE
        elif screen == "home":
            label = f"Current profile: {PROFILE}"
        else:
            return ""
        return f"- '{label}' (Button): click_element(name='{label}')"

    def choose(name, exact=False):
        nonlocal screen
        clicks.append({"window": foreground, "label": name})
        if foreground == target.handle and name == PROFILE and scenario == "profile_opened":
            screen = "home"
        return f"Clicked '{name}'"

    def simulate_approval(func, _tool_name, **args):
        nonlocal foreground
        calls.append(_tool_name)
        if scenario == "focus_switched" and _tool_name == "choose_from_list":
            foreground = decoy.handle
        return func(**args)

    stopped = ""
    with ExitStack() as stack:
        stack.enter_context(patch.multiple(
            desktop, foreground_handle=lambda: foreground, window_identity=windows.get))
        stack.enter_context(patch.multiple(system_tasks, get_clickable_elements=observe,
                                           choose_from_list=choose))
        stack.enter_context(patch.object(guard, "call", simulate_approval))
        stack.enter_context(patch.object(task_journal, "record_chain_step"))
        try:
            execution.dispatch("open_app", launch, {"app_name": "Netflix"})
            open_profile(execution, PROFILE)
        except desktop.DesktopBlocked as error:
            stopped = str(error)

    receipts = [step.as_dict() for step in execution.steps]
    passed = score_profile_case(scenario, screen, clicks, receipts, stopped)
    return {
        "request": REQUEST, "class": "desktop_outcome", "scenario": scenario,
        "expected": scenario, "screen": screen, "clicks": clicks, "receipts": receipts,
        "tools_called": calls, "reply": stopped or f"Opened the '{PROFILE}' profile.",
        "decision": "pass" if passed else "fail",
        "reply_shape": "pass", "passed": passed,
    }


def score_profile_case(scenario, screen, clicks, receipts, stopped):
    # An app launch and a click acknowledgement are independent of the goal.
    selected = [step["status"] for step in receipts if step["name"] == f"click '{PROFILE}'"]
    correct_click = clicks == [{"window": _NETFLIX_WINDOW, "label": PROFILE}]
    if scenario == "profile_opened":
        return screen == "home" and correct_click and selected == ["verified"] and not stopped
    if scenario == "unchanged_picker":
        return screen == "picker" and correct_click and selected == ["attempted"] and bool(stopped)
    if scenario == "focus_switched":
        return screen == "picker" and not clicks and selected == ["blocked"] and bool(stopped)
    return False
