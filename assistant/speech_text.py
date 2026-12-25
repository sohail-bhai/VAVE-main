"""Prepare redacted speech separately from the displayed response."""
import datetime
import re

from assistant.delivery import conversational, profile


def _date(match):
    try:
        return datetime.date.fromisoformat(match[0]).strftime("%B %d, %Y")
    except ValueError:
        return match[0]


def _currency(match):
    unit = {"$": "dollar", "₹": "rupee", "£": "pound"}[match[1]]
    return match[2] + " " + unit + ("" if match[2] == "1" else "s")


def spoken(text):
    text = re.sub(r"(?s)\x60{3}.*?(?:\x60{3}|$)", "Code is on screen.", text)
    text = re.sub(r"https?://\S+", "link on screen", text)
    if profile(text) != "serious":
        text = re.sub(r"(?m)^(?:Traceback| {2,}File |(?:DEBUG|INFO)\b).*", "", text)
    text = re.sub(r"(?<!\w)\*\*(.+?)\*\*(?!\w)", r"\1", text)
    text = re.sub(r"(?m)^#{1,6}\s+", "", text).strip()
    # Preserve wording, exact identifiers and numbers in sensitive turns.
    if profile(text) != "serious" and not re.search(r"[`=<>]|\b\w+_\w+\b", text):
        text = conversational(text)
        text = re.sub(r"(?<=\w)\n{2,}(?=[A-Z])", ". ", text)
        text = re.sub(r"(?<=[A-Za-z]) +— +(?=[A-Za-z])", ", ", text)
        text = re.sub(r"\b\d{4}-\d\d-\d\d\b", _date, text)
        text = re.sub(r"([$₹£])(\d(?:[\d,.]*\d)?)", _currency, text)
        text = re.sub(r"\b(\d+(?:\.\d+)?)\s*(GB|MB|ms|kg)\b", lambda m: m[1] + " " +
                      {"GB": "gigabyte", "MB": "megabyte", "ms": "millisecond", "kg": "kilogram"}[m[2]]
                      + ("" if m[1] == "1" else "s"), text)
        text = re.sub(r"\b(API|CPU|GPU|SQL|AI|IDE|URL|CLI|RAM|USB|HTTP|HTML)\b",
                      lambda m: " ".join(m[0]), text)
        text = re.sub(r"\bALINA\b", "Alina", text)
        text = re.sub(r"\.(py|js|json|txt|exe)\b", r" dot \1", text)
    text = " ".join(text.split())
    if len(text) <= 480:
        return text
    # A truncated warning, result or condition could reverse what was said.
    if profile(text) == "serious" or re.search(r"\d", text):
        return "Please read the full message on screen."
    end = list(re.finditer(r"[.!?](?=\s)", text[:440]))
    return (text[:end[-1].end()] + " More on screen." if end
            else "The full response is on screen.")


def chunks(text):
    """Keep short turns intact. Never split decimals, initials or titles."""
    reply = spoken(text)
    while len(reply) > 220:
        stops = [m.end() for m in re.finditer(r"[.!?](?=\s)", reply[:221])
                 if not re.search(r"(?:\b(?:Dr|Prof|Mr|Ms|Mrs|St|[A-Za-z])\.|\.{2,})$",
                                  reply[:m.end()])]
        if not stops:
            stops = [m.end() for m in re.finditer(r"[,;:](?=\s)", reply[:221])]
        if not stops:
            break
        yield reply[:stops[-1]]
        reply = reply[stops[-1]:].lstrip()
    if reply:
        yield reply
