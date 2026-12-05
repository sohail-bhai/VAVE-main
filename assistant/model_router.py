"""Which brain should handle this request.

One 3B model is fast at clicking and bad at reasoning; a 14B model is the
reverse. Guessing the model from a single keyword over-promotes ("rotate the
volume" is not research) and under-promotes ("work out why the build fails"
is). This module scores the request on evidence instead:

- mechanical desktop steps, which the small model does well;
- reasoning hints, which need the standard model;
- project-scale hints (code, schema, architecture, test suites), which need
  the strongest model the machine can actually load.

It is pure: no settings, no model lookup, no network. `ai_brain` decides which
real model each level maps to and what is installed, so this can be tested on
its own and cannot raise during routing.
"""

from __future__ import annotations

import re

LEVELS = ("simple", "standard", "complex")

RANK = {name: index for index, name in enumerate(LEVELS)}

# Work a person would call a job, not a keystroke: several parts, a judgement,
# prose to produce, or something to work out.
_REASONING_HINTS = (
    "research", "compare", "summarise", "summarize", "summary", "explain",
    "analyse", "analyze", "review", "plan", "draft", "write", "rewrite",
    "essay", "report", "article", "email", "reply", "presentation", "slides",
    "spreadsheet", "code", "debug", "refactor", "fix the", "why does",
    "why is", "how should", "figure out", "work out", "decide", "recommend",
    "suggest", "translate", "rename", "organize", "organise", "convert",
)

# Work where a small model does not merely stumble: it cannot hold the shape of
# the task. Project-scale, multi-file or schema-level requests.
_COMPLEX_HINTS = (
    "implement", "build a", "build the", "create a project", "scaffold",
    "full stack", "fullstack", "backend", "frontend", "database", "schema",
    "api design", "architecture", "algorithm", "data structure", "optimize",
    "performance", "profiling", "refactor the", "rewrite the", "migration",
    "test suite", "unit test", "integration test", "deploy", "ci/cd",
    "docker", "kubernetes", "machine learning", "neural network", "dataset",
    "pipeline", "design pattern", "code review", "pull request",
    "merge request", "repository", "comprehensive", "in-depth", "thorough",
    "exhaustive", "compare and contrast", "pros and cons", "trade-off",
    "tradeoff", "literature review", "technical specification", "multi-step",
)

# A keystroke-level verb. A request made only of these is a desktop task.
_MECHANICAL_WORDS = (
    "open", "close", "click", "press", "type", "scroll", "play", "pause",
    "launch", "switch", "focus", "minimize", "maximize", "mute", "unmute",
    "volume", "screenshot", "lock", "shutdown", "restart", "take", "start",
    "stop", "select", "choose", "pick", "save", "copy", "paste", "find",
    "search", "go to", "turn",
)

# "and then"/"after that" is a chain, and chains are where a small model drops
# the second half. One point, not a promotion on its own.
_CHAIN_WORDS = ("and then", "after that", "step by step", "then ", " and ")

# Words people say around a request rather than in it. "hey, wait, what time
# is it?" is one action; splitting it on commas must not read "hey" and
# "wait" as steps of their own and promote a question to the big model. The
# commands router imports the same list to hear the request under the
# conversation around it, so both halves of the voice path agree on what is
# conversation and what is work.
FILLER_WORDS = ("hey", "hi", "hello", "yo", "um", "uh", "ah", "oh", "okay",
                "ok", "wait", "well", "so", "just", "now", "again", "sorry",
                "thanks", "thank", "you", "please", "there", "look", "vave",
                "jarvis", "dear", "friend", "buddy", "mate", "man", "dude")


def _is_filler_part(part):
    """True for a clause made only of words said around a request."""
    words = re.findall(r"[a-z']+", str(part or "").lower())
    return bool(words) and all(word in FILLER_WORDS for word in words)

_MAX_REASONS = 4

# File names and URLs are not evidence of complexity: "pipeline.xlsx" contains
# the word "pipeline", and scoring that as project work sent a one-tool
# spreadsheet request to the strongest model. Targets are masked before any
# hint is matched.
_FILE_OR_URL = re.compile(
    r"https?://\S+"
    r"|[\w./\\-]+\.(?:xlsx|csv|tsv|json|md|txt|py|js|ts|pdf|docx|pptx|log)\b",
    re.IGNORECASE,
)


def _hits(text, hints):
    """The hints present in `text`, in hint order, without duplicates."""
    found = []
    for hint in hints:
        if hint in text and hint not in found:
            found.append(hint)
    return found


def _has_action_word(text):
    return any(word in text for word in _MECHANICAL_WORDS)


def _step_estimate(text):
    """How many actions the request asks for, without importing the agent.

    Mirrors `ai_brain._STEP_SPLIT`: commas, \"and\", \"then\" and semicolons all
    separate an action. Counting only \"and\" under-counted \"open notepad, type
    the list and save it\" as two steps when it is three. What separates is
    not always work though: "hey, wait, what time is it?" split into three
    and promoted a question to the big model, so a part made only of the
    words said around a request is dropped before counting - the same rule
    `split_steps` applies to clauses that carry no action.
    """
    parts = re.split(r"\s*(?:,|;|\band\b|\bthen\b)\s*", text)
    counted = [part for part in parts
               if part.strip() and not _is_filler_part(part)]
    return max(1, len(counted))


def classify(instruction, steps=None):
    """The complexity level for one request, with the evidence behind it.

    ``steps`` is the number of actions the request asks for, when the caller
    already split it (``ai_brain.split_steps``). Counting them here as well
    keeps the function usable on its own.
    """
    raw = str(instruction or "").strip()
    if not raw:
        return {"level": "simple", "score": 0, "reasons": ["empty request"]}

    # Hint matching happens on the request with its targets masked, so a path
    # or URL cannot promote the request by accident.
    text = _FILE_OR_URL.sub("file", raw).lower()
    words = text.split()
    reasoning = _hits(text, _REASONING_HINTS)
    complex_hits = _hits(text, _COMPLEX_HINTS)
    chained = _hits(text, _CHAIN_WORDS)

    if steps is None:
        steps = _step_estimate(text)

    score = 0
    reasons = []

    if complex_hits:
        score += 3 * min(2, len(complex_hits))
        reasons.append("project-scale: " + ", ".join(complex_hits[:_MAX_REASONS]))
    if reasoning:
        score += 2 * min(2, len(reasoning))
        reasons.append("reasoning: " + ", ".join(reasoning[:_MAX_REASONS]))
    if steps >= 3:
        score += 2
        reasons.append(f"{steps} steps")
    elif steps == 2:
        score += 1
        reasons.append("2 steps")
    if chained:
        score += 1
        reasons.append("chained")
    if len(words) >= 45:
        score += 2
        reasons.append(f"long request ({len(words)} words)")

    level = "simple"
    if complex_hits and score >= 5:
        level = "complex"
    elif score >= 2:
        level = "standard"

    # A desktop chain is several actions but still mechanical. The small model
    # handles one or two of them well; from three on it starts dropping the
    # later ones, so that is standard, never complex. Without this cap
    # "open notepad, type the list and save it" scored as project work.
    mechanical_only = (not reasoning and not complex_hits
                       and _has_action_word(text))
    if mechanical_only:
        level = "standard" if steps >= 3 else "simple"
        if level != "simple":
            reasons = [f"{steps} mechanical steps"]

    return {"level": level, "score": score, "reasons": reasons}


def level_for(instruction, steps=None):
    """The bare level name, for callers that do not need the evidence."""
    return classify(instruction, steps)["level"]
