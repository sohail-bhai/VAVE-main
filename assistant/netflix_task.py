"""A foreground Netflix task can wait while the user does other work."""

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
_PAUSE_SECONDS = 30 * 60
_LOCAL_ORIGINS = {"desktop", "voice"}
_LOCK = threading.Lock()
_PAUSED = {}


def _is_netflix_window(window):
    return window is not None and any(
        part.strip().casefold() == "netflix"
        for part in re.split(r"\s+[|–—-]\s+", window.title)
    )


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

    def _restore_window(self):
        window = self.execution.window
        current = desktop.window_identity(window.handle)
        if current is None or current.identity != window.identity:
            raise self.execution.blocked("The original Netflix window closed. Ask me to open your profile again.")
        self.execution.deadline = time.monotonic() + 50
        self.execution.require_foreground()

    def run(self, say, *, launch=None):
        from assistant.netflix_playback import open_profile, play_after_profile, profile_is_active

        try:
            call_context.check_cancelled()
            if launch is None:
                self._restore_window()
            else:
                self._select(launch)
            if self.profile_opened:
                controls = self.execution.observe()
                if (any(control.label.casefold().startswith("current profile:")
                        or control.label.casefold().endswith("profile (active)")
                        for control in controls)
                        and not profile_is_active(controls, self.profile)):
                    raise desktop.DesktopFocusLost(f"Netflix is showing a different profile. Switch back to '{self.profile}'.")
            else:
                controls = open_profile(self.execution, self.profile)
                self.profile_opened = True
            if self.playback:
                title = play_after_profile(
                    self.execution, controls, self.playback, progress=self.progress)
                result = f"I opened '{self.profile}' and verified that Netflix is playing '{title}'."
            else:
                result = f"I opened the '{self.profile}' profile in Netflix."
            self.execution.record_step("Netflix task", "completed")
            say(result)
        except desktop.DesktopFocusLost as error:
            call_context.check_cancelled()
            if not _is_netflix_window(self.execution.window):
                say(str(error))
                return
            if launch is not None:
                self.expires_at = time.monotonic() + _PAUSE_SECONDS
            key = self.profile.casefold()
            with _LOCK:
                expired = [name for name, task in _PAUSED.items()
                           if task.expires_at <= time.monotonic()]
                for name in expired:
                    del _PAUSED[name]
                _PAUSED[key] = self
            if not self.execution.steps or self.execution.steps[-1].status != "paused":
                self.execution.record_step("Netflix task", "paused", str(error))
            pending = "start playback" if self.profile_opened else f"open the '{self.profile}' profile"
            target = (f"Netflix on the '{self.profile}' profile" if self.profile_opened else
                      "the Netflix window")
            say(f"I paused while trying to {pending}. This step needs Netflix in front. "
                f"Bring {target} back when you're ready, then say 'continue'.")
        except guard.ToolDenied:
            self.execution.record_step("Netflix task", "blocked", "Approval was denied.")
            say("I stopped at the Netflix step that needed approval.")
        except desktop.DesktopBlocked as error:
            prefix = f"I opened the '{self.profile}' profile. " if self.profile_opened else ""
            say(prefix + str(error))


def handle_profile(command, say):
    from assistant.config import get_setting

    if call_context.get_origin() not in _LOCAL_ORIGINS or not desktop.supported():
        return False
    request = re.sub(r"^please\s+", "", str(command or "").strip().rstrip(".!?"), flags=re.I)
    launch = _LAUNCH.match(request)
    work = request[launch.end():] if launch else request
    play = _PLAYBACK.search(work)
    profile_request = work[:play.start()] if play else work
    profile_match = _PROFILE.fullmatch(profile_request.strip())
    if not profile_match:
        return False
    profile = profile_match[1]
    profile, count = re.subn(r"\s+(?:in|on)\s+netflix$", "", profile, flags=re.I)
    if not launch and not count:
        return False
    if not play and not re.search(r"\bprofile\b", profile, flags=re.I):
        return False
    if re.search(r"\b(?:and|then)\s+(?:then\s+)?(?:open|launch|close|select|play)\s+", profile, flags=re.I):
        return False
    named = re.match(r"^(?:the\s+)?profile named\s+", profile, flags=re.I)
    if named:
        profile = profile[named.end():]
    else:
        profile = re.sub(r"^the\s+", "", profile, flags=re.I)
        profile = re.sub(r"^(?:my\s+)?profile\s+|\s+profile$", "", profile, flags=re.I)
    profile = re.sub(r"['’]s$", "", profile, flags=re.I).strip(" \"'“”")
    if profile.casefold() in {"my", "profile", "my profile"}:
        profile = str(get_setting("user_name", "") or "").strip()
    if not profile or profile.casefold() in {"a", "any", "one", "my", "the"}:
        say("Which Netflix profile should I open? Say the name shown on the profile.")
        return True
    with _LOCK:
        _PAUSED.pop(profile.casefold(), None)
    NetflixTask(profile, play[1] if play else "").run(say, launch=bool(launch))
    return True


def handle_continue(command, say):
    match = _CONTINUE.fullmatch(str(command or "").strip())
    if not match or call_context.get_origin() not in _LOCAL_ORIGINS:
        return False
    target = str(match[1] or "").rstrip(".!?").strip(" \"'“”").casefold()
    with _LOCK:
        live = {key: task for key, task in _PAUSED.items()
                if task.expires_at > time.monotonic()}
        _PAUSED.clear()
        _PAUSED.update(live)
        if target:
            task = _PAUSED.pop(target, None)
        elif len(_PAUSED) == 1:
            task = _PAUSED.pop(next(iter(_PAUSED)))
        else:
            task = None
        available = [entry.profile for entry in _PAUSED.values()]
    if task is not None:
        task.run(say)
    elif available:
        say("Which Netflix task should I continue? Say 'continue Netflix for' followed by "
            + ", ".join(available) + ".")
    else:
        say("There is no paused desktop task to continue.")
    return True
