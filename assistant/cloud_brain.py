"""A free hosted brain, spread across every free tier that speaks OpenAI.

The machine runs 3B-9B models. They click and type well and write prose badly.
The providers below each run a standing free tier with no card required, and
all of them answer the OpenAI chat shape, so one request path covers every one.

Free tiers are small: Groq allows 1,000 requests a day, OpenRouter 50, Cerebras
far fewer. That is exactly why this file knows several of them. Keys are stored
per provider (`cloud_api_keys`), each provider keeps its own daily count, and a
request that finds one spent, paused or broken simply moves to the next one in
the chain. A single provider running dry no longer ends the day; the whole
chain has to be empty before the local model takes over.

    python -m assistant.cloud_brain                    # provider table and status
    python -m assistant.cloud_brain --set-key groq     # save one provider's key
    python -m assistant.cloud_brain --test groq        # check that one key
    python -m assistant.cloud_brain --test             # one live round trip, whole chain

Getting a key for each provider is written down in `docs/cloud-keys.md`.

Nothing here is on unless the switch is on and at least one key is present, so
the local engine stays the default. Every miss falls back to Ollama.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

_STDLIB_URLOPEN = urllib.request.urlopen
from pathlib import Path

from assistant import store_recovery

logger = logging.getLogger(__name__)

PREFIX = "cloud:"

# Published limits as of November 2026, ordered by how much free room they
# leave and kept under each provider's own cap so a retry is still possible on
# the day. `daily_limit` is the local budget, not the provider's exact number;
# 0 means no local cap.
PRESETS = {
    "groq": {
        "label": "Groq",
        "base_url": "https://api.groq.com/openai/v1",
        "model": "openai/gpt-oss-120b",
        "vision_model": "meta-llama/llama-4-scout-17b-16e-instruct",
        "daily_limit": 900,
        "key_url": "https://console.groq.com/keys",
        "note": "1,000 free requests/day, 30/min.",
    },
    "gemini": {
        "label": "Google AI Studio",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "model": "gemini-2.5-flash",
        "vision_model": "gemini-2.5-flash",
        "daily_limit": 200,
        "key_url": "https://aistudio.google.com/apikey",
        "note": "Free tier; exact limits are shown in AI Studio.",
    },
    "cerebras": {
        "label": "Cerebras",
        "base_url": "https://api.cerebras.ai/v1",
        "model": "gpt-oss-120b",
        "daily_limit": 90,
        "key_url": "https://cloud.cerebras.ai",
        "note": "Free trial tier; very fast, small daily budget.",
    },
    "mistral": {
        "label": "Mistral",
        "base_url": "https://api.mistral.ai/v1",
        "model": "mistral-small-latest",
        "daily_limit": 250,
        "key_url": "https://console.mistral.ai/api-keys",
        "note": "Free 'Experiment' tier, about one request a second.",
    },
    "openrouter": {
        "label": "OpenRouter",
        "base_url": "https://openrouter.ai/api/v1",
        "model": "openrouter/free",
        "daily_limit": 45,
        "key_url": "https://openrouter.ai/keys",
        "note": "Free variants: 20/min, 50/day without a credit purchase.",
    },
    "sambanova": {
        "label": "SambaNova",
        "base_url": "https://api.sambanova.ai/v1",
        "model": "Meta-Llama-3.3-70B-Instruct",
        "daily_limit": 100,
        "key_url": "https://cloud.sambanova.ai/apis",
        "note": "Free developer tier with a daily request allowance.",
    },
    "nvidia": {
        "label": "NVIDIA NIM",
        "base_url": "https://integrate.api.nvidia.com/v1",
        "model": "meta/llama-3.3-70b-instruct",
        "daily_limit": 100,
        "key_url": "https://build.nvidia.com",
        "note": "Free API credits on build.nvidia.com.",
    },
    "github": {
        "label": "GitHub Models",
        "base_url": "https://models.github.ai/inference",
        "model": "openai/gpt-4.1-mini",
        "vision_model": "openai/gpt-4.1-mini",
        "daily_limit": 80,
        "key_url": "https://github.com/settings/tokens",
        "note": "Free with a GitHub token that has models:read.",
    },
    "together": {
        "label": "Together AI",
        "base_url": "https://api.together.xyz/v1",
        "model": "meta-llama/Llama-3.3-70B-Instruct-Turbo-Free",
        "daily_limit": 50,
        "key_url": "https://api.together.ai/settings/api-keys",
        "note": "Only the models ending in -Free cost nothing.",
    },
    "huggingface": {
        "label": "Hugging Face",
        "base_url": "https://router.huggingface.co/v1",
        "model": "meta-llama/Llama-3.1-8B-Instruct",
        "daily_limit": 60,
        "key_url": "https://huggingface.co/settings/tokens",
        "note": "Free monthly inference credits through the router.",
    },
    "featherless": {
        "label": "Featherless",
        "base_url": "https://api.featherless.ai/v1",
        "model": "meta-llama/Meta-Llama-3.1-8B-Instruct",
        "daily_limit": 1000,
        "key_url": "https://featherless.ai",
        "note": "The plan you already had, now one provider in the chain.",
    },
    "custom": {
        "label": "Custom endpoint",
        "base_url": "",
        "model": "",
        "daily_limit": 0,
        "key_url": "",
        "note": "Any OpenAI-compatible server; set cloud_base_url and cloud_model.",
    },
}

DEFAULT_PROVIDER = "groq"
SETUP_HINT = ("Settings > Free cloud brain: paste a key for one provider, then "
              "add keys for the others to enable failover. Nothing is billed "
              "on a free tier.")

_lock = threading.Lock()


def _setting(key, default=None):
    from assistant.config import get_setting
    return get_setting(key, default)


def _number(key, default):
    """A numeric setting, rejecting booleans and falling back on invalid values."""
    raw = _setting(key, default)
    if isinstance(raw, bool) or raw is None or (isinstance(raw, str) and not raw.strip()):
        return float(default)
    try:
        return float(raw)
    except (TypeError, ValueError):
        return float(default)


# --- provider -----------------------------------------------------------------

def legacy_active():
    """An old Featherless switch and key are the thing in use.

    Read only while the new switch is off, so turning the card off cannot be
    overruled by a setting the user cannot see any more. Unresolvable vault
    references do not count as active keys.
    """
    if bool(_setting("cloud_brain_enabled", False)) or not bool(_setting("featherless_enabled", False)):
        return False
    raw = str(_setting("featherless_api_key", "") or "").strip()
    if not raw:
        return False
    from assistant.control.secrets import resolve_setting
    return bool(str(resolve_setting(raw, capability="model.cloud.chat") or "").strip())


def enabled():
    """The one hosted-brain switch, new card or old config."""
    return bool(_setting("cloud_brain_enabled", False)) or legacy_active()


def _configured_provider():
    name = str(_setting("cloud_provider", DEFAULT_PROVIDER) or DEFAULT_PROVIDER)
    name = name.strip().lower()
    return name if name in PRESETS else "custom"


def _primary_name():
    return "featherless" if legacy_active() else _configured_provider()


def provider_name():
    """The provider picked in Settings. Failover may use a different one."""
    return _primary_name()


def stored_keys():
    """The per-provider keys exactly as stored, without the old single key."""
    raw = _setting("cloud_api_keys", {})
    if not isinstance(raw, dict):
        return {}
    return {str(name).strip().lower(): str(value).strip()
            for name, value in raw.items()
            if str(value or "").strip()}


def keys():
    """Every provider with a usable key, primary first where possible.

    `cloud_api_key` is the old one-provider setting and is still read, so an
    install that never touched the new card keeps working.
    """
    from assistant.control.secrets import resolve_setting
    def resolve(value):
        return str(resolve_setting(value, capability="model.cloud.chat") or "").strip()
    found = {}
    single = resolve(_setting("cloud_api_key", ""))
    if single:
        found[_configured_provider()] = single
    for name, value in stored_keys().items():
        if name in PRESETS:
            # `custom` belongs here too: a private endpoint may want a key, and
            # the card offers a field for it like every other provider.
            resolved = resolve(value)
            if resolved:
                found[name] = resolved
    legacy = resolve(_setting("featherless_api_key", ""))
    if legacy and "featherless" not in found:
        if legacy_active() or _configured_provider() == "featherless":
            found["featherless"] = legacy
    return found


def set_key(provider, key):
    """Store or remove one provider's key, folding an old single key in first.

    Writing through the secret store keeps every key in config.local.json; the
    old `cloud_api_key` is moved into the map rather than left to shadow it.
    """
    from assistant.config import update_setting
    from assistant.control import secrets as _secrets

    name = str(provider or "").strip().lower()
    if name not in PRESETS:
        return False
    mapping = stored_keys()
    removed_refs = []
    if name in mapping:
        removed_refs.append(mapping[name])
    single = str(_setting("cloud_api_key", "") or "").strip()
    if single:
        removed_refs.append(single)
        mapping.setdefault(_configured_provider(), single)
    value = str(key or "").strip()
    if value:
        mapping[name] = value
    else:
        mapping.pop(name, None)
    update_setting("cloud_api_keys", mapping)
    if single:
        update_setting("cloud_api_key", "")

    # Remove orphaned cloud ciphertext rows after publishing updated references.
    if removed_refs:
        remaining_names = set()
        for ref_value in stored_keys().values():
            match = _secrets.REFERENCE.fullmatch(str(ref_value or "").strip())
            if match:
                remaining_names.add(match.group(1))
        for raw_ref in removed_refs:
            match = _secrets.REFERENCE.fullmatch(str(raw_ref or "").strip())
            if not match:
                continue
            secret_name = match.group(1)
            if secret_name in remaining_names:
                continue
            if secret_name == "cloud_api_key" or secret_name.startswith(_secrets.CLOUD_MAP_PREFIX):
                try:
                    _secrets._shared_secret_store().delete(secret_name)
                except Exception:
                    logger.debug("Could not prune orphaned cloud secret %s.", secret_name, exc_info=True)

    # A stored key is a fresh start: neither the old refusal nor the old check
    # result describes it any more.
    _clear_rejection(name)
    _forget_check(name)
    return True


def _chosen_model(model=None):
    """An explicit model id, if the caller or the settings named one."""
    chosen = str(model or "").strip()
    if is_cloud_model(chosen):
        chosen = chosen[len(PREFIX):]
    if not chosen:
        chosen = str(_setting("cloud_model", "") or "").strip()
        if not chosen and legacy_active():
            chosen = str(_setting("featherless_model", "") or "").strip()
    return chosen


def _candidate(name, key, model=None):
    entry = PRESETS.get(name) or PRESETS["custom"]
    base = entry["base_url"]
    if name == _configured_provider():
        base = str(_setting("cloud_base_url", "") or "").strip() or base
    return {"provider": name, "entry": entry, "key": key,
            "model": model or entry["model"], "base": base.rstrip("/")}


def chain(model=None):
    """Providers to try, in order, each already resolved.

    The picked provider goes first and every other provider with a key follows
    in preset order. A named model pins the call to the picked provider: model
    ids differ between providers, so sending one provider's id to another is
    just a 404 waiting to happen.
    """
    primary = _primary_name()
    found = keys()
    chosen = _chosen_model(model)

    names = []
    if found.get(primary) or primary == "custom":
        names.append(primary)
    if not legacy_active():
        for name in PRESETS:
            if name == "custom" or name == primary or not found.get(name):
                continue
            names.append(name)

    candidates = []
    for name in names:
        if chosen and name != primary:
            continue
        candidate = _candidate(name, found.get(name, ""), chosen or None)
        if candidate["base"] and candidate["model"]:
            candidates.append(candidate)
    return candidates


def _resolved(model=None):
    """The first provider that would be tried, even when none is ready."""
    candidates = chain(model)
    if candidates:
        return candidates[0]
    primary = _primary_name()
    entry = PRESETS[primary]
    base = entry["base_url"]
    if primary == _configured_provider():
        base = str(_setting("cloud_base_url", "") or "").strip() or base
    return {"provider": primary, "entry": entry, "key": "",
            "model": _chosen_model(model) or entry["model"],
            "base": base.rstrip("/")}


def preset(name=None):
    return dict(PRESETS.get(str(name or provider_name()).strip().lower(),
                            PRESETS["custom"]))


def api_key():
    return _resolved()["key"]


def base_url():
    """The endpoint root, without a trailing slash or /chat/completions."""
    return _resolved()["base"]


def endpoint():
    return base_url() + "/chat/completions"


def model_name(model=None):
    """The provider model id. Accepts a plain name or the `cloud:` form."""
    return _resolved(model)["model"]


def is_cloud_model(name):
    """True for a route target that lives in the cloud, e.g. `cloud:groq`."""
    return str(name or "").strip().lower().startswith(PREFIX)


# --- pictures ---------------------------------------------------------------

def vision_chain(model=None):
    """Providers that can read a picture, in the same failover order."""
    rows = []
    for candidate in chain(model):
        entry = candidate["entry"]
        vision = entry.get("vision_model") or ""
        if candidate["provider"] == "custom" and not vision:
            vision = candidate["model"]
        if not vision:
            continue
        row = dict(candidate)
        row["model"] = vision
        rows.append(row)
    return rows


def look(image_b64, prompt="Describe what is on this screen."):
    """Read one picture with a hosted vision model. None means: use moondream.

    A free multimodal model describes a screen crop far better than a 2B local
    one, and the request is counted against the same per-provider budget as a
    text call, so a busy screen day still cannot burn a provider.
    """
    if not enabled() or not bool(_setting("cloud_vision_enabled", True)):
        return None
    data = str(image_b64 or "").strip()
    if not data:
        return None
    messages = [{"role": "user", "content": [
        {"type": "text", "text": str(prompt or "Describe this image.")},
        {"type": "image_url",
         "image_url": {"url": f"data:image/jpeg;base64,{data}"}},
    ]}]
    for candidate in vision_chain():
        if not _ready(candidate) or not _reserve_one(candidate):
            continue
        reply = _call(candidate, messages, None, None)
        text = str((reply or {}).get("content") or "").strip()
        if text:
            return text
    return None


# --- per-provider daily budget ------------------------------------------------

# The budget bookkeeping and the terminal CLI are their own modules; both
# are re-exported here so callers and tests keep importing what they did.
from assistant.cloud_usage import (  # noqa: F401
    _budget,
    _clear_rejection,
    _count,
    _empty_budget,
    _load_usage,
    _next_midnight,
    _path,
    _reject,
    _save_budget,
    _save_usage,
    _seconds,
    _today,
    daily_limit,
    pause,
    paused,
    record_request,
    remaining,
    rejection,
    rejections,
    usage,
)
from assistant.cloud_brain_cli import main  # noqa: F401

def checks():
    """The last key check per provider, kept across restarts."""
    rows = _load_usage().get("checks")
    return dict(rows) if isinstance(rows, dict) else {}


def last_check(provider=None):
    row = checks().get(str(provider or provider_name()).strip().lower())
    return dict(row) if isinstance(row, dict) else None


def _record_check(provider, result):
    name = str(provider or provider_name()).strip().lower()
    rows = checks()
    rows[name] = {"ok": bool(result.get("ok")), "at": time.time(),
                  "detail": str(result.get("detail") or "")[:300],
                  "model": str(result.get("model") or ""),
                  "vision": bool(result.get("vision"))}
    raw = _load_usage()
    raw["checks"] = rows
    _save_usage(raw)


def _forget_check(provider):
    name = str(provider or provider_name()).strip().lower()
    rows = checks()
    if name not in rows:
        return
    rows.pop(name, None)
    raw = _load_usage()
    if rows:
        raw["checks"] = rows
    else:
        raw.pop("checks", None)
    _save_usage(raw)


def _ready(candidate):
    """One provider can take a request right now."""
    provider = candidate["provider"]
    if not candidate["base"] or not candidate["model"]:
        return False
    if not candidate["key"] and provider != "custom":
        return False
    if rejection(provider):
        return False
    if _budget(provider)["paused_until"] > time.time():
        return False
    limit = daily_limit(provider)
    return limit <= 0 or _budget(provider)["requests"] < limit


def available(provider=None):
    """Ready to answer: switched on, keyed, inside budget and not paused."""
    if not enabled():
        return False
    candidates = chain()
    if provider:
        return any(c["provider"] == str(provider).strip().lower()
                   and _ready(c) for c in candidates)
    return any(_ready(c) for c in candidates)


def _reserve_one(candidate):
    """Claim one request from that provider's budget. The lock makes it exact."""
    with _lock:
        state = _budget(candidate["provider"])
        if state["paused_until"] > time.time():
            return False
        limit = daily_limit(candidate["provider"])
        if limit > 0 and state["requests"] >= limit:
            return False
        state["requests"] += 1
        _save_budget(candidate["provider"], state)
    return True


def reserve(provider=None):
    """Claim one request for a provider, or for the first ready one."""
    if not enabled():
        return False
    candidates = chain()
    if provider:
        candidates = [c for c in candidates
                      if c["provider"] == str(provider).strip().lower()]
    return any(_reserve_one(c) for c in candidates if _ready(c))


# --- the call -----------------------------------------------------------------

def _normalise(message):
    """An OpenAI `message` reshaped into the dict the agent loop expects.

    Ollama hands back `tool_calls[].function.arguments` as an object; OpenAI
    sends a JSON string. The agent passes that value straight into a tool, so
    a string would arrive as one odd keyword argument.
    """
    message = message if isinstance(message, dict) else {}
    content = message.get("content")
    if isinstance(content, list):
        content = "".join(str(part.get("text", "")) if isinstance(part, dict) else str(part)
                          for part in content)
    reply = {"role": "assistant", "content": content or ""}

    calls = []
    for call in message.get("tool_calls") or []:
        function = (call or {}).get("function") or {}
        name = str(function.get("name") or "").strip()
        if not name:
            continue
        arguments = function.get("arguments")
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments) if arguments.strip() else {}
            except ValueError:
                logger.info("[VAVE] cloud model sent unreadable arguments for %s: %s",
                            name, arguments)
                arguments = {}
        calls.append({"function": {"name": name,
                                   "arguments": arguments if isinstance(arguments, dict) else {}}})
    if calls:
        reply["tool_calls"] = calls
    return reply


class _Refused(Exception):
    """A provider answered with an HTTP error; the body is kept as the reason."""

    def __init__(self, code, detail=""):
        super().__init__(f"{code} {detail}".strip())
        self.code = code
        self.detail = detail


class _CloudRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Enforce URL safety on HTTP redirects and strip Authorization across origins."""

    allow_private = False

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        from assistant import web_api

        parsed_old = urllib.parse.urlparse(req.get_full_url())
        parsed_new = urllib.parse.urlparse(str(newurl or ""))
        scheme_new = parsed_new.scheme.lower()
        if scheme_new not in ("http", "https"):
            raise web_api.BlockedAddress(
                f"redirect endpoint must use http or https, got '{scheme_new or 'none'}'")
        if parsed_old.scheme.lower() == "https" and scheme_new != "https":
            raise web_api.BlockedAddress("redirect downgraded HTTPS endpoint to HTTP")
        web_api.check_address(newurl, allow_private=self.allow_private)
        new_req = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new_req is None:
            return None
        if ((parsed_old.hostname or "").lower() != (parsed_new.hostname or "").lower()
                or parsed_old.port != parsed_new.port
                or parsed_old.scheme.lower() != scheme_new):
            for header_name in list(new_req.headers):
                if header_name.lower() == "authorization":
                    del new_req.headers[header_name]
        return new_req


def _post(candidate, payload, timeout=None):
    """POST one chat request and hand back the decoded body.

    The failover call and the key check send the same request; they only
    disagree about what to do with a failure. So an HTTP answer raises
    `_Refused` with its reason attached, and a transport or body error is left
    to the caller's own except clause.
    """
    # The base URL is user-editable for the custom endpoint, so the scheme is
    # checked here: `file:` or a bare path must never reach urlopen.
    scheme = urllib.parse.urlparse(str(candidate["base"])).scheme.lower()
    if scheme not in ("http", "https"):
        raise _Refused(0, f"endpoint must use http or https, got '{scheme or 'none'}'")

    headers = {"Content-Type": "application/json"}
    if candidate["key"]:
        headers["Authorization"] = f"Bearer {candidate['key']}"
    request = urllib.request.Request(
        candidate["base"] + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
    )
    from assistant import call_context
    timeout = call_context.bounded_timeout(float(timeout or _number("cloud_timeout_seconds", 60)))
    allow_private = candidate.get("provider") == "custom"

    class _Handler(_CloudRedirectHandler):
        pass
    _Handler.allow_private = allow_private

    def _open_request():
        if urllib.request.urlopen is not _STDLIB_URLOPEN:
            return urllib.request.urlopen(request, timeout=float(timeout))
        return urllib.request.build_opener(_Handler).open(request, timeout=float(timeout))

    try:
        with _open_request() as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        # The body says why (bad tool schema, model retired). Without it a 400
        # is indistinguishable from a typo the user cannot see.
        detail = ""
        try:
            detail = error.read().decode("utf-8", "replace").strip()[:300]
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)
        raise _Refused(error.code, detail) from None


def _call(candidate, messages, offered, timeout, model=None):
    """One provider's turn. None means it failed and the chain moves on."""
    label = candidate["entry"]["label"]
    payload = {
        "model": candidate["model"],
        "messages": messages,
        "stream": False,
        "temperature": _number("llm_tool_temperature" if offered else "llm_chat_temperature",
                               0.1 if offered else 0.7),
    }
    if offered:
        payload["tools"] = offered
        payload["tool_choice"] = "auto"

    started = time.monotonic()
    try:
        body = _post(candidate, payload, timeout)
    except _Refused as error:
        if error.code == 429:
            pause(_number("cloud_pause_seconds", 60), candidate["provider"])
            logger.info("[VAVE] %s said slow down (429); moving to the next free provider.",
                        label)
        else:
            if error.code in (401, 403):
                _reject(candidate["provider"], error.code)
            logger.info("[VAVE] %s returned %s: %s", label, error.code,
                        error.detail or error)
        return None
    except Exception as error:
        logger.info("[VAVE] %s unreachable: %s", label, error)
        return None

    try:
        for choice in body.get("choices") or []:
            message = _normalise((choice or {}).get("message"))
            if message.get("content") or message.get("tool_calls"):
                # Recorded under the name routing knows, `cloud:groq`, so the
                # latency table can decide about the route itself.
                try:
                    from assistant import model_stats
                    model_stats.record(str(model or candidate["model"]),
                                       time.monotonic() - started, ok=True)
                except Exception:
                    logger.debug("Best-effort step failed; continuing.", exc_info=True)
                return message
    except AttributeError:
        logger.info("[VAVE] %s sent an unexpected body: %s", label, str(body)[:200])
    return None


def complete(messages, tools=None, model=None, timeout=None):
    """One chat call, walking the chain. None means: use the local model."""
    if not enabled():
        logger.info("[VAVE] free cloud brain not used this turn: %s",
                    status()["detail"])
        return None
    candidates = chain(model)
    if not candidates:
        logger.info("[VAVE] free cloud brain not used this turn: %s",
                    status()["detail"])
        return None

    if tools is False:
        offered = None
    elif tools is None:
        from assistant.ai_brain import LLM_TOOLS
        offered = LLM_TOOLS
    else:
        offered = tools

    for candidate in candidates:
        if not _ready(candidate) or not _reserve_one(candidate):
            continue
        reply = _call(candidate, messages, offered, timeout, model)
        if reply is not None:
            return reply
    logger.info("[VAVE] every free cloud provider was tried and none answered: %s",
                status()["detail"])
    return None


# --- checking one key ----------------------------------------------------------

CHECK_PROMPT = "Reply with the single word: ready"
# A check is a health probe, not a conversation: it must come back (or fail)
# while the person is still looking at the row.
CHECK_TIMEOUT = 15


def _test_picture():
    """A small generated JPEG, so a vision check needs no screen or key file."""
    import base64
    from io import BytesIO

    from PIL import Image

    buffer = BytesIO()
    Image.new("RGB", (64, 64), (240, 240, 240)).save(buffer, "JPEG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def _picture_messages():
    return [{"role": "user", "content": [
        {"type": "text", "text": "Describe this image in one short sentence."},
        {"type": "image_url",
         "image_url": {"url": f"data:image/jpeg;base64,{_test_picture()}"}},
    ]}]


def _explain(code, detail, label):
    """A status code turned into something a person can act on."""
    if code in (401, 403):
        return f"{label} rejected this key ({code}). Paste a current key."
    if code == 404:
        return (f"{label} has no such model or endpoint (404)."
                + (f" {detail}" if detail else ""))
    if code == 429:
        return (f"{label} says the free limit is reached right now (429). "
                f"The key works; try again later.")
    return f"{label} returned {code}." + (f" {detail}" if detail else "")


def _probe(candidate, timeout=None, messages=None):
    """One request aimed at one provider, with the failure reason kept.

    `_call` returns None on any failure because the chain only needs to know
    whether to move on. A key check needs the opposite: the reason is the
    whole answer, so it sends the same request through `_post` and keeps what
    came back. `messages` is the picture form for a vision check.
    """
    label = candidate["entry"]["label"]
    payload = {
        "model": candidate["model"],
        "messages": messages or [{"role": "user", "content": CHECK_PROMPT}],
        "stream": False,
        "temperature": 0,
    }
    started = time.monotonic()

    def failed(detail, code=None):
        return {"ok": False, "detail": detail, "code": code,
                "seconds": round(time.monotonic() - started, 1)}

    try:
        body = _post(candidate, payload, timeout)
    except _Refused as error:
        return failed(_explain(error.code, error.detail, label), error.code)
    except Exception as error:
        return failed(f"Could not reach {label}: {error}")

    try:
        for choice in body.get("choices") or []:
            message = _normalise((choice or {}).get("message"))
            text = str(message.get("content") or "").strip()
            if text:
                return {"ok": True,
                        "detail": f"{label} answered: {text[:80]}",
                        "seconds": round(time.monotonic() - started, 1)}
    except AttributeError:
        return failed(f"{label} sent a body that is not a chat reply.")
    return failed(f"{label} answered with no text.")


def _check(provider, vision=False, timeout=None):
    """One real request to one provider, with the reason kept either way.

    The Test button, Test all and `--test <provider>` all come through here,
    so a key is checked against the provider it belongs to rather than
    whichever provider failover would have picked. It runs whether or not the
    cloud brain is switched on - a key can be checked before it is used - and
    it is not counted against the local daily budget, because a check has to
    keep working on a day the budget has already stopped.

    The result is remembered (`last_check`), and a refused key is remembered
    as refused so the chain stops paying for it on every turn.
    """
    name = str(provider or "").strip().lower()
    if name not in PRESETS:
        return {"ok": False, "provider": name, "label": name,
                "vision": bool(vision),
                "detail": "Unknown provider. Known ones: "
                          + ", ".join(n for n in PRESETS if n != "custom"),
                "seconds": 0.0}
    entry = PRESETS[name]
    result = {"ok": False, "provider": name, "label": entry["label"],
              "model": entry["model"], "vision": bool(vision),
              "seconds": 0.0, "detail": ""}
    key = keys().get(name, "")
    if not key and name != "custom":
        result["detail"] = f"No {entry['label']} key is saved yet."
        return result
    if name == "custom" and not str(_setting("cloud_base_url", "") or "").strip():
        result["detail"] = "Set cloud_base_url and cloud_model first."
        return result

    if vision:
        model = entry.get("vision_model") or (entry["model"] if name == "custom"
                                             else "")
        if not model:
            result["detail"] = (f"{entry['label']} has no vision model in this "
                                f"build. Groq, Google AI Studio and GitHub "
                                f"Models do.")
            return result
    else:
        model = entry["model"]
        chosen = _chosen_model()
        if chosen and name == _primary_name():
            model = chosen
    result["model"] = model

    outcome = _probe(_candidate(name, key, model), timeout or CHECK_TIMEOUT,
                     messages=_picture_messages() if vision else None)
    result.update(outcome)
    if outcome["ok"]:
        _clear_rejection(name)
    elif outcome.get("code") in (401, 403):
        _reject(name, outcome["code"])
    _record_check(name, result)
    return result


def test_provider(provider, timeout=None):
    """Check one provider's key with one real text request."""
    return _check(provider, vision=False, timeout=timeout)


def test_vision(provider, timeout=None):
    """Check one provider's vision model with one real picture request."""
    return _check(provider, vision=True, timeout=timeout)


def duplicate_of(provider, key):
    """Another provider already holds that exact key, or ''.

    Pasting one key into two rows is a common mistake and makes the second
    test fail for a reason that looks like a provider problem.
    """
    value = str(key or "").strip()
    name = str(provider or "").strip().lower()
    if not value:
        return ""
    for other, stored in keys().items():
        if other != name and stored == value:
            return other
    return ""


def key_hint(provider):
    """The last four characters of a stored key, so a user can tell it apart.

    Short keys are never echoed; there is nothing safe to show in four
    characters of a short secret.
    """
    value = keys().get(str(provider or "").strip().lower(), "")
    return f"\u2026{value[-4:]}" if len(value) >= 12 else ""


# --- reporting ----------------------------------------------------------------

def _provider_state(candidate):
    """One provider's row for the card and the CLI."""
    provider = candidate["provider"]
    budget = _budget(provider)
    limit = daily_limit(provider)
    refused = rejection(provider)
    if refused:
        state = "rejected"
    elif budget["paused_until"] > time.time():
        state = "paused"
    elif limit > 0 and budget["requests"] >= limit:
        state = "spent"
    else:
        state = "ready"
    return {"provider": provider, "label": candidate["entry"]["label"],
            "model": candidate["model"], "requests": budget["requests"],
            "limit": limit, "ready": state == "ready", "state": state,
            "rejected": refused, "check": last_check(provider),
            "reset_at": _next_midnight()}


def chain_summary():
    """The failover order in one line, e.g. `Groq (12/900) > Gemini (0/200)`."""
    return "  >  ".join(
        f"{row['label']} ({row['requests']}/{row['limit']} today)"
        if row["limit"] > 0 else f"{row['label']} ({row['requests']} used)"
        for row in (_provider_state(c) for c in chain()))


def status():
    """What the Settings page and `vave doctor` show. Never calls the network."""
    state = {"enabled": enabled(), "label": "Off", "connected": False,
             "provider": provider_name(), "model": "", "detail": "",
             "backups": 0, "chain": []}

    candidates = chain() if state["enabled"] else []
    primary = candidates[0] if candidates else _resolved()
    state.update(provider=primary["provider"], model=primary["model"],
                 model_label=primary["entry"]["label"])
    rows = [_provider_state(c) for c in candidates]
    state["chain"] = rows
    state["backups"] = max(0, len([r for r in rows if r["ready"]]) - 1)
    label = primary["entry"]["label"]

    if not state["enabled"]:
        state["detail"] = (f"{label} is ready if you want it. Off: VAVE is "
                           f"thinking on this computer.")
        return state
    if not candidates:
        if state["provider"] == "custom":
            state.update(label="Not configured",
                         detail="Set cloud_base_url and cloud_model for a custom endpoint.")
        else:
            state.update(label="Needs a key",
                         detail=(f"Paste a {label} key in Settings. Add keys for "
                                 f"other providers too, so one free tier running "
                                 f"out does not stop the cloud brain."))
        return state

    ready = [row for row in rows if row["ready"]]
    if not ready:
        refused = [row for row in rows if row["state"] == "rejected"]
        paused_rows = [row for row in rows if row["state"] == "paused"]
        if refused and len(refused) == len(rows):
            state.update(
                label="Key rejected",
                detail=("Every saved key was refused by its provider. Paste a "
                        "fresh key in Settings, then Test it - the old one is "
                        "skipped until you do."))
            return state
        if paused_rows and len(paused_rows) == len(rows):
            state.update(label="Paused",
                         detail=("Every free provider asked us to slow down. "
                                 "Local models take over for a few minutes, then "
                                 "the cloud brain comes back."))
        else:
            state.update(label="Daily limit reached",
                         detail=(f"All {len(rows)} free provider(s) are spent "
                                 f"today. Local models take over until midnight; "
                                 f"the chain refills itself tomorrow."))
        return state

    first = ready[0]
    used = (f"{first['requests']}/{first['limit']} today"
            if first["limit"] > 0 else f"{first['requests']} calls today")
    if len(ready) > 1:
        backup_text = f" {len(ready) - 1} more free provider(s) on standby if it runs out."
    else:
        backup_text = (" Add another provider's key, so running out of this "
                       "one does not end the cloud brain.")
    note = PRESETS[first["provider"]]["note"]
    state.update(label="Ready", connected=True,
                 detail=f"{first['model']} on {first['label']}, {used}."
                        f"{backup_text} {note}")
    return state


def describe():
    """One line per provider, for the CLI."""
    lines = ["Free cloud brains (OpenAI-compatible, no card required):"]
    for name, entry in PRESETS.items():
        if name != "custom":
            lines.append(f"  {name:<11} {entry['label']:<18} {entry['model']}")
            lines.append(f"  {'':<11} {entry['note']}  key: {entry['key_url']}")
    lines.append("")
    lines.append("Keys are per provider (`cloud_api_keys`) and a request that "
                 "finds one spent, paused or broken moves to the next. Set "
                 "cloud_provider for the first choice and the "
                 "cloud_brain_enabled switch to use the chain.")
    lines.append("")
    lines.append("  python -m assistant.cloud_brain --set-key groq   # save one key")
    lines.append("  python -m assistant.cloud_brain --test groq     # check that key")
    lines.append("  python -m assistant.cloud_brain --test         # one call, whole chain")
    lines.append("  python -m assistant.cloud_brain --test-vision groq  # check its vision model")
    lines.append(f"chain: {chain_summary() or 'none - no keys stored'}")
    return "\n".join(lines)


if __name__ == "__main__":
    raise SystemExit(main())
