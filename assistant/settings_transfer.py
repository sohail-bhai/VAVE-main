"""Non-secret settings export and validated import (R2.1).

Lets the user back up or move preferences, websites, routines, and safety rules
without ever exporting API keys, bot tokens, email passwords, or private machine
paths, and refuses bundles that attempt to smuggle secret keys.
"""
from __future__ import annotations

import copy
import datetime
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

logger = logging.getLogger(__name__)

BUNDLE_VERSION = 1

_SECRET_EXACT_KEYS = frozenset({
    # Legacy Telegram keys stay listed (2C.1): a pre-removal profile may
    # still carry them, and a transfer bundle must never export them.
    "telegram_bot_token",
    "telegram_chat_id",
    "telegram_peers",
    "featherless_api_key",
    "cloud_api_key",
    "cloud_api_keys",
    "email_address",
    "email_app_password",
    "whatsapp_access_token",
    "whatsapp_phone_number_id",
    "whatsapp_verify_token",
    "twilio_account_sid",
    "twilio_auth_token",
    "twilio_from_number",
    "channel_peers",
    "web_push_vapid_public",
    "web_push_vapid_private",
    "web_push_vapid_subject",
    "vave_data_dir",
    "browser_profile_dir",
    "custom_wakeword_model",
    "online_speech_allowed",
    "online_stt_allowed",
    "microphone_index",
    "microphone_muted",
    "antigravity_cli_path",
    "opencode_cli_path",
    "openclaw_cli_path",
})

_SECRET_SUBSTRINGS = (
    "api_key",
    "secret",
    "token",
    "password",
    "passwd",
    "private",
    "encrypted",
    "credential",
    "vapid",
    "chat_id",
)


# Authority/privacy/device settings that a portable settings import must never
# silently override (WP-3B.3). Owners enable these explicitly per machine.
_NON_TRANSFERABLE_AUTHORITY_KEYS = frozenset({
    "self_evolution_enabled",
    "cloud_brain_enabled",
    "cloud_zero_cost_only",
    "cloud_background_allowed",
    "cloud_allow_private_to_trial_providers",
    "cloud_routing_mode",
    "cloud_base_url",
    "api_require_auth",
    "api_trust_localhost",
    "api_host",
    "api_port",
    "api_cors_origins",
    "api_sse_query_token",
    "api_tls_enabled",
    "device_token_ttl_seconds",
    "agent_token_ttl_seconds",
    "file_shares",
    "files_allow_write",
    "files_allow_delete",
    "require_wake_phrase",
    "safety",
    "overwatch",
    "vave_server",
    "vave_server_token_host",
    "ollama_models_dir",
    "cloudflare_account_id",
})


def is_secret_key(key: str) -> bool:
    """True if a config key holds credentials, PII, or private machine paths."""
    from assistant.config import SECRET_KEYS

    lowered = str(key or "").strip().lower()
    if not lowered:
        return True
    if lowered in SECRET_KEYS or lowered in _SECRET_EXACT_KEYS:
        return True
    return any(marker in lowered for marker in _SECRET_SUBSTRINGS)


def _strip_secrets(settings: Dict[str, Any]) -> Dict[str, Any]:
    clean: Dict[str, Any] = {}
    for key, val in settings.items():
        if not is_secret_key(key) and key not in _NON_TRANSFERABLE_AUTHORITY_KEYS:
            clean[key] = copy.deepcopy(val)
    return clean


def export_non_secret_settings(out_path: Union[str, Path, None] = None) -> Dict[str, Any]:
    """Return (and optionally write atomically) a portable non-secret settings bundle."""
    from assistant.config import load_config

    current = load_config()
    bundle = {
        "version": BUNDLE_VERSION,
        "app": "VAVE",
        "exported_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "settings": _strip_secrets(current),
    }
    if out_path is not None:
        dest = Path(out_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(f"{dest.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(bundle, indent=2), encoding="utf-8")
        os.replace(tmp, dest)
    return bundle


def _compatible_type(default_val: Any, candidate: Any) -> bool:
    if default_val is None:
        return candidate is None or isinstance(candidate, (int, float, str))
    if isinstance(default_val, bool):
        return isinstance(candidate, bool)
    if isinstance(default_val, int):
        return isinstance(candidate, int) and not isinstance(candidate, bool)
    if isinstance(default_val, float):
        return isinstance(candidate, (int, float)) and not isinstance(candidate, bool)
    return isinstance(candidate, type(default_val))


def validate_settings_bundle(payload: Any) -> Tuple[bool, List[str]]:
    """Validate structure, secret exclusion, and type/range compatibility of a bundle."""
    from assistant.config import DEFAULT_CONFIG, validate_config

    errors: List[str] = []
    if not isinstance(payload, dict):
        return False, ["Bundle must be a JSON object."]
    if payload.get("version") != BUNDLE_VERSION:
        errors.append(f"Unsupported settings bundle version: {payload.get('version')!r}.")
    raw_settings = payload.get("settings")
    if not isinstance(raw_settings, dict):
        errors.append("Bundle 'settings' must be a JSON object.")
        return False, errors

    candidate_clean: Dict[str, Any] = {}
    for key, val in raw_settings.items():
        if is_secret_key(key):
            errors.append(f"Secret or private key rejected: {key}")
            continue
        if key in _NON_TRANSFERABLE_AUTHORITY_KEYS:
            errors.append(f"Authority or privacy setting rejected from import: {key}")
            continue
        if key not in DEFAULT_CONFIG:
            errors.append(f"Unknown setting key rejected: {key}")
            continue
        if not _compatible_type(DEFAULT_CONFIG[key], val):
            errors.append(
                f"Invalid type for '{key}': expected {type(DEFAULT_CONFIG[key]).__name__}, "
                f"got {type(val).__name__}."
            )
            continue
        candidate_clean[key] = val

    if candidate_clean:
        sanitized, issues = validate_config(candidate_clean)
        for item in issues:
            path_key = str(item.get("path") or "").split(".")[0]
            if path_key in candidate_clean and sanitized.get(path_key) != candidate_clean[path_key]:
                errors.append(f"Validation failed for '{path_key}': {item.get('message')}")
    return len(errors) == 0, errors


def _load_bundle_source(source: Union[str, Path, Dict[str, Any]]) -> Dict[str, Any]:
    if isinstance(source, dict):
        return source
    path = Path(source)
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Settings file did not contain a JSON object.")
    return data


def _backup_active_config() -> Optional[str]:
    from assistant import config as cfg_mod

    cfg_path = Path(cfg_mod.CONFIG_FILE)
    if not cfg_path.exists():
        return None
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_path = cfg_path.with_name(f"config.pre-import.{stamp}.bak")
    # Never copy raw config bytes: a legacy shared config can still hold
    # credentials, and the pre-import copy must not become a plaintext fallback
    # (Phase 2G G06/L8). Keep only non-secret settings, as the export does.
    raw = cfg_path.read_text(encoding="utf-8")
    backup_path.write_text(cfg_mod._sanitized_config_backup(raw), encoding="utf-8")
    return str(backup_path)


def import_non_secret_settings(
    source: Union[str, Path, Dict[str, Any]],
    backup: bool = True,
) -> Dict[str, Any]:
    """Validate and atomically apply non-secret settings while keeping local secrets intact."""
    from assistant import config as cfg_mod

    payload = _load_bundle_source(source)
    ok, errors = validate_settings_bundle(payload)
    if not ok:
        raise ValueError("Invalid settings bundle: " + "; ".join(errors))

    backup_path = _backup_active_config() if backup else None
    applied = sorted(payload["settings"].keys())
    if not applied:
        return {"applied": [], "backup_path": backup_path}

    with cfg_mod._write_lock():
        cfg_mod.reset_config_cache()
        current = copy.deepcopy(cfg_mod.load_config())
        for local_key in cfg_mod.LOCAL_SETTING_KEYS:
            current.pop(local_key, None)
        try:
            original = cfg_mod._read_json_object(cfg_mod.CONFIG_FILE)
        except (OSError, ValueError):
            original = {}
        for secret_key in cfg_mod.SECRET_KEYS:
            if original.get(secret_key):
                current[secret_key] = original[secret_key]
        for key in applied:
            current[key] = copy.deepcopy(payload["settings"][key])
        sanitized, issues = cfg_mod.validate_config(current)
        for key in applied:
            if any(item.get("path") == key for item in issues):
                raise ValueError(f"Validation failed for '{key}' during import.")
        cfg_mod.save_config(sanitized, create_backup=False)
        cfg_mod.reset_config_cache()
        if "speech_enabled" in payload["settings"]:
            try:
                from assistant.speech import set_speech_enabled
                set_speech_enabled(bool(payload["settings"]["speech_enabled"]))
            except Exception:
                logger.debug(
                    "Could not sync runtime speech_enabled after settings import.",
                    exc_info=True,
                )

    return {"applied": applied, "backup_path": backup_path}
