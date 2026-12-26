"""Split "do X then Y" requests into separate commands.

The model misses chains that name two clear actions. The parser is small on
purpose: it only splits on unquoted "then", "and then" and semicolons, and
leaves a sentence whole when a piece looks like ordinary prose ("then and now"),
a conditional, a correction, or quoted literal content.
"""

from __future__ import annotations

import re

_SPLIT_AT = re.compile(r"(?:;|,?\s*\band\s+then\b|\bthen\b)", re.IGNORECASE)

# A piece that starts with "and" is usually the second half of a phrase, not
# a command ("search for then and now").
_NOT_A_STEP = re.compile(r"^(?:and|but|or)\b", re.IGNORECASE)

# "If it rains then close the window" and hypotheticals ("Imagine deleting a
# file then mute microphone") are single non-executable requests, not chains.
_CONDITIONAL = re.compile(
    r"^(?:if|when|whenever|unless|while|after|before|as\s+soon\s+as|imagine|suppose)\b",
    re.IGNORECASE,
)

# Self-corrections supersede the previous clause ("open Chrome then actually use
# Brave instead", "open Chrome then no, open Brave", "open Notepad then stop"):
# splitting them would execute the discarded step first. Bare "stop"/"cancel"
# are matched without blocking legitimate steps like "stop overwatch".
_CORRECTION = re.compile(
    r"^(?:(?:actually(?:\s+use)?|instead|wait\s+no|no\s+wait|never\s*mind|i\s+meant|sorry\s+i\s+meant|"
    r"scratch\s+that|forget\s+that|ignore\s+that|drop\s+that|leave\s+it)\b|"
    r"(?:no|nope|nah|wait)\s*,|"
    r"(?:cancel|stop)(?:\s*(?:,|$|\b(?:that|it)\b)))",
    re.IGNORECASE,
)
_INLINE_CORRECTION_COMMA = re.compile(
    r",\s*(?=(?:actually(?:\s+use)?|instead|"
    r"wait\s+no|no\s+wait|scratch\s+that|forget\s+that|ignore\s+that|"
    r"never\s*mind|i\s+meant|sorry\s+i\s+meant)\b|"
    r"(?:no|nope|nah|wait)\s*,)",
    re.IGNORECASE,
)
_QUOTE_MAP = {'"': '"', "'": "'", "\u201c": "\u201d", "\u2018": "\u2019"}
_NEGATED_LEAD = re.compile(r"^(?:don['’]?t|do\s+not|never)\b", re.IGNORECASE)
_PRONOUN_REF = re.compile(r"\b(?:it|that|them|those|this)\b", re.IGNORECASE)


def _split_unquoted(text: str, delim_re: re.Pattern = _SPLIT_AT) -> list[str]:
    """Split on `delim_re` only outside ASCII/Unicode quotes, escapes, and paths."""
    close_quote = None
    escaped = False
    parts: list[str] = []
    start = 0
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if escaped:
            escaped = False
            i += 1
            continue
        if close_quote is not None:
            if ch == "\\" and close_quote in ('"', "\u201d"):
                escaped = True
            elif ch == close_quote:
                close_quote = None
            i += 1
            continue
        if ch in _QUOTE_MAP:
            close_quote = _QUOTE_MAP[ch]
            i += 1
            continue
        # Do not split a Windows/file path containing ';' when surrounded by non-space chars.
        if ch == ";" and i > 0 and i + 1 < n and not text[i - 1].isspace() and not text[i + 1].isspace():
            i += 1
            continue
        match = delim_re.match(text, i)
        if match:
            delim = match.group(0)
            end = match.end()
            # Word delimiters must have whitespace/boundary on both sides.
            if delim.strip(" ,;") and delim != ";":
                left_ok = i == 0 or text[i - 1].isspace() or text[i - 1] in ",;:"
                right_ok = end == n or text[end].isspace() or text[end] in ",;:"
                if not (left_ok and right_ok):
                    i += 1
                    continue
            parts.append(text[start:i])
            start = end
            i = end
            continue
        i += 1
    parts.append(text[start:])
    return parts


def _normalize_unquoted(text: str) -> str:
    """Collapse whitespace only outside quotes; preserve literal payloads verbatim."""
    raw = str(text or "")
    out: list[str] = []
    close_quote = None
    escaped = False
    pending_space = False
    for ch in raw:
        if escaped:
            out.append(ch)
            escaped = False
            continue
        if close_quote is not None:
            out.append(ch)
            if ch == "\\" and close_quote in ('"', "\u201d"):
                escaped = True
            elif ch == close_quote:
                close_quote = None
            continue
        if ch in _QUOTE_MAP:
            if pending_space and out:
                out.append(" ")
            pending_space = False
            close_quote = _QUOTE_MAP[ch]
            out.append(ch)
            continue
        if ch.isspace():
            pending_space = bool(out)
            continue
        if pending_space:
            out.append(" ")
            pending_space = False
        out.append(ch)
    result = "".join(out).strip()
    # Strip trailing sentence punctuation only when it is outside any quote.
    if result and result[-1] in ".!?":
        end = len(result)
        while end > 0 and result[end - 1] in ".!?":
            end -= 1
        result = result[:end].rstrip()
    return result


def split_unquoted_clauses(text: str, delim_re: re.Pattern) -> list[str]:
    """Shared quote-aware splitter for command routing and agent step planning."""
    raw = _normalize_unquoted(text)
    if not raw:
        return []
    return [part.strip(" ,;:") for part in _split_unquoted(raw, delim_re) if part.strip(" ,;:")]


def resolve_correction(text: str, delim_re: re.Pattern | None = None) -> tuple[str, list[str]]:
    """Resolve unambiguous self-corrections into ``(active_text, discarded_clauses)``.

    Handles chain delimiters (``then``, ``;``) and inline correction commas
    (``"Search for cats, no, search for dogs."``, ``"Open Chrome, actually Brave."``)
    strictly outside quoted literals.
    """
    raw = _normalize_unquoted(text)
    if not raw:
        return "", []
    combined_re = delim_re or _SPLIT_AT
    # First split on unquoted chain delimiters, then split each clause on
    # unquoted correction commas ("..., no, ...").
    clauses: list[str] = []
    for piece in _split_unquoted(raw, combined_re):
        for sub in _split_unquoted(piece, _INLINE_CORRECTION_COMMA):
            cleaned = sub.strip(" ,;:")
            if cleaned:
                clauses.append(cleaned)
    if len(clauses) < 2:
        return raw, []

    kept: list[str] = []
    discarded: list[str] = []
    saw_correction = False
    for part in clauses:
        is_corr = bool(_CORRECTION.match(part))
        ends_instead = bool(re.search(r"\binstead$", part, re.IGNORECASE)) and not is_corr
        if kept and (is_corr or ends_instead):
            saw_correction = True
            prev = kept.pop()
            discarded.append(prev)
            body = _CORRECTION.sub("", part, count=1).strip(" ,;:") if is_corr else part
            body = re.sub(r"\s+instead$", "", body, flags=re.IGNORECASE).strip(" ,;:")
            # Pure cancellation ("then never mind", "then wait, cancel") drops the
            # preceding step without keeping a bogus action.
            if body and not _CORRECTION.match(body) and body.casefold() not in (
                "cancel", "stop", "never mind", "nevermind", "leave it", "forget it",
                "skip it", "drop it", "scratch that", "ignore that",
            ):
                kept.append(body)
            continue
        kept.append(part)
    if not saw_correction:
        return raw, []
    return ", ".join(kept).strip(), discarded


def split_chain(text):
    """The steps in a spoken chain, or ``[text]`` when there is no chain."""
    raw = _normalize_unquoted(text)
    if not raw:
        return []
    parts = [part.strip(" ,;:") for part in _split_unquoted(raw)]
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
