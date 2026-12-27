"""Model selection: which installed model serves this request.

Split out of ai_brain.py so routing can be read and tested on its own.
The agent loop asks `select_model` once per request and, when a task is
visibly stuck, steps up through `escalation_chain`. A model known not to
load this session is never chosen; `chat_with_fallback` in ai_brain.py
skips unfit models when a call fails mid-task.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import time
import urllib.parse
import urllib.request

_STDLIB_URLOPEN = urllib.request.urlopen

from assistant import cloud_brain
from assistant import model_router
from assistant.config import get_setting

logger = logging.getLogger(__name__)

# Ollama's wording for "this model will not fit". Not a hiccup to be retried:
# the next attempt spends the same 10-15 seconds trying to allocate the same
# buffer and fails the same way, so a task that retries it three times pays
# most of a minute for nothing.
_LOAD_FAILURE_MARKERS = ("out-of-memory", "out of memory", "failed to allocate",
                         "unable to allocate", "error loading model",
                         "startup failed", "cuda error", "0xc0000409",
                         "exit status 0xc0000409")


def _looks_like_a_load_failure(detail):
    """True when Ollama said the model could not be loaded, not merely refused."""
    text = str(detail or "").lower()
    return any(marker in text for marker in _LOAD_FAILURE_MARKERS)


def _write_off_model(model, reason):
    """Stop choosing `model` this session, and say why once."""
    if not model or _is_unserviceable(model):
        return
    _unavailable_models[model] = _DISABLE_AFTER_MISSES
    logger.info("[VAVE] %s. Continuing on the smaller model.", reason)

# Models that answered with nothing this session, usually because they could
# not be loaded into memory. A model is only given up on after several misses
# in a row: one blank answer can be a hiccup, and giving up then would silently
# downgrade the rest of the session - whereas a 9B that genuinely will not fit
# fails every single time, so the limit only trips for models that really are
# unserviceable.
_unavailable_models = {}
_DISABLE_AFTER_MISSES = 3

# The same request asks for a model more than once (the loop picks one, the
# journal records it). Repeating the identical routing line made one request
# look like two, so an identical line is logged once per couple of seconds.
_LAST_ROUTE_LOG = {"key": None, "ts": 0.0}

# Owner hardware constraint: maximum local text LLM size is nominal 3B.
# The 3.25B metadata tolerance applies ONLY to owner-approved `qwen2.5:3b`
# (reported by Ollama as ~3.1B parameters / 1.80 GB Q4_K_M); all other local
# models remain strictly capped at <= 3.0B.
# Vision models such as `moondream:latest` are kept strictly separate.
LOCAL_MAX_LLM_BILLIONS = 3.0
LOCAL_METADATA_MAX_BILLIONS = 3.25
APPROVED_LOCAL_TEXT_MODELS = frozenset({"qwen2.5:3b"})
APPROVED_LOCAL_VISION_MODELS = frozenset({"moondream:latest", "moondream"})


def _is_approved_text_model(norm: str) -> bool:
    return norm in APPROVED_LOCAL_TEXT_MODELS or f"{norm}:latest" in APPROVED_LOCAL_TEXT_MODELS


def _metadata_cap_for(norm: str, role: str) -> float:
    if role == "text" and _is_approved_text_model(norm):
        return LOCAL_METADATA_MAX_BILLIONS
    return LOCAL_MAX_LLM_BILLIONS
_KNOWN_OVER_CAP_NAMES = frozenset({
    "phi4", "phi4:latest", "qwen3:4b", "qwen3.5:9b", "mixtral", "codellama",
    "llama3:8b", "llama3.1:8b", "llama3.2:11b", "llama3.3:70b",
    "qwen2.5:7b", "qwen2.5:14b", "qwen2.5:32b", "qwen2.5:72b",
    "gemma2:9b", "gemma2:27b", "deepseek-r1:7b", "deepseek-r1:8b",
    "deepseek-r1:14b", "deepseek-r1:32b", "deepseek-r1:70b",
})
_SIZE_TAG_RE = re.compile(r"(?:^|[:\-_])(\d+(?:\.\d+)?)\s*([bm])(?:$|[:\-_])", re.IGNORECASE)
_VISION_NAME_RE = re.compile(r"(?:^|[:\-_/])(moondream|llava|bakllava|minicpm-v|vision|vl)(?:$|[:\-_/])", re.IGNORECASE)


def _normalize_model_name(name: str) -> str:
    return str(name or "").strip().lower()


def _parse_billions(value) -> float | None:
    text = str(value or "").strip().upper()
    if not text:
        return None
    if text.endswith("B"):
        try:
            return float(text[:-1].strip())
        except ValueError:
            return None
    if text.endswith("M"):
        try:
            return float(text[:-1].strip()) / 1000.0
        except ValueError:
            return None
    return None


def _parse_billions_from_name(name: str) -> float | None:
    norm = _normalize_model_name(name)
    if not norm:
        return None
    matches = _SIZE_TAG_RE.findall(norm)
    if not matches:
        return None
    # Prefer the largest explicit size token if multiple appear (e.g. a3b vs 30b).
    values = []
    for num_s, unit in matches:
        try:
            val = float(num_s)
        except ValueError:
            continue
        values.append(val / 1000.0 if unit.lower() == "m" else val)
    return max(values) if values else None


def _is_vision_model_name_or_meta(name: str, metadata: dict | None = None) -> bool:
    if _normalize_model_name(name) in APPROVED_LOCAL_VISION_MODELS:
        return True
    if _VISION_NAME_RE.search(_normalize_model_name(name)):
        return True
    if isinstance(metadata, dict):
        families = metadata.get("families") or ()
        if any(str(fam).strip().lower() in ("clip", "mllama", "vision") for fam in families):
            return True
    return False


# The eval harness (and tests) force one model so a recorded model is the
# model that actually answered. Empty means normal routing.
_FORCED_MODEL = ""


def force_model(name: str = "") -> str:
    """Make select_model answer ``name`` regardless of routing. Returns the
    previous pin; pass "" to restore normal routing. Local text models over
    the <=3B hardware cap or unverified models are rejected loudly."""
    global _FORCED_MODEL
    cleaned = str(name or "").strip()
    if cleaned and not cloud_brain.is_cloud_model(cleaned):
        verdict = check_local_model_eligibility(cleaned, purpose="text")
        if not verdict["eligible"]:
            raise ValueError(
                f"Local model '{cleaned}' rejected by hardware policy: {verdict['reason']}"
            )
    previous = _FORCED_MODEL
    _FORCED_MODEL = cleaned
    return previous

# What Ollama actually has, asked for once. A model named in config that has
# not been pulled yet otherwise costs a full generation timeout on the first
# escalated request before the fallback notices.
_installed_models = None
_installed_model_meta: dict[str, dict] | None = None
_inventory_retry_after = {}
_INVENTORY_RETRY_SECONDS = 10


def _store_installed_payload(payload: dict) -> set[str]:
    global _installed_models, _installed_model_meta
    names: set[str] = set()
    meta: dict[str, dict] = {}
    for item in payload.get("models", []) or ():
        if not isinstance(item, dict):
            continue
        raw_name = str(item.get("name", "") or "").strip()
        if not raw_name:
            continue
        names.add(raw_name)
        det = item.get("details") if isinstance(item.get("details"), dict) else {}
        entry = {
            "name": raw_name,
            "size": int(item.get("size") or 0),
            "parameter_size": str(det.get("parameter_size") or ""),
            "family": str(det.get("family") or ""),
            "families": list(det.get("families") or ()),
            "quantization_level": str(det.get("quantization_level") or ""),
        }
        meta[raw_name] = entry
        meta[_normalize_model_name(raw_name)] = entry
    _installed_models = names
    _installed_model_meta = meta
    return names


def local_model_metadata(name: str, *, refresh: bool = False) -> dict | None:
    """Return cached Ollama `/api/tags` metadata for ``name``, or None."""
    if not name or cloud_brain.is_cloud_model(name):
        return None
    if refresh:
        installed_models(refresh=True)
    meta = _installed_model_meta
    if not isinstance(meta, dict):
        return None
    norm = _normalize_model_name(name)
    for key in (str(name).strip(), norm, f"{norm}:latest"):
        if key in meta:
            return dict(meta[key])
    return None


def check_local_model_eligibility(
    model: str,
    *,
    purpose: str = "text",
    metadata: dict | None = None,
) -> dict:
    """Centralized runtime eligibility gate enforcing the <=3B local LLM cap.

    Metadata (from Ollama `/api/tags` `details.parameter_size`) always takes
    precedence over model-name substrings so mislabeled models cannot bypass
    the hardware constraint. Unknown local text models are rejected until
    metadata establishes <=3B eligibility. Vision models (e.g. moondream)
    remain separate from text LLM routing.
    """
    raw = str(model or "").strip()
    norm = _normalize_model_name(raw)
    role = str(purpose or "text").strip().lower()
    if not raw:
        return {
            "eligible": False,
            "model": raw,
            "purpose": role,
            "reason": "empty_model_name",
            "parameter_billions": None,
            "source": "validation",
        }
    if cloud_brain.is_cloud_model(raw):
        return {
            "eligible": True,
            "model": raw,
            "purpose": role,
            "reason": "cloud_route",
            "parameter_billions": None,
            "source": "cloud",
        }

    meta = metadata if isinstance(metadata, dict) else local_model_metadata(raw)
    meta_b = _parse_billions(meta.get("parameter_size")) if isinstance(meta, dict) else None
    is_vision = _is_vision_model_name_or_meta(raw, meta)

    if role == "vision":
        if meta_b is not None and meta_b > _metadata_cap_for(norm, role):
            return {
                "eligible": False,
                "model": raw,
                "purpose": role,
                "reason": f"metadata parameter_size {meta_b:.2f}B exceeds local vision cap",
                "parameter_billions": meta_b,
                "source": "metadata",
            }
        if not is_vision:
            return {
                "eligible": False,
                "model": raw,
                "purpose": role,
                "reason": "model is not an approved local vision model",
                "parameter_billions": meta_b if meta_b is not None else _parse_billions_from_name(raw),
                "source": "metadata" if meta is not None else "policy",
            }
        return {
            "eligible": True,
            "model": raw,
            "purpose": role,
            "reason": "approved_local_vision",
            "parameter_billions": meta_b,
            "source": "metadata" if meta_b is not None else "allowlist",
        }

    # Purpose == "text": keep vision models separate from text LLM routing.
    if is_vision:
        return {
            "eligible": False,
            "model": raw,
            "purpose": role,
            "reason": "vision model is kept separate from local text LLM routing",
            "parameter_billions": meta_b,
            "source": "metadata" if meta is not None else "allowlist",
        }

    # Reliable metadata always outranks model-name substring checks.
    # Tolerance above 3.0B (up to 3.25B) applies ONLY to approved `qwen2.5:3b`.
    if meta_b is not None:
        cap_b = _metadata_cap_for(norm, role)
        if meta_b > cap_b:
            return {
                "eligible": False,
                "model": raw,
                "purpose": role,
                "reason": (
                    f"metadata parameter_size {meta_b:.2f}B exceeds "
                    f"local <= {LOCAL_MAX_LLM_BILLIONS:.0f}B text LLM constraint"
                ),
                "parameter_billions": meta_b,
                "source": "metadata",
            }
        return {
            "eligible": True,
            "model": raw,
            "purpose": role,
            "reason": (
                "approved_qwen25_3b_metadata_tolerance"
                if meta_b > LOCAL_MAX_LLM_BILLIONS
                else "metadata_within_3b_cap"
            ),
            "parameter_billions": meta_b,
            "source": "metadata",
        }

    # No metadata available: check explicit size tag / known-large list / allowlist.
    name_b = _parse_billions_from_name(raw)
    if norm in _KNOWN_OVER_CAP_NAMES or norm.split(":", 1)[0] in {"phi4"}:
        return {
            "eligible": False,
            "model": raw,
            "purpose": role,
            "reason": f"{raw} exceeds local <= {LOCAL_MAX_LLM_BILLIONS:.0f}B text LLM constraint",
            "parameter_billions": name_b,
            "source": "policy_denylist",
        }
    if name_b is not None and name_b > LOCAL_MAX_LLM_BILLIONS:
        return {
            "eligible": False,
            "model": raw,
            "purpose": role,
            "reason": (
                f"model size tag {name_b:.2f}B exceeds "
                f"local <= {LOCAL_MAX_LLM_BILLIONS:.0f}B text LLM constraint"
            ),
            "parameter_billions": name_b,
            "source": "name_tag",
        }
    if _is_approved_text_model(norm):
        return {
            "eligible": True,
            "model": raw,
            "purpose": role,
            "reason": "approved_local_text_default",
            "parameter_billions": name_b,
            "source": "allowlist",
        }
    return {
        "eligible": False,
        "model": raw,
        "purpose": role,
        "reason": "unknown local text model size is unverified; refusing automatic use until metadata confirms <=3B",
        "parameter_billions": name_b,
        "source": "unverified",
    }


def is_local_model_eligible(model: str, *, purpose: str = "text", metadata: dict | None = None) -> bool:
    return bool(check_local_model_eligibility(model, purpose=purpose, metadata=metadata)["eligible"])


def installed_models(refresh=False):
    """The model names Ollama reports, or None when it cannot be asked."""
    global _installed_models, _installed_model_meta
    if _installed_models is not None and not refresh:
        return _installed_models

    url = str(get_setting("ollama_url", "http://localhost:11434")).rstrip("/") + "/api/tags"
    if not refresh and _inventory_retry_after.get(url, 0) > time.monotonic():
        return None
    try:
        parsed_url = urllib.parse.urlparse(url)
        host = (parsed_url.hostname or "").lower()
        if urllib.request.urlopen is _STDLIB_URLOPEN and host in ("localhost", "127.0.0.1", "::1"):
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            ctx = opener.open(url, timeout=3)
        else:
            ctx = urllib.request.urlopen(url, timeout=3)
        with ctx as response:
            payload = json.loads(response.read().decode("utf-8"))
        _store_installed_payload(payload)
        _inventory_retry_after.pop(url, None)
    except Exception:
        # No answer is not the same as "not installed", so nothing is ruled out.
        _installed_models = None
        _installed_model_meta = None
        _inventory_retry_after[url] = time.monotonic() + _INVENTORY_RETRY_SECONDS
    return _installed_models


def _is_installed(name):
    """False only when Ollama answered and did not list this model."""
    if not name:
        return False
    if cloud_brain.is_cloud_model(name):
        # Respect local-only mode and check real cloud availability (budget/cooldown).
        if cloud_brain.routing_mode() == "local_only":
            return False
        return cloud_brain.available()
    present = installed_models()
    if present is None:
        return True
    return name in present or f"{name}:latest" in present

# Words that mark work worth a bigger model: several moving parts, a judgement
# to make, prose to write. Mechanical desktop actions (typing, clicking, volume,
# launching apps) stay on 3B for sub-3s response speed.
_ESCALATION_HINTS = (
    "research", "compare", "summarise", "summarize", "summary", "explain",
    "analyse", "analyze", "review", "plan", "draft", "write", "rewrite",
    "essay", "report", "article", "email", "reply", "presentation", "slides",
    "spreadsheet", "code", "debug", "refactor", "fix the", "why does",
    "why is", "how should", "figure out", "work out", "decide", "recommend",
    "suggest", "translate", "rename", "organize", "organise", "convert",
    "and then", "after that", "step by step",
)

# --- Deep-tier hints: tasks that need serious reasoning, coding, or project work.
# These route to phi4:14b when available.  Speed is not critical here;
# quality is.
_DEEP_HINTS = (
    "implement", "build", "create a project", "scaffold", "full stack",
    "backend", "frontend", "database", "schema", "api design", "architecture",
    "algorithm", "data structure", "optimize", "performance", "profiling",
    "refactor the", "rewrite the", "migration", "test suite", "unit test",
    "integration test", "deploy", "ci/cd", "docker", "kubernetes",
    "machine learning", "neural network", "train", "dataset", "pipeline",
    "write a script", "write a module", "write a function", "write a class",
    "write a cli", "write an api", "write a web app", "write a tool",
    "design pattern", "code review", "pull request", "merge request",
    "gitlab", "github", "repository", "branch", "commit",
    "long document", "complex analysis", "multi-step", "detailed plan",
    "comprehensive", "in-depth", "thorough", "exhaustive",
    "compare and contrast", "pros and cons", "trade-off", "tradeoff",
    "write a detailed", "write a comprehensive", "write an essay",
    "write a report", "write documentation", "write a blog",
    "research paper", "literature review", "technical specification",
)


def _available_ram_gb():
    """Return free system RAM in GB, or 0 if we cannot tell."""
    try:
        import psutil
        return psutil.virtual_memory().available / (1024 ** 3)
    except Exception:
        return 0


def _can_run_deep():
    """True when there is enough free RAM to load the deep model safely."""
    free = _available_ram_gb()
    if free <= 0:
        return True  # unknown = assume yes, let Ollama fail naturally
    return free >= 6.0  # phi4 at Q4 needs ~8GB; 6GB free + Ollama overhead


def _pinned_model():
    """The model the user asked for by name, or None if they never said.

    `switch to high performance` writes straight to `llm_model`, and that has
    to keep working: an explicit choice outranks anything guessed from the
    wording of a task.
    """
    pinned = str(get_setting("llm_model", "") or "").strip()
    fast = str(get_setting("llm_model_fast", "qwen2.5:3b") or "").strip()
    return pinned if pinned and pinned != fast else None


def _is_unserviceable(model):
    """True once a model has missed often enough to stop being worth trying."""
    return _unavailable_models.get(model, 0) >= _DISABLE_AFTER_MISSES

# Latency seen in this process. The statistics file is the better record, but
# one failed read of it used to put the slow model straight back in rotation,
# so a session also remembers what it measured itself.
_CALL_SECONDS = {}


def _note_latency(model, seconds):
    try:
        samples = _CALL_SECONDS.setdefault(str(model), [])
        samples.append(max(0.0, float(seconds)))
        del samples[:-10]
    except (TypeError, ValueError):
        pass


def _slowest_median(values):
    values = sorted(value for value in values if value >= 0.05)
    if not values:
        return None
    middle = len(values) // 2
    return values[middle] if len(values) % 2 else (values[middle - 1] + values[middle]) / 2


def _too_slow(model):
    """True when measured call time says this model cannot keep up.

    A model that answers is not automatically usable: qwen3:4b answered on
    this machine, at 107s a call, so every routed standard task sat for
    minutes and looked hung. The numbers come from `model_stats`, i.e. from
    real completed calls, never from a guess about model size.
    """
    name = str(model or "").strip()
    if not name:
        return False
    try:
        threshold = float(get_setting("model_slow_seconds", 60))
    except (TypeError, ValueError):
        threshold = 60.0
    if threshold <= 0:
        return False
    average = _slowest_median(_CALL_SECONDS.get(name, ()))
    if average is None:
        try:
            from assistant import model_stats
            average = model_stats.recent_average(name, 10)
        except Exception as error:  # statistics must never break routing
            logger.debug("[VAVE] latency lookup failed for %s: %s", name, error)
            average = None
    return average is not None and average > threshold


def _quality_too_low(model):
    """True when a measured tool-choice probe says this model picks badly.

    Speed and quality are separate failures: a model can answer in nine
    seconds and still offer prose for "write the file". The score comes from
    `python -m assistant.model_probe`, never from a guess about size.
    """
    name = str(model or "").strip()
    if not name:
        return False
    try:
        floor = float(get_setting("model_min_quality", 0.6))
    except (TypeError, ValueError):
        floor = 0.6
    if floor <= 0:
        return False
    try:
        from assistant import model_stats
        score = model_stats.probe_score(name)
    except Exception as error:  # statistics must never break routing
        logger.debug("[VAVE] probe lookup failed for %s: %s", name, error)
        return False
    return score is not None and score < floor


def _unfit(model):
    """Routed around: measured too slow, or measured choosing the wrong tool."""
    return _too_slow(model) or _quality_too_low(model)


def _raw_tier_models():
    """Configured tier model names before <=3B hardware eligibility filtering."""
    fast = str(get_setting("llm_model_fast", "qwen2.5:3b") or "qwen2.5:3b")
    smart = str(get_setting("llm_model_smart", "") or "")
    deep = str(get_setting("llm_model_deep", "") or "")
    simple = str(get_setting("model_route_simple", "") or "").strip() or fast
    standard = str(get_setting("model_route_standard", "") or "").strip() or smart
    complex_model = str(get_setting("model_route_complex", "") or "").strip() or deep
    return simple, standard, complex_model


def _tier_models():
    """The three tier models, filtered by the <=3B local text LLM constraint.

    Ineligible local models (>3B or unverified) are excluded here without
    mutating owner configuration. Cloud routes pass through untouched.
    """
    raw = _raw_tier_models()
    out = []
    for name in raw:
        if name and not cloud_brain.is_cloud_model(name):
            verdict = check_local_model_eligibility(name, purpose="text")
            if not verdict["eligible"]:
                logger.info(
                    "[VAVE] Tier model '%s' excluded by local <=3B policy (%s).",
                    name, verdict["reason"],
                )
                out.append("")
                continue
        out.append(name)
    return tuple(out)


def classify_request(instruction, steps=None):
    """The complexity level for this request, with the evidence behind it."""
    return model_router.classify(instruction, steps)


_SENSITIVE_TEXT_MARKERS = (
    "secret://", "api_key", "api key", "apikey", "access token", "auth token",
    "refresh token", "session token", "client secret", "password", "passcode",
    "private key", "id_rsa", "bank account", "credit card", "aadhaar",
    "social security", "ssn", "tax return", "medical", "diagnosis",
    "prescription", "salary", "payroll", "confidential", "private note",
    "diary", "journal", "verification code",
)

_PRIVACY_CONTEXT_MARKERS = (
    "permanent memories", "here are relevant permanent memories",
    "--- content from", "clipboard", "ocr text", "screen text",
    "on my screen", "screenshot", "voice transcript", "background task",
)

_CREDENTIAL_PATTERNS = (
    re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"),
    re.compile(r"\b(?:sk|nvapi|gsk|ghp|gho|ghs|cfut|cfat|xox[baprs])[-_][A-Za-z0-9._\-]{12,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z\-_]{20,}\b"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-+/=]{16,}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b"),
    re.compile(r"\b(?:\d{4}[ -]){3}\d{4}\b"),
    re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
)


def _request_ref(text) -> str:
    """Short non-reversible fingerprint so logs never store raw user prompts."""
    raw = str(text or "")
    if not raw:
        return "empty"
    return hashlib.sha256(raw.encode("utf-8", "replace")).hexdigest()[:8]


def _extract_message_texts(messages) -> tuple[list[str], bool]:
    """Return all textual fragments (including tool calls/outputs) and whether images exist."""
    texts: list[str] = []
    has_image = False
    for msg in messages or ():
        if not isinstance(msg, dict):
            texts.append(str(msg or ""))
            continue
        content = msg.get("content")
        if isinstance(content, list):
            for part in content:
                if isinstance(part, dict):
                    if part.get("type") == "image_url":
                        has_image = True
                    else:
                        t = part.get("text")
                        if t:
                            texts.append(str(t))
                elif part:
                    texts.append(str(part))
        elif content:
            texts.append(str(content))
        tcalls = msg.get("tool_calls")
        if tcalls:
            try:
                texts.append(json.dumps(tcalls, default=str))
            except (TypeError, ValueError):
                texts.append(str(tcalls))
    return texts, has_image


def _text_is_local_only_sensitive(text: str) -> str:
    """Return reason tag if ``text`` contains credentials/private-record data, else ''."""
    if not text:
        return ""
    low = text.lower()
    for marker in _SENSITIVE_TEXT_MARKERS:
        if marker in low:
            return f"marker:{marker}"
    for idx, pat in enumerate(_CREDENTIAL_PATTERNS):
        if pat.search(text):
            return f"pattern:{idx}"
    return ""


def _text_has_privacy_context(text: str) -> str:
    if not text:
        return ""
    low = text.lower()
    for marker in _PRIVACY_CONTEXT_MARKERS:
        if marker in low:
            return f"context:{marker}"
    return ""


def _contains_sensitive_text(messages) -> bool:
    texts, _has_image = _extract_message_texts(messages)
    return any(_text_is_local_only_sensitive(chunk) for chunk in texts)


_MIXED_FLOOR_TOOLS = frozenset({
    "press_key", "type_text", "click_at",
    "get_clickable_elements", "focus_window", "list_windows",
    "close_window", "click_element", "open_app", "wait",
    "browse", "browser_elements", "browser_click",
})


def _is_generic_default_tools(tools) -> bool:
    """True when `tools` is just select_tools()'s generic fallback floor."""
    if not tools or tools is False:
        return False
    try:
        from assistant.tool_registry import DEFAULT_TOOL_NAMES
        generic = _MIXED_FLOOR_TOOLS | set(DEFAULT_TOOL_NAMES)
    except Exception:
        generic = _MIXED_FLOOR_TOOLS
    names = {
        str(item.get("function", {}).get("name") or "")
        for item in tools
        if isinstance(item, dict)
    }
    names.discard("")
    return bool(names) and names.issubset(generic)


def _explicitly_names_tool(instruction, tools) -> bool:
    if not tools or tools is False:
        return False
    inst_low = str(instruction or "").lower()
    for item in tools:
        if not isinstance(item, dict):
            continue
        name = str(item.get("function", {}).get("name") or "").strip().lower()
        if name and name in inst_low:
            return True
    return False


def select_cloud_options(instruction, messages=None, tools=None, workload="foreground"):
    """Build capability/privacy/tier routing hints for ``cloud_brain.complete``.

    Sensitive text (credentials, financial/medical/personal records, sensitive
    memories, tool outputs, OCR/clipboard/file/history content) sets
    ``local_only_sensitive=True`` so ALINA keeps the request strictly on local
    Ollama across primary, retry, and fallback paths. Non-secret personal
    context (memories, screenshots, file excerpts, clipboard, voice transcripts)
    sets ``privacy_sensitive=True`` to exclude trial-logging providers.
    """
    msg_texts, has_image = _extract_message_texts(messages)
    context_chars = sum(len(chunk) for chunk in msg_texts)
    decision = model_router.classify(instruction, context_chars=context_chars)
    inst_text = str(instruction or "")

    local_reason = _text_is_local_only_sensitive(inst_text)
    if not local_reason:
        for chunk in msg_texts:
            local_reason = _text_is_local_only_sensitive(chunk)
            if local_reason:
                break
    # Stored personal context (memories, file excerpts, clipboard, OCR,
    # transcripts) defaults to local-only unless the owner explicitly opts in.
    # Provider ZDR policy alone is NOT owner consent.
    allow_personal = bool(get_setting("cloud_allow_personal_context", False))
    if not local_reason and not allow_personal:
        ctx_reason = _text_has_privacy_context(inst_text)
        if not ctx_reason:
            for chunk in msg_texts:
                ctx_reason = _text_has_privacy_context(chunk)
                if ctx_reason:
                    break
        # Note: explicit "on my screen" query with no injected OCR/memory text
        # stays privacy_sensitive (blocks trial providers) unless personal
        # context markers are present in messages/history/tool output.
        if ctx_reason and ctx_reason != "context:on my screen":
            local_reason = ctx_reason
    sensitive_text = bool(local_reason)

    privacy_reason = local_reason
    privacy = bool(decision.get("privacy_sensitive")) or sensitive_text or has_image
    if has_image and not privacy_reason:
        privacy_reason = "image_input"
    if decision.get("privacy_sensitive") and not privacy_reason:
        privacy_reason = "router_privacy_hint"
    if not privacy_reason:
        ctx_reason = _text_has_privacy_context(inst_text)
        if not ctx_reason:
            for chunk in msg_texts:
                ctx_reason = _text_has_privacy_context(chunk)
                if ctx_reason:
                    break
        if ctx_reason:
            privacy = True
            privacy_reason = ctx_reason

    has_tools = bool(tools and tools is not False)
    task_type = str(decision.get("task_type") or "chat")
    prefer_tools_model = bool(
        has_tools and (
            decision.get("requires_tools")
            or task_type in ("planning", "desktop", "vision")
            or _explicitly_names_tool(instruction, tools)
            or not _is_generic_default_tools(tools)
        )
    )
    if prefer_tools_model and task_type in ("chat", "desktop"):
        task_type = "planning"
    return {
        "tier": int(decision.get("tier", 2)),
        "task_type": task_type,
        "privacy_sensitive": privacy,
        "local_only_sensitive": sensitive_text,
        "privacy_reason": privacy_reason or "none",
        "workload": workload,
        "max_tokens": int(decision.get("expected_output_tokens") or 1024),
        "requires_vision": bool(decision.get("requires_vision")) or has_image,
        "prefer_tools_model": prefer_tools_model,
    }


def _can_use(candidate, complex_model):
    """Whether this model may be selected: eligible (<=3B local), installed, fits."""
    if not candidate:
        return False
    if not cloud_brain.is_cloud_model(candidate):
        verdict = check_local_model_eligibility(candidate, purpose="text")
        if not verdict["eligible"]:
            _write_off_model(
                candidate,
                f"{candidate} excluded by local <=3B policy ({verdict['reason']})",
            )
            return False
    if _is_unserviceable(candidate):
        return False
    if not _is_installed(candidate):
        # A cloud route can come back (tomorrow's budget, a backoff that ends),
        # so it is never written off for the session the way a missing local
        # model is. Writing it off claimed "not installed", which was a lie.
        if not cloud_brain.is_cloud_model(candidate):
            _write_off_model(candidate, f"{candidate} is not installed")
        return False
    if (candidate == complex_model and not _can_run_deep()
            and not cloud_brain.is_cloud_model(candidate)):
        return False
    return True


def select_model(instruction="", messages=None):
    """The model to use for this request.

    Enforces the owner's <=3B local text LLM hardware constraint at selection
    time. Incompatible explicit pins are rejected clearly (returning ``""``)
    without silently loading larger models or modifying owner preferences.
    When cloud auto-routing is explicitly enabled and the request is eligible,
    ``cloud:auto`` is preferred ahead of local tiers.
    """
    if _FORCED_MODEL:
        if not cloud_brain.is_cloud_model(_FORCED_MODEL):
            verdict = check_local_model_eligibility(_FORCED_MODEL, purpose="text")
            if not verdict["eligible"]:
                logger.warning(
                    "[VAVE] Forced local model '%s' rejected by <=3B policy: %s",
                    _FORCED_MODEL, verdict["reason"],
                )
                return ""
        return _FORCED_MODEL

    simple, standard, complex_model = _tier_models()

    pinned = _pinned_model()
    if pinned:
        if not cloud_brain.is_cloud_model(pinned):
            verdict = check_local_model_eligibility(pinned, purpose="text")
            if not verdict["eligible"]:
                logger.warning(
                    "[VAVE] Pinned local model '%s' rejected by <=3B policy (%s). "
                    "Owner preferences were NOT modified; pick an eligible <=3B "
                    "model or switch to auto mode.",
                    pinned, verdict["reason"],
                )
                return ""
        return simple if _is_unserviceable(pinned) else pinned

    # Routing is optional. Off means the old behaviour: the small model for
    # everything, which is what a machine with one model wants.
    if not get_setting("model_routing_enabled", True):
        return simple
    if not get_setting("model_escalation_enabled", True):
        return simple

    try:
        # Let the classifier count the actions itself: split_steps only splits
        # on "then"/"and", so "open netflix, click sohail and play" looked like
        # two steps when it is three, and a three-step desktop chain is where
        # the small model starts dropping the later actions.
        decision = classify_request(instruction)
    except Exception as error:  # routing must never break a request
        logger.debug("[VAVE] complexity classification failed: %s", error)
        return simple

    level = decision["level"]
    tiers = {
        "simple": [simple],
        "standard": [standard, simple],
        "complex": [complex_model, standard, simple],
    }[level]

    # When multi-provider cloud auto-routing is explicitly enabled by the user
    # and neither the request nor its conversation context is sensitive/personal
    # (and it is not a single mechanical desktop action), prefer `cloud:auto`
    # ahead of local tiers so configuring a local smart/deep model cannot
    # unintentionally suppress hybrid cloud routing. Explicit `llm_model` pins
    # already returned above.
    try:
        allow_personal = bool(get_setting("cloud_allow_personal_context", False))
        history_sensitive = (
            bool(_contains_sensitive_text(messages))
            or (not allow_personal and any(
                _text_has_privacy_context(chunk)
                for chunk in _extract_message_texts(messages)[0]
            ))
        ) if messages else False
        request_sensitive = bool(_text_is_local_only_sensitive(str(instruction or "")))
        if not request_sensitive and not allow_personal:
            req_ctx = _text_has_privacy_context(str(instruction or ""))
            if req_ctx and req_ctx != "context:on my screen":
                request_sensitive = True
        sensitivity_failed = False
    except Exception:
        logger.warning("[VAVE] sensitivity check failed in select_model; keeping local.")
        history_sensitive = True
        request_sensitive = True
        sensitivity_failed = True
    if (cloud_brain.enabled()
            and cloud_brain.routing_mode() == "auto"
            and not sensitivity_failed
            and not decision.get("privacy_sensitive")
            and not request_sensitive
            and not history_sensitive
            and decision.get("tier", 2) != 0):
        if "cloud:auto" not in tiers:
            tiers = ["cloud:auto"] + tiers

    for candidate in tiers:
        if _can_use(candidate, complex_model) and not _unfit(candidate):
            import time as _time
            ref = _request_ref(instruction)
            mode = str(decision.get("conversation_mode") or "operational")
            tier = int(decision.get("tier", 2))
            key = (ref, len(str(instruction or "")), mode, tier, level, candidate)
            now = _time.monotonic()
            if (_LAST_ROUTE_LOG["key"] != key
                    or now - _LAST_ROUTE_LOG["ts"] > 2.0):
                logger.info(
                    "[VAVE] routing ref=%s len=%d mode=%s tier=%d as %s (%s) -> %s",
                    ref, len(str(instruction or "")), mode, tier, level,
                    ", ".join(decision["reasons"]) or "no strong signal",
                    candidate)
                _LAST_ROUTE_LOG.update(key=key, ts=now)
            return candidate

    return simple


def explain_route(instruction="", messages=None, tools=None, workload="foreground") -> dict:
    """Privacy-safe structured diagnostic explaining the routing decision.

    Never returns raw prompt text, credentials, file contents, or memories.
    """
    raw = str(instruction or "")
    ref = _request_ref(raw)
    try:
        hints = select_cloud_options(raw, messages=messages, tools=tools, workload=workload)
        decision = classify_request(raw)
        sensitivity_error = ""
    except Exception as error:
        hints = {
            "tier": 0, "task_type": "chat", "privacy_sensitive": True,
            "local_only_sensitive": True, "privacy_reason": "classifier_error_fail_closed",
            "workload": workload, "max_tokens": 512, "requires_vision": False,
            "prefer_tools_model": False,
        }
        decision = {"level": "simple", "reasons": ["classifier error"], "conversation_mode": "operational"}
        sensitivity_error = type(error).__name__

    selected = select_model(raw, messages=messages)
    is_cloud = cloud_brain.is_cloud_model(selected)
    pinned = _pinned_model()
    pin_verdict = (
        check_local_model_eligibility(pinned, purpose="text")
        if (pinned and not cloud_brain.is_cloud_model(pinned))
        else None
    )
    pin_rejected = bool(pin_verdict and not pin_verdict["eligible"])
    capability_limited = bool(
        not selected
        or (
            decision.get("level") == "complex"
            and not is_cloud
            and not hints["local_only_sensitive"]
        )
    )
    limitation_note = ""
    if pin_rejected:
        limitation_note = (
            f"Pinned local model '{pinned}' rejected by <=3B hardware policy: "
            f"{pin_verdict['reason']}. Owner config was not modified."
        )
    elif decision.get("level") == "complex" and not is_cloud:
        limitation_note = (
            "Complex task lacks a >3B eligible model locally (approved local cap "
            "is qwen2.5:3b). Enable cloud routing for non-private tasks or simplify."
        )
    if _FORCED_MODEL:
        selection_reason = "forced_model" if selected else "forced_model_rejected_policy"
    elif pin_rejected:
        selection_reason = "pin_rejected_local_3b_policy"
    elif pinned:
        selection_reason = "owner_pinned"
    elif hints["local_only_sensitive"]:
        selection_reason = f"privacy_local_only:{hints['privacy_reason']}"
    elif sensitivity_error:
        selection_reason = "classifier_error_fail_closed"
    elif is_cloud:
        selection_reason = f"cloud_auto:{hints['task_type']}:tier{hints['tier']}"
    elif int(hints.get("tier", 2)) == 0:
        selection_reason = "local_tier0_mechanical"
    elif not selected:
        selection_reason = "no_eligible_model"
    else:
        selection_reason = "local_default_or_cloud_disabled"

    cloud_candidates = []
    provider_health_map = {}
    budget_map = {}
    if not hints["local_only_sensitive"] and cloud_brain.enabled() and cloud_brain.routing_mode() != "local_only":
        try:
            cands = cloud_brain.select_candidates(
                tier=hints["tier"],
                task_type=hints["task_type"],
                requires_tools=bool(tools and tools is not False),
                requires_vision=bool(hints["requires_vision"]),
                privacy_sensitive=bool(hints["privacy_sensitive"]),
                workload=workload,
                prefer_tools_model=hints.get("prefer_tools_model"),
            )
            cloud_candidates = [f"{c['provider']}:{c['model']}" for c in cands[:6]]
            for pname in dict.fromkeys(c["provider"] for c in cands[:6]):
                provider_health_map[pname] = cloud_brain.provider_health(pname).get("health")
                pm = cloud_brain.provider_metrics(pname)
                budget_map[pname] = {
                    "local_remaining": pm.get("local_remaining"),
                    "local_neurons_remaining": pm.get("local_neurons_remaining"),
                    "reserved_neurons": pm.get("reserved_neurons"),
                    "budget_authority": pm.get("budget_authority", "local_estimate"),
                }
        except Exception:
            logger.debug("Diagnostic cloud candidate inspection failed.", exc_info=True)

    latency_ms = None
    try:
        from assistant import model_stats
        avg_s = model_stats.recent_average(selected, 10)
        if avg_s is not None:
            latency_ms = round(avg_s * 1000.0, 1)
    except Exception:
        logger.debug("Diagnostic latency lookup failed.", exc_info=True)

    provider = cloud_candidates[0].split(":", 1)[0] if (is_cloud and cloud_candidates) else ("cloud" if is_cloud else "ollama")
    return {
        "request_ref": ref,
        "instruction_chars": len(raw),
        "selected_model": selected,
        "provider": provider,
        "selection_reason": selection_reason,
        "level": decision.get("level", "simple"),
        "tier": hints["tier"],
        "task_type": hints["task_type"],
        "conversation_mode": decision.get("conversation_mode", "operational"),
        "privacy_sensitive": bool(hints["privacy_sensitive"]),
        "local_only_sensitive": bool(hints["local_only_sensitive"]),
        "privacy_reason": hints["privacy_reason"],
        "cloud_eligible": bool(not hints["local_only_sensitive"] and cloud_brain.enabled() and cloud_brain.routing_mode() != "local_only"),
        "fallback_order": cloud_candidates + [m for m in escalation_chain() if not cloud_brain.is_cloud_model(m)],
        "remaining_local_budget": budget_map,
        "provider_health": provider_health_map,
        "latency_ms": latency_ms,
        "pin_rejected": pin_rejected,
        "capability_limited": capability_limited,
        "limitation_note": limitation_note,
        "local_llm_cap_billions": LOCAL_MAX_LLM_BILLIONS,
    }


def escalation_chain():
    """The configured models from weakest to strongest, without duplicates."""
    chain = []
    for name in _tier_models():
        if name and name not in chain:
            chain.append(name)
    return chain


def next_stronger_model(current):
    """The next usable model above `current`, or None when there is none.

    Used when a task is visibly stuck: the same click failing three times is
    evidence the model cannot see the problem, not that the task is
    impossible. One tier up, once, is cheaper than the task failing.
    """
    current = str(current or "").strip()
    if not current:
        return None
    if not get_setting("model_routing_enabled", True):
        return None
    if not get_setting("model_escalation_enabled", True):
        return None
    chain = escalation_chain()
    if current not in chain:
        return None
    _simple, _standard, complex_model = _tier_models()
    for candidate in chain[chain.index(current) + 1:]:
        if candidate == current:
            continue
        if _can_use(candidate, complex_model) and not _unfit(candidate):
            return candidate
    return None


def available_model_inventory() -> dict:
    """Summarize configured tiers alongside the models actually pulled in Ollama."""
    simple, standard, complex_model = _raw_tier_models()
    vision = str(get_setting("llm_model_vision", "") or "").strip()
    installed = installed_models()
    installed_list = sorted(name for name in (installed or ()) if name)

    tiers = {"simple": simple, "standard": standard, "complex": complex_model}
    assigned = {m for m in (*tiers.values(), vision) if m}
    missing_tiers = []
    ineligible_tiers = {}
    if installed is not None:
        for tier_name, model_name in tiers.items():
            if model_name and not _is_installed(model_name):
                missing_tiers.append(tier_name)
    for tier_name, model_name in tiers.items():
        if model_name and not cloud_brain.is_cloud_model(model_name):
            verdict = check_local_model_eligibility(model_name, purpose="text")
            if not verdict["eligible"]:
                ineligible_tiers[tier_name] = {
                    "model": model_name,
                    "reason": verdict["reason"],
                }

    unassigned = [name for name in installed_list if name not in assigned]
    return {
        "ollama_reachable": installed is not None,
        "tiers": tiers,
        "installed": installed_list,
        "missing_tiers": missing_tiers,
        "ineligible_tiers": ineligible_tiers,
        "unassigned_installed": unassigned,
        "local_llm_cap_billions": LOCAL_MAX_LLM_BILLIONS,
    }


