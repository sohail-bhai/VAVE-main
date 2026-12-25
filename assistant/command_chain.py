"""Split "do X then Y" requests into separate commands.

The model misses chains that name two clear actions. The parser is small on
purpose: it only splits on "then", "and then" and semicolons, and leaves a
sentence whole when a piece looks like ordinary prose ("then and now").
"""

from __future__ import annotations

import re

_SPLIT = re.compile(r"\s*(?:;|,?\s*\band\s+then\b|\bthen\b)\s*", re.IGNORECASE)

# A piece that starts with "and" is usually the second half of a phrase, not
# a command ("search for then and now").
_NOT_A_STEP = re.compile(r"^(?:and|but|or)\b", re.IGNORECASE)

# "If it rains then close the window" is one conditional request, not two commands.
_CONDITIONAL = re.compile(
    r"^(?:if|when|whenever|unless|while|after|before|as\s+soon\s+as)\b",
    re.IGNORECASE,
)

# Self-corrections supersede the previous clause ("open Chrome then actually use
# Brave instead"): splitting them would execute the discarded step first.
_CORRECTION = re.compile(
    r"^(?:actually|instead|wait\s+no|no\s+wait|never\s*mind|i\s+meant|sorry\s+i\s+meant)\b",
    re.IGNORECASE,
)
_NEGATED_LEAD = re.compile(r"^(?:don['’]?t|do\s+not|never)\b", re.IGNORECASE)
_PRONOUN_REF = re.compile(r"\b(?:it|that|them|those|this)\b", re.IGNORECASE)


def split_chain(text):
    """The steps in a spoken chain, or ``[text]`` when there is no chain."""
    raw = " ".join(str(text or "").split()).strip().rstrip(".!?")
    if not raw:
        return []
    parts = [part.strip(" ,;:") for part in _SPLIT.split(raw)]
    parts = [part for part in parts if part]
    if len(parts) < 2 or _CONDITIONAL.match(raw):
        return [raw]
    if any(len(part) < 2 or _NOT_A_STEP.match(part) for part in parts):
        return [raw]
    if any(_CORRECTION.match(part) for part in parts[1:]):
        return [raw]
    if _NEGATED_LEAD.match(parts[0]) and any(_PRONOUN_REF.search(part) for part in parts[1:]):
        return [raw]
    return parts
