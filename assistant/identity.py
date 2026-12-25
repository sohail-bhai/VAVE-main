"""Presentation only. Storage names, API headers and launcher paths stay stable."""
import re

PRODUCT = "ALINA"
SPOKEN = "Alina"
WAKE_PHRASES = (f"Hey {SPOKEN}", SPOKEN)
_LEAD = re.compile(r"^(?:hey,?\s+)?(?:alina|vave|jarvis)(?:[,.!?:]+\s*|\s+|$)", re.I)


def spoken_name(value):
    name = str(value or "").strip()
    return SPOKEN if name.casefold() in {"", "vave", "jarvis", "alina"} else name


def addressed_request(text):
    return _LEAD.sub("", text, count=1).strip()


def voice_request(text, required, following):
    """Accept recognition variants only after an explicit 'hey'."""
    normalized = re.sub(r"^hey,?\s+(?:elena|elina)\b", "Hey Alina", text, flags=re.I)
    if _LEAD.match(normalized):
        return normalized
    return text if following or not required else ""


def assistant_window(title):
    """Exclude both generations of desktop windows from observation and typing."""
    value = str(title or "").casefold()
    return "vave" in value or PRODUCT.casefold() in value
