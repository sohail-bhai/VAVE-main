import logging
logger = logging.getLogger(__name__)

import copy
import json
import os
import tempfile
import threading
from pathlib import Path
from urllib.parse import urlparse

from assistant import paths as _paths

PROJECT_ROOT = Path(__file__).resolve().parent.parent
# Settings must be writable by a standard user even when the program is
# installed under Program Files, so the file resolves through the
# writable profile (see assistant/paths).
CONFIG_FILE = _paths.state_root() / "config.json"

DEFAULT_CONFIG = {
    "user_name": "Sohail",
    "assistant_name": "Vave",
    "voice_rate": 170,
    "voice_volume": 1.0,
    "wake_word_enabled": True,
    "llm_model": "qwen2.5:3b",
    # Legacy Featherless settings. Featherless is now one provider on the
    # Free Cloud Brain card (`cloud_provider`), and `cloud_brain` reads these
    # only while that card's switch is off, so an existing setup keeps working
    # without a second switch. New setups should set `cloud_*` instead.
    "featherless_enabled": False,
    "featherless_api_key": "",
    "featherless_model": "meta-llama/Meta-Llama-3.1-8B-Instruct",
    # A free hosted brain, for work the local 3B-9B models cannot do. Groq,
    # Google AI Studio, OpenRouter's free variants and Cerebras all run a free
    # tier with no card; see `python -m assistant.cloud_brain`. Off unless the
    # switch is on and a key is stored, and capped by a local daily budget so
    # the provider's own free limit is never the thing that stops it.
    "cloud_brain_enabled": False,
    "cloud_provider": "groq",
    # The old single key is still read and is folded into `cloud_api_keys` the
    # first time a key is saved from the card.
    "cloud_api_key": "",
    # One key per provider, so a spent free tier can hand the request to the
    # next one instead of ending the day. Lives in config.local.json.
    "cloud_api_keys": {},
    # Blank keeps the provider's default model and endpoint.
    "cloud_model": "",
    "cloud_base_url": "",
    # 0 = the provider's published free cap, -1 = no local cap.
    "cloud_daily_limit": 0,
    "cloud_timeout_seconds": 60,
    # How long to leave the cloud alone after a 429, in seconds.
    "cloud_pause_seconds": 60,
    # EXPERIMENTAL: a hosted multimodal model reading a screen crop. Written
    # and unit-tested, never exercised against a live provider in this build,
    # so treat the first real call as a test. Prove it with
    # `python -m assistant.cloud_brain --test-vision` before relying on it.
    # Counts against the same per-provider budget as a text call.
    "cloud_vision_enabled": True,
    # "Open notepad", "take a screenshot" and battery answered without the
    # model. Only safe tools, and every call still goes through the guard.
    "fast_path_enabled": True,
    # Two brains, picked per task. Only the fast model is named by default,
    # and it is the same one `llm_model` names and the setup wizard pulls -
    # the defaults used to name qwen2.5:7b/14b here while the brain's own
    # fallbacks named qwen2.5:3b, so a fresh profile routed to models that
    # were never pulled and the doctor warned on every clean install.
    # Add smart/deep names once those models exist; escalation skips blanks.
    "llm_model_fast": "qwen2.5:3b",
    "llm_model_smart": "",
    "llm_model_deep": "",
    "model_escalation_enabled": True,
    # Complexity routing: each request is scored as simple, standard or
    # complex and sent to the matching model, so a project-scale task never
    # lands on the 3B model and "close notepad" never waits for a 14B one.
    # A task that visibly stalls is moved one tier up mid-task.
    "model_routing_enabled": True,
    # Optional per-level overrides; blank means the fast/smart/deep models
    # above. Set these to route a level to any installed model by name.
    "model_route_simple": "",
    "model_route_standard": "",
    "model_route_complex": "",
    # A model that answers but takes over a minute per call is not usable in a
    # request. Measured call times (data/model_stats.json) above this many
    # seconds are routed around; 0 disables the check.
    "model_slow_seconds": 60,
    # `python -m assistant.model_probe` measures tool-choice accuracy per
    # model. A model scoring below this is routed around. 0 disables.
    "model_min_quality": 0.6,

    # Cosine distance bar for memory retrieval: facts nearer than this
    # reach the model's turn prompt, sentences that merely share a word do
    # not. The collection is cosine space, so 0 is identical and 2 is
    # opposite; 0.9 keeps real matches and drops word-overlap junk.
    "memory_max_distance": 0.9,
    # One connection reset on the way to Ollama is often a blip, not a
    # dead endpoint. This many extra attempts (2s apart) run before the
    # escalation chain takes over. HTTP errors are never retried.
    "llm_transient_retries": 1,
    # Push-to-talk: press this key combination from any app and say one
    # command. Set to "" to disable the registration entirely.
    "push_to_talk_hotkey": "ctrl+alt+space",
    # Read-only update check, run only by `vave doctor` against a URL the
    # user sets. Empty means off: VAVE never calls home unprompted and
    # never self-installs.
    "update_check_url": "",
    # How long an agent's own credential lasts. 0 means no expiry, which is
    # only right for a workstation that deliberately holds one. The API mints
    # a fresh credential on request, so a month costs nothing to renew.
    "agent_token_ttl_seconds": 30 * 86400,
    # Settings this machine's own dashboard consults rather than the default
    # file: where another VAVE runs, and the credential this dashboard paired
    # with to reach it. The token is a SECRET_KEY - whoever holds it can drive
    # that machine's control plane - so it lives in config.local.json. Both
    # were written and read for a release while missing from here, which is
    # what the doctor's config-drift check kept reporting.
    "vave_server": "",
    "vave_server_token": "",
    # Move the data folder somewhere else (a drive with room, a synced folder).
    # VAVE_DATA_DIR wins over it, and the notes, the control database and the
    # backups all follow.
    "vave_data_dir": "",
    # A delegated OpenClaw job can run for minutes. Tell the user when it ends.
    "openclaw_notify_background": True,
    # Choosing a tool is not a creative act. Ollama's own default of 0.8 made
    # the same request pick a different action on each run.
    "llm_tool_temperature": 0.1,
    "llm_chat_temperature": 0.7,
    # Thinking models reason before answering. Useful for prose, expensive for
    # choosing a tool: measured at minutes per turn on a routed 4B model.
    "ollama_think": False,
    # Where Ollama is listening. Point this elsewhere for a second instance
    # (a CPU-only one, say) or for Ollama on another machine.
    "ollama_url": "http://localhost:11434",
    # Passed through to Ollama as num_gpu; null leaves the server default.
    "ollama_num_gpu": None,
    # A model running on the CPU needs longer to read a long prompt than one
    # on a GPU. A timeout is indistinguishable from "no model", so be generous.
    "llm_timeout_seconds": 300,

    "telegram_bot_token": "",
    "telegram_chat_id": "",
    
    "email_address": "",
    "email_app_password": "",
    
    # Control plane API. Authentication is on by default; callers on this
    # machine are trusted so the desktop app keeps working without a token.
    "api_require_auth": True,
    "api_trust_localhost": True,
    # The embedded local server's bind address. These were read through
    # get_setting() but were missing from the defaults, so config drift could
    # not tell a typo from a supported setting. Loopback by default; `--server
    # --host 0.0.0.0` is the deliberate opt-in for phone access. (This block was
    # added twice during a merge; the second copy silently won, which is why a
    # repeated key in DEFAULT_CONFIG is now a test failure.)
    "api_host": "127.0.0.1",
    "api_port": 8765,
    "api_rate_limit_per_minute": 120,
    # EventSource cannot set an Authorization header. The browser gets a
    # single-use ticket for the event stream; this only keeps `?token=`
    # working for a client that cannot be updated, at the cost of a device
    # token in browser history, proxy logs and Referer headers.
    "api_sse_query_token": False,
    # Extra origins allowed to READ cross-origin API responses (same-origin
    # callers like the served PWA need nothing). Empty = same-origin only.
    # Pairing endpoints additionally reject any cross-origin browser request.
    "api_cors_origins": [],
    "device_token_ttl_seconds": 2592000,
    # Send approvals, failures and security events to Telegram as well as the
    # phone's own connection. This is the master switch for automatic pushes;
    # even when it is on, the policy below keeps the phone quiet by default.
    "notify_telegram": False,
    # What may reach the phone without being asked: "off" (nothing automatic -
    # notifications wait for the chat's /digest pull), "urgent" (approvals and
    # security only), or "all". Never audio, never calls: one text message.
    "notify_telegram_policy": "off",
    # Hours when no push may arrive except security events, e.g. "08:30-17:00".
    # Empty = no quiet window. Set from the phone with /quiet.
    "notify_quiet_hours": "",
    # Extra chats allowed to talk to VAVE, with lesser roles than the owner:
    # [{"chat_id": "123", "role": "family"|"guest"}]. Owner-only from chat.
    "telegram_peers": [],
    # Other chat channels (assistant/channels/). Both are opt-in and silent
    # until someone in that chat writes first; unknown senders are guests.
    # channel_peers: [{"channel": "whatsapp"|"sms", "from": "+91...",
    #                  "role": "owner"|"family"|"guest"}]
    "whatsapp_enabled": False,
    "whatsapp_access_token": "",
    "whatsapp_phone_number_id": "",
    "whatsapp_verify_token": "",
    "whatsapp_api_version": "v20.0",
    "sms_enabled": False,
    "twilio_account_sid": "",
    "twilio_auth_token": "",
    "twilio_from_number": "",
    "channel_peers": [],
    # Incoming Twilio voice calls (assistant/channels/voice_twilio.py).
    # VAVE never dials out: it answers, takes one spoken instruction and
    # speaks the reply. Uses the twilio_* credentials above.
    "voice_calls_enabled": False,
    # Web Push to the PWA (assistant/web_push.py). Off by default; when on,
    # the same quiet policy as Telegram decides what may buzz the phone.
    # VAPID keys are generated on first enable (needs pywebpush + py_vapid)
    # or can be set here manually.
    "web_push_enabled": False,
    "web_push_vapid_public": "",
    "web_push_vapid_private": "",
    "web_push_vapid_subject": "mailto:vave@localhost",

    # Web work is many small tool calls, so one task step gets a longer loop.
    "agent_max_steps": 15,
    # Seeing the browser matters: some sites serve an empty page to a headless
    # one, and a login has to be done by a person in a window they can see.
    "browser_headless": False,
    # Attach to an existing browser via Chrome DevTools Protocol (CDP) if available.
    "browser_cdp_url": "http://127.0.0.1:9222",
    # Automatically pick up interrupted tasks on startup.
    "auto_resume_tasks": True,

    # Disk preservation policy: the GUI flags low free space on the system
    # drive below this many gigabytes.
    "disk_warning_gb": 15.0,

    # Desktop presence. A small always-on-top pill shows what VAVE is doing
    # while the dashboard is hidden, and a tray icon brings the window back.
    # Off means neither is created.
    "presence_enabled": True,
    # Where the pill sits, as [x, y]; [] means bottom-right. Dragging it
    # updates this.
    "presence_position": [],
    # How long a reply or a heard phrase stays in the pill.
    "presence_hold_seconds": 8,
    # Freeze 3D orb motion while preserving live state colours and messages.
    "presence_reduced_motion": False,
    # Auto-unload idle Ollama models after this many minutes (0 = disabled).
    "ollama_idle_unload_minutes": 0,
    # Serve the local control-plane API over self-signed HTTPS when enabled.
    "api_tls_enabled": False,
    # Keep a memory-only ring buffer of the last 10 non-secret copies.
    "clipboard_history_enabled": True,
    # The window's X hides the dashboard and leaves VAVE running in the tray
    # instead of quitting. Off restores plain close.
    "close_to_tray": True,

    # Voice output on/off. The mute commands write this, and the controller
    # reads it, so it belongs with the other defaults.
    "speech_enabled": True,

    # Point and ask: Ctrl+Shift+T, drag a box over the screen, VAVE reads that
    # area and answers. It only reads - it never clicks or types there.
    "point_at_enabled": True,
    "point_at_question": (
        "What is this? Explain it in a few sentences and tell me what I "
        "should do next."),

    # The dashboard once answered a few phrases with canned demo results for
    # the hackathon stage. Off by default: those replies looked real but no
    # file was searched and no email was read.
    "demo_commands_enabled": False,

    # Guided walkthroughs: "walk me through saving a file" reads a curated
    # step list from data/walkthroughs.json. No model is needed at run time.
    # guidance_highlight rings the named control on screen.
    "guidance_enabled": True,
    "guidance_highlight": True,

    # Darker quiet text for bright rooms and low-quality screens. A display
    # preference, nothing else: it changes only text tones.
    "high_contrast": False,

    # Folder knowledge is opt-in: nothing is indexed until a folder is listed
    # here. Caps keep one large folder from filling the vector store.
    "knowledge_folders": [],
    "knowledge_max_files": 200,
    "knowledge_max_file_bytes": 2097152,
    "knowledge_auto_refresh_minutes": 0,
    # Semantic memory hygiene: duplicates collapse and the newest N facts are
    # kept (0 = no cap). `python -m assistant.memory --prune` does it on demand.
    "memory_max_facts": 2000,

    # Scheduled routines: commands VAVE runs on a timer, independent of the
    # phrase routines below. Empty means nothing is scheduled. Each entry is
    # {"name": "...", "command": "...", "every_minutes": 60,
    #  "enabled": true}; a routine that comes due while VAVE is closed runs
    # once on the next start rather than every missed turn.
    "scheduled_routines": [],

    # Speech recognition. "auto" uses faster-whisper offline when it is
    # installed and falls back to Google's recogniser - which sends audio off
    # this machine, so the listen status line and `vave doctor` both say which
    # one is in use. "whisper" stays
    # offline; "google" skips the local engine entirely.
    "stt_engine": "auto",
    "whisper_model": "base.en",

    # Set true by the first-run setup wizard (or by dismissing it) so it
    # shows exactly once on a fresh install.
    "setup_complete": False,

    # The local vision model used for pictures and screen crops.
    "vlm_model": "moondream:latest",
    "vlm_timeout_seconds": 120,

    # Coding workflow: how many coder/test-writer agents may run at once,
    # how long one test command may take, and an optional override for
    # projects whose test command cannot be detected.
    "antigravity_cli_path": "",
    "opencode_cli_path": "",
    "openclaw_cli_path": "",
    "opencode_only_for_complex": True,
    "coding_max_parallel_agents": 3,
    "coding_test_timeout_seconds": 300,
    "coding_test_command": "",

    # Background health sweep cadence in seconds. 0 disables it.
    "health_sweep_seconds": 60,

    # Reliability supervisor. It runs lightweight checks in long-lived modes;
    # `vave doctor` adds network and hardware probes on demand.
    "reliability_supervisor_interval_seconds": 60,
    "reliability_failure_threshold": 3,
    "reliability_recovery_seconds": 300,
    "doctor_probe_timeout_seconds": 3,

    # Smart home bridge. Empty URL disables the Home Assistant tools; the
    # long-lived access token lives in the secret store as "homeassistant".
    "home_assistant_url": "",

    # Folders a paired phone can reach. Nothing is shared until you list one.
    # Example: ["~/Documents", "~/Pictures"]
    "file_shares": [],
    "files_allow_write": True,
    "files_allow_delete": False,

    "default_volume_step": 5,
    "listen_timeout_seconds": 8,
    "listen_phrase_time_limit_seconds": 25,
    "listen_pause_threshold_seconds": 2.0,
    "normal_pause_seconds": 2.0,
    "notes_pause_seconds": 3.0,
    "normal_max_phrase_time": 25,
    "notes_max_phrase_time": 60,

    # Hands-free wake word. openwakeword ships a handful of pretrained models;
    # "hey_jarvis" is the closest fit and is downloaded on first use. A custom
    # model can be pointed at by giving a path to a .onnx/.tflite file instead.
    "wakeword_model": "hey_jarvis",
    "wakeword_threshold": 0.6,

    "websites": {
        "youtube": "https://www.youtube.com",
        "google": "https://www.google.com",
        "gmail": "https://mail.google.com",
        "github": "https://github.com",
        "chatgpt": "https://chatgpt.com",
        "whatsapp": "https://web.whatsapp.com",
        "whatsapp web": "https://web.whatsapp.com",
        "instagram": "https://www.instagram.com"
    },
    
    "routines": {
        "good morning": [
            "what time is it",
            "what is the battery percentage",
            "read my emails"
        ],
        "focus mode": [
            "set volume to 20",
            "open chatgpt"
        ],
        "dev mode": [
            "split screen code and cmd",
            "set volume to 30"
        ],
        "split screen": [
            "split screen notepad and calculator"
        ],
        "movie mode": [
            "open netflix",
            "maximize netflix",
            "set volume to 60"
        ]
    },
    "safety": {
        "voice": {
            "mode": "allow",
            "allow_safe": True,
            "allow_sensitive": True,
            "allow_destructive": False,
            "confirm_sensitive": False,
            "confirm_destructive": True
        },
        # Work ordered from the API or the phone lives here. It is not a
        # spoken request in front of a person, so it gets the phone's limits
        # rather than inheriting voice's allow_sensitive.
        "mobile": {
            "mode": "allow",
            "allow_safe": True,
            "allow_sensitive": False,
            "allow_destructive": False,
            "confirm_sensitive": True,
            "confirm_destructive": True
        },
        # A command typed into the dashboard is not spoken: it is answered
        # by the in-app approval card. Same limits as voice otherwise, so
        # typing is not a way around the destructive-step confirmation.
        "desktop": {
            "mode": "allow",
            "allow_safe": True,
            "allow_sensitive": True,
            "allow_destructive": False,
            "confirm_sensitive": False,
            "confirm_destructive": True
        },
        "telegram": {
            "mode": "allow",
            "allow_safe": True,
            "allow_sensitive": False,
            "allow_destructive": False,
            "confirm_sensitive": True,
            "confirm_destructive": True
        },
        "routine": {
            "mode": "allow",
            "allow_safe": True,
            "allow_sensitive": True,
            "allow_destructive": True,
            "confirm_sensitive": False,
            "confirm_destructive": False
        }
    },
    "overwatch": {
        "max_z_order": 3,
        "scan_interval": 1.0,
        "rules": [
            {
                "target_text": "submit",
                "auto_click": False,
                "require_focus": False,
                "pattern": "exact"
            },
            {
                "target_text": "proceed",
                "auto_click": False,
                "require_focus": False,
                "pattern": "exact"
            },
            {
                "target_text": "yes",
                "auto_click": False,
                "require_focus": False,
                "pattern": "exact"
            }
        ]
    }
}

# Credentials do not belong in a file that is committed. Anything in
# config.local.json wins over config.json, and that file is git-ignored, so a
# token lives on the machine that uses it instead of in the repository.
LOCAL_CONFIG_FILE = CONFIG_FILE.parent / "config.local.json"

# Keys that must never be written back to the shared config.json.
SECRET_KEYS = frozenset({
    "telegram_bot_token", "telegram_chat_id", "email_app_password",
    "featherless_api_key", "cloud_api_key", "cloud_api_keys",
    "gitlab_token", "openai_api_key", "anthropic_api_key",
    "whatsapp_access_token", "whatsapp_verify_token",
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

_STRING_LIMITS = {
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
    CONFIG_FILE.write_text(
        json.dumps(DEFAULT_CONFIG, indent=4),
        encoding="utf-8"
    )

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

def save_config(config, create_backup=True):
    data = json.dumps(config, indent=4)
    if create_backup and CONFIG_FILE.exists():
        previous = CONFIG_FILE.read_text(encoding="utf-8", errors="replace")
        _atomic_write_text(
            _config_backup_path(),
            previous,
            ".config-backup.",
        )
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
    with _config_lock:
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
                 if key in SECRET_KEYS and sanitized.get(key)}
        if moved:
            local_config, _ = _read_local_config()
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
    if key in SECRET_KEYS:
        return _update_local_setting(key, value)
    if key not in DEFAULT_CONFIG:
        raise ValueError(
            f"{key!r} is not a setting this version reads; "
            "add it to DEFAULT_CONFIG in assistant/config.py first")

    # The threading lock orders threads in one process; the file lock
    # orders processes. A GUI and a CLI run share config.json, and a
    # read-modify-write with only the thread lock could lose one side's
    # change to the other's.
    from assistant.filelock import locked
    with _config_lock, locked(CONFIG_FILE):
        # Work on a copy: load_config() returns the shared cache, and the
        # secret-stripping below used to destroy cached credentials in memory.
        config = copy.deepcopy(load_config())
        config[key] = value
        # The cache holds values merged from config.local.json; writing it back
        # wholesale would copy a credential into the shared file.
        for secret in SECRET_KEYS:
            config.pop(secret, None)
        config, issues = validate_config(config)
        rejected = [item for item in issues if item.get("path") == key]
        if rejected and config.get(key) != value:
            raise ValueError(rejected[0]["message"])
        save_config(config)


def _update_local_setting(key, value):
    global _local_mtime
    with _config_lock:
        local_config, _ = _read_local_config()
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
