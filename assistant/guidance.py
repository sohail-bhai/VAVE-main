"""Guided walkthroughs: step-by-step help that does not need a model.

The user asks "walk me through saving a file", and VAVE reads a curated
walkthrough from ``data/walkthroughs.json`` one step at a time. Each step is
spoken and written to the system log, and a step that names a control can also
highlight it on screen.

Steps may carry an optional ``action`` (a tool name plus its arguments) so a
deterministic part of the procedure - opening Notepad, pressing a shortcut -
is replayed through the same tools and the same safety gate the agent uses.
Nothing here invents a step at run time: a walkthrough is a fixed list, which
is why it stays correct with no local model running.
"""
from __future__ import annotations

import json
import logging
import re
import threading
from pathlib import Path

from assistant.config import get_setting
from assistant.events import (
    EVENT_GUIDANCE_END,
    EVENT_GUIDANCE_STEP,
    emit_global,
)

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
WALKTHROUGHS_PATH = PROJECT_ROOT / "data" / "walkthroughs.json"

MIN_SCORE = 1.0

_STOP_WORDS = frozenset({
    "a", "an", "the", "to", "of", "in", "on", "for", "my", "me", "i", "how",
    "do", "does", "can", "you", "please", "and", "with", "from", "is", "it",
    "that", "this", "guide", "walk", "through", "show", "teach", "step",
    "steps", "want", "need", "help",
})

# "walk me through ..." starts a walkthrough. "how do i ..." only starts one
# when a walkthrough actually matches, so ordinary questions still reach the
# brain instead of being answered with "I have no walkthrough for that".
_START_PATTERN = re.compile(
    r"^(?:please\s+)?(?:walk\s+me\s+through|guide\s+me\s+through|"
    r"guide\s+me|start\s+(?:the\s+)?walkthrough(?:\s+(?:for|on))?|"
    r"walkthrough(?:\s+(?:for|on))?|teach\s+me)\s+(.+)$")
_HOW_PATTERN = re.compile(
    r"^(?:please\s+)?how\s+(?:do|can|could)\s+i\s+(.+)$")

_NEXT_WORDS = frozenset({
    "next", "next step", "continue", "go on", "what now", "done",
    "ok next", "okay next", "yes next",
})
_BACK_WORDS = frozenset({"back", "previous", "go back", "last step"})
_REPEAT_WORDS = frozenset({"repeat", "again", "say that again", "repeat step"})
_STOP_WORDS_REQUEST = frozenset({
    "stop", "stop guidance", "stop walkthrough", "cancel", "cancel walkthrough",
    "cancel guidance", "end walkthrough", "end guidance", "quit walkthrough",
    "close walkthrough", "never mind",
})
_LIST_HINTS = (
    "what walkthroughs", "list walkthroughs", "which walkthroughs",
    "what can you teach", "walkthrough list", "what guides",
)

_active = None
_lock = threading.RLock()


# -- library ---------------------------------------------------------------

def _tokens(text: str) -> set:
    words = re.findall(r"[a-z0-9]+", str(text or "").lower())
    return {word for word in words
            if len(word) > 1 and word not in _STOP_WORDS}


def _clean_walkthrough(raw) -> dict | None:
    """One validated walkthrough, or None when it cannot be used."""
    if not isinstance(raw, dict):
        return None
    title = str(raw.get("title") or "").strip()
    if not title:
        return None

    steps = []
    for raw_step in raw.get("steps") or []:
        if not isinstance(raw_step, dict):
            continue
        say = str(raw_step.get("say") or "").strip()
        target = str(raw_step.get("target") or "").strip()
        action = raw_step.get("action")
        if isinstance(action, dict):
            tool = str(action.get("tool") or "").strip()
            args = action.get("args")
            action = {"tool": tool, "args": args if isinstance(args, dict) else {}}
            if not tool:
                action = None
        else:
            action = None
        if not (say or target or action):
            continue
        steps.append({"say": say, "target": target, "action": action})

    if not steps:
        return None

    aliases = [str(alias).strip() for alias in raw.get("aliases") or []
               if str(alias).strip()]
    tags = [str(tag).strip() for tag in raw.get("tags") or []
            if str(tag).strip()]
    return {
        "id": str(raw.get("id") or title).strip().lower().replace(" ", "-"),
        "title": title,
        "intro": str(raw.get("intro") or "").strip(),
        "aliases": aliases,
        "tags": tags,
        "steps": steps,
    }


def load_walkthroughs(path: Path | str | None = None) -> list:
    """Every usable walkthrough. A missing or broken file means none."""
    path = Path(path) if path else WALKTHROUGHS_PATH
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        logger.info("[Guidance] No walkthrough library at %s", path)
        return []
    except Exception as error:
        logger.info("[Guidance] Walkthrough library could not be read: %s", error)
        return []

    raw_items = data.get("walkthroughs") if isinstance(data, dict) else data
    if not isinstance(raw_items, list):
        return []

    walkthroughs = []
    for raw in raw_items:
        cleaned = _clean_walkthrough(raw)
        if cleaned:
            walkthroughs.append(cleaned)
        elif raw:
            logger.info("[Guidance] Skipped an unusable walkthrough entry")
    return walkthroughs


def _score(walkthrough: dict, goal_text: str, goal_tokens: set) -> float:
    phrases = [walkthrough.get("title", "")] + list(walkthrough.get("aliases") or [])
    best = 0.0
    for phrase in phrases:
        phrase = str(phrase).lower().strip()
        phrase_tokens = _tokens(phrase)
        if not phrase_tokens:
            continue
        overlap = len(phrase_tokens & goal_tokens) / len(phrase_tokens)
        score = overlap * 2.0
        if phrase and phrase in goal_text:
            score += 1.5
        best = max(best, score)
    tags = {str(tag).lower() for tag in walkthrough.get("tags") or []}
    best += 0.5 * len(tags & goal_tokens)
    return best


def find_walkthrough(goal: str, walkthroughs: list | None = None):
    """The best walkthrough for this request, or None."""
    goal_text = " ".join(str(goal or "").lower().split()).strip(" ?.!")
    goal_tokens = _tokens(goal_text)
    if not goal_tokens:
        return None
    best = None
    best_score = 0.0
    for walkthrough in (walkthroughs if walkthroughs is not None
                        else load_walkthroughs()):
        score = _score(walkthrough, goal_text, goal_tokens)
        if score > best_score:
            best, best_score = walkthrough, score
    return best if best_score >= MIN_SCORE else None


def list_titles(walkthroughs: list | None = None) -> list:
    return [item["title"] for item in
            (walkthroughs if walkthroughs is not None else load_walkthroughs())]


# -- replay ----------------------------------------------------------------

def _speak(text: str) -> None:
    try:
        from assistant.speech import speak
        speak(text)
    except Exception:
        logger.debug("[Guidance] Could not speak the step", exc_info=True)


def _teach_procedure(goal: str):
    """A spoken walkthrough for something the library does not cover.

    Nothing here touches the machine: the model is asked to explain, not to
    act, so an unknown request is still taught instead of dead-ending at
    "I do not have a walkthrough for that". Returns None when the local model
    is unavailable, and the caller falls back to the honest message.
    """
    try:
        from assistant.ai_brain import query_local_llm_chat
        from assistant.config import get_setting

        reply = query_local_llm_chat(
            [
                {"role": "system", "content": (
                    "You are a patient tutor sitting next to the user. Explain "
                    "how to do the task in 3 to 6 numbered steps. Name the "
                    "buttons and menus as they appear in the app. Do not use "
                    "tools, do not claim you did anything, and do not offer to "
                    "do it for them. Plain sentences, no markdown headings."
                )},
                {"role": "user", "content": f"How do I {goal}?"},
            ],
            model=get_setting("llm_model", "qwen2.5:3b"),
            tools=False,
        )
        from assistant.agent_tools import reply_text
        text = reply_text(str((reply or {}).get("content") or "")).strip()
        return text or None
    except Exception:
        logger.debug("[Guidance] Could not teach %r", goal, exc_info=True)
        return None


def _default_call_tool(tool: str, args: dict):
    """Run one curated step through the normal tools and safety gate."""
    from assistant import guard
    from assistant.ai_brain import AVAILABLE_FUNCTIONS

    func = AVAILABLE_FUNCTIONS.get(str(tool))
    if func is None:
        return f"I do not know how to run '{tool}' yet."
    try:
        return guard.call(func, _tool_name=str(tool), **dict(args or {}))
    except guard.ToolDenied:
        return "That step needs your approval, so I left it for you to do."
    except Exception as error:
        logger.info("[Guidance] Step action '%s' failed: %s", tool, error)
        return "That step did not work, so please do it yourself."


def _emit(event_type: str, message: str = "", **payload) -> None:
    try:
        emit_global(event_type, message, **payload)
    except Exception:
        logger.debug("[Guidance] Could not emit %s", event_type, exc_info=True)


class GuidanceSession:
    """One walkthrough in progress. ``next`` is the only thing that acts."""

    def __init__(self, walkthrough: dict, speak=None, call_tool=None,
                 on_step=None, on_finish=None):
        self.walkthrough = walkthrough
        self.steps = list(walkthrough.get("steps") or [])
        self._speak = speak or _speak
        self._call_tool = call_tool or _default_call_tool
        self._on_step = on_step or self._default_on_step
        self._on_finish = on_finish or self._default_on_finish
        self._index = -1
        self._finished = False
        self._lock = threading.RLock()

    # -- state ---------------------------------------------------------

    @property
    def finished(self) -> bool:
        return self._finished

    @property
    def index(self) -> int:
        return self._index

    def status(self) -> dict:
        with self._lock:
            step = (self.steps[self._index]
                    if 0 <= self._index < len(self.steps) else None)
            return {
                "title": self.walkthrough.get("title", ""),
                "index": self._index,
                "number": self._index + 1,
                "total": len(self.steps),
                "finished": self._finished,
                "step": dict(step) if step else None,
            }

    # -- controls ------------------------------------------------------

    def start(self) -> dict | None:
        with self._lock:
            if self._index >= 0 or self._finished:
                return self.status()
            intro = (self.walkthrough.get("intro")
                     or f"Walkthrough: {self.walkthrough.get('title', '')}.")
            self._speak(intro)
            return self._advance()

    def next(self) -> dict | None:
        with self._lock:
            if self._finished:
                return None
            return self._advance()

    def back(self) -> dict | None:
        with self._lock:
            if self._finished or self._index < 0:
                return self.status()
            self._index = max(0, self._index - 1)
            return self._deliver(run_action=False)

    def repeat(self) -> dict | None:
        with self._lock:
            if self._finished or self._index < 0:
                return self.status()
            return self._deliver(run_action=False)

    def stop(self, reason="Walkthrough stopped.") -> None:
        with self._lock:
            if self._finished:
                return
            self._finished = True
            self._on_finish(reason)
        # A session stopped through the object must not stay reachable as the
        # active one, or the next "next" would advance a finished walkthrough.
        _clear_active(self)

    # -- internals -----------------------------------------------------

    def _advance(self) -> dict | None:
        if self._index + 1 >= len(self.steps):
            return self._finish()
        self._index += 1
        return self._deliver()

    def _deliver(self, run_action: bool = True) -> dict:
        step = self.steps[self._index]
        line = step.get("say") or step.get("target") or ""
        result = None
        if run_action and step.get("action"):
            action = step["action"]
            try:
                result = self._call_tool(action["tool"], action.get("args") or {})
            except Exception:
                logger.exception("[Guidance] Step action raised")
                result = "That step did not work."
            result = str(result).strip() if result is not None else ""
            if result:
                line = f"{line} {result}".strip() if line else result

        info = {
            "title": self.walkthrough.get("title", ""),
            "index": self._index,
            "number": self._index + 1,
            "total": len(self.steps),
            "say": line,
            "target": step.get("target", ""),
            "finished": False,
        }
        if line:
            self._speak(line)
        try:
            self._on_step(info)
        except Exception:
            logger.exception("[Guidance] Step callback failed")
        return info

    def _finish(self) -> dict:
        self._finished = True
        # The session is cleared right after this, so do not tell the user to
        # say "stop guidance" - there would be nothing left to stop.
        message = (f"That is the whole walkthrough: "
                   f"{self.walkthrough.get('title', '')}.")
        self._speak(message)
        try:
            self._on_finish(message)
        except Exception:
            logger.exception("[Guidance] Finish callback failed")
        _clear_active(self)
        return {
            "title": self.walkthrough.get("title", ""),
            "index": len(self.steps) - 1,
            "number": len(self.steps),
            "total": len(self.steps),
            "say": message,
            "target": "",
            "finished": True,
        }

    def _default_on_step(self, info: dict) -> None:
        _emit(EVENT_GUIDANCE_STEP, info.get("say", ""), **info)

    def _default_on_finish(self, message: str) -> None:
        _emit(EVENT_GUIDANCE_END, message,
              title=self.walkthrough.get("title", ""))


# -- module-level session --------------------------------------------------

def active_session():
    with _lock:
        return _active


def _set_active(session) -> None:
    global _active
    with _lock:
        _active = session


def _clear_active(session) -> None:
    global _active
    with _lock:
        if _active is session:
            _active = None


def stop_active() -> bool:
    session = active_session()
    if session is None:
        return False
    session.stop()
    _clear_active(session)
    return True


def advance_active() -> bool:
    """``Ctrl+Shift+G``: the next step of a running walkthrough."""
    session = active_session()
    if session is None:
        _speak("No walkthrough is running. Say 'walk me through' and what "
               "you want to do.")
        return False
    session.next()
    return True


def start_walkthrough(goal: str, walkthroughs: list | None = None,
                      speak=None, call_tool=None):
    """Match and start. Returns the session, or None when nothing matches."""
    match = find_walkthrough(goal, walkthroughs)
    if match is None:
        return None
    # A new request replaces whatever was running; leaving the old session
    # reachable would mean two walkthroughs answering the same "next".
    stop_active()
    session = GuidanceSession(match, speak=speak, call_tool=call_tool)
    _set_active(session)
    session.start()
    return session


# -- command routing -------------------------------------------------------

def _clean_request(text: str) -> str:
    return " ".join(str(text or "").lower().split()).strip(" ?.!")


def handle_guide_request(command: str, walkthroughs: list | None = None) -> bool:
    """Voice/text route. True when the command was a guidance request."""
    if not get_setting("guidance_enabled", True):
        return False

    text = _clean_request(command)
    if not text:
        return False

    session = active_session()
    if session is not None and not session.finished:
        if text in _STOP_WORDS_REQUEST:
            stop_active()
            _speak("Walkthrough stopped.")
            return True
        if text in _NEXT_WORDS:
            session.next()
            return True
        if text in _BACK_WORDS:
            session.back()
            return True
        if text in _REPEAT_WORDS:
            session.repeat()
            return True

    if any(hint in text for hint in _LIST_HINTS):
        titles = list_titles(walkthroughs)
        if not titles:
            _speak("I do not have any walkthroughs yet.")
        else:
            _speak("I can walk you through: " + "; ".join(titles) + ".")
        return True

    match = _START_PATTERN.match(text)
    optional = False
    if not match:
        match = _HOW_PATTERN.match(text)
        optional = True
    if not match:
        return False

    goal = match.group(1).strip()
    found = find_walkthrough(goal, walkthroughs)
    if found is None:
        if optional:
            # "how do I write a for loop" is a question for the brain, not a
            # missing walkthrough.
            return False
        # No curated walkthrough, but the user asked to be guided, not to be
        # told we have nothing. Teach it, and never touch the machine.
        taught = _teach_procedure(goal)
        if taught:
            _speak(taught)
            return True
        titles = list_titles(walkthroughs)
        known = (" I know: " + "; ".join(titles) + ".") if titles else ""
        _speak(f"I do not have a walkthrough for that yet.{known}")
        return True

    stop_active()
    session = GuidanceSession(found)
    _set_active(session)
    session.start()
    return True


def _reset_for_tests() -> None:
    """Drop any running session. Used by the test suite between cases."""
    global _active
    with _lock:
        _active = None
