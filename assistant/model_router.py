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
                "alina", "jarvis", "dear", "friend", "buddy", "mate", "man", "dude")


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


# Privacy sensitivity markers: content matching these should never be routed
# automatically to free-trial tiers that may log prompts for model improvement.
_PRIVACY_HINTS = (
    "password", "passcode", "api key", "apikey", "access token", "secret",
    "credit card", "bank account", "aadhaar", "ssn", "social security",
    "tax return", "medical", "diagnosis", "prescription", "salary", "payroll",
    "private", "confidential", "diary", "journal", "personal note",
    "my email", "read my emails", "screenshot", "my screen",
)

_VISION_HINTS = (
    "screenshot", "on my screen", "on the screen", "look at this image",
    "describe this image", "describe the image", "read the screen",
    "ocr", "picture", "photo", "diagram",
)

_CODE_HINTS = (
    "code", "python", "javascript", "typescript", "debug", "refactor",
    "function", "class ", "script", "bug", "stack trace", "traceback",
    "sql", "regex", "unit test", "test suite", "api", "endpoint", "compile",
)

_JSON_HINTS = ("json", "structured output", "schema", "yaml")

_PLANNING_HINTS = ("plan", "roadmap", "architecture", "step by step", "multi-step", "strategy")

_SUMMARY_HINTS = ("summarise", "summarize", "summary", "rewrite", "rephrase", "tl;dr", "tldr", "translate")

_GREETING_RE = re.compile(
    r"^\s*(?:hello(?:\s+there)?|hi(?:\s+there)?|hey(?:\s+there)?"
    r"|how(?:'s|\s+is)\s+(?:it\s+going|you\s+doing|are\s+you)"
    r"|what(?:'s|\s+is)\s+up|goodbye|bye|see\s+ya|who\s+are\s+you"
    r"|thanks|thank\s+you|ok(?:ay)?"
    r"|what\s+is\s+\d+\s*(?:plus|minus|times|divided|\+|\-|\*|\/)\s*\d+"
    r")\s*[.!?]*\s*$",
    re.IGNORECASE,
)

# Structural conversational-mode patterns (no endless exact-phrase list).
_OPTIONAL_ADDRESS_PREFIX_RE = re.compile(
    r"^\s*(?:(?:hey+|hi+|hii+|hello+|helo+|yo|ok(?:ay)?|well|so|um+|uh+"
    r"|please|plz|pls|alina|vave|jarvis|buddy|mate|friend)[,\s]+)+",
    re.IGNORECASE,
)
_NEGATED_ACTION_RE = re.compile(
    r"^(?:(?:wait|no|nope|nah|actually|sorry|hold\s+on)[,\s]+)*"
    r"(?:don['\u2019]?t|do\s+not|dont|never|no\s+need\s+to)\s+"
    r"(?!let\s+me\s+forget\b|forget\b)",
    re.IGNORECASE,
)
_DISMISSAL_CLAUSE = (
    r"(?:never\s*mind|leave\s+it|forget\s+(?:it|that|about\s+it)|skip\s+(?:it|that)|"
    r"drop\s+it|ignore\s+that|scratch\s+that|rehne\s+do|chhod\s+do|"
    r"kuch\s+nahi|bas\s+karo|no\s+thanks?)"
)
_DISMISSAL_RE = re.compile(
    r"^(?:(?:actually|wait|no|nope|nah|ok(?:ay)?|thanks?|thx|acha|accha|nahi|bas|sorry|oh)[,\s]+)*"
    + _DISMISSAL_CLAUSE
    + r"(?:\s*(?:,|;|\band\b)\s*"
    + _DISMISSAL_CLAUSE
    + r")*$",
    re.IGNORECASE,
)
_POLITE_QUESTION_PREFIX_RE = re.compile(
    r"^(?:(?:wait|actually|hold\s+on|also|btw|by\s+the\s+way|hmm|oh)[,\s]+)*"
    r"(?:(?:can|could|would|will)\s+you\s+(?:please\s+)?|do\s+you\s+know\s+)?",
    re.IGNORECASE,
)
_UNCONDITIONAL_HYPOTHETICAL_RE = re.compile(
    r"^(?:imagine\b|suppose\b|how\s+(?:do|can|would)\s+i\s+delete\b|what\s+if\s+i\s+delete\b)",
    re.IGNORECASE,
)
_ADVISORY_OR_HYPOTHETICAL_RE = re.compile(
    r"^(?:should\s+i\b|"
    r"is\s+it\s+(?:safe|okay|ok|good|bad|wise|better)\s+to\b|"
    r"what\s+(?:would\s+happen|happens)\s+if\s+i\b|"
    r"what\s+if\s+i\b)",
    re.IGNORECASE,
)
_IMPERATIVE_FOLLOWUP_RE = re.compile(
    r"\b(?:and\s+then|then|and\s+(?:open|run|check|create|delete|save|send|close|restart|shutdown))\b",
    re.IGNORECASE,
)
_AFFIRMATIVE_PIVOT_RE = re.compile(
    r"(?:\b(?:instead|rather|but)\b|,\s*(?:open|launch|start|run|close|check|"
    r"search|find|read|write|create|delete|save|send|play|pause|mute|set|"
    r"turn|click|type|press|focus|restart|shutdown|lock|remember|note|add|"
    r"browse|show|list)\b)",
    re.IGNORECASE,
)
_SESSION_RECALL_RE = re.compile(
    r"^(?:what|which)\s+(?:did|have)\s+i\s+(?:just\s+|previously\s+|earlier\s+)?"
    r"(?:ask(?:ed)?|say|said|tell|told)\b"
    r"|^what\s+(?:were|are)\s+we\s+talking\s+about\b"
    r"|^repeat\s+(?:my\s+last|the\s+last)\s+(?:question|message)\b",
    re.IGNORECASE,
)
_META_EXPLANATION_RE = re.compile(
    r"^(?:explain(?:\s+to\s+me)?|define|teach\s+me|describe|"
    r"walk\s+me\s+through|give\s+me\s+an\s+example\s+of|"
    r"compare\b(?!\s+(?:my|the|these)\s+(?:files?|docs?|documents?|emails?|windows?))|"
    r"what\s+(?:is|are|was|were)\s+(?:a|an|the\s+difference\s+between|the\s+meaning\s+of|"
    r"the\s+purpose\s+of|the\s+concept\s+of)\b|"
    r"what['\u2019]?s\s+(?:a|an|the\s+difference\s+between|the\s+meaning\s+of)\b|"
    r"what\s+(?:does|do)\s+.+\s+mean\b|"
    r"what\s+(?:happens|would\s+happen)\s+if\b|"
    r"what\s+if\s+i\b|"
    r"how\s+(?:do\s+i|to|can\s+i|does\s+\w+(?:\s+\w+){0,5}\s+work|would\s+i)\b|"
    r"why\s+(?:does|do|is|are|would)\b|"
    r"difference\s+between\b|"
    r"tell\s+me\s+(?:about|how\s+to)\b)",
    re.IGNORECASE,
)
# Explicit live, local-machine, or personal-data targets that MUST keep tools.
_LIVE_OR_PERSONAL_TARGET_RE = re.compile(
    r"(?:\b(?:my|the)\s+(?:screen|battery|notes?|emails?|inbox|calendar|drive|"
    r"files?|folder|folders|downloads?|desktop|clipboard|memory|windows?|tabs?|"
    r"lights?|volume|brightness|wifi|bluetooth|cpu|ram|disk|system\s+status|"
    r"schedule|tasks?|reminders?|repos?|issues?|prs?)\b"
    r"|\b(?:weather|forecast|temperature|right\s+now|(?<!doing\s)(?<!going\s)(?<!are\syou\s)today|tonight|tomorrow|"
    r"this\s+week|current\s+time|time\s+is\s+it|date\s+is\s+it|remember\s+about|"
    r"in\s+your\s+memory|in\s+my\s+notes|on\s+screen|on\s+my\s+screen|screenshot|"
    r"gitlab|github|gmail|google\s+docs?|google\s+drive|calendar|home\s+assistant|"
    r"spotify|netflix|youtube|whatsapp|notepad|calculator)\b"
    r"|https?://|\b[\w./\\-]+\.(?:xlsx|csv|tsv|json|md|txt|py|js|ts|pdf|docx|pptx|log|zip)\b)",
    re.IGNORECASE,
)
_PURE_CHAT_TOKEN_RE = re.compile(
    r"^(?:hi+|hey+|hello+|helo+|hii+|yo|greetings?|good\s+(?:morning|afternoon|evening|night)|"
    r"bye+|goodbye|see\s+ya|farewell|thanks?|thank\s+you|thx|ty|tysm|np|ok(?:ay)?|cool|nice|"
    r"great|awesome|sorry|please|plz|pls|alina|vave|jarvis|buddy|mate|friend|there|"
    r"how|how'?s|are|is|you|doing|going|it|your|day|what'?s|up|who|can|do|tell|me|a|an|"
    r"joke|riddle|fun|fact|say|greet|back|briefly|quick|quickly|short|shortly|politely|"
    r"funny|clean|simple|another|new|little|"
    r"warmly|friendly|nicely|kindly|calmly|softly|cheerfully|simply|plainly|casually|"
    r"offline|locally|in|one|two|few|word|words|line|sentence|again|just|for|the|"
    r"help|helped|helpful|worked|works|appreciate|lovely|sweet|that|this|was|"
    r"so|much|lot|sm|very|talking|to|chatting|glad|good|gud|evening|morning|mrng|"
    r"afternoon|night|gm|gn|welcome|sup|well|umm*|uhh*|r|u|ur|hw|hru|wbu|yep|ya|nope|"
    r"yaar|bhai|dost|kya|haal|hai|kaise|ho|sab|theek|thik|accha|acha|haan|ji|"
    r"shukriya|dhanyavaad|dhanyavad|namaste|salam|salaam|bahut|badiya|badhiya|mast|nahi|"
    r"today|\d+|plus|minus|times|divided|by|"
    r"and|\+|\-|\*|\/|what|my|name|am|i|about|yourself)$",
    re.IGNORECASE,
)
_PURE_CHAT_ANCHOR_RE = re.compile(
    r"\b(?:hi+|hey+|hello+|helo+|hii+|yo|greetings?|good\s+(?:morning|afternoon|evening|night)|"
    r"gud\s+mrng|gm|gn|bye+|goodbye|see\s+ya|farewell|thanks?|thank\s+you|thx|ty|tysm|"
    r"ok(?:ay)?|cool|nice|great|awesome|sorry|alina|vave|jarvis|how(?:'s|\s+is|\s+are)|"
    r"(?:how|hw)\s+r\s+u|hru|sup|what'?s\s+up|who\s+are\s+you|"
    r"kya\s+haal|kaise\s+ho|sab\s+(?:theek|thik)|(?:theek|thik)\s+hai|"
    r"shukriya|dhanyavaad|dhanyavad|namaste|salaa?m|"
    r"what\s+can\s+you\s+do|tell\s+me\s+(?:a\s+|an\s+|another\s+)?(?:(?:short|quick|good|funny|clean|simple|new|little)\s+)*(?:joke|riddle|fun\s+fact)|"
    r"say\s+(?:hi+|hello+|hey+|welcome|good\s+(?:morning|evening|afternoon|night))|"
    r"greet\s+me|what\s+is\s+\d+\s*(?:plus|minus|times|divided|\+|\-|\*|\/)\s*\d+)\b",
    re.IGNORECASE,
)
_NON_CHAT_ACTION_RE = re.compile(
    r"\b(?:open|launch|start|close|kill|click|tap|press|type|write|scroll|"
    r"drag|move|focus|switch|minimize|minimise|maximize|maximise|mute|unmute|"
    r"volume|screenshot|lock|shutdown|restart|reboot|delete|remove|erase|"
    r"rename|zip|compress|copy|paste|save|create|upload|download|send|draft|"
    r"email|search|find|browse|play|pause|stop|note|jot|remember|recall|"
    r"read|list|check|run|execute|install|build|implement|refactor|fix|debug|"
    r"edit|update|commit|merge|deploy|turn|set|put|add|clear|sync|export|"
    r"kholo|khol|band|karo|kar|likho|likh|bhejo|bhej|chalao|chala|dhundho|dhundh|"
    r"batao|bata|lo|dekho|dekh|suno|sun|"
    r"notepad|chrome|brave|edge|firefox|explorer|vscode|terminal|powershell|cmd)\b",
    re.IGNORECASE,
)


def classify_conversation_mode(instruction: str) -> str:
    """Classify structural conversation mode without relying on exact phrases.

    Returns one of:
    - ``"negated_action"``: explicit prohibition without affirmative pivot
    - ``"session_recall"``: asks about earlier turns in the current chat
    - ``"meta_explanation"``: definitional/how-to/hypothetical question with no
      live/personal/file target or imperative follow-up
    - ``"pure_chat"``: greetings, small talk, thanks, self-questions, jokes,
      or simple arithmetic containing zero operational clauses
    - ``"operational"``: default (preserve full tool selection & safety gates)
    """
    raw = str(instruction or "").strip()
    if not raw:
        return "pure_chat"
    cleaned = re.sub(r"[.!?]+$", "", raw).strip()
    if not cleaned:
        return "pure_chat"

    # Strip optional conversational address prefix ("Hey VAVE, ...").
    body = _OPTIONAL_ADDRESS_PREFIX_RE.sub("", cleaned).strip() or cleaned

    if _UNCONDITIONAL_HYPOTHETICAL_RE.search(body):
        return "meta_explanation"

    if _ADVISORY_OR_HYPOTHETICAL_RE.search(body) and not _IMPERATIVE_FOLLOWUP_RE.search(body):
        return "meta_explanation"

    if _DISMISSAL_RE.match(body):
        return "negated_action"

    if _NEGATED_ACTION_RE.search(body) and not _AFFIRMATIVE_PIVOT_RE.search(body):
        return "negated_action"

    if _SESSION_RECALL_RE.search(body):
        return "session_recall"

    question_body = _POLITE_QUESTION_PREFIX_RE.sub("", body).strip() or body
    if (
        _META_EXPLANATION_RE.search(question_body)
        and not _LIVE_OR_PERSONAL_TARGET_RE.search(question_body)
        and not _IMPERATIVE_FOLLOWUP_RE.search(question_body)
    ):
        return "meta_explanation"

    # Pure chat only if there is an anchor AND zero action/tool/file words
    # AND every token belongs to the small conversational vocabulary.
    if _PURE_CHAT_ANCHOR_RE.search(cleaned):
        if _LIVE_OR_PERSONAL_TARGET_RE.search(cleaned):
            return "operational"
        tokens = re.findall(r"[A-Za-z0-9'+\-*/]+", cleaned)
        # Allow "say hi briefly" (uses "say"), while blocking operational verbs.
        if tokens and not _NON_CHAT_ACTION_RE.search(cleaned) and all(
            _PURE_CHAT_TOKEN_RE.match(tok) for tok in tokens
        ):
            return "pure_chat"

    if _GREETING_RE.search(raw):
        return "pure_chat"

    return "operational"


def classify(instruction, steps=None, context_chars=0):
    """The complexity level and Tier 0-4 metadata for one request.

    ``steps`` is the number of actions the request asks for, when the caller
    already split it (``ai_brain.split_steps``). ``context_chars`` lets callers
    promote very large contexts to Tier 4 (long-context models).
    """
    raw = str(instruction or "").strip()
    if not raw:
        return {
            "level": "simple", "score": 0, "reasons": ["empty request"],
            "tier": 0, "task_type": "chat", "requires_tools": False,
            "requires_vision": False, "privacy_sensitive": False,
            "expected_output_tokens": 256,
        }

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

    requires_vision = any(hint in text for hint in _VISION_HINTS)
    privacy_sensitive = requires_vision or any(hint in text for hint in _PRIVACY_HINTS)
    is_long_ctx = int(context_chars or 0) >= 60000
    conv_mode = classify_conversation_mode(raw)
    is_greeting = conv_mode == "pure_chat" or bool(_GREETING_RE.search(raw))

    if conv_mode in ("negated_action", "session_recall"):
        level = "simple"
        tier = 1
        task_type = "chat"
        requires_tools = False
        expected_out = 512
        reasons = [conv_mode.replace("_", " ")]
        return {
            "level": level,
            "score": 0,
            "reasons": reasons,
            "tier": tier,
            "task_type": task_type,
            "conversation_mode": conv_mode,
            "requires_tools": requires_tools,
            "requires_vision": False,
            "privacy_sensitive": privacy_sensitive,
            "expected_output_tokens": expected_out,
        }

    if requires_vision:
        task_type = "vision"
    elif is_long_ctx:
        task_type = "long_context"
    elif conv_mode == "meta_explanation":
        task_type = "reasoning"
    elif any(hint in text for hint in _CODE_HINTS):
        task_type = "code"
    elif any(hint in text for hint in _JSON_HINTS):
        task_type = "json"
    elif any(hint in text for hint in _PLANNING_HINTS):
        task_type = "planning"
    elif any(hint in text for hint in _SUMMARY_HINTS):
        task_type = "summary"
    elif mechanical_only:
        task_type = "desktop"
    elif reasoning or complex_hits:
        task_type = "reasoning"
    else:
        task_type = "chat"

    if requires_vision or is_long_ctx:
        tier = 4
    elif conv_mode == "meta_explanation":
        level = "standard" if level == "simple" else level
        tier = 3 if level == "complex" else 2
    elif level == "complex":
        tier = 3
    elif level == "standard":
        tier = 2
    elif mechanical_only and steps == 1 and not is_greeting:
        tier = 0
    else:
        tier = 1

    requires_tools = (
        conv_mode == "operational"
        and not is_greeting
        and (mechanical_only or task_type in ("desktop", "vision") or steps >= 2)
    )
    if tier <= 1:
        expected_out = 512 if task_type in ("summary", "chat") else 256
    elif tier == 2:
        expected_out = 1536 if task_type in ("code", "planning", "reasoning") else 1024
    elif tier == 3:
        expected_out = 3072
    else:
        expected_out = 1536

    return {
        "level": level,
        "score": score,
        "reasons": reasons,
        "tier": tier,
        "task_type": task_type,
        "conversation_mode": conv_mode,
        "requires_tools": requires_tools,
        "requires_vision": requires_vision,
        "privacy_sensitive": privacy_sensitive,
        "expected_output_tokens": expected_out,
    }


def level_for(instruction, steps=None):
    """The bare level name, for callers that do not need the evidence."""
    return classify(instruction, steps)["level"]
