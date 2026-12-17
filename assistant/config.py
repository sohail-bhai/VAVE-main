import logging
logger = logging.getLogger(__name__)

import copy
import json
import os
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlparse

from assistant import paths as _paths

PROJECT_ROOT = Path(__file__).resolve().parent.parent
# Settings must be writable by a standard user even when the program is
# installed under Program Files, so the file resolves through the
# writable profile (see assistant/paths).
CONFIG_FILE = _paths.state_root() / "config.json"

# Every setting and its default live in one table, in their own module.
from assistant.config_defaults import DEFAULT_CONFIG  # noqa: F401

# Credentials do not belong in a file that is committed. Anything in
# config.local.json wins over config.json, and that file is git-ignored, so a
# token lives on the machine that uses it instead of in the repository.
LOCAL_CONFIG_FILE = CONFIG_FILE.parent / "config.local.json"

# Keys that must never be written back to the shared config.json.
# (The telegram_* names remain after the 2C.1 decommission so a legacy
# profile's leftover token is still scrubbed from shared-config writes.)
SECRET_KEYS = frozenset({
    "telegram_bot_token", "telegram_chat_id", "email_app_password",
    "featherless_api_key", "cloud_api_key", "cloud_api_keys",
    "gitlab_token", "openai_api_key", "anthropic_api_key",
    "whatsapp_access_token", "whatsapp_verify_token", "whatsapp_app_secret",
    "github_token", "homeassistant_token", "ntfy_topic",
    "twilio_account_sid", "twilio_auth_token",
    "web_push_vapid_private",
    # A paired remote dashboard's token: it drives another machine's control
    # plane, so it is as sensitive as a device token. `remote.py` used to write
    # it straight into the shared, committed config.json.
    "vave_server_token",
})

_config_cache = None
_config_mtime = 0
_local_mtime = 0
_backup_mtime = 0
_config_source = "primary"

# Reads and writes race between the voice loop, task workers and the API.
_config_lock = threading.RLock()

# Last validation result is exposed to `vave doctor` without leaking values.
_config_validation_issues = []

LOCAL_SETTING_KEYS = SECRET_KEYS | {"ollama_models_dir"}

_STRING_LIMITS = {
    "ollama_models_dir": 2048,
    "user_name": 80,
    "assistant_name": 80,
    "llm_model": 200,
    "llm_model_fast": 200,
    "llm_model_smart": 200,
    "llm_model_deep": 200,
    "featherless_model": 300,
    "ollama_url": 2048,
    "browser_cdp_url": 2048,
    "home_assistant_url": 2048,
    "telegram_chat_id": 128,
    "api_host": 255,
    "wakeword_model": 2048,
    "antigravity_cli_path": 2048,
    "opencode_cli_path": 2048,
    "openclaw_cli_path": 2048,
    "coding_test_command": 4096,
    "vave_server": 2048,
    "vave_data_dir": 2048,
}

_NUMBER_RANGES = {
    "voice_rate": (80, 400),
    "voice_volume": (0.0, 1.0),
    "llm_tool_temperature": (0.0, 2.0),
    "llm_chat_temperature": (0.0, 2.0),
    "llm_timeout_seconds": (1, 3600),
    "api_rate_limit_per_minute": (1, 100000),
    "api_port": (1, 65535),
    "device_token_ttl_seconds": (60, 31536000),
    "agent_token_ttl_seconds": (0, 31536000),
    "agent_max_steps": (1, 100),
    "disk_warning_gb": (0.1, 10000.0),
    "coding_max_parallel_agents": (1, 32),
    "orchestration_max_depth": (1, 16),
    "orchestration_max_child_tasks": (0, 10000),
    "orchestration_max_concurrent": (0, 256),
    "orchestration_max_model_calls": (0, 100000),
    "orchestration_max_tool_calls": (0, 100000),
    "orchestration_max_retries": (0, 1000),
    "orchestration_max_subprocesses": (0, 10000),
    "orchestration_max_side_effects": (0, 100000),
    "orchestration_deadline_seconds": (0, 86400),
    "swarm_max_parallel": (1, 64),
    "coding_test_timeout_seconds": (1, 7200),
    "health_sweep_seconds": (0, 86400),
    "reliability_supervisor_interval_seconds": (0, 86400),
    "reliability_failure_threshold": (1, 100),
    "reliability_recovery_seconds": (1, 86400),
    "doctor_probe_timeout_seconds": (1, 60),
    "default_volume_step": (1, 100),
    "listen_timeout_seconds": (1, 300),
    "listen_phrase_time_limit_seconds": (1, 600),
    "listen_pause_threshold_seconds": (0.1, 30.0),
    "normal_pause_seconds": (0.1, 30.0),
    "notes_pause_seconds": (0.1, 60.0),
    "normal_max_phrase_time": (1, 600),
    "notes_max_phrase_time": (1, 1200),
    "wakeword_threshold": (0.0, 1.0),
    "ollama_idle_unload_minutes": (0, 1440),
}

_URL_KEYS = frozenset({"ollama_url", "browser_cdp_url", "home_assistant_url"})


def _config_backup_path():
    return CONFIG_FILE.with_name(f"{CONFIG_FILE.name}.bak")


def _issue(path, message, severity="warning"):
    return {"path": path, "severity": severity, "message": message}


def _bounded_unknown(value, path, issues):
    """Bound extension settings without rejecting future config keys."""
    if isinstance(value, str) and len(value) > 16384:
        issues.append(_issue(path, "value exceeds 16384 characters; truncated"))
        return value[:16384]
    if isinstance(value, list):
        if len(value) > 500:
            issues.append(_issue(path, "list exceeds 500 items; truncated"))
        return [
            _bounded_unknown(item, f"{path}[{index}]", issues)
            for index, item in enumerate(value[:500])
        ]
    if isinstance(value, dict):
        items = list(value.items())
        if len(items) > 500:
            issues.append(_issue(path, "object exceeds 500 keys; truncated"))
        return {
            str(key)[:200]: _bounded_unknown(item, f"{path}.{key}", issues)
            for key, item in items[:500]
        }
    return value


def _validate_value(key, value, default, path, issues):
    if key == "ollama_num_gpu":
        if value is None:
            return None
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            issues.append(_issue(path, "expected null or non-negative integer; default restored"))
            return None
        return value
    if isinstance(default, bool):
        if not isinstance(value, bool):
            issues.append(_issue(path, "expected boolean; default restored"))
            return copy.deepcopy(default)
        return value

    if isinstance(default, int) and not isinstance(default, bool):
        if not isinstance(value, int) or isinstance(value, bool):
            issues.append(_issue(path, "expected integer; default restored"))
            return default
    elif isinstance(default, float):
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            issues.append(_issue(path, "expected number; default restored"))
            return default
        value = float(value)
    elif isinstance(default, str):
        if not isinstance(value, str):
            issues.append(_issue(path, "expected text; default restored"))
            return default
        limit = _STRING_LIMITS.get(key, 16384)
        if len(value) > limit:
            issues.append(_issue(path, f"exceeds {limit} characters; default restored"))
            return default
        if key in ("user_name", "assistant_name") and not value.strip():
            issues.append(_issue(path, "must not be empty; default restored"))
            return default
        if key in _URL_KEYS and value:
            parsed = urlparse(value)
            if parsed.scheme not in ("http", "https") or not parsed.netloc:
                issues.append(_issue(path, "must be an http(s) URL; default restored"))
                return default
        return value
    elif isinstance(default, list):
        if not isinstance(value, list):
            issues.append(_issue(path, "expected list; default restored"))
            return copy.deepcopy(default)
        if len(value) > 200:
            issues.append(_issue(path, "list exceeds 200 items; truncated"))
        if default and isinstance(default[0], dict):
            cleaned = []
            template = default[0]
            for index, item in enumerate(value[:200]):
                if not isinstance(item, dict):
                    issues.append(
                        _issue(f"{path}[{index}]", "expected object; item removed")
                    )
                    continue
                cleaned.append(
                    _validate_value(
                        key,
                        item,
                        template,
                        f"{path}[{index}]",
                        issues,
                    )
                )
            return cleaned
        cleaned = []
        for index, item in enumerate(value[:200]):
            if not isinstance(item, str):
                if not default and isinstance(item, (int, float)) and not isinstance(item, bool):
                    # An empty default must not mean "this list holds text":
                    # a user's numbers (a saved window position) survive.
                    cleaned.append(item)
                    continue
                issues.append(_issue(f"{path}[{index}]", "expected text; item removed"))
                continue
            if len(item) > 2048:
                issues.append(_issue(f"{path}[{index}]", "item too long; removed"))
                continue
            cleaned.append(item)
        return cleaned
    elif isinstance(default, dict):
        if not isinstance(value, dict):
            issues.append(_issue(path, "expected object; default restored"))
            return copy.deepcopy(default)
        cleaned = {}
        for child_key, child_value in value.items():
            child_path = f"{path}.{child_key}" if path else str(child_key)
            if child_key in default:
                cleaned[child_key] = _validate_value(
                    child_key,
                    child_value,
                    default[child_key],
                    child_path,
                    issues,
                )
            else:
                cleaned[child_key] = _bounded_unknown(child_value, child_path, issues)
        return cleaned

    bounds = _NUMBER_RANGES.get(key)
    if bounds is not None:
        minimum, maximum = bounds
        if value < minimum or value > maximum:
            issues.append(
                _issue(path, f"must be between {minimum} and {maximum}; default restored")
            )
            return default
    return value


def validate_config(config_data: dict) -> tuple[dict, list]:
    """Return ``(sanitized_overrides, issues)`` without mutating input."""
    if not isinstance(config_data, dict):
        return {}, [_issue("config", "root must be a JSON object", "error")]
    issues = []
    sanitized = {}
    for key, value in config_data.items():
        if key in DEFAULT_CONFIG:
            sanitized[key] = _validate_value(
                key,
                value,
                DEFAULT_CONFIG[key],
                key,
                issues,
            )
        else:
            sanitized[key] = _bounded_unknown(value, str(key), issues)
    return sanitized, issues

def create_default_config() -> dict:
    # First run on a fresh profile: the directory may not exist yet.
    CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    with _write_lock():
        if not CONFIG_FILE.exists():
            _atomic_write_text(CONFIG_FILE, json.dumps(DEFAULT_CONFIG, indent=4), ".config.")

def deep_merge(base: dict, override: dict) -> dict:
    merged = base.copy()
    for k, v in override.items():
        if isinstance(v, dict) and k in merged and isinstance(merged[k], dict):
            merged[k] = deep_merge(merged[k], v)
        else:
            merged[k] = v
    return merged

def _read_local_config():
    """The machine's own settings and credentials, if it has any."""
    if not LOCAL_CONFIG_FILE.exists():
        return {}, 0
    try:
        with open(LOCAL_CONFIG_FILE, "r", encoding="utf-8") as file:
            return json.load(file), os.path.getmtime(LOCAL_CONFIG_FILE)
    except Exception as error:
        logger.info("Could not read config.local.json: %s", error)
        return {}, 0


def _read_json_object(path):
    with open(path, "r", encoding="utf-8") as file:
        value = json.load(file)
    if not isinstance(value, dict):
        raise ValueError("config root must be a JSON object")
    return value


def _atomic_write_text(path, text, prefix):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent),
        prefix=prefix,
        suffix=".tmp",
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            file.write(text)
            file.flush()
            os.fsync(file.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def inspect_config() -> dict:
    """Return safe config diagnostics without returning setting values."""
    path = Path(CONFIG_FILE)
    backup = _config_backup_path()
    result = {
        "path": str(path),
        "backup_path": str(backup),
        "exists": path.exists(),
        "valid_json": False,
        "backup_valid": False,
        "recoverable": False,
        "source": "default",
        "issues": [],
    }

    primary = None
    if path.exists():
        try:
            primary = _read_json_object(path)
            result["valid_json"] = True
            result["source"] = "primary"
        except Exception as error:
            result["issues"].append(
                _issue("config", f"cannot parse config.json: {error}", "error")
            )
    else:
        result["issues"].append(
            _issue("config", "config.json does not exist", "error")
        )

    backup_data = None
    if backup.exists():
        try:
            backup_data = _read_json_object(backup)
            result["backup_valid"] = True
        except Exception as error:
            result["issues"].append(
                _issue("config.backup", f"backup is invalid: {error}")
            )

    source_data = primary if primary is not None else backup_data
    if source_data is not None:
        _, validation_issues = validate_config(source_data)
        result["issues"].extend(validation_issues)
        if primary is None:
            result["source"] = "backup"
            result["recoverable"] = True
    else:
        result["recoverable"] = True
    return result


def load_config() -> dict:
    global _config_cache, _config_mtime, _local_mtime
    global _backup_mtime, _config_source, _config_validation_issues
    with _config_lock:
        if not CONFIG_FILE.exists():
            create_default_config()

        current_mtime = os.path.getmtime(CONFIG_FILE)
        backup = _config_backup_path()
        backup_mtime = os.path.getmtime(backup) if backup.exists() else 0
        local_config, local_mtime = _read_local_config()

        if (_config_cache is not None and current_mtime == _config_mtime
                and local_mtime == _local_mtime
                and backup_mtime == _backup_mtime):
            return _config_cache

        issues = []
        try:
            user_config = _read_json_object(CONFIG_FILE)
            _config_source = "primary"
        except Exception as error:
            issues.append(_issue("config", f"primary config invalid: {error}", "error"))
            try:
                user_config = _read_json_object(backup)
                _config_source = "backup"
                logger.warning("Config error: config.json is invalid; using validated backup %s", backup)
            except Exception:
                user_config = {}
                _config_source = "default"
                logger.warning("Config error: config.json is invalid and no usable backup exists; using defaults")

        user_config, shared_issues = validate_config(user_config)
        local_config, local_issues = validate_config(local_config)
        issues.extend(shared_issues)
        issues.extend(
            {**item, "path": f"local.{item['path']}"}
            for item in local_issues
        )

        # Deep-copy the defaults: deep_merge copies only the top level, so a
        # nested default (websites, safety) would otherwise be shared with the
        # cached config and a later edit would change DEFAULT_CONFIG itself.
        merged = deep_merge(copy.deepcopy(DEFAULT_CONFIG), user_config)
        _config_cache = deep_merge(merged, local_config)
        _config_mtime = current_mtime
        _local_mtime = local_mtime
        _backup_mtime = backup_mtime
        _config_validation_issues = issues
        return _config_cache

_writer = threading.local()


@contextmanager
def _write_lock():
    """One strict OS lock across read, validation and nested save_config."""
    from assistant.filelock import hold
    with _config_lock:
        if getattr(_writer, "active", False):
            yield
            return
        with hold(str(CONFIG_FILE) + ".lock"):
            _writer.active = True
            try:
                yield
            finally:
                _writer.active = False


def save_config(config, create_backup=True):
    with _write_lock():
        _save_config_locked(config, create_backup)


def _save_config_locked(config, create_backup=True):
    data = json.dumps(config, indent=4)
    if create_backup and CONFIG_FILE.exists():
        previous = CONFIG_FILE.read_text(encoding="utf-8")
        try:
            valid = isinstance(json.loads(previous), dict)
        except ValueError:
            valid = False
        if valid:
            _atomic_write_text(_config_backup_path(), previous, ".config-backup.")
        else:
            _atomic_write_text(Path(str(CONFIG_FILE) + ".corrupt"), previous, ".config-corrupt.")
    _atomic_write_text(CONFIG_FILE, data, ".config.")
    global _config_mtime, _backup_mtime
    with _config_lock:
        _config_mtime = 0
        _backup_mtime = 0


def get_config_issues():
    """Current redacted validation issues, refreshing cache when needed."""
    load_config()
    return copy.deepcopy(_config_validation_issues)


def config_source():
    load_config()
    return _config_source


def reset_config_cache():
    """Clear cached config state. Intended for tests and safe repair flows."""
    global _config_cache, _config_mtime, _local_mtime, _backup_mtime
    global _config_validation_issues, _config_source
    with _config_lock:
        _config_cache = None
        _config_mtime = 0
        _local_mtime = 0
        _backup_mtime = 0
        _config_validation_issues = []
        _config_source = "primary"


def repair_config():
    """Safely rewrite config from primary, backup, or defaults.

    Existing config is retained as ``config.json.bak`` by ``save_config``.
    Returns a machine-readable result for `vave doctor --repair-safe`.
    """
    from assistant.filelock import hold
    with _write_lock(), hold(str(LOCAL_CONFIG_FILE) + ".lock"):
        source = "default"
        raw = {}
        try:
            raw = _read_json_object(CONFIG_FILE)
            source = "primary"
        except Exception:
            try:
                raw = _read_json_object(_config_backup_path())
                source = "backup"
            except Exception:
                raw = {}

        sanitized, issues = validate_config(raw)
        # A repair also writes the defaults this version has and the file does
        # not: load_config merges them in memory, but a file missing half the
        # settings is what a hand-edited config looks like just before someone
        # asks why a documented setting is not in it.
        sanitized = deep_merge(copy.deepcopy(DEFAULT_CONFIG), sanitized)
        # A credential belongs in the untracked config.local.json. An older
        # build could leave one in the shared file (a paired dashboard's
        # token was written there), so a repair moves it instead of dropping
        # it - the value is kept, only the file it lives in changes.
        moved = {key: sanitized.pop(key) for key in list(sanitized)
                 if key in LOCAL_SETTING_KEYS and sanitized.get(key)}
        # An empty secret key belongs in the shared file no more than a full
        # one: `"cloud_api_keys": {}` is not a credential, but it is the same
        # key a real one would use, and every check that reads this committed
        # file would have to tell the two apart forever. Defaults merge them
        # in; drop them again before writing.
        for key in [k for k in list(sanitized) if k in LOCAL_SETTING_KEYS]:
            sanitized.pop(key)
        if moved:
            local_config = _read_json_object(LOCAL_CONFIG_FILE) if LOCAL_CONFIG_FILE.exists() else {}
            local_config = {**moved, **local_config}
            local_config, _ = validate_config(local_config)
            _atomic_write_text(LOCAL_CONFIG_FILE,
                               json.dumps(local_config, indent=4),
                               ".config-local.")
        save_config(sanitized, create_backup=(source == "primary"))
        reset_config_cache()
        load_config()
        return {
            "ok": True,
            "source": source,
            "backup": str(_config_backup_path()),
            "issues_repaired": len(issues),
            "secrets_moved": sorted(moved),
        }

def get_setting(key: str, default=None):
    config = load_config()
    return config.get(key, default)


def normalize_ollama_models_dir(value=None):
    """Return configured model directory as an absolute expanded path."""
    if value is None:
        value = get_setting("ollama_models_dir") or os.environ.get("OLLAMA_MODELS")
    text = os.path.expandvars(os.path.expanduser(str(value or "").strip()))
    if not text:
        return ""
    return str(Path(text).resolve())


def apply_ollama_models_dir(value=None, persist_user=False):
    """Apply model path to this process and optionally Windows user env.

    Existing Ollama processes cannot inherit a changed environment. Callers
    surface ``restart_required`` rather than killing or restarting Ollama.
    """
    path = normalize_ollama_models_dir(value)
    if not path:
        raise ValueError("Ollama model directory cannot be empty.")

    previous = os.environ.get("OLLAMA_MODELS", "")
    persisted = False
    if persist_user and os.name == "nt":
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            "Environment",
            0,
            winreg.KEY_SET_VALUE,
        ) as key:
            winreg.SetValueEx(
                key,
                "OLLAMA_MODELS",
                0,
                winreg.REG_SZ,
                path,
            )
        persisted = True
        try:
            import ctypes

            result = ctypes.c_ulong()
            ctypes.windll.user32.SendMessageTimeoutW(
                0xFFFF,
                0x001A,
                0,
                "Environment",
                0x0002,
                5000,
                ctypes.byref(result),
            )
        except Exception:
            logger.debug("Could not broadcast Ollama environment change.", exc_info=True)

    os.environ["OLLAMA_MODELS"] = path
    return {
        "path": path,
        "exists": Path(path).is_dir(),
        "persisted": persisted,
        "restart_required": bool(
            persist_user
            or os.path.normcase(previous) != os.path.normcase(path)
        ),
    }

def get_int_setting(key: str, default: int = 0) -> int:
    """A numeric setting, tolerating what a hand-edited config can hold.

    config.json is user-editable and is also written by older versions, so
    `"normal_max_phrase_time": ""` happens. `int("")` used to raise inside the
    listen loop, which turned a typo into a broken microphone instead of a
    default.
    """
    value = get_setting(key, default)
    # `int(True)` is 1: a boolean is not a number here, it is a config typo
    # that would otherwise read as a valid count or timeout of one.
    if isinstance(value, bool):
        return int(default)
    try:
        return int(value)
    except (TypeError, ValueError):
        return int(default)


def get_float_setting(key: str, default: float = 0.0) -> float:
    """The same tolerance for float settings such as pause thresholds."""
    value = get_setting(key, default)
    if isinstance(value, bool):
        return float(default)
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)

def update_setting(key: str, value) -> None:
    """Change one setting. Credentials go to the untracked local file.

    A key this version never reads is refused instead of saved. A typo like
    `use_name` used to be written happily, read by nobody, and the setting it
    was meant to change stayed at its default with no explanation - the same
    drift the doctor reports, created by the writer. `remote.py` writing
    `vave_server` is why those settings are in DEFAULT_CONFIG at all.
    """
    if key in LOCAL_SETTING_KEYS:
        return _update_local_setting(key, value)
    if key not in DEFAULT_CONFIG:
        raise ValueError(
            f"{key!r} is not a setting this version reads; "
            "add it to DEFAULT_CONFIG in assistant/config.py first")

    # The threading lock orders threads in one process; the file lock
    # orders processes. A GUI and a CLI run share config.json, and a
    # read-modify-write with only the thread lock could lose one side's
    # change to the other's.
    with _write_lock():
        reset_config_cache()
        # Work on a copy: load_config() returns the shared cache, and the
        # secret-stripping below used to destroy cached credentials in memory.
        config = copy.deepcopy(load_config())
        config[key] = value
        # The cache holds values merged from config.local.json; writing it back
        # wholesale would copy a credential into the shared file.
        for local_key in LOCAL_SETTING_KEYS:
            config.pop(local_key, None)
        config, issues = validate_config(config)
        rejected = [item for item in issues if item.get("path") == key]
        if rejected and config.get(key) != value:
            raise ValueError(rejected[0]["message"])
        save_config(config)


def _update_local_setting(key, value):
    global _local_mtime
    from assistant.filelock import hold
    with _config_lock, hold(str(LOCAL_CONFIG_FILE) + ".lock"):
        local_config = _read_json_object(LOCAL_CONFIG_FILE) if LOCAL_CONFIG_FILE.exists() else {}
        local_config[key] = value
        local_config, issues = validate_config(local_config)
        rejected = [item for item in issues if item.get("path") == key]
        if rejected and local_config.get(key) != value:
            raise ValueError(rejected[0]["message"])
        data = json.dumps(local_config, indent=4)
        _atomic_write_text(
            LOCAL_CONFIG_FILE,
            data,
            ".config-local.",
        )
        _local_mtime = 0
