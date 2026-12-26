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
import random
import re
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
        "model": "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
        "fast_model": "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
        "smart_model": "nvidia/nemotron-3.5-super-vl-120b-a12b",
        "code_model": "nvidia/nemotron-3.5-super-vl-120b-a12b",
        "free_models": (
            "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
            "nvidia/nemotron-3.5-super-vl-120b-a12b",
        ),
        "model_meta": {
            "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning": {
                "context_window": 256000, "max_output": 8192, "vision": False, "tools": True, "reasoning": True,
            },
            "nvidia/nemotron-3.5-super-vl-120b-a12b": {
                "context_window": 1000000, "max_output": 8192, "vision": False, "tools": True, "reasoning": True,
            },
        },
        "daily_limit": 100,
        "rpm_limit": 40,
        "context_window": 256000,
        "reset_tz": "local",
        "privacy": "trial_may_improve_models",
        "capabilities": ("chat", "tools", "reasoning", "code", "planning", "json", "long_context"),
        "key_url": "https://build.nvidia.com",
        "note": "Free prototyping tier (~40 RPM). Trial logs may improve models; no private/PII data. (meta/llama-3.3-70b-instruct retired 2026-08-26.)",
    },
    "zai": {
        "label": "Z.AI",
        "base_url": "https://api.z.ai/api/paas/v4",
        "model": "glm-4.7-flash",
        "fast_model": "glm-4.5-flash",
        "smart_model": "glm-4.7-flash",
        "code_model": "glm-4.7-flash",
        "vision_model": "glm-4.6v-flash",
        "free_models": ("glm-4.7-flash", "glm-4.5-flash", "glm-4.6v-flash"),
        "model_meta": {
            "glm-4.7-flash": {"context_window": 200000, "max_output": 128000, "vision": False, "tools": True, "reasoning": True},
            "glm-4.5-flash": {"context_window": 128000, "max_output": 98304, "vision": False, "tools": True, "reasoning": True},
            "glm-4.6v-flash": {"context_window": 128000, "max_output": 32768, "vision": True, "tools": True, "reasoning": True},
        },
        "daily_limit": 300,
        "max_concurrency": 1,
        "context_window": 200000,
        "reset_tz": "UTC",
        "privacy": "no_train_ephemeral",
        "capabilities": ("chat", "tools", "reasoning", "code", "planning", "json", "vision", "long_context"),
        "key_url": "https://z.ai/manage-apikey/apikey-list",
        "note": "Published $0 models: glm-4.7-flash, glm-4.5-flash, glm-4.6v-flash. No published RPM/TPM; local concurrency=1.",
    },
    "cloudflare": {
        "label": "Cloudflare Workers AI",
        "base_url": "https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1",
        "model": "@cf/openai/gpt-oss-120b",
        "fast_model": "@cf/ibm-granite/granite-4.0-h-micro",
        "reasoning_model": "@cf/openai/gpt-oss-20b",
        "smart_model": "@cf/openai/gpt-oss-120b",
        "code_model": "@cf/openai/gpt-oss-120b",
        "vision_model": "@cf/meta/llama-4-scout-17b-16e-instruct",
        "free_models": (
            "@cf/ibm-granite/granite-4.0-h-micro",
            "@cf/openai/gpt-oss-20b",
            "@cf/openai/gpt-oss-120b",
            "@cf/meta/llama-3.3-70b-instruct-fp8-fast",
            "@cf/meta/llama-4-scout-17b-16e-instruct",
            "@cf/mistralai/mistral-small-3.1-24b-instruct",
            "@cf/qwen/qwen2.5-coder-32b-instruct",
        ),
        "model_meta": {
            "@cf/ibm-granite/granite-4.0-h-micro": {"context_window": 131000, "max_output": 4096, "vision": False, "tools": True, "reasoning": False},
            "@cf/openai/gpt-oss-20b": {"context_window": 128000, "max_output": 8192, "vision": False, "tools": True, "reasoning": True},
            "@cf/openai/gpt-oss-120b": {"context_window": 128000, "max_output": 8192, "vision": False, "tools": True, "reasoning": True},
            "@cf/meta/llama-3.3-70b-instruct-fp8-fast": {"context_window": 24000, "max_output": 4096, "vision": False, "tools": True, "reasoning": True},
            "@cf/meta/llama-4-scout-17b-16e-instruct": {"context_window": 131000, "max_output": 4096, "vision": True, "tools": True, "reasoning": False},
            "@cf/mistralai/mistral-small-3.1-24b-instruct": {"context_window": 128000, "max_output": 4096, "vision": False, "tools": True, "reasoning": False},
            "@cf/qwen/qwen2.5-coder-32b-instruct": {"context_window": 32768, "max_output": 4096, "vision": False, "tools": False, "reasoning": False},
        },
        "daily_limit": 120,
        "daily_neuron_limit": 10000,
        "context_window": 128000,
        "reset_tz": "UTC",
        "privacy": "zdr_no_train",
        "capabilities": ("chat", "tools", "reasoning", "code", "json", "vision", "long_context"),
        "key_url": "https://dash.cloudflare.com/profile/api-tokens",
        "note": "10,000 free Neurons/day (00:00 UTC reset). Requires cloudflare_account_id. Paid-only frontier models excluded.",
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
_in_flight: dict[str, int] = {}
_CLOUDFLARE_ACCOUNT_RE = re.compile(r"^[0-9a-fA-F]{32}$")
_CONTEXT_OVERFLOW_MARKERS = (
    "context length", "maximum context", "too many tokens", "token limit",
    "context_length_exceeded", "prompt is too long", "exceeds the maximum",
)
_INVALID_MODEL_MARKERS = (
    "model not found", "does not exist", "invalid model", "unknown model",
    "no such model", "decommissioned", "retired", "model_not_found",
)
_RETRYABLE_HTTP_CODES = frozenset({500, 502, 503, 504})
_TRIAL_PRIVACY_TIERS = frozenset({"trial_may_improve_models"})
_PRIVACY_RANK = {
    "zdr_no_train": 0.0,
    "no_train_ephemeral": 0.25,
    "free_tier_unspecified": 1.5,
    "trial_may_improve_models": 4.0,
}

# Canonical 9-state provider health model.
HEALTH_NOT_CONFIGURED = "NOT_CONFIGURED"
HEALTH_UNVERIFIED = "UNVERIFIED"
HEALTH_HEALTHY = "HEALTHY"
HEALTH_RATE_LIMITED = "RATE_LIMITED"
HEALTH_TEMPORARILY_UNAVAILABLE = "TEMPORARILY_UNAVAILABLE"
HEALTH_AUTH_FAILED = "AUTH_FAILED"
HEALTH_QUOTA_EXHAUSTED = "QUOTA_EXHAUSTED"
HEALTH_MODEL_UNAVAILABLE = "MODEL_UNAVAILABLE"
HEALTH_DISABLED = "DISABLED"

_ZAI_RATE_CODES = frozenset({"1302"})
_ZAI_OVERLOAD_CODES = frozenset({"1305"})
_ZAI_QUOTA_CODES = frozenset({"1110", "1111", "1112", "1113", "1308", "1309", "1310"})
_ZAI_AUTH_CODES = frozenset({"1000", "1001", "1002", "1003", "1004"})
_ZAI_MODEL_CODES = frozenset({"1211", "1214"})
_ZAI_POLICY_CODES = frozenset({"1301"})
_MAX_FALLBACK_CANDIDATES = 6


def attempt_budget_for(tier: int, workload: str = "foreground") -> int:
    """Shared per-call hosted attempt cap across retries + fallbacks combined."""
    if str(workload or "foreground").strip().lower() == "background":
        return 1
    if int(tier) <= 1:
        return 2
    return 3


def _outbound_payload_blocked(messages, provider: str) -> str:
    """Recheck outbound payload eligibility immediately before HTTP dispatch."""
    try:
        from assistant.model_selection import (
            _extract_message_texts,
            _text_has_privacy_context,
            _text_is_local_only_sensitive,
        )
        texts, has_img = _extract_message_texts(messages)
        for chunk in texts:
            reason = _text_is_local_only_sensitive(chunk)
            if reason:
                return reason
        allow_personal = bool(_setting("cloud_allow_personal_context", False))
        if not allow_personal:
            for chunk in texts:
                ctx_reason = _text_has_privacy_context(chunk)
                if ctx_reason and ctx_reason != "context:on my screen":
                    return ctx_reason
        if (has_img or any(_text_has_privacy_context(chunk) for chunk in texts)) and (
            _provider_privacy(provider) in _TRIAL_PRIVACY_TIERS
            and not bool(_setting("cloud_allow_private_to_trial_providers", False))
        ):
            return "trial_provider_blocked"
        return ""
    except Exception:
        return "privacy_recheck_error"
_CF_AUTH_CODES = frozenset({"10000", "9109", "6003", "6111"})
_CF_MODEL_CODES = frozenset({"7000", "7003", "5007"})
_CF_QUOTA_CODES = frozenset({"4006"})
_BEARER_REDACT_RE = re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-+/=]{8,}")
_KEY_TOKEN_RE = re.compile(r"\b(?:nvapi|gsk|sk|cfut|cfat)-[A-Za-z0-9._\-]{8,}\b")


def _sanitize_error_text(text: str, extra_secrets=()) -> str:
    """Redact credentials, Bearer headers, and token patterns before storing/printing."""
    out = str(text or "").strip()
    if not out:
        return ""
    candidates = list(extra_secrets or ())
    try:
        candidates.extend(keys().values())
    except Exception:
        logger.debug("Could not fetch keys while sanitizing error.", exc_info=True)
    for secret in candidates:
        s = str(secret or "").strip()
        if len(s) >= 8:
            out = out.replace(s, "[REDACTED]")
    out = _BEARER_REDACT_RE.sub(r"\1[REDACTED]", out)
    out = _KEY_TOKEN_RE.sub("[REDACTED]", out)
    return out[:300]


def _extract_provider_error(provider: str, http_code: int | None, detail: str) -> dict:
    """Parse sanitized internal code, message, and canonical health state."""
    pname = str(provider or "").strip().lower()
    raw = str(detail or "").strip()
    internal_code = ""
    message = ""
    try:
        parsed = json.loads(raw) if raw.startswith("{") else None
    except ValueError:
        parsed = None
    if isinstance(parsed, dict):
        if isinstance(parsed.get("error"), dict):
            err = parsed["error"]
            internal_code = str(err.get("code") or "").strip()
            message = str(err.get("message") or "").strip()
        elif isinstance(parsed.get("errors"), list) and parsed["errors"]:
            first = parsed["errors"][0] if isinstance(parsed["errors"][0], dict) else {}
            internal_code = str(first.get("code") or "").strip()
            message = str(first.get("message") or "").strip()
        elif parsed.get("message"):
            message = str(parsed.get("message") or "").strip()
    if not message:
        message = raw
    message = _sanitize_error_text(message)
    low = message.lower()

    if pname == "zai":
        if internal_code in _ZAI_OVERLOAD_CODES:
            return {"health": HEALTH_TEMPORARILY_UNAVAILABLE, "internal_code": internal_code,
                    "message": message or "The service is temporarily overloaded."}
        if internal_code in _ZAI_RATE_CODES:
            return {"health": HEALTH_RATE_LIMITED, "internal_code": internal_code,
                    "message": message or "Rate limit reached; reduce concurrent requests."}
        if internal_code in _ZAI_QUOTA_CODES or any(m in low for m in ("insufficient balance", "quota", "no resource package")):
            return {"health": HEALTH_QUOTA_EXHAUSTED, "internal_code": internal_code,
                    "message": message or "Insufficient balance or quota exhausted."}
        if internal_code in _ZAI_AUTH_CODES or http_code in (401, 403):
            return {"health": HEALTH_AUTH_FAILED, "internal_code": internal_code,
                    "message": message or "Authentication failed."}
        if internal_code in _ZAI_POLICY_CODES:
            return {"health": HEALTH_HEALTHY, "internal_code": internal_code,
                    "message": message or "Request rejected by provider content filter.",
                    "policy_rejected": True}
        if internal_code in _ZAI_MODEL_CODES or _is_invalid_model(http_code or 0, raw):
            return {"health": HEALTH_MODEL_UNAVAILABLE, "internal_code": internal_code,
                    "message": message or "Model unavailable."}

    if pname == "cloudflare":
        if http_code in (401, 403) or (internal_code in _CF_AUTH_CODES and http_code != 405):
            return {"health": HEALTH_AUTH_FAILED, "internal_code": internal_code,
                    "message": (message or "Authentication error") + " (verify token has Workers AI permission and Account Resources include cloudflare_account_id)"}
        if internal_code in _CF_QUOTA_CODES or any(m in low for m in ("daily limit", "neuron", "quota")):
            return {"health": HEALTH_QUOTA_EXHAUSTED, "internal_code": internal_code,
                    "message": message or "Daily Neuron quota exhausted."}
        if internal_code in _CF_MODEL_CODES or http_code == 404:
            return {"health": HEALTH_MODEL_UNAVAILABLE, "internal_code": internal_code,
                    "message": message or "Model unavailable."}

    if http_code == 410:
        return {"health": HEALTH_MODEL_UNAVAILABLE, "internal_code": internal_code or "410",
                "message": (message or "Model permanently retired (HTTP 410 Gone)."), "retired": True}
    if http_code in (401, 403):
        return {"health": HEALTH_AUTH_FAILED, "internal_code": internal_code, "message": message}
    if http_code == 429:
        if any(m in low for m in ("insufficient", "quota", "billing", "credit", "balance", "resource package")):
            return {"health": HEALTH_QUOTA_EXHAUSTED, "internal_code": internal_code, "message": message}
        return {"health": HEALTH_RATE_LIMITED, "internal_code": internal_code, "message": message}
    if _is_invalid_model(http_code or 0, raw):
        return {"health": HEALTH_MODEL_UNAVAILABLE, "internal_code": internal_code, "message": message}
    return {"health": HEALTH_TEMPORARILY_UNAVAILABLE, "internal_code": internal_code, "message": message}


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
    if chosen.lower() == "auto":
        chosen = ""
    if not chosen:
        chosen = str(_setting("cloud_model", "") or "").strip()
        if not chosen and legacy_active():
            chosen = str(_setting("featherless_model", "") or "").strip()
    return chosen


def _is_valid_cloudflare_account_id(value) -> bool:
    return bool(_CLOUDFLARE_ACCOUNT_RE.fullmatch(str(value or "").strip()))


def _resolve_base_url(name, entry) -> str:
    raw = str(entry.get("base_url") or "").strip()
    if "{account_id}" in raw:
        account_id = str(_setting("cloudflare_account_id", "") or "").strip()
        if not _is_valid_cloudflare_account_id(account_id):
            return ""
        raw = raw.replace("{account_id}", account_id.lower())
    return raw.rstrip("/")


def _builtin_hosts() -> dict[str, str]:
    hosts = {}
    for pname, pentry in PRESETS.items():
        if pname == "custom":
            continue
        parsed = urllib.parse.urlparse(str(pentry.get("base_url") or "").replace("{account_id}", "0" * 32))
        if parsed.hostname:
            hosts[pname] = parsed.hostname.lower()
    return hosts


def _validate_endpoint_for_provider(provider: str, url: str) -> str:
    """Block bad schemes, URL userinfo, and cross-provider credential leakage."""
    text = str(url or "").strip()
    parsed = urllib.parse.urlparse(text)
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https") or not parsed.hostname:
        raise _Refused(0, f"endpoint must use http or https, got '{scheme or 'none'}'")
    if parsed.username or parsed.password:
        raise _Refused(0, "endpoint URL must not contain embedded credentials")
    pname = str(provider or "").strip().lower()
    if pname != "custom":
        if scheme != "https":
            raise _Refused(0, f"{pname} requires HTTPS")
        host = parsed.hostname.lower()
        builtin = _builtin_hosts()
        own_host = builtin.get(pname, "")
        other_hosts = {h: p for p, h in builtin.items() if p != pname}
        if host in other_hosts:
            raise _Refused(
                0,
                f"refusing to send {pname} credentials to {other_hosts[host]} endpoint ({host})",
            )
        override = str(_setting("cloud_base_url", "") or "").strip() if pname == _configured_provider() else ""
        if not override and own_host and host != own_host:
            raise _Refused(0, f"unexpected host '{host}' for provider {pname}")
    return text


def _disabled_providers() -> set[str]:
    raw = _setting("cloud_disabled_providers", [])
    if not isinstance(raw, list):
        return set()
    return {str(item).strip().lower() for item in raw if str(item or "").strip()}


def routing_mode() -> str:
    mode = str(_setting("cloud_routing_mode", "auto") or "auto").strip().lower()
    return mode if mode in ("auto", "manual", "local_only") else "auto"


def is_zero_cost_allowed(provider: str, model: str) -> bool:
    """Enforce zero-cost model allowlist when ``cloud_zero_cost_only`` is on."""
    if not bool(_setting("cloud_zero_cost_only", True)):
        return True
    pname = str(provider or "").strip().lower()
    mid = str(model or "").strip()
    if not mid:
        return False
    if pname in ("custom", "featherless"):
        return True
    entry = PRESETS.get(pname) or {}
    free_models = tuple(entry.get("free_models") or ())
    if free_models:
        if mid in free_models:
            return True
        if pname == "openrouter" and mid.endswith(":free"):
            return True
        if pname == "together" and mid.lower().endswith("-free"):
            return True
        return False
    if pname == "openrouter":
        return mid == "openrouter/free" or mid.endswith(":free")
    if pname == "together":
        return mid.lower().endswith("-free")
    # Providers whose single API key mixes free and paid models declare an
    # explicit `free_models` allowlist; unverified models stay blocked under
    # cloud_zero_cost_only=True.
    return True


def _model_meta(provider: str, model: str) -> dict:
    entry = PRESETS.get(str(provider or "").strip().lower()) or {}
    meta_map = entry.get("model_meta") or {}
    if isinstance(meta_map, dict) and model in meta_map:
        return dict(meta_map[model])
    return {
        "context_window": int(entry.get("context_window") or 32768),
        "max_output": int(entry.get("max_output_tokens") or 4096),
        "vision": bool(entry.get("vision_model") and model == entry.get("vision_model")),
        "tools": "tools" in (entry.get("capabilities") or ("tools",)),
        "reasoning": "reasoning" in (entry.get("capabilities") or ()),
    }


def _provider_privacy(provider: str) -> str:
    entry = PRESETS.get(str(provider or "").strip().lower()) or {}
    return str(entry.get("privacy") or "free_tier_unspecified")


def _provider_model_for_task(provider: str, *, tier=2, task_type="chat",
                             requires_vision=False, requires_tools=False,
                             prefer_tools_model=None) -> str:
    pname = str(provider or "").strip().lower()
    entry = PRESETS.get(pname) or PRESETS["custom"]
    overrides = _setting("cloud_provider_models", {})
    if isinstance(overrides, dict):
        override = str(overrides.get(pname) or "").strip()
        if override and not requires_vision:
            return override
    route_tools = requires_tools if prefer_tools_model is None else bool(prefer_tools_model)
    if requires_vision:
        return str(entry.get("vision_model") or (entry.get("model") if pname == "custom" else ""))
    if task_type == "code" and entry.get("code_model"):
        return str(entry["code_model"])
    if task_type == "reasoning" and not route_tools and entry.get("reasoning_model"):
        return str(entry["reasoning_model"])
    if (route_tools or task_type == "planning") and entry.get("smart_model"):
        return str(entry["smart_model"])
    if tier <= 1 and not route_tools and entry.get("fast_model"):
        return str(entry["fast_model"])
    if tier >= 2 and entry.get("smart_model"):
        return str(entry["smart_model"])
    return str(entry.get("model") or "")


def _provider_max_concurrency(provider: str) -> int:
    pname = str(provider or "").strip().lower()
    if pname == "zai":
        raw = _setting("zai_max_concurrency", 1)
        if not isinstance(raw, bool):
            try:
                return max(1, int(raw))
            except (TypeError, ValueError):
                return 1
    entry = PRESETS.get(pname) or {}
    return max(0, int(entry.get("max_concurrency") or 0))


def _acquire_slot(provider: str) -> bool:
    pname = str(provider or "").strip().lower()
    cap = _provider_max_concurrency(pname)
    with _lock:
        active = _in_flight.get(pname, 0)
        if cap > 0 and active >= cap:
            return False
        _in_flight[pname] = active + 1
        return True


def _release_slot(provider: str) -> None:
    pname = str(provider or "").strip().lower()
    with _lock:
        active = _in_flight.get(pname, 0)
        if active <= 1:
            _in_flight.pop(pname, None)
        else:
            _in_flight[pname] = active - 1


def _candidate(name, key, model=None):
    entry = PRESETS.get(name) or PRESETS["custom"]
    base = _resolve_base_url(name, entry)
    if name == _configured_provider():
        base = str(_setting("cloud_base_url", "") or "").strip() or base
    overrides = _setting("cloud_provider_models", {})
    override_model = ""
    if isinstance(overrides, dict):
        override_model = str(overrides.get(name) or "").strip()
    return {"provider": name, "entry": entry, "key": key,
            "model": model or override_model or entry["model"],
            "base": base.rstrip("/")}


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
    base = _resolve_base_url(primary, entry)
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


def _chain_entry_allowed(candidate, *, privacy_sensitive=False, requires_tools=False,
                         requires_vision=False, context_tokens=0,
                         expected_output=0, workload="foreground") -> bool:
    provider = candidate["provider"]
    model = candidate["model"]
    if provider in _disabled_providers():
        return False
    if not is_zero_cost_allowed(provider, model):
        return False
    if privacy_sensitive and _provider_privacy(provider) in _TRIAL_PRIVACY_TIERS:
        if not bool(_setting("cloud_allow_private_to_trial_providers", False)):
            return False
    meta = _model_meta(provider, model)
    if requires_vision and not meta.get("vision") and provider != "custom":
        # Allow preset vision_model entries explicitly even when custom metadata omits it.
        if model != candidate["entry"].get("vision_model"):
            return False
    if requires_tools and not meta.get("tools"):
        return False
    if context_tokens > 0 and (context_tokens + expected_output) > int(meta.get("context_window") or 32768):
        return False
    if workload == "background" and not background_budget_ok(provider):
        return False
    if provider == "cloudflare" and neuron_budget(provider) > 0:
        est_n = estimate_cloudflare_neurons(model, context_tokens, expected_output)
        nrem = neurons_remaining(provider)
        if nrem is not None and (nrem <= 0 or (est_n > 0 and est_n > nrem)):
            return False
    return True


def _candidate_score(candidate, *, tier=2, task_type="chat", requires_tools=False,
                     prefer_tools_model=None, primary=""):
    provider = candidate["provider"]
    model = candidate["model"]
    low_m = model.lower()
    metrics = provider_metrics(provider)
    meta = _model_meta(provider, model)
    caps = set(candidate["entry"].get("capabilities") or ())
    route_tools = requires_tools if prefer_tools_model is None else bool(prefer_tools_model)

    # Tier/task fit (lower is better).
    fit = 0.0
    if task_type == "vision":
        if "llama-4-scout" in low_m:
            fit -= 4.0
        elif "4.6v" in low_m:
            fit -= 3.0
    elif task_type == "code":
        if "gpt-oss-120b" in low_m or "glm-4.7" in low_m or ("coder" in low_m and (not requires_tools or meta.get("tools"))):
            fit -= 4.0
        elif "70b" in low_m or "120b" in low_m:
            fit -= 2.5
        elif "code" in caps:
            fit -= 1.0
    elif task_type == "long_context":
        fit -= min(6.0, float(meta.get("context_window") or 0) / 40000.0)
    elif task_type == "reasoning" and not route_tools:
        if "gpt-oss-20b" in low_m:
            fit -= 4.0
        elif "4.5-flash" in low_m or "nemotron-3-nano" in low_m:
            fit -= 2.5
        elif "120b" in low_m or "glm-4.7" in low_m:
            fit -= 1.5
    elif task_type == "planning" or route_tools:
        if "gpt-oss-120b" in low_m:
            fit -= 4.0
        elif "glm-4.7" in low_m or "70b" in low_m or "120b" in low_m:
            fit -= 3.0
    elif tier <= 1:
        if "micro" in low_m or "8b" in low_m or "4.5-flash" in low_m or "mini" in low_m:
            fit -= 4.0
    elif tier >= 3:
        if "gpt-oss-120b" in low_m or "glm-4.7" in low_m or "70b" in low_m or "120b" in low_m:
            fit -= 4.0
    else:
        if "gpt-oss-120b" in low_m or "glm-4.7" in low_m or "70b" in low_m or "120b" in low_m:
            fit -= 2.5

    if task_type in ("reasoning", "planning") and meta.get("reasoning"):
        fit -= 1.5

    # Privacy preference (ZDR/ephemeral ahead of unspecified ahead of trial).
    privacy_penalty = _PRIVACY_RANK.get(_provider_privacy(provider), 2) * 1.5
    # Health & latency penalties from real measured calls.
    fail_penalty = float(metrics.get("failure_rate") or 0.0) * 10.0
    latency_penalty = min(5.0, float(metrics.get("avg_latency_ms") or 0.0) / 5000.0)
    # Mild tie-breaker for user's configured primary provider among safe tiers.
    primary_bonus = -1.0 if provider == primary else 0.0
    return (fit + privacy_penalty + fail_penalty + latency_penalty + primary_bonus, provider)


def select_candidates(model=None, *, tier=2, task_type="chat", requires_tools=False,
                      requires_vision=False, context_tokens=0, expected_output=512,
                      privacy_sensitive=False, workload="foreground",
                      min_context_window=0, prefer_tools_model=None):
    """Ranked provider/model candidates honouring mode, zero-cost, privacy, and health."""
    mode = routing_mode()
    if mode == "local_only":
        return []
    primary = _primary_name()
    chosen = _chosen_model(model)
    base_chain = chain(model)
    disabled = _disabled_providers()

    candidates = []
    for cand in base_chain:
        pname = cand["provider"]
        if pname in disabled:
            continue
        target_model = chosen if (chosen and pname == primary) else (
            _provider_model_for_task(
                pname, tier=tier, task_type=task_type,
                requires_vision=requires_vision, requires_tools=requires_tools,
                prefer_tools_model=prefer_tools_model,
            ) or cand["model"]
        )
        if not target_model:
            continue
        row = dict(cand)
        row["model"] = target_model
        if min_context_window > 0:
            if int(_model_meta(pname, target_model).get("context_window") or 0) < min_context_window:
                continue
        if not _chain_entry_allowed(
            row,
            privacy_sensitive=privacy_sensitive,
            requires_tools=requires_tools,
            requires_vision=requires_vision,
            context_tokens=context_tokens,
            expected_output=expected_output,
            workload=workload,
        ) or is_model_retired(row["model"], pname):
            continue
        candidates.append(row)

    # Also allow an alternate free model on the same provider (e.g. glm-4.5-flash
    # when glm-4.7-flash is cooling down) as a fallback after its main choice.
    if not chosen and mode == "auto":
        extra = []
        seen = {(c["provider"], c["model"]) for c in candidates}
        for cand in list(candidates):
            pname = cand["provider"]
            entry = cand["entry"]
            for alt in (entry.get("smart_model"), entry.get("model"), entry.get("fast_model")):
                alt_id = str(alt or "").strip()
                if not alt_id or (pname, alt_id) in seen or is_model_retired(alt_id, pname):
                    continue
                alt_row = dict(cand)
                alt_row["model"] = alt_id
                if _chain_entry_allowed(
                    alt_row,
                    privacy_sensitive=privacy_sensitive,
                    requires_tools=requires_tools,
                    requires_vision=requires_vision,
                    context_tokens=context_tokens,
                    expected_output=expected_output,
                    workload=workload,
                ):
                    extra.append(alt_row)
                    seen.add((pname, alt_id))
        candidates.sort(
            key=lambda row: _candidate_score(
                row, tier=tier, task_type=task_type,
                requires_tools=requires_tools,
                prefer_tools_model=prefer_tools_model, primary=primary,
            )
        )
        candidates.extend(extra)
    return candidates


def look(image_b64, prompt="Describe what is on this screen."):
    """Read one picture with a hosted vision model. None means: use moondream.

    Screenshots are treated as privacy-sensitive by default so free trial
    tiers that log content for model improvement never receive them unless
    the user explicitly enables ``cloud_allow_private_to_trial_providers``.
    """
    if not enabled() or not bool(_setting("cloud_vision_enabled", True)):
        return None
    if routing_mode() == "local_only":
        return None
    data = str(image_b64 or "").strip()
    if not data:
        return None
    # Enforce privacy defense-in-depth on vision prompt before outbound dispatch.
    try:
        from assistant.model_selection import _text_is_local_only_sensitive
        if _text_is_local_only_sensitive(str(prompt or "")):
            logger.info("[VAVE] sensitive vision prompt kept local (cloud vision skipped).")
            return None
    except Exception:
        logger.warning("[VAVE] vision sensitivity check failed; failing closed to local.")
        return None
    messages = [{"role": "user", "content": [
        {"type": "text", "text": str(prompt or "Describe this image.")},
        {"type": "image_url",
         "image_url": {"url": f"data:image/jpeg;base64,{data}"}},
    ]}]
    from assistant import call_context
    origin = call_context.get_origin()
    workload = "background" if origin in ("routine", "overwatch") else "foreground"
    est_in = estimate_tokens(messages)
    out_cap = 512
    candidates = select_candidates(
        tier=4,
        task_type="vision",
        requires_vision=True,
        context_tokens=est_in,
        expected_output=out_cap,
        privacy_sensitive=True,
        workload=workload,
    )
    for candidate in candidates[:_MAX_FALLBACK_CANDIDATES]:
        provider = candidate["provider"]
        if not _ready(candidate) or model_paused(candidate["model"], provider):
            continue
        if not _acquire_slot(provider):
            continue
        try:
            rid = reserve_call(
                provider, candidate["model"],
                est_input_tokens=est_in, max_output_tokens=out_cap,
                workload=workload,
            )
            if not rid:
                continue
            reply, _tag = _call_outcome(
                candidate, messages, None, None,
                max_tokens=out_cap, reservation_id=rid, workload=workload,
            )
            text = str((reply or {}).get("content") or "").strip()
            if text:
                return text
        finally:
            _release_slot(provider)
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
    _next_reset,
    _path,
    _reject,
    _reset_key,
    _save_budget,
    _save_usage,
    _seconds,
    _today,
    background_budget_ok,
    clear_retired_models,
    daily_limit,
    estimate_cloudflare_neurons,
    estimate_tokens,
    is_model_retired,
    mark_model_retired,
    model_paused,
    neuron_budget,
    neurons_remaining,
    parse_retry_after,
    pause,
    pause_model,
    paused,
    provider_metrics,
    record_outcome,
    record_request,
    refund_request,
    release_reservation,
    remaining,
    rejection,
    rejections,
    reserve_call,
    retired_models,
    rpm_ok,
    settle_reservation,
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
    prev = dict(rows.get(name)) if isinstance(rows.get(name), dict) else {}
    ok = bool(result.get("ok"))
    detail = _sanitize_error_text(str(result.get("detail") or ""))
    row = {
        "ok": ok,
        "at": time.time(),
        "detail": detail[:300],
        "model": str(result.get("model") or ""),
        "vision": bool(result.get("vision")),
        "inference_ok": ok,
        "health": str(result.get("health") or (HEALTH_HEALTHY if ok else HEALTH_TEMPORARILY_UNAVAILABLE)),
        "http_code": result.get("code"),
        "internal_code": str(result.get("internal_code") or "")[:32],
    }
    if prev.get("discovered_at"):
        row["discovered_at"] = prev["discovered_at"]
        row["discovered_count"] = prev.get("discovered_count", 0)
        row["discovered_allowed"] = prev.get("discovered_allowed", 0)
        row["discovered_ok"] = prev.get("discovered_ok", False)
        row["discovered_detail"] = prev.get("discovered_detail", "")
    rows[name] = row
    raw = _load_usage()
    raw["checks"] = rows
    _save_usage(raw)


def _record_discovery(provider, *, count: int, allowed: int, detail: str = "", ok: bool = True):
    """Record model discovery metadata without implying inference health."""
    name = str(provider or provider_name()).strip().lower()
    rows = checks()
    prev = dict(rows.get(name)) if isinstance(rows.get(name), dict) else {}
    prev["discovered_at"] = time.time()
    prev["discovered_ok"] = bool(ok)
    prev["discovered_count"] = int(count)
    prev["discovered_allowed"] = int(allowed)
    prev["discovered_detail"] = _sanitize_error_text(detail)[:240]
    rows[name] = prev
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
    if provider in _disabled_providers():
        return False
    if not candidate["base"] or not candidate["model"]:
        return False
    if not candidate["key"] and provider != "custom":
        return False
    if rejection(provider):
        return False
    if _budget(provider)["paused_until"] > time.time():
        return False
    if model_paused(candidate["model"], provider):
        return False
    if is_model_retired(candidate["model"], provider):
        return False
    if not rpm_ok(provider):
        return False
    nb = neuron_budget(provider)
    if nb > 0:
        nrem = neurons_remaining(provider)
        if nrem is not None and nrem <= 0:
            return False
    limit = daily_limit(provider)
    return limit <= 0 or _budget(provider)["requests"] < limit


def available(provider=None):
    """Ready to answer: switched on, keyed, inside budget and not paused."""
    if not enabled() or routing_mode() == "local_only":
        return False
    candidates = chain()
    if provider:
        return any(c["provider"] == str(provider).strip().lower()
                   and _ready(c) for c in candidates)
    return any(_ready(c) for c in candidates)


def _reserve_one(candidate, *, est_input_tokens: int = 0,
                 max_output_tokens: int = 0, workload: str = "foreground") -> bool:
    """Claim one request (and optional Neuron hold) from that provider's budget."""
    rid = reserve_call(
        candidate["provider"],
        candidate.get("model", ""),
        est_input_tokens=est_input_tokens,
        max_output_tokens=max_output_tokens,
        workload=workload,
    )
    return bool(rid)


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
    """A provider answered with an HTTP error; headers and body are preserved."""

    def __init__(self, code, detail="", headers=None):
        super().__init__(f"{code} {detail}".strip())
        self.code = code
        self.detail = detail
        self.headers = headers or {}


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


def _extract_quota_headers(headers) -> dict:
    """Capture provider-reported rate-limit headers when present (never invent)."""
    if not headers or not hasattr(headers, "get"):
        return {}
    out = {}
    for key in (
        "x-ratelimit-remaining-requests",
        "x-ratelimit-remaining-tokens",
        "x-ratelimit-limit-requests",
        "x-ratelimit-reset-requests",
    ):
        val = headers.get(key)
        if val is not None and str(val).strip():
            norm = key.replace("x-ratelimit-", "").replace("-", "_")
            out[norm] = str(val).strip()[:64]
    return out


def _post_with_headers(candidate, payload, timeout=None):
    """POST one chat request and return ``(decoded_body, response_headers)``."""
    base_url = _validate_endpoint_for_provider(candidate.get("provider", ""), candidate["base"])
    headers = {"Content-Type": "application/json"}
    if candidate["key"]:
        headers["Authorization"] = f"Bearer {candidate['key']}"
    request = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions",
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
            raw_headers = getattr(response, "headers", None) or {}
            body = json.loads(response.read().decode("utf-8"))
            return body, raw_headers
    except urllib.error.HTTPError as error:
        detail = ""
        try:
            detail = error.read().decode("utf-8", "replace").strip()[:400]
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)
        raise _Refused(error.code, detail, getattr(error, "headers", None) or {}) from None


def _post(candidate, payload, timeout=None):
    """POST one chat request and hand back the decoded body."""
    body, _headers = _post_with_headers(candidate, payload, timeout=timeout)
    return body


def _is_context_overflow(code: int, detail: str) -> bool:
    if code == 413:
        return True
    low = str(detail or "").lower()
    return code == 400 and any(marker in low for marker in _CONTEXT_OVERFLOW_MARKERS)


def _is_invalid_model(code: int, detail: str) -> bool:
    if code == 404:
        return True
    low = str(detail or "").lower()
    return code == 400 and any(marker in low for marker in _INVALID_MODEL_MARKERS)


def _zai_error_code(detail: str) -> str:
    text = str(detail or "")
    for code in ("1302", "1305"):
        if f'"{code}"' in text or f": {code}" in text or f":{code}" in text:
            return code
    return ""


def _default_max_output(tier: int, offered) -> int:
    if offered:
        return 1536 if tier <= 2 else 4096
    if tier <= 1:
        return 768
    if tier == 2:
        return 2048
    return 4096


def _backoff_sleep(attempt: int, retry_after_s: float | None = None) -> None:
    if retry_after_s is not None:
        delay = min(10.0, max(0.25, retry_after_s))
    else:
        delay = min(8.0, (0.5 * (2 ** attempt)) + random.uniform(0.05, 0.35))
    time.sleep(delay)


def _call_outcome(candidate, messages, offered, timeout, model=None, max_tokens=None,
                  reservation_id=None, workload="foreground", max_attempts=None):
    """Execute one provider attempt with bounded transient retries and reservations.

    Returns ``(message_or_none, status_tag)`` where ``status_tag`` is one of:
    ``"ok"``, ``"context_overflow"``, ``"rate_limited"``, ``"auth"``,
    ``"invalid_model"``, ``"retryable"``, ``"bad_response"``, ``"cancelled"``.
    """
    from assistant import call_context

    provider = candidate["provider"]
    target_model = candidate["model"]
    label = candidate["entry"]["label"]
    est_in = estimate_tokens(messages, offered)
    out_cap = int(max_tokens) if (max_tokens and int(max_tokens) > 0) else 0
    payload = {
        "model": target_model,
        "messages": messages,
        "stream": False,
        "temperature": _number("llm_tool_temperature" if offered else "llm_chat_temperature",
                               0.1 if offered else 0.7),
    }
    if out_cap > 0:
        payload["max_tokens"] = out_cap
    if offered:
        payload["tools"] = offered
        payload["tool_choice"] = "auto"

    if provider == "zai" and out_cap and out_cap <= 1024 and not offered:
        payload["thinking"] = {"type": "disabled"}
    if provider == "cloudflare" and "gpt-oss" in target_model:
        payload["reasoning_effort"] = "low"
    if provider == "nvidia" and "nemotron" in target_model and out_cap and out_cap <= 1024 and not offered:
        payload["chat_template_kwargs"] = {"enable_thinking": False}

    max_retries = max(0, min(5, int(_number("cloud_max_retries", 2))))
    if max_attempts is not None:
        max_retries = max(0, min(max_retries, int(max_attempts) - 1))
    started = time.monotonic()
    body = None
    headers = {}
    last_tag = "retryable"
    active_rid = reservation_id
    attempts_used = 0

    for attempt in range(max_retries + 1):
        try:
            call_context.check_cancelled()
        except call_context.Cancelled:
            if active_rid:
                release_reservation(provider, active_rid)
            elif attempt == 0:
                refund_request(provider)
            return None, "cancelled"

        # Recheck outbound payload eligibility immediately before every send.
        block_reason = _outbound_payload_blocked(payload["messages"], provider)
        if block_reason:
            logger.info("[VAVE] outbound cloud dispatch blocked pre-send (%s) for %s.", block_reason, provider)
            if active_rid:
                release_reservation(provider, active_rid)
                active_rid = None
            elif attempt == 0:
                refund_request(provider)
            return None, "privacy_blocked"

        # Enforce the root request's aggregate hosted request & retry budgets
        # before every outbound attempt (reusing OrchestrationBudget).
        # Planned agent steps consume only `hosted_requests`; retries of the
        # same failed operation consume both `hosted_requests` and `hosted_retries`.
        if attempt > 0 and not call_context.consume("hosted_retries"):
            logger.info("[VAVE] root request hosted-retry budget exhausted for %s.", provider)
            if active_rid:
                release_reservation(provider, active_rid)
                active_rid = None
            return None, "root_retry_budget_exhausted"
        if not call_context.consume("hosted_requests"):
            logger.info("[VAVE] root request hosted-request budget exhausted for %s.", provider)
            if active_rid:
                release_reservation(provider, active_rid)
                active_rid = None
            elif attempt == 0:
                refund_request(provider)
            return None, "root_budget_exhausted"

        if attempt > 0:
            active_rid = reserve_call(
                provider, target_model,
                est_input_tokens=est_in, max_output_tokens=out_cap,
                workload=workload,
            )
            if not active_rid:
                logger.info("[VAVE] %s budget/RPM reached before retry %d; failing over.",
                            label, attempt)
                return None, "rate_limited"

        attempts_used += 1
        try:
            body, headers = _post_with_headers(candidate, payload, timeout)
            break
        except _Refused as error:
            elapsed = time.monotonic() - started
            parsed_err = _extract_provider_error(provider, error.code, error.detail)
            err_health = parsed_err["health"]
            internal_code = parsed_err["internal_code"]
            clean_msg = parsed_err["message"]
            quota_hdrs = _extract_quota_headers(error.headers)
            if err_health == HEALTH_QUOTA_EXHAUSTED:
                pause(min(3600, max(300, _number("cloud_pause_seconds", 60) * 5)), provider)
                settle_reservation(
                    provider, active_rid, target_model, ok=False, uncertain=False,
                    latency_seconds=elapsed, error_code=error.code,
                    internal_code=internal_code, health_state=HEALTH_QUOTA_EXHAUSTED,
                    error_detail=clean_msg, reported_quota=quota_hdrs,
                )
                active_rid = None
                logger.info("[VAVE] %s quota exhausted (%s/%s): %s",
                            label, error.code, internal_code or "-", clean_msg)
                return None, "rate_limited"
            if error.code == 429 and err_health == HEALTH_RATE_LIMITED:
                wait_s = parse_retry_after(error.headers, _number("cloud_pause_seconds", 60))
                pause(wait_s, provider)
                settle_reservation(
                    provider, active_rid, target_model, ok=False, uncertain=False,
                    latency_seconds=elapsed, error_code=error.code,
                    internal_code=internal_code, health_state=HEALTH_RATE_LIMITED,
                    error_detail=clean_msg, rate_limited=True, reported_quota=quota_hdrs,
                )
                active_rid = None
                logger.info("[VAVE] %s rate-limited (%s/%s); pausing %ss and moving on.",
                            label, error.code, internal_code or "-", wait_s)
                return None, "rate_limited"
            if error.code in (401, 403) or err_health == HEALTH_AUTH_FAILED:
                _reject(provider, error.code)
                settle_reservation(
                    provider, active_rid, target_model, ok=False, uncertain=False,
                    latency_seconds=elapsed, error_code=error.code,
                    internal_code=internal_code, health_state=HEALTH_AUTH_FAILED,
                    error_detail=clean_msg, reported_quota=quota_hdrs,
                )
                active_rid = None
                logger.info("[VAVE] %s rejected credentials (%s/%s); skipping until replaced.",
                            label, error.code, internal_code or "-")
                return None, "auth"
            if _is_context_overflow(error.code, error.detail):
                settle_reservation(
                    provider, active_rid, target_model, ok=False, uncertain=False,
                    latency_seconds=elapsed, error_code=error.code,
                    internal_code=internal_code, error_detail=clean_msg,
                    reported_quota=quota_hdrs,
                )
                active_rid = None
                logger.info("[VAVE] %s context overflow (%s); routing to larger window.",
                            label, error.code)
                return None, "context_overflow"
            if error.code == 410 or parsed_err.get("retired"):
                mark_model_retired(target_model, clean_msg, provider=provider, code=410)
                settle_reservation(
                    provider, active_rid, target_model, ok=False, uncertain=False,
                    latency_seconds=elapsed, error_code=410,
                    internal_code=internal_code or "410",
                    health_state=HEALTH_MODEL_UNAVAILABLE,
                    error_detail=clean_msg, reported_quota=quota_hdrs,
                )
                active_rid = None
                logger.info("[VAVE] %s model %s permanently retired (410); will not retry.",
                            label, target_model)
                return None, "invalid_model"
            if parsed_err.get("policy_rejected"):
                settle_reservation(
                    provider, active_rid, target_model, ok=False, uncertain=False,
                    latency_seconds=elapsed, error_code=error.code,
                    internal_code=internal_code, error_detail=clean_msg,
                    reported_quota=quota_hdrs,
                )
                active_rid = None
                logger.info("[VAVE] %s rejected request under content policy (%s/%s); not retrying.",
                            label, error.code, internal_code or "-")
                return None, "policy_rejected"
            if err_health == HEALTH_MODEL_UNAVAILABLE or _is_invalid_model(error.code, error.detail):
                pause_model(target_model, 600, provider)
                settle_reservation(
                    provider, active_rid, target_model, ok=False, uncertain=False,
                    latency_seconds=elapsed, error_code=error.code,
                    internal_code=internal_code, health_state=HEALTH_MODEL_UNAVAILABLE,
                    error_detail=clean_msg, reported_quota=quota_hdrs,
                )
                active_rid = None
                logger.info("[VAVE] %s model %s invalid/unavailable (%s/%s); cooling model down.",
                            label, target_model, error.code, internal_code or "-")
                return None, "invalid_model"
            if error.code in _RETRYABLE_HTTP_CODES or internal_code in _ZAI_OVERLOAD_CODES:
                effective_retries = 0 if (internal_code in _ZAI_OVERLOAD_CODES and max_attempts is not None and int(max_attempts) <= 2) else (min(max_retries, 1) if internal_code in _ZAI_OVERLOAD_CODES else max_retries)
                if attempt < effective_retries:
                    settle_reservation(
                        provider, active_rid, target_model, ok=False, uncertain=False,
                        latency_seconds=elapsed, error_code=error.code,
                        internal_code=internal_code,
                        health_state=HEALTH_TEMPORARILY_UNAVAILABLE,
                        error_detail=clean_msg, reported_quota=quota_hdrs,
                    )
                    active_rid = None
                    logger.info("[VAVE] %s transient error (%s/%s); retry %d/%d.",
                                label, error.code, internal_code or "-", attempt + 1, effective_retries)
                    _backoff_sleep(attempt)
                    continue
                if internal_code in _ZAI_OVERLOAD_CODES:
                    pause_model(target_model, 90, provider)
                else:
                    pause(min(60, _number("cloud_pause_seconds", 60)), provider)
                settle_reservation(
                    provider, active_rid, target_model, ok=False, uncertain=False,
                    latency_seconds=elapsed, error_code=error.code,
                    internal_code=internal_code, health_state=HEALTH_TEMPORARILY_UNAVAILABLE,
                    error_detail=clean_msg, reported_quota=quota_hdrs,
                )
                active_rid = None
                return None, "retryable"
            # error.code == 0 indicates local endpoint validation refusal before send.
            if error.code == 0 and active_rid:
                release_reservation(provider, active_rid)
                active_rid = None
            else:
                settle_reservation(
                    provider, active_rid, target_model, ok=False, uncertain=False,
                    latency_seconds=elapsed, error_code=error.code,
                    internal_code=internal_code, health_state=err_health,
                    error_detail=clean_msg, reported_quota=quota_hdrs,
                )
                active_rid = None
            logger.info("[VAVE] %s returned %s: %s", label, error.code, clean_msg)
            return None, "bad_response"
        except (TimeoutError, OSError, urllib.error.URLError) as error:
            clean_err = _sanitize_error_text(str(error))
            is_timeout = isinstance(error, TimeoutError) or "timed out" in clean_err.lower()
            elapsed = time.monotonic() - started
            # Bytes may already have reached the provider: mark uncertain so
            # reserved Neurons are NOT auto-refunded.
            settle_reservation(
                provider, active_rid, target_model, ok=False, uncertain=is_timeout,
                latency_seconds=elapsed, health_state=HEALTH_TEMPORARILY_UNAVAILABLE,
                error_detail=clean_err, timeout=is_timeout,
            )
            active_rid = None
            if attempt < max_retries:
                logger.info("[VAVE] %s transport error (%s); retry %d/%d.",
                            label, clean_err, attempt + 1, max_retries)
                _backoff_sleep(attempt)
                continue
            logger.info("[VAVE] %s unreachable: %s", label, clean_err)
            return None, "retryable"
        except Exception as error:
            clean_err = _sanitize_error_text(str(error))
            elapsed = time.monotonic() - started
            settle_reservation(
                provider, active_rid, target_model, ok=False, uncertain=True,
                latency_seconds=elapsed, error_detail=clean_err,
            )
            active_rid = None
            logger.info("[VAVE] %s failed: %s", label, clean_err)
            return None, "bad_response"

    elapsed = time.monotonic() - started
    quota_hdrs = _extract_quota_headers(headers)
    try:
        choices = body.get("choices") or []
        usage_payload = body.get("usage") if isinstance(body.get("usage"), dict) else None
        for choice in choices:
            finish_reason = str((choice or {}).get("finish_reason") or "").lower()
            message = _normalise((choice or {}).get("message"))
            if message.get("content") or message.get("tool_calls"):
                if finish_reason == "length":
                    logger.info("[VAVE] %s response truncated (finish_reason=length).", label)
                est_out = estimate_tokens([message])
                settle_reservation(
                    provider, active_rid, target_model, ok=True,
                    latency_seconds=elapsed, usage_payload=usage_payload,
                    estimated_in=est_in, estimated_out=est_out,
                    reported_quota=quota_hdrs,
                )
                active_rid = None
                try:
                    from assistant import model_stats
                    model_stats.record(str(model or target_model), elapsed, ok=True)
                except Exception:
                    logger.debug("Best-effort step failed; continuing.", exc_info=True)
                return message, "ok"
        last_tag = "bad_response"
    except AttributeError:
        logger.info("[VAVE] %s sent an unexpected body: %s", label, str(body)[:200])
        last_tag = "bad_response"

    settle_reservation(
        provider, active_rid, target_model, ok=False, uncertain=True,
        latency_seconds=elapsed, error_detail="empty or malformed completion body",
        reported_quota=quota_hdrs,
    )
    try:
        from assistant import model_stats
        model_stats.record(str(model or target_model), elapsed, ok=False)
    except Exception:
        logger.debug("Best-effort step failed; continuing.", exc_info=True)
    return None, last_tag


def _call(candidate, messages, offered, timeout, model=None, max_tokens=None):
    """One provider's turn. None means it failed and the chain moves on."""
    message, _tag = _call_outcome(
        candidate, messages, offered, timeout, model=model, max_tokens=max_tokens
    )
    return message


def _latest_user_text(messages) -> str:
    for msg in reversed(messages or ()):
        if isinstance(msg, dict) and msg.get("role") == "user":
            content = msg.get("content")
            if isinstance(content, list):
                return " ".join(
                    str(part.get("text") or "") for part in content
                    if isinstance(part, dict) and part.get("type") == "text"
                )
            return str(content or "")
    return ""


def _resolve_offered_tools(messages, tools):
    if tools is False:
        return None
    if tools is not None:
        return tools
    query = _latest_user_text(messages)
    if query:
        try:
            from assistant.tool_registry import select_tools
            scoped = select_tools(query)
            return scoped if scoped else None
        except Exception:
            logger.debug("Scoped tool selection failed; falling back.", exc_info=True)
    from assistant.ai_brain import LLM_TOOLS
    return LLM_TOOLS


def complete(messages, tools=None, model=None, timeout=None, *,
             tier=2, task_type="chat", privacy_sensitive=False,
             workload="foreground", max_tokens=None, requires_vision=False,
             local_only_sensitive=False, prefer_tools_model=None):
    """One chat call, walking the ranked chain. None means: use the local model."""
    if local_only_sensitive:
        logger.info("[VAVE] sensitive request kept on local Ollama (cloud skipped).")
        return None
    from assistant import call_context
    if not enabled() or routing_mode() == "local_only":
        logger.info("[VAVE] free cloud brain not used this turn: %s",
                    status()["detail"])
        return None

    # Defense-in-depth privacy check for direct cloud_brain.complete() callers.
    try:
        from assistant.model_selection import (
            _extract_message_texts,
            _text_has_privacy_context,
            _text_is_local_only_sensitive,
        )
        texts, has_img = _extract_message_texts(messages)
        allow_personal = bool(_setting("cloud_allow_personal_context", False))
        if any(_text_is_local_only_sensitive(chunk) for chunk in texts):
            logger.info("[VAVE] sensitive message context kept on local Ollama (cloud skipped).")
            return None
        if not allow_personal:
            for chunk in texts:
                ctx_reason = _text_has_privacy_context(chunk)
                if ctx_reason and ctx_reason != "context:on my screen":
                    logger.info("[VAVE] personal context (%s) kept local (cloud skipped).", ctx_reason)
                    return None
        if has_img or any(_text_has_privacy_context(chunk) for chunk in texts):
            privacy_sensitive = True
    except Exception:
        logger.warning("[VAVE] privacy check failed inside cloud_brain.complete; failing closed to local.")
        return None

    offered = _resolve_offered_tools(messages, tools)
    est_in = estimate_tokens(messages, offered)
    out_cap = int(max_tokens) if max_tokens else _default_max_output(tier, offered)
    requires_tools = bool(offered)

    candidates = select_candidates(
        model,
        tier=tier,
        task_type=task_type,
        requires_tools=requires_tools,
        requires_vision=requires_vision,
        context_tokens=est_in,
        expected_output=out_cap,
        privacy_sensitive=privacy_sensitive,
        workload=workload,
        prefer_tools_model=prefer_tools_model,
    )
    if not candidates:
        logger.info("[VAVE] free cloud brain not used this turn: %s",
                    status()["detail"])
        return None

    attempted = set()
    idx = 0
    attempts_left = attempt_budget_for(tier, workload=workload)
    had_retryable_failure = False
    while idx < len(candidates) and len(attempted) < _MAX_FALLBACK_CANDIDATES and attempts_left > 0:
        candidate = candidates[idx]
        idx += 1
        key_pair = (candidate["provider"], candidate["model"])
        if key_pair in attempted:
            continue
        provider = candidate["provider"]
        if not _ready(candidate) or model_paused(candidate["model"], provider):
            continue
        if had_retryable_failure and not call_context.consume("hosted_retries"):
            logger.info("[VAVE] root request hosted-retry budget exhausted before failover to %s.", provider)
            return None
        if not _acquire_slot(provider):
            logger.info("[VAVE] %s at max concurrency; trying next provider.",
                        candidate["entry"]["label"])
            continue
        attempted.add(key_pair)
        before_req = usage(provider)["requests"]
        try:
            rid = reserve_call(
                provider, candidate["model"],
                est_input_tokens=est_in, max_output_tokens=out_cap,
                workload=workload,
            )
            if not rid:
                continue
            reply, tag = _call_outcome(
                candidate, messages, offered, timeout, model=model,
                max_tokens=out_cap, reservation_id=rid, workload=workload,
                max_attempts=attempts_left,
            )
        finally:
            _release_slot(provider)
        spent = max(0, usage(provider)["requests"] - before_req)
        if tag == "auth" and str(workload or "foreground").strip().lower() != "background":
            # One-time permanent credential rejection skips the provider on all
            # future turns; do not strand a healthy fallback provider on turn 1.
            auth_failover_used = True
        else:
            auth_failover_used = False
        if not auth_failover_used:
            attempts_left = max(0, attempts_left - max(spent, 0))
        if reply is not None:
            return reply
        if tag in ("cancelled", "policy_rejected", "privacy_blocked",
                   "root_budget_exhausted", "root_retry_budget_exhausted"):
            return None
        if tag != "auth":
            had_retryable_failure = True
        if tag == "context_overflow":
            larger_min = int(_model_meta(provider, candidate["model"]).get("context_window") or 0) + 1
            wider = select_candidates(
                None,
                tier=max(tier, 4),
                task_type="long_context",
                requires_tools=requires_tools,
                requires_vision=requires_vision,
                context_tokens=est_in,
                expected_output=out_cap,
                privacy_sensitive=privacy_sensitive,
                workload=workload,
                min_context_window=larger_min,
            )
            candidates.extend(
                w for w in wider if (w["provider"], w["model"]) not in attempted
            )
    logger.info("[VAVE] every free cloud provider was tried and none answered: %s",
                status()["detail"])
    return None


def _http_get_json(url: str, headers: dict, *, allow_private: bool = False, timeout: int = 10) -> dict:
    req = urllib.request.Request(url, headers=headers, method="GET")

    class _Handler(_CloudRedirectHandler):
        pass
    _Handler.allow_private = allow_private
    try:
        if urllib.request.urlopen is not _STDLIB_URLOPEN:
            ctx = urllib.request.urlopen(req, timeout=timeout)
        else:
            ctx = urllib.request.build_opener(_Handler).open(req, timeout=timeout)
        with ctx as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        raw_detail = ""
        try:
            raw_detail = error.read().decode("utf-8", "replace").strip()[:400]
        except Exception:
            logger.debug("Could not read HTTP error body.", exc_info=True)
        raise _Refused(error.code, raw_detail, getattr(error, "headers", None) or {}) from None


def _discover_cloudflare_models(acct_id: str, key: str, timeout: int = 10) -> dict:
    """Provider-specific discovery using Cloudflare's paginated models/search API."""
    base_url = f"https://api.cloudflare.com/client/v4/accounts/{acct_id.lower()}/ai/models/search"
    _validate_endpoint_for_provider("cloudflare", base_url)
    headers = {"Accept": "application/json", "Authorization": f"Bearer {key}"}
    models = []
    page = 1
    max_pages = 5
    while page <= max_pages:
        url = f"{base_url}?per_page=100&page={page}"
        payload = _http_get_json(url, headers, allow_private=False, timeout=timeout)
        if not isinstance(payload, dict) or not payload.get("success", False):
            errs = payload.get("errors") if isinstance(payload, dict) else []
            raise _Refused(0, json.dumps({"errors": errs or [{"message": "Cloudflare API returned success=false"}]}))
        rows = payload.get("result") or []
        for item in rows:
            if not isinstance(item, dict):
                continue
            mid = str(item.get("name") or item.get("id") or "").strip()
            if mid:
                models.append({"id": mid, "zero_cost_allowed": is_zero_cost_allowed("cloudflare", mid)})
        info = payload.get("result_info") or {}
        total_pages = int(info.get("total_pages") or 1)
        if page >= total_pages or not rows:
            break
        page += 1
    listed_ids = {m["id"] for m in models}
    for retired_id in list(retired_models("cloudflare")):
        if retired_id in listed_ids:
            clear_retired_models("cloudflare", retired_id)
    allowed_count = sum(1 for m in models if m["zero_cost_allowed"])
    detail = f"{len(models)} model(s) listed via Cloudflare models/search ({allowed_count} allowed under zero-cost)"
    _record_discovery("cloudflare", count=len(models), allowed=allowed_count, detail=detail, ok=True)
    return {
        "ok": True,
        "provider": "cloudflare",
        "models": models,
        "endpoint": base_url,
        "documented_free_models": list(PRESETS["cloudflare"].get("free_models") or ()),
        "detail": detail,
        "note": "Model discovery does not prove inference access.",
    }


def discover_models(provider: str, timeout: int = 10) -> dict:
    """Read-only provider-aware model discovery (never sets inference health HEALTHY)."""
    name = str(provider or "").strip().lower()
    if name not in PRESETS:
        return {"ok": False, "provider": name, "models": [], "detail": f"Unknown provider: {name}"}
    entry = PRESETS[name]
    key = keys().get(name, "")
    if not key and name != "custom":
        return {"ok": False, "provider": name, "models": [], "health": HEALTH_NOT_CONFIGURED,
                "detail": f"No {entry['label']} key saved."}
    if name == "cloudflare":
        acct = str(_setting("cloudflare_account_id", "") or "").strip()
        if not _is_valid_cloudflare_account_id(acct):
            return {"ok": False, "provider": name, "models": [], "health": HEALTH_NOT_CONFIGURED,
                    "detail": "Set cloudflare_account_id (32-char hex) first."}
        try:
            return _discover_cloudflare_models(acct, key, timeout=timeout)
        except _Refused as error:
            parsed_err = _extract_provider_error(name, error.code, error.detail)
            msg = f"HTTP {error.code}" + (f" (code {parsed_err['internal_code']})" if parsed_err["internal_code"] else "") + f": {parsed_err['message']}"
            _record_discovery(name, count=0, allowed=0, detail=msg, ok=False)
            return {"ok": False, "provider": name, "models": [],
                    "code": error.code, "internal_code": parsed_err["internal_code"],
                    "health": parsed_err["health"], "detail": msg}
        except Exception as error:
            msg = _sanitize_error_text(str(error))
            _record_discovery(name, count=0, allowed=0, detail=msg, ok=False)
            return {"ok": False, "provider": name, "models": [], "detail": msg}

    base = _resolve_base_url(name, entry)
    if name == _configured_provider():
        base = str(_setting("cloud_base_url", "") or "").strip() or base
    if not base:
        return {"ok": False, "provider": name, "models": [], "detail": "No base URL configured."}
    try:
        validated = _validate_endpoint_for_provider(name, base)
    except _Refused as error:
        return {"ok": False, "provider": name, "models": [], "detail": _sanitize_error_text(error.detail)}
    headers = {"Accept": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    url = validated.rstrip("/") + "/models"
    try:
        payload = _http_get_json(url, headers, allow_private=(name == "custom"), timeout=timeout)
    except _Refused as error:
        parsed_err = _extract_provider_error(name, error.code, error.detail)
        msg = f"HTTP {error.code}" + (f" (code {parsed_err['internal_code']})" if parsed_err["internal_code"] else "") + f": {parsed_err['message']}"
        _record_discovery(name, count=0, allowed=0, detail=msg, ok=False)
        return {"ok": False, "provider": name, "models": [],
                "code": error.code, "internal_code": parsed_err["internal_code"],
                "health": parsed_err["health"], "detail": msg}
    except Exception as error:
        msg = _sanitize_error_text(str(error))
        _record_discovery(name, count=0, allowed=0, detail=msg, ok=False)
        return {"ok": False, "provider": name, "models": [], "detail": msg}

    items = payload.get("data") if isinstance(payload, dict) else []
    ids = []
    for item in items or ():
        if isinstance(item, dict) and item.get("id"):
            mid = str(item["id"])
            ids.append({"id": mid, "zero_cost_allowed": is_zero_cost_allowed(name, mid)})
    listed_ids = {m["id"] for m in ids}
    for retired_id in list(retired_models(name)):
        if retired_id in listed_ids:
            clear_retired_models(name, retired_id)
    allowed_count = sum(1 for m in ids if m["zero_cost_allowed"])
    doc_free = list(entry.get("free_models") or ())
    missing_free = [mid for mid in doc_free if all(m["id"] != mid for m in ids)]
    detail = f"{len(ids)} model(s) listed ({allowed_count} allowed under zero-cost)"
    note = "Model discovery does not prove inference access."
    if missing_free:
        note += f" Documented free model(s) omitted from /models catalog: {', '.join(missing_free)}."
    _record_discovery(name, count=len(ids), allowed=allowed_count, detail=detail, ok=True)
    return {
        "ok": True,
        "provider": name,
        "models": ids,
        "endpoint": url,
        "documented_free_models": doc_free,
        "omitted_free_models": missing_free,
        "detail": detail,
        "note": note,
    }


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


def _explain(code, detail, label, provider=""):
    """A status code (plus internal provider code) turned into actionable text."""
    parsed_err = _extract_provider_error(provider, code, detail)
    internal = parsed_err["internal_code"]
    msg = parsed_err["message"]
    health = parsed_err["health"]
    code_tag = f"{code}/{internal}" if internal else str(code)
    if health == HEALTH_AUTH_FAILED or code in (401, 403):
        extra = f" {msg}" if msg and msg.lower() not in ("unauthorized", "forbidden") else ""
        return f"{label} rejected this key ({code_tag}).{extra} Paste a current key."
    if health == HEALTH_QUOTA_EXHAUSTED:
        return f"{label} quota/balance exhausted ({code_tag}): {msg}"
    if health == HEALTH_TEMPORARILY_UNAVAILABLE and code == 429:
        return f"{label} is temporarily overloaded ({code_tag}): {msg}"
    if health == HEALTH_MODEL_UNAVAILABLE or code == 404:
        return (f"{label} model retired or unavailable ({code_tag})."
                + (f" {msg}" if msg else ""))
    if code == 429:
        return (f"{label} rate limit reached ({code_tag}). "
                f"{msg or 'Try again later.'}")
    return f"{label} returned {code_tag}." + (f" {msg}" if msg else "")


def _probe(candidate, timeout=None, messages=None):
    """One request aimed at one provider, with sanitized error details & health state."""
    provider = candidate["provider"]
    label = candidate["entry"]["label"]
    payload = {
        "model": candidate["model"],
        "messages": messages or [{"role": "user", "content": CHECK_PROMPT}],
        "stream": False,
        "temperature": 0,
    }
    if not messages:
        payload["max_tokens"] = 32
        if provider == "zai":
            payload["thinking"] = {"type": "disabled"}
        if provider == "cloudflare" and "gpt-oss" in candidate["model"]:
            payload["reasoning_effort"] = "low"
    started = time.monotonic()

    def failed(detail, code=None, internal_code="", health=HEALTH_TEMPORARILY_UNAVAILABLE):
        return {
            "ok": False,
            "detail": _sanitize_error_text(detail),
            "code": code,
            "internal_code": str(internal_code or ""),
            "health": health,
            "seconds": round(time.monotonic() - started, 1),
        }

    try:
        body = _post(candidate, payload, timeout)
    except _Refused as error:
        parsed_err = _extract_provider_error(provider, error.code, error.detail)
        return failed(
            _explain(error.code, error.detail, label, provider=provider),
            code=error.code,
            internal_code=parsed_err["internal_code"],
            health=parsed_err["health"],
        )
    except Exception as error:
        return failed(f"Could not reach {label}: {error}", health=HEALTH_TEMPORARILY_UNAVAILABLE)

    try:
        for choice in body.get("choices") or []:
            raw_msg = (choice or {}).get("message") or {}
            finish_reason = str((choice or {}).get("finish_reason") or "").lower()
            message = _normalise(raw_msg)
            text = str(message.get("content") or "").strip()
            if text:
                return {"ok": True,
                        "health": HEALTH_HEALTHY,
                        "code": 200,
                        "internal_code": "",
                        "detail": f"{label} answered: {text[:80]}",
                        "seconds": round(time.monotonic() - started, 1)}
            if finish_reason == "length" and str(raw_msg.get("reasoning_content") or "").strip():
                return failed(
                    f"{label} exhausted max_tokens on reasoning_content without emitting reply text.",
                    code=200,
                    health=HEALTH_TEMPORARILY_UNAVAILABLE,
                )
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
              "health": HEALTH_NOT_CONFIGURED,
              "seconds": 0.0, "detail": ""}
    key = keys().get(name, "")
    if not key and name != "custom":
        result["detail"] = f"No {entry['label']} key is saved yet."
        return result
    if name == "custom" and not str(_setting("cloud_base_url", "") or "").strip():
        result["detail"] = "Set cloud_base_url and cloud_model first."
        return result
    if name == "cloudflare" and not _resolve_base_url(name, entry):
        result["detail"] = "Set cloudflare_account_id (32-character hex ID) first."
        return result

    if vision:
        model = entry.get("vision_model") or (entry["model"] if name == "custom"
                                             else "")
        if not model:
            result["detail"] = (f"{entry['label']} has no vision model in this "
                                f"build. Z.AI, Groq, Google AI Studio and GitHub "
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
        clear_retired_models(name, model)
    elif outcome.get("code") == 410:
        mark_model_retired(model, outcome.get("detail") or "HTTP 410 Gone", provider=name, code=410)
    elif outcome.get("health") == HEALTH_AUTH_FAILED or outcome.get("code") in (401, 403):
        _reject(name, outcome.get("code") or 401)
    _record_check(name, result)
    return result


def test_provider(provider, timeout=None):
    """Check one provider's key with one real text request."""
    return _check(provider, vision=False, timeout=timeout)


def test_vision(provider, timeout=None):
    """Check one provider's vision model with one real picture request."""
    return _check(provider, vision=True, timeout=timeout)


def duplicate_of(provider, key):
    """Another provider already holds that exact resolved credential, or ''.

    Skips unresolved ``secret://`` references so a failed vault read never
    causes a false duplicate match across unrelated providers.
    """
    value = str(key or "").strip()
    name = str(provider or "").strip().lower()
    if not value or value.startswith("secret://"):
        return ""
    for other, stored in keys().items():
        s = str(stored or "").strip()
        if other == name or not s or s.startswith("secret://"):
            continue
        if s == value:
            return other
    return ""


def provider_health(provider=None) -> dict:
    """Canonical 9-state health view persisted from real inference checks/calls.

    Model discovery alone never marks a provider HEALTHY, and missing
    credentials always report NOT_CONFIGURED.
    """
    name = str(provider or provider_name()).strip().lower()
    entry = PRESETS.get(name) or PRESETS["custom"]
    check = last_check(name) or {}
    metrics = provider_metrics(name)
    budget = _budget(name)
    limit = daily_limit(name)
    refused = rejection(name)
    has_key = bool(keys().get(name)) or name == "custom"
    base_ok = bool(_resolve_base_url(name, entry) or (
        name == _configured_provider() and str(_setting("cloud_base_url", "") or "").strip()
    ))
    checked_at = float(check.get("at") or 0.0)
    outcome_at = max(float(metrics.get("last_success_at") or 0.0), float(metrics.get("last_error_at") or 0.0))
    last_err_reason = _sanitize_error_text(
        str(metrics.get("last_error") or check.get("detail") or "")
    ) if (check and not check.get("inference_ok", check.get("ok"))) or metrics.get("last_error") else ""
    last_err_code = metrics.get("last_error_code") or check.get("http_code")
    internal_code = str(metrics.get("last_internal_code") or check.get("internal_code") or "")
    verified_at = max(checked_at if check.get("inference_ok", check.get("ok")) else 0.0, float(metrics.get("last_success_at") or 0.0))
    now = time.time()

    if name in _disabled_providers():
        health = HEALTH_DISABLED
    elif not has_key or not base_ok:
        health = HEALTH_NOT_CONFIGURED
    elif refused:
        health = HEALTH_AUTH_FAILED
        last_err_code = refused.get("code")
        if not last_err_reason:
            last_err_reason = _sanitize_error_text(str(check.get("detail") or f"HTTP {refused.get('code')}"))
    elif (limit > 0 and budget["requests"] >= limit) or (
        metrics.get("local_neuron_budget") and (metrics.get("local_neurons_remaining") or 0) <= 0
    ):
        health = HEALTH_QUOTA_EXHAUSTED
    elif metrics.get("last_health_state") == HEALTH_QUOTA_EXHAUSTED and metrics.get("last_error_at", 0) >= metrics.get("last_success_at", 0):
        health = HEALTH_QUOTA_EXHAUSTED
    elif check.get("health") == HEALTH_QUOTA_EXHAUSTED and checked_at >= outcome_at:
        health = HEALTH_QUOTA_EXHAUSTED
    elif not rpm_ok(name):
        health = HEALTH_RATE_LIMITED
    elif budget["paused_until"] > now:
        if metrics.get("last_health_state") == HEALTH_TEMPORARILY_UNAVAILABLE:
            health = HEALTH_TEMPORARILY_UNAVAILABLE
        else:
            health = HEALTH_RATE_LIMITED
    elif check and check.get("at") and not check.get("inference_ok", check.get("ok")) and checked_at >= metrics.get("last_success_at", 0.0):
        stored_h = str(check.get("health") or HEALTH_TEMPORARILY_UNAVAILABLE)
        health = stored_h if stored_h in (
            HEALTH_RATE_LIMITED, HEALTH_TEMPORARILY_UNAVAILABLE, HEALTH_AUTH_FAILED,
            HEALTH_QUOTA_EXHAUSTED, HEALTH_MODEL_UNAVAILABLE,
        ) else HEALTH_TEMPORARILY_UNAVAILABLE
    elif metrics.get("last_health_state") in (
        HEALTH_RATE_LIMITED, HEALTH_TEMPORARILY_UNAVAILABLE, HEALTH_AUTH_FAILED,
        HEALTH_QUOTA_EXHAUSTED, HEALTH_MODEL_UNAVAILABLE,
    ) and float(metrics.get("last_error_at") or 0.0) > float(metrics.get("last_success_at") or 0.0):
        health = metrics["last_health_state"]
    elif (check.get("inference_ok") is True or (check.get("ok") is True and "at" in check) or float(metrics.get("last_success_at") or 0.0) > 0):
        health = HEALTH_HEALTHY
    else:
        health = HEALTH_UNVERIFIED

    return {
        "provider": name,
        "health": health,
        "verified_at": verified_at or None,
        "checked_at": checked_at or None,
        "discovered_at": check.get("discovered_at") or None,
        "discovered_count": check.get("discovered_count", 0),
        "discovered_allowed": check.get("discovered_allowed", 0),
        "last_error_code": last_err_code,
        "last_internal_code": internal_code,
        "last_error_reason": last_err_reason if health not in (HEALTH_HEALTHY, HEALTH_UNVERIFIED, HEALTH_NOT_CONFIGURED, HEALTH_DISABLED) else "",
    }


def key_hint(provider):
    """The last four characters of a stored key, so a user can tell it apart.

    Short keys are never echoed; there is nothing safe to show in four
    characters of a short secret.
    """
    value = keys().get(str(provider or "").strip().lower(), "")
    return f"\u2026{value[-4:]}" if len(value) >= 12 else ""


# --- reporting ----------------------------------------------------------------

def _provider_state(candidate):
    """One provider's row for the card, doctor, telemetry and CLI."""
    provider = candidate["provider"]
    budget = _budget(provider)
    metrics = provider_metrics(provider)
    hinfo = provider_health(provider)
    health = hinfo["health"]
    limit = daily_limit(provider)
    refused = rejection(provider)
    if health == HEALTH_DISABLED:
        state = "disabled"
    elif health == HEALTH_AUTH_FAILED:
        state = "rejected"
    elif health in (HEALTH_RATE_LIMITED, HEALTH_TEMPORARILY_UNAVAILABLE) and budget["paused_until"] > time.time():
        state = "paused"
    elif health == HEALTH_QUOTA_EXHAUSTED:
        state = "spent"
    elif health == HEALTH_NOT_CONFIGURED:
        state = "not_configured"
    elif not rpm_ok(provider):
        state = "paused"
    else:
        state = "ready"
    return {
        "provider": provider,
        "label": candidate["entry"]["label"],
        "model": candidate["model"],
        "requests": budget["requests"],
        "limit": limit,
        "ready": state == "ready",
        "state": state,
        "health": health,
        "verified_at": hinfo["verified_at"],
        "checked_at": hinfo["checked_at"],
        "discovered_at": hinfo["discovered_at"],
        "last_error_code": hinfo["last_error_code"],
        "last_internal_code": hinfo["last_internal_code"],
        "last_error_reason": hinfo["last_error_reason"],
        "rejected": refused,
        "check": last_check(provider),
        "reset_at": _next_reset(provider),
        "reset_tz": metrics["reset_tz"],
        "privacy": _provider_privacy(provider),
        "capabilities": list(candidate["entry"].get("capabilities") or ("chat", "tools")),
        "input_tokens": metrics["input_tokens"],
        "output_tokens": metrics["output_tokens"],
        "reasoning_tokens": metrics["reasoning_tokens"],
        "cached_tokens": metrics["cached_tokens"],
        "neurons_used": metrics["neurons_used"],
        "reserved_neurons": metrics.get("reserved_neurons", 0.0),
        "uncertain_neurons": metrics.get("uncertain_neurons", 0.0),
        "pending_reservations": metrics.get("pending_reservations", 0),
        "local_neuron_budget": metrics["local_neuron_budget"],
        "local_neurons_remaining": metrics["local_neurons_remaining"],
        "budget_authority": metrics.get("budget_authority", "local_estimate"),
        "remote_quota_verified": metrics.get("remote_quota_verified", False),
        "usage_source": metrics["usage_source"],
        "reported_remaining": metrics["reported_remaining"],
        "avg_latency_ms": metrics["avg_latency_ms"],
        "p95_latency_ms": metrics["p95_latency_ms"],
        "rate_limits": metrics["rate_limits"],
        "failed": metrics["failed"],
        "paused_until": budget["paused_until"],
        "last_success_at": metrics["last_success_at"],
        "model_cooldowns": metrics["model_cooldowns"],
    }


def chain_summary():
    """The failover order in one line, e.g. `Groq (12/900) > Gemini (0/200)`."""
    return "  >  ".join(
        f"{row['label']} ({row['requests']}/{row['limit']} today)"
        if row["limit"] > 0 else f"{row['label']} ({row['requests']} used)"
        for row in (_provider_state(c) for c in chain()))


def status():
    """What the Settings page and `vave doctor` show. Never calls the network."""
    mode = routing_mode()
    state = {"enabled": enabled(), "mode": mode, "label": "Off", "connected": False,
             "provider": provider_name(), "model": "", "detail": "",
             "backups": 0, "chain": [],
             "tokens_today": 0, "neurons_today": 0.0}

    if not state["enabled"]:
        primary_name = _primary_name()
        entry = PRESETS.get(primary_name) or PRESETS["custom"]
        state.update(
            provider=primary_name,
            model=_chosen_model() or entry["model"],
            model_label=entry["label"],
            detail=(f"{entry['label']} is ready if you want it. Off: ALINA is "
                    f"thinking on this computer."),
        )
        return state
    if mode == "local_only":
        primary_name = _primary_name()
        entry = PRESETS.get(primary_name) or PRESETS["custom"]
        state.update(
            provider=primary_name,
            model=_chosen_model() or entry["model"],
            model_label=entry["label"],
            label="Local only",
            detail="Cloud routing mode is Local only; every request stays on Ollama.",
        )
        return state

    candidates = chain()
    primary = candidates[0] if candidates else _resolved()
    state.update(provider=primary["provider"], model=primary["model"],
                 model_label=primary["entry"]["label"])
    rows = [_provider_state(c) for c in candidates]
    state["chain"] = rows
    state["backups"] = max(0, len([r for r in rows if r["ready"]]) - 1)
    state["tokens_today"] = sum(
        int(r.get("input_tokens", 0) or 0) + int(r.get("output_tokens", 0) or 0)
        for r in rows
    )
    state["neurons_today"] = round(
        sum(float(r.get("neurons_used", 0.0) or 0.0) for r in rows), 2
    )
    label = primary["entry"]["label"]
    if not candidates:
        if state["provider"] == "custom":
            state.update(label="Not configured",
                         detail="Set cloud_base_url and cloud_model for a custom endpoint.")
        elif state["provider"] == "cloudflare" and keys().get("cloudflare") and not _resolve_base_url("cloudflare", PRESETS["cloudflare"]):
            state.update(label="Needs account ID",
                         detail="Set cloudflare_account_id (32-character hex ID) to use Cloudflare Workers AI.")
        else:
            state.update(label="Needs a key",
                         detail=(f"Paste a {label} key in Settings. Add keys for "
                                 f"other providers too, so one free tier running "
                                 f"out does not stop the cloud brain."))
        return state

    ready = [row for row in rows if row["ready"]]
    if not ready:
        disabled_rows = [row for row in rows if row["state"] == "disabled"]
        refused = [row for row in rows if row["state"] == "rejected"]
        paused_rows = [row for row in rows if row["state"] == "paused"]
        if disabled_rows and len(disabled_rows) == len(rows):
            state.update(
                label="Disabled",
                detail=("Every keyed cloud provider is disabled in Settings. "
                        "Local models handle requests until you re-enable one."))
            return state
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

    healthy = [row for row in rows if row.get("health") == HEALTH_HEALTHY]
    first = healthy[0] if healthy else ready[0]
    used = (f"{first['requests']}/{first['limit']} today"
            if first["limit"] > 0 else f"{first['requests']} calls today")
    if len(ready) > 1:
        backup_text = f" {len(ready) - 1} more free provider(s) on standby if it runs out."
    else:
        backup_text = (" Add another provider's key, so running out of this "
                       "one does not end the cloud brain.")
    note = PRESETS[first["provider"]]["note"]
    if healthy:
        top_label = "Ready"
        health_note = ""
    elif first.get("health") == HEALTH_UNVERIFIED:
        top_label = "Unverified"
        health_note = " Not verified with an inference test yet."
    else:
        top_label = first.get("health", "Degraded").replace("_", " ").title()
        reason = first.get("last_error_reason") or ""
        health_note = f" Last check: {first.get('health')}" + (f" ({reason[:120]})" if reason else "") + "."
    state.update(label=top_label, connected=bool(healthy or first.get("health") == HEALTH_UNVERIFIED),
                 detail=f"{first['model']} on {first['label']}, {used}.{health_note}"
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
