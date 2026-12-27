"""Turns a goal in the user's words into steps a person can watch.

The user says "prepare my project for deployment". This is what decides that
means analysing the repository, running the tests, building, deploying and
checking health - and which of those can happen at the same time.

The model call is injectable, so planning is tested without a local model and
a different model can be used later without touching the orchestrator.
"""

import json
import logging
import re

logger = logging.getLogger(__name__)

# Enough steps to be useful, few enough to stay readable on a phone.
MAX_STEPS = 8

PLANNING_PROMPT = """Break this goal into at most {limit} steps.

Goal: {goal}

Rules:
- Each label is the action you will take, phrased for a person watching:
  "Analysing the repository", not "read_file()".
- If the goal is already a single simple action or read-only question, return a
  single 1-item array rather than inventing extra steps. Never invent generic
  filler steps like "Finding the relevant files" or "Closing the task".
- List `depends_on` as the indexes of steps that must finish first. Never run
  desktop UI, browser, file-to-browser, or sequential ("and then", "then",
  "after that") actions in parallel — chain them via `depends_on`. Only leave
  `depends_on` empty when tasks genuinely do not share computer UI focus or
  produce files needed by later steps.
- No step for asking the user, and no step for reporting back at the end.

Answer with JSON only, in this shape:
[{{"label": "Finding the relevant files", "depends_on": []}},
 {{"label": "Running the tests", "depends_on": [0]}}]
"""

_CHAIN_MARKER_RE = re.compile(
    r"\b(?:and\s+then|then|after\s+that|and\s+also)\b|;",
    re.IGNORECASE,
)
_EXPLICIT_PARALLEL_RE = re.compile(
    r"\b(?:in\s+parallel|parallelly|simultaneously|at\s+the\s+same\s+time)\b",
    re.IGNORECASE,
)
_SEQUENTIAL_GOAL_RE = re.compile(
    r"\b(?:and\s+then|then|after\s+that|before|paste|upload|compress|zip|"
    r"brave|chrome|edge|firefox|explorer|file\s+explorer|chatgpt|tab|window)\b|;",
    re.IGNORECASE,
)
_MULTI_ACTION_RE = re.compile(
    r"\b(?:open|launch|start|close|click|tap|press|type|write|save|send|"
    r"email|draft|create|build|prepare|deploy|implement|refactor|fix|"
    r"delete|remove|tidy|organi[sz]e|schedule|upload|run)\b",
    re.IGNORECASE,
)
_SINGLE_READ_QUERY_RE = re.compile(
    r"\b(?:"
    r"(?:what(?:'s|\s+is)|wht\s+is|whats)\s+(?:going\s+on\s+)?on\s+(?:my\s+|the\s+)?screen"
    r"|(?:analy[sz]e|describe|read|see|check|look\s+at)\s+(?:my\s+|the\s+)?screen"
    r"|(?:take\s+)?(?:a\s+)?screenshot"
    r"|(?:check|what(?:'s|\s+is)|wht\s+is|tell)\s+(?:my\s+|the\s+)?battery"
    r"|what\s+time\s+is\s+it|what(?:'s|\s+is)\s+today(?:'s)?\s+date"
    r"|(?:list|what)\s+(?:are\s+the\s+)?open\s+windows"
    r"|(?:read|check)\s+(?:my\s+)?(?:notes|clipboard|schedule|unread\s+emails?)"
    r"|(?:(?:notify|alert|ping|tell)\s+(?:me\s+)?when\b[^\n]{0,60}?\b(?:done|finish(?:es|ed)?|ready|complete(?:s|d)?))"
    r"|(?:watch\s+(?:the\s+|this\s+|my\s+)?(?:app|window|chatgpt|codex|claude|terminal|powershell|vscode|build))"
    r"|(?:wait(?:ing)?\s+(?:for|until)\b[^\n]{0,60}?\b(?:response|reply|answer|output|finish|done|ready|chatgpt|codex|claude|gemini|brave))"
    r")\b",
    re.IGNORECASE,
)


def _is_single_step_read_query(goal: str) -> bool:
    """True when a simple read-only query needs no LLM step breakdown."""
    text = " ".join(str(goal or "").split())
    if not text or len(text) > 160:
        return False
    if _CHAIN_MARKER_RE.search(text) or _MULTI_ACTION_RE.search(text):
        return False
    return bool(_SINGLE_READ_QUERY_RE.search(text))


class Planner:
    """Plans a goal into steps. Falls back to one step when planning fails."""

    def __init__(self, ask=None, max_steps=MAX_STEPS):
        self._ask = ask
        self.max_steps = max_steps

    def plan(self, goal):
        """Return a list of step dicts. Never raises, never returns nothing."""
        from assistant.file_summary import summary_source

        if summary_source(goal):
            return [{
                "label": goal,
                "depends_on": [],
                "preview": "Find the shared file, summarize it locally, and ask before saving a new summary beside it.",
            }]
        if _is_single_step_read_query(goal):
            return [{"label": goal, "depends_on": []}]
        try:
            reply = self._ask_model(
                PLANNING_PROMPT.format(goal=goal, limit=self.max_steps))
        except Exception:
            logger.exception("Planning failed for %r", goal)
            return [{"label": goal, "depends_on": []}]

        steps = self._parse(reply)
        if not steps:
            return [{"label": goal, "depends_on": []}]
        return _enforce_sequential_order(goal, steps)

    def _ask_model(self, prompt):
        if self._ask is not None:
            return self._ask(prompt)

        # Imported late so the control plane stays importable without the
        # assistant's heavier runtime dependencies.
        from assistant import cloud_brain
        from assistant.ai_brain import query_local_llm_chat
        from assistant.config import get_setting
        from assistant.model_selection import check_local_model_eligibility, select_model

        chosen = str(get_setting("llm_model", "") or "").strip() or select_model(prompt) or str(get_setting("llm_model_fast", "qwen2.5:3b") or "qwen2.5:3b")
        if not cloud_brain.is_cloud_model(chosen):
            verdict = check_local_model_eligibility(chosen, purpose="text")
            if not verdict["eligible"]:
                raise RuntimeError(f"Planner model '{chosen}' rejected by <=3B policy: {verdict['reason']}")
        message = query_local_llm_chat(
            [{"role": "user", "content": prompt}],
            model=chosen, tools=False)
        if not message:
            raise RuntimeError("Could not reach the local model.")
        return message.get("content", "")

    def _parse(self, reply):
        """Read the model's answer defensively. Anything unusable is dropped."""
        payload = _first_json_array(reply or "")
        if payload is None:
            return []

        steps = []
        orig_to_new = {}
        for orig_index, entry in enumerate(payload):
            if len(steps) >= self.max_steps:
                break

            label = (entry.get("label") if isinstance(entry, dict) else entry) or ""
            label = str(label).strip()
            if not label:
                continue

            new_index = len(steps)
            orig_to_new[orig_index] = new_index
            depends_on = entry.get("depends_on", []) if isinstance(entry, dict) else []
            mapped_deps = []
            for value in (depends_on or []):
                if isinstance(value, bool):
                    continue
                if isinstance(value, int) and value in orig_to_new and orig_to_new[value] < new_index:
                    mapped_deps.append(orig_to_new[value])
                elif isinstance(value, float) and value.is_integer():
                    iv = int(value)
                    if iv in orig_to_new and orig_to_new[iv] < new_index:
                        mapped_deps.append(orig_to_new[iv])
            steps.append({
                "label": label,
                # Only backwards references to kept steps survive, so cycles
                # and skipped-entry index drift are impossible.
                "depends_on": sorted(set(mapped_deps)),
            })

        return steps


def _enforce_sequential_order(goal, steps):
    """Ensure chained, file-handoff, or UI/browser plans never branch into parallel races."""
    if len(steps) <= 1 or _EXPLICIT_PARALLEL_RE.search(str(goal or "")):
        return steps
    if not _SEQUENTIAL_GOAL_RE.search(str(goal or "")):
        return steps
    for index, step in enumerate(steps):
        if index > 0 and not step.get("depends_on"):
            step["depends_on"] = [index - 1]
    return steps


def _first_json_array(text):
    """Models like to wrap JSON in prose or fences. Parse the first step array."""
    raw = str(text or "")
    decoder = json.JSONDecoder()
    pos = 0
    fallback = None
    while True:
        start = raw.find("[", pos)
        if start < 0:
            return fallback
        try:
            payload, _end = decoder.raw_decode(raw, start)
        except (ValueError, TypeError):
            pos = start + 1
            continue
        if isinstance(payload, list):
            if any(isinstance(item, dict) for item in payload):
                return payload
            if fallback is None and all(isinstance(item, str) for item in payload):
                fallback = payload
        pos = start + 1
