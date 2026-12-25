"""Deterministic, audio-only delivery. Never rewrite the transcript."""
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Delivery:
    rate: float
    sentence: float
    clause: float


# Speed relative to the owner's rate. Pauses in seconds at model batch joins.
PROFILES = {
    "friendly": Delivery(.98, .24, .10),
    "casual": Delivery(1.02, .22, .09),
    "playful": Delivery(1.04, .26, .11),
    "excited": Delivery(1.07, .19, .08),
    "thoughtful": Delivery(.95, .31, .13),
    "explanatory": Delivery(.97, .27, .12),
    "reassuring": Delivery(.92, .32, .14),
    "serious": Delivery(.96, .28, .12),
    "quick": Delivery(1.06, .18, .08),
    "technical": Delivery(.94, .28, .13),
}

_PROTECTED = re.compile(
    r"\b(?:confirm\w*|approv\w*|deny|allow|proceed|are you sure|yes or no|"
    r"warning|danger|safety|unsafe|urgent|emergency|must|never|password|"
    r"token|secret|permission|security|payment|transfer|delete\w*|remove\w*|"
    r"failed|failure|error|success\w*|completed|done|sent|saved|cancel\w*|"
    r"executed|stop|keep|requires?|do not|exit code|result|status|blocked|denied|not|no)\b|n['’]t\b", re.I)


def profile(text):
    t = text.casefold().replace("’", "'")
    if _PROTECTED.search(t):
        return "serious"
    if re.search(r"\b(it's okay|take your time|still got time|one step at a time)\b", t):
        return "reassuring"
    if re.search(r"\b(api|a p i|cpu|gpu|sql|debug|code|calculating|function|algorithm|compiler|server)\b", t):
        return "technical"
    if re.fullmatch(r"(?:yep|okay|ok|sure|got it|on it|yep, on it)[.!]?", t):
        return "quick"
    if re.search(r"\b(nice one|amazing|awesome|it actually worked|congratulations)\b", t):
        return "excited"
    if re.search(r"\b(joking|obviously|another feature|kidding|plot twist)\b", t):
        return "playful"
    if re.search(r"\b(hmm|i think|i wonder|perhaps|let's consider)\b", t):
        return "thoughtful"
    if re.search(r"\b(because|for example|first|here's how|in other words)\b", t):
        return "explanatory"
    if re.search(r"\b(oh|yeah|honestly|anyway|really)\b", t):
        return "casual"
    return "friendly"


def conversational(text):
    """Allow only unambiguous leading phrases in informal prose."""
    if _PROTECTED.search(text) or re.search(r'["“”\x60=<>{}/\\]|^\s*[\x27‘]', text):
        return text
    for old, new in (
        ("I am happy to help", "I'm happy to help"),
        ("I am glad", "I'm glad"), ("I am here", "I'm here"),
        ("I will explain", "I'll explain"), ("You are right", "You're right"),
        ("You are welcome", "You're welcome"), ("Here is how", "Here's how"),
        ("Let us take a look", "Let's take a look"),
        ("In order to ", "To "), ("For your information, ", ""),
    ):
        if text.startswith(old) and (old.endswith(" ") or not text[len(old):len(old)+1].isalnum()):
            candidate = new + text[len(old):]
            return candidate or text
    return text
