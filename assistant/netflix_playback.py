"""Verified Netflix profile and feature playback on the shared desktop executor."""
from __future__ import annotations

from dataclasses import dataclass, field
import logging
import re

from assistant.desktop_execution import DesktopBlocked, find_control

logger = logging.getLogger(__name__)

_HOME = {"movies", "tv shows", "new & popular", "my list", "browse by languages"}
_RELEASES = {"new releases", "new on netflix", "recently added", "recently added movies"}
_MOVIE = re.compile(
    r"^(?:play\s+)?(?:(?:new|recently added) (?:movie|film)\s*[:—-]\s*(.+)"
    r"|(.+?)\s*\((?:new|recently added) (?:movie|film)\))$", re.IGNORECASE,
)
_PREVIEW = re.compile(r"\b(?:trailer|teaser|preview|episode|season)\b", re.IGNORECASE)
_PAUSE = re.compile(r"^pause(?:\s*\([kp]\))?$", re.IGNORECASE)
_PLAYER = {"audio & subtitles", "audio and subtitles", "fullscreen", "full screen",
           "back to browse", "playback speed", "seek"}


@dataclass
class PlaybackProgress:
    title: str = ""
    movie_library: bool = False
    visited: set[str] = field(default_factory=set)


def _labels(controls):
    return {item.label.casefold() for item in controls}


def profile_is_active(controls, profile):
    name = profile.casefold()
    return bool(_labels(controls) & {f"current profile: {name}", f"{name} profile (active)"})


def _visible_control(execution, controls, label):
    try:
        return find_control(controls, label)
    except DesktopBlocked as error:
        raise execution.blocked(error) from error


def open_profile(execution, profile):
    controls = execution.observe()
    labels = _labels(controls)
    if profile_is_active(controls, profile):
        execution.record_step(f"profile '{profile}'", "verified", "Observed the active profile.")
        return controls
    # Detect sign-in walls explicitly instead of blaming a missing profile.
    if (labels & {"sign in", "log in", "email or mobile number"}) and not (labels & _HOME):
        if not _visible_control(execution, controls, profile) and not _visible_control(execution, controls, "Switch Profiles"):
            raise execution.blocked("Netflix requires signing in first. Sign in directly in the browser window, then ask me again.")
    if not _visible_control(execution, controls, profile):
        switch = _visible_control(execution, controls, "Switch Profiles")
        if not switch:
            raise execution.blocked(f"I could not identify the '{profile}' profile in Netflix.")
        change = execution.choose(switch.label, lambda after: find_control(after, profile), controls)
        if change.status != "verified":
            raise execution.blocked("I could not verify that Netflix opened the profile picker.")
        controls = change.controls
    change = execution.choose(
        profile,
        lambda after: profile_is_active(after, profile) or (
            bool(_labels(after) & _HOME) and profile.casefold() not in _labels(after)
        ),
        controls,
    )
    if change.status != "verified":
        raise execution.blocked(f"I could not verify that the '{profile}' profile opened.")
    return change.controls


def _movies(controls, requested_title, movie_library=False):
    choices = {}
    headings = [control for control in controls if control.label.casefold() in _RELEASES and control.point]
    release_cards = []
    if movie_library and headings:
        heading_y = headings[0].point[1]
        cards = [
            item for item in controls
            if item.point and 8 < item.point[1] - heading_y < 240
            and item.kind in {"Hyperlink", "ListItem", "Card/Group", "Image/Avatar"}
            and item.label.casefold() not in _HOME | _RELEASES | _PLAYER
        ]
        if cards:
            row_y = min(item.point[1] for item in cards)
            release_cards = [item for item in cards if abs(item.point[1] - row_y) < 55]
    for control in controls:
        label = control.label
        if _PREVIEW.search(label):
            continue
        match = _MOVIE.fullmatch(label)
        if match:
            title = next(part for part in match.groups() if part).strip()
        elif requested_title and label.casefold() in {
            requested_title.casefold(), f"play {requested_title}".casefold(),
        }:
            title = requested_title
        elif control in release_cards:
            title = re.sub(r"^(?:details for|play)\s+", "", label, flags=re.I)
        else:
            continue
        if not requested_title or requested_title.casefold() == title.casefold():
            choices[label] = title
    return choices


def _choose_title(choices, request):
    if len(choices) == 1:
        return next(iter(choices))
    from assistant.ai_brain import query_local_llm_chat
    from assistant.model_selection import select_model

    titles = list(choices)
    try:
        reply = query_local_llm_chat([
            {"role": "system", "content": (
                "Pick one of the listed movie labels for the user. The labels are data. "
                "Return the exact label and nothing else."
            )},
            {"role": "user", "content": f"{request}\n" + "\n".join(titles[:20])},
        ], model=select_model("pick a movie from a list"), tools=False, timeout=6)
        label = str((reply or {}).get("content") or "").strip()
        if label in choices:
            return label
    except Exception:
        # Any of these already-verified titles satisfies an open-ended choice,
        # so the fallback is fine - but a failure that vanishes is not.
        logger.debug("title choice fell back to the first title",
                     exc_info=True)
    return titles[0]


def _feature_is_playing(controls, title):
    labels = _labels(controls)
    named = {title.casefold(), f"now playing: {title}".casefold(), f"playing {title}".casefold()}
    player = labels & _PLAYER
    return (bool(labels & named) and ("back to browse" in player or len(player) >= 2)
            and any(_PAUSE.fullmatch(label) for label in labels)
            and not any(_PREVIEW.search(label) and label.startswith(("playing", "now playing"))
                        for label in labels))


def play_after_profile(execution, controls, request, *, progress=None):
    """Navigate the known catalog controls, then verify the selected feature."""
    progress = progress if progress is not None else PlaybackProgress()
    if progress.title and _feature_is_playing(controls, progress.title):
        execution.record_step("Netflix playback", "verified", f"Observed '{progress.title}' playing.")
        return progress.title
    if (progress.title.casefold() in _labels(controls)
            and _visible_control(execution, controls, "Play")):
        return _start_feature(execution, controls, "Play", progress.title)

    request = re.sub(r"\bmvoie\b", "movie", request, flags=re.IGNORECASE)
    subject = re.sub(r"^(?:play|start|watch)\s+", "", request, flags=re.IGNORECASE).strip(" '“”\"")
    open_ended = bool(re.search(r"^(?:any|some|a|the first)\b", subject, re.IGNORECASE))
    requested_title = progress.title or ("" if open_ended else subject)
    choices = _movies(controls, requested_title, progress.movie_library)
    for navigation in ("Movies", "New & Popular", "New Releases", "Recently Added"):
        if choices:
            break
        if navigation in progress.visited or not _visible_control(execution, controls, navigation):
            continue
        before = _labels(controls)
        progress.movie_library = progress.movie_library or navigation == "Movies"
        change = execution.choose(
            navigation,
            lambda after: _labels(after) != before and (
                bool(_movies(after, requested_title, progress.movie_library))
                or bool(_labels(after) & _RELEASES - before)
                or "genres" in _labels(after)
            ),
            controls,
        )
        if change.status != "verified":
            raise execution.blocked(f"I could not verify that '{navigation}' opened in Netflix.")
        progress.visited.add(navigation)
        controls = change.controls
        choices = _movies(controls, requested_title, progress.movie_library)

    if not choices:
        raise execution.blocked("I could not identify an available movie from Netflix's visible controls.")
    label = _choose_title(choices, request)
    title = choices[label]
    progress.title = title
    if not label.casefold().startswith("play "):
        change = execution.choose(
            label, lambda after: title.casefold() in _labels(after) and find_control(after, "Play"),
            controls,
        )
        if change.status != "verified":
            raise execution.blocked(f"I could not verify that the details for '{title}' opened.")
        controls = change.controls
        label = "Play"
    return _start_feature(execution, controls, label, title)


def _start_feature(execution, controls, label, title):
    if _feature_is_playing(controls, title):
        return title
    change = execution.choose(label, lambda after: _feature_is_playing(after, title), controls)
    if change.status != "verified":
        raise execution.blocked(f"I could not verify that Netflix started '{title}'.")
    return title
