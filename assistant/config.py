import logging
logger = logging.getLogger(__name__)

import copy
import json
import os
import tempfile
import threading
from pathlib import Path

from assistant import paths as _paths

PROJECT_ROOT = Path(__file__).resolve().parent.parent
# Settings must be writable by a standard user even when the program is
# installed under Program Files, so the file resolves through the
# writable profile (see assistant/paths).
CONFIG_FILE = _paths.state_root() / "config.json"

DEFAULT_CONFIG = {
    "user_name": "Sohail",
    "assistant_name": "Tejas",
    "voice_rate": 170,
    "voice_volume": 1.0,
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
    # Two brains, picked per task. The small one is quick and handles the
    # atomic desktop work well; the large one is for genuine reasoning -
    # planning, research, code, anything with several moving parts. Escalation
    # is automatic, and falls back to the fast model if the big one won't load.
    "llm_model_fast": "qwen2.5:3b",
    "llm_model_smart": "qwen3:4b",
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
    # Read-only update check, run only by `tejas doctor` against a URL the
    # user sets. Empty means off: TEJAS never calls home unprompted and
    # never self-installs.
    "update_check_url": "",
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
    # not tell a typo from a supported setting.
    "api_host": "0.0.0.0",
    "api_port": 8765,
    "api_rate_limit_per_minute": 120,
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
    # Extra chats allowed to talk to TEJAS, with lesser roles than the owner:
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
    # TEJAS never dials out: it answers, takes one spoken instruction and
    # speaks the reply. Uses the twilio_* credentials above.
    "voice_calls_enabled": False,
    # Web Push to the PWA (assistant/web_push.py). Off by default; when on,
    # the same quiet policy as Telegram decides what may buzz the phone.
    # VAPID keys are generated on first enable (needs pywebpush + py_vapid)
    # or can be set here manually.
    "web_push_enabled": False,
    "web_push_vapid_public": "",
    "web_push_vapid_private": "",
    "web_push_vapid_subject": "mailto:tejas@localhost",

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

    # Desktop presence. A small always-on-top pill shows what TEJAS is doing
    # while the dashboard is hidden, and a tray icon brings the window back.
    # Off means neither is created.
    "presence_enabled": True,
    # Where the pill sits, as [x, y]; [] means bottom-right. Dragging it
    # updates this.
    "presence_position": [],
    # How long a reply or a heard phrase stays in the pill.
    "presence_hold_seconds": 8,
    # The window's X hides the dashboard and leaves TEJAS running in the tray
    # instead of quitting. Off restores plain close.
    "close_to_tray": True,

    # Voice output on/off. The mute commands write this, and the controller
    # reads it, so it belongs with the other defaults.
    "speech_enabled": True,

    # Point and ask: Ctrl+Shift+T, drag a box over the screen, TEJAS reads that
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

    # Scheduled routines: commands TEJAS runs on a timer, independent of the
    # phrase routines below. Empty means nothing is scheduled. Each entry is
    # {"name": "...", "command": "...", "every_minutes": 60,
    #  "enabled": true}; a routine that comes due while TEJAS is closed runs
    # once on the next start rather than every missed turn.
    "scheduled_routines": [],

    # Speech recognition. "auto" uses faster-whisper offline when it is
    # installed and falls back to Google's recogniser - which sends audio off
    # this machine, so the listen status line and `tejas doctor` both say which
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

    # Background health sweep cadence in seconds. 0 disables it.
    "health_sweep_seconds": 60,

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
    "telegram_bot_token", "email_app_password", "featherless_api_key",
    "cloud_api_key", "cloud_api_keys", "gitlab_token", "openai_api_key",
    "anthropic_api_key",
    "whatsapp_access_token", "whatsapp_verify_token",
    "twilio_account_sid", "twilio_auth_token",
    "web_push_vapid_private",
})

_config_cache = None
_config_mtime = 0
_local_mtime = 0

# Reads and writes race between the voice loop, task workers and the API.
_config_lock = threading.RLock()

def create_default_config():
    # First run on a fresh profile: the directory may not exist yet.
    CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(
        json.dumps(DEFAULT_CONFIG, indent=4),
        encoding="utf-8"
    )

def deep_merge(base, override):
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


def load_config():
    global _config_cache, _config_mtime, _local_mtime
    with _config_lock:
        if not CONFIG_FILE.exists():
            create_default_config()

        try:
            current_mtime = os.path.getmtime(CONFIG_FILE)
            local_config, local_mtime = _read_local_config()

            if (_config_cache is not None and current_mtime == _config_mtime
                    and local_mtime == _local_mtime):
                return _config_cache

            with open(CONFIG_FILE, "r", encoding="utf-8") as file:
                user_config = json.load(file)

            # Deep-copy the defaults: deep_merge copies only the top level, so a
            # nested default (websites, safety) would otherwise be shared with the
            # cached config and a later edit would change DEFAULT_CONFIG itself.
            merged = deep_merge(copy.deepcopy(DEFAULT_CONFIG), user_config)
            _config_cache = deep_merge(merged, local_config)
            _config_mtime = current_mtime
            _local_mtime = local_mtime

            return _config_cache

        except Exception as error:
            logger.warning("Config error: %s. Using default config.", error)
            return copy.deepcopy(DEFAULT_CONFIG)

def save_config(config):
    data = json.dumps(config, indent=4)
    fd, tmp_name = tempfile.mkstemp(dir=str(CONFIG_FILE.parent),
                                    prefix=".config.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            file.write(data)
        os.replace(tmp_name, CONFIG_FILE)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    global _config_mtime
    with _config_lock:
        _config_mtime = 0

def get_setting(key, default=None):
    config = load_config()
    return config.get(key, default)

def update_setting(key, value):
    """Change one setting. Credentials go to the untracked local file."""
    if key in SECRET_KEYS:
        return _update_local_setting(key, value)

    # The threading lock orders threads in one process; the file lock
    # orders processes. A GUI and a CLI run share config.json, and a
    # read-modify-write with only the thread lock could lose one side's
    # change to the other's.
    from assistant.file_lock import locked
    with _config_lock, locked(CONFIG_FILE):
        # Work on a copy: load_config() returns the shared cache, and the
        # secret-stripping below used to destroy cached credentials in memory.
        config = copy.deepcopy(load_config())
        config[key] = value
        # The cache holds values merged from config.local.json; writing it back
        # wholesale would copy a credential into the shared file.
        for secret in SECRET_KEYS:
            config.pop(secret, None)
        save_config(config)


def _update_local_setting(key, value):
    global _local_mtime
    with _config_lock:
        local_config, _ = _read_local_config()
        local_config[key] = value
        data = json.dumps(local_config, indent=4)
        fd, tmp_name = tempfile.mkstemp(dir=str(LOCAL_CONFIG_FILE.parent),
                                        prefix=".config-local.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                file.write(data)
            os.replace(tmp_name, LOCAL_CONFIG_FILE)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
        _local_mtime = 0
