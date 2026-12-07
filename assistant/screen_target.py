"""Recheck desktop click targets at the point where input is sent."""

from assistant import call_context, desktop_execution as desktop, guard


class TargetChanged(RuntimeError):
    """The intended control cannot be verified on the current screen."""


def active_window():
    try:
        return desktop.window_identity(desktop.foreground_handle())
    except (AttributeError, OSError):
        return None


def owns_point(window, point):
    try:
        return window is not None and active_window() == window and (
            desktop.window_at(*point) == window.handle)
    except (AttributeError, OSError):
        return False


def locator_for(window, label):
    if window is None or not window.title or not label:
        return {}
    import psutil

    try:
        app = psutil.Process(window.process).name()
    except (OSError, psutil.Error):
        return {}
    return {"label": label, "window_title": window.title, "app": app} if app else {}


def _find(window, label, *, allow_text=False):
    from assistant import system_tasks, vision

    if window is None or active_window() != window:
        return None
    bounds = system_tasks._foreground_window_bounds()
    if not bounds:
        return None

    def owns(x, y):
        return owns_point(window, (x, y))

    point = vision.find_control_on_screen(label, within=bounds, owns_point=owns, exact=True)
    if point is None and allow_text:
        # Coordinate comparison below requires a fresh scan of the intended window.
        point = vision.find_text_on_screen(label, within=bounds, owns_point=owns, exact=True)
    return point


def _click(window, label, point, *, allow_text=False, still_requested=None):
    from assistant import system_tasks

    def checked(x, y):
        if still_requested is not None and not still_requested():
            raise TargetChanged
        if _find(window, label, allow_text=allow_text) != (x, y):
            raise TargetChanged
        call_context.check_cancelled()
        if still_requested is not None and not still_requested():
            raise TargetChanged
        if not owns_point(window, (x, y)):
            raise TargetChanged
        return system_tasks.click_at(x, y)

    return guard.call(checked, _tool_name="click_at", x=point[0], y=point[1])


def click_pointed(target, *, still_requested=None):
    try:
        return _click(target["window"], target["label"], target["point"],
                      allow_text=True, still_requested=still_requested)
    except TargetChanged:
        return "The pointed control changed. Point to it again before asking me to click."


def replay_click(locator):
    label = str(locator.get("label") or "").strip()
    expected = {key: locator.get(key) for key in ("label", "window_title", "app")}
    if not all(expected.values()):
        return "This saved step needs a manual click. Teach it again to save a window and control."
    window = active_window()
    if locator_for(window, label) != expected:
        return f"Bring '{expected['window_title']}' forward to use this step."
    try:
        point = _find(window, label)
        if point is None:
            raise TargetChanged
        return _click(window, label, point)
    except TargetChanged:
        return f"I could not verify a single '{label}' control. Please do this step yourself."
