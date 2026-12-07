"""Find a visible label, glide the orb there, and leave a temporary arrow."""
from __future__ import annotations

import logging
import math
import threading
import time

import customtkinter as ctk

from gui import a11y, ui_queue
from gui.guidance_halo import GuidanceHalo, _virtual_bounds
from gui.overlay import HEIGHT, ORB_SIZE

logger = logging.getLogger(__name__)

GLIDE_SECONDS = 0.42
POINT_HOLD_MS = 5200
MIN_HOLD_MS = 1200
MAX_HOLD_MS = 15000
# With "until acknowledged" on, the arrow waits for the person rather than a
# timer, and this is only the backstop for walking away from the desk.
ACK_BACKSTOP_MS = 20000


def _hold_until_ack():
    try:
        from assistant.config import get_setting
        return bool(get_setting("point_hold_until_dismissed", True))
    except Exception:
        return True


def _backstop_ms():
    """How long an unacknowledged arrow is left up before it clears itself."""
    return max(_hold_ms(), ACK_BACKSTOP_MS)


def _hold_ms():
    """How long the arrow stays, from `point_hold_ms` when it is set."""
    try:
        from assistant.config import get_setting
        value = get_setting("point_hold_ms", POINT_HOLD_MS)
        return max(MIN_HOLD_MS, min(MAX_HOLD_MS, int(value)))
    except Exception:
        return POINT_HOLD_MS


def _foreground_handle():
    try:
        import ctypes
        return ctypes.windll.user32.GetForegroundWindow()
    except (AttributeError, OSError):
        return None


def _own_window_handle(dashboard):
    """The toplevel handle, not the inner Tk one a screen reader ignores."""
    try:
        import ctypes
        handle = ctypes.windll.user32.GetAncestor(dashboard.winfo_id(), 2)
        return int(handle or dashboard.winfo_id())
    except Exception:
        return None


def _dashboard_frontmost(dashboard, foreground):
    if foreground is None:
        return dashboard.focus_displayof() is not None
    import ctypes
    return ctypes.windll.user32.GetAncestor(dashboard.winfo_id(), 2) == foreground


def _dashboard_button(dashboard, label):
    stack = list(dashboard.winfo_children())
    matches = []
    while stack:
        widget = stack.pop()
        if not widget.winfo_ismapped():
            continue
        name = getattr(widget, "_a11y_name", "")
        if not name and isinstance(widget, ctk.CTkButton):
            name = widget.cget("text")
        if str(name).strip().casefold() == label.casefold():
            matches.append((widget.winfo_rootx() + widget.winfo_width() // 2,
                            widget.winfo_rooty() + widget.winfo_height() // 2))
        stack.extend(widget.winfo_children())
    if len(matches) > 1:
        return "ambiguous"
    return matches[0] if matches else None


def _orb_destination(point, bounds):
    x, y = point
    left, top, width, height = bounds
    gap = ORB_SIZE + 44
    center_x = x - gap if x - gap - ORB_SIZE / 2 >= left else x + gap
    orb_x = min(max(center_x - ORB_SIZE / 2, left), left + width - ORB_SIZE)
    orb_y = min(max(y - HEIGHT / 2 - 24, top), top + height - HEIGHT)
    return round(orb_x), round(orb_y)


class ScreenPointer:
    def __init__(self, dashboard, presence, report):
        self.dashboard = dashboard
        self.presence = presence
        self.report = report
        self.arrow = GuidanceHalo(dashboard)
        self._generation = 0
        self._job = None
        self._home = None
        self._holding = False
        # Announcements land in the log the pointer already reports to, and
        # the OS alert a screen reader listens for needs VAVE's own window.
        try:
            from assistant import announce
            announce.set_sink(report)
            announce.set_window(lambda: _own_window_handle(dashboard))
        except Exception:
            logger.debug("Announcements not wired", exc_info=True)
        # Any click or key press on the dashboard means "seen it": the arrow
        # goes away without making the person hunt for a dismiss control.
        # Bound once behind a guard flag rather than rebound per point, so
        # there is nothing to unbind afterwards.
        for sequence in ("<Button-1>", "<Key>"):
            try:
                dashboard.bind_all(sequence, self._on_user_input, add="+")
            except Exception:
                logger.debug("Could not bind %s to dismiss the arrow",
                             sequence, exc_info=True)

    def _on_user_input(self, _event=None):
        """A click or key while the arrow is up counts as acknowledging it."""
        if self._holding:
            self.cancel()

    def cancel(self):
        from assistant.point_choice import clear_point

        clear_point()
        self._generation += 1
        self._holding = False
        if self._job is not None:
            self.dashboard.after_cancel(self._job)
            self._job = None
        self.arrow.hide()
        if self._home is not None:
            if self.presence.window is not None:
                self._move(*self._home)
            self._home = None
            self.presence.set_pointing(False)

    def stop(self):
        self.cancel()
        self.arrow.stop()

    def request(self, label):
        self.cancel()
        a11y._hide_tooltip()
        if not label:
            return
        generation = self._generation
        foreground = _foreground_handle()
        if _dashboard_frontmost(self.dashboard, foreground):
            local = _dashboard_button(self.dashboard, label)
            if local == "ambiguous":
                self.report(f"I found more than one '{label}' button.")
                return
            if local is not None:
                self._show(label, local, foreground, generation)
                return

        def find():
            from assistant.desktop_execution import window_at
            from assistant.system_tasks import _foreground_window_bounds
            from assistant.vision import find_text_on_screen

            try:
                bounds = _foreground_window_bounds()
                owns = lambda x, y: window_at(x, y) == foreground
                point = (find_text_on_screen(
                            label, within=bounds, exact=True,
                            owns_point=owns, cache_key=foreground)
                         if bounds and _foreground_handle() == foreground else None)
                if point is None and bounds and _foreground_handle() == foreground:
                    # OCR reads drawn text only. An icon-only toolbar button
                    # has no text but does publish a name to UI Automation.
                    from assistant.vision import find_control_on_screen
                    point = find_control_on_screen(label, within=bounds,
                                                   owns_point=owns)
            except Exception:
                point = None
            ui_queue.post_to(self.dashboard,
                             lambda: self._show(label, point, foreground, generation))

        threading.Thread(target=find, name="vave-screen-pointer", daemon=True).start()

    def _show(self, label, point, foreground, generation):
        if generation != self._generation:
            return
        if _foreground_handle() != foreground:
            self.report("The active window changed. Point again in the window you want.")
            return
        if point is None:
            self._report_missing(label, foreground, generation)
            return
        bounds = _virtual_bounds(self.dashboard)
        destination = _orb_destination(point, bounds)
        center = (destination[0] + ORB_SIZE / 2, destination[1] + HEIGHT / 2)
        dx, dy = point[0] - center[0], point[1] - center[1]
        scale = min(0.7, (ORB_SIZE * 0.48) / max(1.0, math.hypot(dx, dy)))
        arrow_start = (center[0] + dx * scale, center[1] + dy * scale)

        def arrive():
            if _foreground_handle() != foreground:
                self.cancel()
                return
            self.arrow.show_arrow(arrow_start, point)
            self._remember(label, point, foreground)
            if _hold_until_ack():
                # Stays until the person clicks or presses a key, so reading
                # at one's own pace is not a race against a timer.
                self._holding = True
                self._job = self.dashboard.after(_backstop_ms(), leave)
            else:
                self._job = self.dashboard.after(_hold_ms(), leave)

        def leave():
            from assistant.point_choice import clear_point

            clear_point()
            self._job = None
            self._holding = False
            self.arrow.hide()
            if self._home is None:
                return
            self._glide(destination, self._home, self.cancel)

        if not self.presence.visible or self.presence.window is None:
            arrive()
            return
        window = self.presence.window
        self._home = (self.presence._anchor_x if self.presence._anchor_x is not None
                      else window.winfo_x(), window.winfo_y())
        self.presence.set_pointing(True)
        self._glide(self._home, destination, arrive)

    def _remember(self, label, point, foreground):
        """Hand the found spot to the assistant so 'click it' has a target."""
        try:
            from assistant.point_choice import remember_point, remember_suggestions
            remember_point(label, point, foreground=foreground)
            # A hit replaces whatever a previous miss was still offering.
            remember_suggestions(None)
        except Exception:
            logger.debug("Point not remembered", exc_info=True)
        # Words, speech and the OS alert, not only the arrow: the arrow is
        # pixels, and an announcement has to reach someone who cannot see it.
        try:
            from assistant import announce
            announce.point_at(label, point, sink=self.report)
        except Exception:
            self.report(f"Pointing at '{label}' ({int(point[0])}, {int(point[1])}).")

    def _report_missing(self, label, foreground, generation):
        """Say what is nearby instead of only that this label was not found."""
        def look():
            names = []
            try:
                from assistant.system_tasks import _foreground_window_bounds
                from assistant.vision import nearby_labels
                bounds = _foreground_window_bounds()
                if bounds:
                    names = nearby_labels(label, within=bounds,
                                          cache_key=foreground)
            except Exception:
                names = []
            ui_queue.post_to(self.dashboard,
                             lambda: self._say_missing(
                                 label, names, foreground, generation))

        threading.Thread(target=look, name="vave-screen-suggest",
                         daemon=True).start()

    def _say_missing(self, label, names, foreground, generation):
        if generation != self._generation:
            return
        if _foreground_handle() != foreground:
            self.report("The active window changed. Point again in the window "
                        "you want.")
            return
        # Keep the near names answerable by number: "/point 2".
        try:
            from assistant.point_choice import remember_suggestions
            remember_suggestions(names)
        except Exception:
            logger.debug("Near names not kept", exc_info=True)
        try:
            from assistant import announce
            announce.missing(label, names, sink=self.report)
        except Exception:
            if names:
                options = ", ".join(f"'{name}'" for name in names)
                self.report(f"I could not find '{label}' in the active window. "
                            f"I can see {options}.")
            else:
                self.report(f"I could not find '{label}' in the active window.")

    def _move(self, x, y):
        self.presence.window.geometry(f"{ORB_SIZE}x{HEIGHT}+{round(x)}+{round(y)}")

    def _glide(self, origin, target, done):
        if self.presence._reduced_motion:
            self._move(*target)
            done()
            return
        started = time.monotonic()

        def frame():
            self._job = None
            if not self.presence.visible or self.presence.window is None:
                self.cancel()
                return
            progress = min(1.0, (time.monotonic() - started) / GLIDE_SECONDS)
            eased = 1.0 - (1.0 - progress) ** 3
            self._move(origin[0] + (target[0] - origin[0]) * eased,
                       origin[1] + (target[1] - origin[1]) * eased)
            if progress < 1.0:
                self._job = self.dashboard.after(16, frame)
            else:
                done()

        frame()
