"""Central bounded credential redaction helper (RC6-05 / RC6-06 / DEF-46).

Reuses ``assistant.control.secrets.redact_if_initialized`` and covers:
- Multiline PEM private-key blocks (closed and unclosed header-to-EOF).
- JSON/YAML/quoted credential fields with spaces (``"password": "my secret"``).
- Quoted values with spaces (``api_key="tok with spaces"``).
- Unquoted ``key=value`` / ``key: value`` / ``key is value`` assignments.
- Well-known provider token prefixes, JWTs, bearer headers, credit cards, SSNs.
- Fails closed on unexpected redaction errors (never passes raw text through).
"""
from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)

_KEY_NAMES = (
    r"password|passwd|pwd|passcode|pin|api[_-]?key|apikey|access[_-]?token|"
    r"auth[_-]?token|refresh[_-]?token|session[_-]?(?:id|token)|client[_-]?secret|"
    r"private[_-]?key|app[_-]?password|secret|otp|verification\s+code|2fa\s+code|cvv|cvc"
)

# 1. Multiline PEM private key blocks (closed or unclosed to end-of-text).
_PEM_PRIVATE_KEY_RE = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----(?:.*?-----END [A-Z0-9 ]*PRIVATE KEY-----|.*)",
    re.DOTALL,
)

# 2. JSON / quoted key + quoted value (allows spaces and escaped quotes).
_QUOTED_KEY_QUOTED_VAL_RE = re.compile(
    rf'(?i)(?P<prefix>["\'](?:{_KEY_NAMES})["\']\s*[:=]\s*)(?P<val>"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\')'
)

# 2b. JSON / quoted credential key + unquoted numeric scalar (e.g. {"pin":1234}).
_QUOTED_KEY_NUMERIC_VAL_RE = re.compile(
    rf'(?i)(?P<prefix>["\'](?:{_KEY_NAMES})["\']\s*[:=]\s*)(?P<val>-?\d+(?:\.\d+)?)(?=\s*[,}}\]\r\n]|$)'
)

# 3. Unquoted key + quoted value (allows spaces and escaped quotes).
_KEY_QUOTED_VAL_RE = re.compile(
    rf'(?i)\b(?P<prefix>(?:{_KEY_NAMES})\s*(?:is|are|was|:|=)\s*)(?P<val>"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\')'
)

# 4. Unquoted key + non-whitespace value / known token shapes.
_UNQUOTED_SECRET_RE = re.compile(
    rf"(?i)(?:"
    rf"\b(?:{_KEY_NAMES})\b\s*(?:is|are|was|:|=)\s*\S+"
    rf"|\b(?:sk|nvapi|gsk|ghp|gho|ghs|glpat|cfut|cfat|xox[baprs])[-_][A-Za-z0-9._\-]{{12,}}\b"
    rf"|\bgithub_pat_[A-Za-z0-9_]{{20,}}\b"
    rf"|\bAIza[0-9A-Za-z\-_]{{20,}}\b"
    rf"|\bAKIA[0-9A-Z]{{16}}\b"
    rf"|\bya29\.[A-Za-z0-9._\-]{{16,}}\b"
    rf"|\bbearer\s+[A-Za-z0-9._\-+/=]{{12,}}\b"
    rf"|\bsecret://[^\s'\",;]+"
    rf"|\beyJ[A-Za-z0-9_\-]{{10,}}\.[A-Za-z0-9_\-]{{10,}}\.[A-Za-z0-9_\-]{{10,}}\b"
    rf"|\b(?:\d{{4}}[ -]){{3}}\d{{4}}\b"
    rf"|\b\d{{3}}-\d{{2}}-\d{{4}}\b"
    rf")"
)

_PATTERNS = (
    _PEM_PRIVATE_KEY_RE,
    _QUOTED_KEY_QUOTED_VAL_RE,
    _QUOTED_KEY_NUMERIC_VAL_RE,
    _KEY_QUOTED_VAL_RE,
    _UNQUOTED_SECRET_RE,
)


def sanitize_text(text: str, *, placeholder: str = "[REDACTED_SECRET]") -> tuple[str, bool]:
    """Redact credentials from ``text``. Returns ``(sanitized_text, changed)``.

    Fails closed: if any unexpected error occurs during sanitization, returns
    ``("[REDACTED_ERROR]", True)`` so raw unredacted content is never persisted
    or returned.
    """
    if text is None:
        return "", False
    try:
        cleaned = str(text)
        if not cleaned:
            return "", False
        changed = False

        cleaned, n_pem = _PEM_PRIVATE_KEY_RE.subn(placeholder, cleaned)
        if n_pem:
            changed = True

        cleaned, n_qq = _QUOTED_KEY_QUOTED_VAL_RE.subn(
            lambda m: f'{m.group("prefix")}"{placeholder}"', cleaned
        )
        if n_qq:
            changed = True

        cleaned, n_qn = _QUOTED_KEY_NUMERIC_VAL_RE.subn(
            lambda m: f'{m.group("prefix")}"{placeholder}"', cleaned
        )
        if n_qn:
            changed = True

        cleaned, n_kq = _KEY_QUOTED_VAL_RE.subn(
            lambda m: f'{m.group("prefix")}"{placeholder}"', cleaned
        )
        if n_kq:
            changed = True

        cleaned, n_uq = _UNQUOTED_SECRET_RE.subn(placeholder, cleaned)
        if n_uq:
            changed = True

        # Optional vault scrubber: when the vault is uninitialized (None),
        # redact_if_initialized returns text untouched; when initialized and
        # store.redact() fails, fail_closed=True raises so we fail closed.
        from assistant.control.secrets import redact_if_initialized
        after_vault = redact_if_initialized(cleaned, fail_closed=True)
        if after_vault != cleaned:
            cleaned = after_vault
            changed = True

        return cleaned, changed
    except Exception:
        logger.warning("Credential redaction failed; failing closed.", exc_info=True)
        return "[REDACTED_ERROR]", True


def contains_secret(text: str) -> bool:
    """Return True if ``text`` matches any known credential or private-key pattern."""
    if not text:
        return False
    raw = str(text)
    return any(pat.search(raw) for pat in _PATTERNS)
