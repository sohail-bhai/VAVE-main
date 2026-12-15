"""A foreground Netflix task can wait while the user does other work.

A paused task is a real, inspectable thing, not a hidden flag. It remembers
which profile it was working on, the exact step it stopped at, what the user
has to put back (the window, the profile, the tab), and when it stops being
worth continuing. The Activity page reads that record through
``paused_tasks``, so a pause is visible where the task is, and Cancel can
clear it from either surface.
"""

from dataclasses import dataclass, field
import re
import threading
import time

from assistant import call_context, desktop_execution as desktop, guard
from assistant.netflix_playback import PlaybackProgress

_LAUNCH = re.compile(
    r"^(?:open|launch|start)\s+(?:the\s+)?netflix(?:\s+app)?"
    r"(?:\s*[,;]\s*|\s+)(?:(?:and\s+)?then\s+|and\s+)?",
    re.I,
)
_PROFILE = re.compile(r"^(?:open|select|pick|choose|click|switch to)\s+(.+)$", re.I)
_PLAYBACK = re.compile(
    r"(?:\s*,\s*(?:(?:and\s+)?then\s+|and\s+)?|\s+(?:and(?:\s+then)?|then)\s+)"
    r"((?:play|start|watch)\s+.+)$",
    re.I,
)
_CONTINUE = re.compile(
    r"^(?:(?:yes|yeah|yep|ok(?:ay)?)[, ]+)?(?:please\s+)?(?:continue|resume)"
    r"(?:\s+(?:the\s+work(?:\s+you\s+were\s+doing)?|(?:the\s+)?(?:paused\s+)?"
    r"(?:current\s+)?task|that|it|netflix(?:\s+for\s+(.+))?))?[.!?]*$",
    re.I,
)
_CANCEL = re.compile(
    r"^(?:(?:please|could\s+you)\s+)?(?:cancel|stop|drop|forget|discard|abandon)\s+"
    r"(?:the\s+|that\s+|this\s+|my\s+)?(?:paused|waiting|parked|pending)\s+"
    r"(?:netflix\s+|desktop\s+)?(?:task|work|job|thing|step|one)"
    r"(?:\s+(?:for|on)\s+(.+?))?[.!?]*$",
    re.I,
)

_PAUSE_SECONDS = 30 * 60
_LOCAL_ORIGINS = {"desktop", "voice"}
_LOCK = threading.Lock()
_PAUSED = {}


def _is_netflix_window(window):
    return window is not None and any(
        part.strip().casefold() == "netflix"
        for part in re.split(r"\s+[|–—-]\s+", window.title)
    )


def _announce(text):
    """Say what the task is doing right now, on the orb."""
    from assistant import task_progress

    return task_progress.announce(text, task="Netflix")


def _minutes(seconds):
    return max(1, int(seconds or 0) // 60)


class NetflixExecution(desktop.DesktopExecution):
    def require_foreground(self):
        window = super().require_foreground()
        if not _is_netflix_window(window):
            raise desktop.DesktopFocusLost("The Netflix tab is no longer the active one.")
        return window


@dataclass
class NetflixTask:
    profile: str
    playback: str = ""
    execution: NetflixExecution = field(default_factory=NetflixExecution)
    progress: PlaybackProgress = field(default_factory=PlaybackProgress)
    profile_opened: bool = False
    expires_at: float = 0.0
    # What the user has to put back before this can run, in their words.
    needs: str = ""
    # The step that stopped, so the card can name it instead of saying "paused".
    paused_step: str = ""
    paused_at: float = 0.0
    paused_reason: str = ""

    def _select(self, launch):
        from assistant import system_tasks

        if not launch:
            self.execution.dispatch("focus_window", system_tasks.focus_window, {"title": "Netflix"})
            return

        def open_app(app_name):
            result = system_tasks.open_app(app_name)
            # Older launchers do not publish a handle. A browser tab may
            # take a moment to supply its title after the launch returns.
            deadline = time.monotonic() + 1.5
            while self.execution.window is None:
                call_context.check_cancelled()
                active = desktop.window_identity(desktop.foreground_handle())
                if _is_netflix_window(active):
                    desktop.record_activation(active.handle)
                    break
                if time.monotonic() >= deadline:
                    break
                time.sleep(0.05)
            return result

        self.execution.dispatch("open_app", open_app, {"app_name": "Netflix"})

    def _saved_window(self):
        window = self.execution.window
        current = desktop.window_identity(window.handle)
        if current is None or current.identity != window.identity:
            self.needs = "a new Netflix window; the original one closed"
            raise self.execution.blocked(
                "The original Netflix window closed. Ask me to open your profile again.")
        if not _is_netflix_window(current):
            self.needs = "the Netflix tab in that window"
            # A focus error, not a dead task: the window is still there and the
            # user can put the tab back, so this stays parked.
            raise desktop.DesktopFocusLost(
                "That window is showing a different page instead of Netflix.")
        return current

    def _restore_window(self):
        """Bring the saved Netflix window forward through the normal guard."""
        window = self._saved_window()
        self.execution.deadline = time.monotonic() + 50
        _announce("Bringing the Netflix window forward")
        foreground = desktop.window_identity(desktop.foreground_handle())
        if foreground is None or foreground.identity != window.identity:
            from assistant import system_tasks

            def activate(title):
                return system_tasks.activate_window(self._saved_window().handle)

            guard.call(activate, _tool_name="focus_window", title=window.title)
        self.execution.require_foreground()

    def _park(self, error):
        """Keep this task where Activity and 'continue' can both find it."""
        self.paused_reason = str(error)
        self.paused_at = time.time()
        self.expires_at = time.monotonic() + _PAUSE_SECONDS
        with _LOCK:
            _PAUSED[self.profile.casefold()] = self

    def run(self, say, *, launch=None):
        from assistant.netflix_playback import open_profile, play_after_profile, profile_is_active

        try:
            call_context.check_cancelled()
            if launch is None:
                _announce("Bringing the Netflix window forward")
                self._restore_window()
            else:
                _announce("Opening Netflix")
                self._select(launch)
            if self.profile_opened:
                controls = self.execution.observe()
                if (any(control.label.casefold().startswith("current profile:")
                        or control.label.casefold().endswith("profile (active)")
                        for control in controls)
                        and not profile_is_active(controls, self.profile)):
                    self.needs = f"the '{self.profile}' profile"
                    raise desktop.DesktopFocusLost(f"Netflix is showing a different profile. Switch back to '{self.profile}'.")
            else:
                _announce(f"Looking for the '{self.profile}' profile")
                controls = open_profile(self.execution, self.profile)
                self.profile_opened = True
            if self.playback:
                _announce("Starting playback")
                title = play_after_profile(
                    self.execution, controls, self.playback, progress=self.progress)
                result = f"I opened '{self.profile}' and verified that Netflix is playing '{title}'."
            else:
                result = f"I opened the '{self.profile}' profile in Netflix."
            self.execution.record_step("Netflix task", "completed")
            _announce(result)
            say(result)
        except desktop.DesktopFocusLost as error:
            call_context.check_cancelled()
            if not _is_netflix_window(self.execution.window):
                say(str(error))
                _announce(str(error))
                return
            pending = ("start playback" if self.profile_opened
                       else f"open the '{self.profile}' profile")
            self.paused_step = pending
            current = desktop.window_identity(self.execution.window.handle)
            if current is not None and not _is_netflix_window(current):
                self.needs = "the Netflix tab in that window"
                instruction = ("I paused because that window is showing a different page. "
                               "Bring the Netflix tab back, then say 'continue'.")
            else:
                self.needs = self.needs or "the Netflix window in front"
                target = (f"Netflix on the '{self.profile}' profile" if self.profile_opened
                          else "the Netflix window")
                instruction = (f"I paused while trying to {pending}. This step needs Netflix in front. "
                               f"Bring {target} back when you're ready, then say 'continue'.")
            self._park(error)
            if not self.execution.steps or self.execution.steps[-1].status != "paused":
                self.execution.record_step("Netflix task", "paused", str(error))
            _announce(instruction)
            say(instruction)
        except guard.ToolDenied:
            reason = ("Approval was denied. Ask me again and approve the card when it appears.")
            self.execution.record_step("Netflix task", "blocked", reason)
            _announce("Stopped at the Netflix step that needed approval.")
            say("I stopped at the Netflix step that needed approval.")
        except desktop.DesktopBlocked as error:
            prefix = f"I opened the '{self.profile}' profile. " if self.profile_opened else ""
            _announce(prefix + str(error))
            say(prefix + str(error))


def paused_tasks():
    """Every parked Netflix task, newest first, expired ones included.

    An expired task is kept rather than swept away: the Activity page has to
    be able to say that it expired and what to do instead, and Cancel has to
    be able to clear it. It never resumes.
    """
    now = time.monotonic()
    with _LOCK:
        parked = list(_PAUSED.values())
    parked.sort(key=lambda task: task.paused_at or 0.0, reverse=True)
    rows = []
    for task in parked:
        remaining = max(0.0, float(task.expires_at or 0.0) - now)
        rows.append({
            "profile": task.profile,
            "needs": task.needs or "the Netflix window in front",
            "step": task.paused_step,
            "reason": task.paused_reason,
            "paused_at": task.paused_at,
            "expires_in": int(remaining),
            "expires_in_minutes": _minutes(remaining),
            "expired": remaining <= 0,
        })
    return rows


def profile_command_match(command):
    """(profile, playback, launched) if `command` is a Netflix profile request.

    The matching half of `handle_profile`, without the origin/platform
    checks or any side effect, so the command router can tell a compound
    request ("open Netflix and open my profile and then play a new movie")
    from a chain of two commands before it splits on "then". Splitting
    that sentence left "play a new movie" alone, which no fast path owns.
    Returns None when the request is not a profile request.
    """
    from assistant.config import get_setting

    request = re.sub(r"^please\s+", "", str(command or "").strip().rstrip(".!?"), flags=re.I)
    launch = _LAUNCH.match(request)
    work = request[launch.end():] if launch else request
    play = _PLAYBACK.search(work)
    profile_request = work[:play.start()] if play else work
    profile_match = _PROFILE.fullmatch(profile_request.strip())
    if not profile_match:
        return None
    profile = profile_match[1]
    profile, count = re.subn(r"\s+(?:in|on)\s+netflix$", "", profile, flags=re.I)
    if not launch and not count:
        return None
    if not play and not re.search(r"\bprofile\b", profile, flags=re.I):
        return None
    if re.search(r"\b(?:and|then)\s+(?:then\s+)?(?:open|launch|close|select|play)\s+\b", profile, flags=re.I):
        return None
    named = re.match(r"^(?:the\s+)?profile named\s+\s*", profile, flags=re.I)
    if named:
        profile = profile[named.end():]
    else:
        profile = re.sub(r"^the\s+", "", profile, flags=re.I)
        profile = re.sub(r"^(?:my\s+)?profile\s+|(?:\s+profile)$", "", profile, flags=re.I)
    profile = re.sub(r"['’]s$", "", profile, flags=re.I).strip(" \"'“”")
    if profile.casefold() in {"my", "profile", "my profile"}:
        profile = str(get_setting("user_name", "") or "").strip()
    return profile, (play[1] if play else ""), bool(launch)


def handle_profile(command, say):
    if call_context.get_origin() not in _LOCAL_ORIGINS or not desktop.supported():
        return False
    matched = profile_command_match(command)
    if matched is None:
        return False
    profile, playback, launch = matched
    if not profile or profile.casefold() in {"a", "any", "one", "my", "the"}:
        say("Which Netflix profile should I open? Say the name shown on the profile.")
        return True
    with _LOCK:
        _PAUSED.pop(profile.casefold(), None)
    NetflixTask(profile, playback).run(say, launch=launch)
    return True


def handle_continue(command, say):
    match = _CONTINUE.fullmatch(str(command or "").strip())
    if not match or call_context.get_origin() not in _LOCAL_ORIGINS:
        return False
    target = str(match[1] or "").rstrip(".!?").strip(" \"'“”").casefold()
    now = time.monotonic()
    task = None
    expired = None
    with _LOCK:
        live = {key: parked for key, parked in _PAUSED.items()
                if parked.expires_at > now}
        if target:
            task = live.pop(target, None)
            expired = _PAUSED.pop(target, None) if task is None else None
        elif len(live) == 1:
            key, task = next(iter(live.items()))
            live.pop(key)
        if task is not None:
            _PAUSED.pop(task.profile.casefold(), None)
        available = [parked.profile for parked in live.values()]
    if task is not None:
        task.run(say)
    elif expired is not None and expired.expires_at <= now:
        say(f"The paused Netflix task for '{expired.profile}' expired "
            f"{_minutes(_PAUSE_SECONDS)} minutes after it paused. "
            "Ask me to open your profile again.")
    elif not target and not available:
        stale = [row for row in paused_tasks() if row["expired"]]
        if stale:
            with _LOCK:
                _PAUSED.clear()
            say(f"The paused Netflix task for '{stale[0]['profile']}' expired "
                f"{_minutes(_PAUSE_SECONDS)} minutes after it paused. "
                "Ask me to open your profile again.")
        else:
            say("There is no paused desktop task to continue.")
    elif available:
        say("Which Netflix task should I continue? Say 'continue Netflix for' followed by "
            + ", ".join(available) + ".")
    else:
        say("There is no paused desktop task to continue.")
    return True


def handle_cancel(command, say):
    """Forget a paused task, so 'continue' cannot bring it back."""
    match = _CANCEL.fullmatch(str(command or "").strip())
    if not match or call_context.get_origin() not in _LOCAL_ORIGINS:
        return False
    target = str(match[1] or "").rstrip(".!?").strip(" \"'“”").casefold()
    now = time.monotonic()
    with _LOCK:
        if target:
            task = _PAUSED.pop(target, None)
        elif len(_PAUSED) == 1:
            key, task = next(iter(_PAUSED.items()))
            _PAUSED.pop(key)
        else:
            task = None
        available = [parked.profile for parked in _PAUSED.values()]
    if task is None:
        if available:
            say("Which Netflix task should I cancel? Say 'cancel the paused task for' followed by "
                + ", ".join(available) + ".")
        else:
            say("There is no paused desktop task to cancel.")
        return True
    reason = "Cancelled by the user."
    if task.paused_step:
        reason = f"Cancelled by the user at {task.paused_step}."
    task.execution.record_step("Netflix task", "cancelled", reason)
    _announce(f"Cancelled the paused Netflix task for '{task.profile}'.")
    if task.expires_at <= now:
        say(f"I cancelled the paused Netflix task for '{task.profile}'. It had already "
            "expired, so nothing was waiting to run.")
    else:
        say(f"I cancelled the paused Netflix task for '{task.profile}'. Nothing was "
            "clicked, and 'continue' will no longer resume it.")
    return True
