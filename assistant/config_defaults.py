"""The settings this version reads, and what each is when it is unset.

Pure data. `config.py` merges it into whatever the file says,
`update_setting` refuses a key that is not in it, and the doctor reports
the keys it does not know. Changing a setting means changing this table
and nothing else.
"""

from assistant.identity import SPOKEN

DEFAULT_CONFIG = {
    "user_name": "Sohail",
    "assistant_name": SPOKEN,
    "conversation_style": "friend",
    "humour_enabled": True,
    "voice_engine": "system",
    "kokoro_voice": "af_heart",
    "online_speech_allowed": False,
    "online_stt_allowed": False,
    "voice_rate": 170,
    "voice_volume": 1.0,
    "require_wake_phrase": False,
    "follow_up_seconds": 8,
    "microphone_muted": False,
    "microphone_index": -1,
    "barge_in_enabled": True,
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
    # Multi-provider intelligent routing: "auto" picks by capability/tier/
    # privacy/budget/latency, "manual" honours cloud_provider order, and
    # "local_only" keeps every request on local Ollama.
    "cloud_routing_mode": "auto",
    # Provider ids explicitly turned off without deleting their saved keys.
    "cloud_disabled_providers": [],
    # Keep background jobs off cloud quotas unless opted in; reserve keeps
    # interactive foreground headroom when background jobs are allowed.
    "cloud_background_allowed": False,
    "cloud_foreground_reserve_ratio": 0.25,
    # Optional per-provider local daily request budgets and model overrides.
    "cloud_provider_daily_budgets": {},
    "cloud_provider_models": {},
    # Privacy & zero-cost guardrails. Trial tiers whose terms allow using
    # prompts to improve models (NVIDIA NIM free trial) never receive private
    # context, memory, or screenshots unless explicitly allowed.
    "cloud_allow_private_to_trial_providers": False,
    # Stored personal memories, file excerpts, clipboard, OCR, and transcripts
    # stay local-only unless the owner explicitly opts in (provider retention
    # policies alone do not grant consent). Credentials remain local-only always.
    "cloud_allow_personal_context": False,
    "cloud_zero_cost_only": True,
    "cloud_max_retries": 2,
    # Provider-specific local guards (stored in config.local.json for account id).
    "cloudflare_account_id": "",
    "cloudflare_daily_neuron_budget": 8000,
    "zai_max_concurrency": 1,
    "nvidia_rpm_budget": 30,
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
    "ollama_models_dir": "",  # Machine-local override for OLLAMA_MODELS.
    "dry_run_enabled": False,
    # Autonomous self-modification (self-evolution builds). Recording a
    # capability gap stays available either way; only implementing an
    # approved gap is gated. Default-off (DEF-16): explicit opt-in required
    # (or VAVE_DISABLE_SELF_MODIFICATION=0 for a single process).
    "self_evolution_enabled": False,
    # Passed through to Ollama as num_gpu; null leaves the server default.
    "ollama_num_gpu": None,
    # A model running on the CPU needs longer to read a long prompt than one
    # on a GPU. A timeout is indistinguishable from "no model", so be generous.
    "llm_timeout_seconds": 300,

    "email_address": "",
    "email_app_password": "",
    
    # Control plane API. Authentication is on by default; callers on this
    # machine are trusted so the desktop app keeps working without a token.
    "api_require_auth": True,
    "api_trust_localhost": True,
    "api_docs_enabled": True,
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
    # What may reach the phone without being asked: "off" (nothing automatic -
    # notifications wait in the digest the app pulls), "urgent" (approvals and
    # security only), or "all". Never audio, never calls: one text message.
    # (Renamed from notify_telegram_policy in 2C.1; the legacy key is still
    # read as a fallback so existing profiles keep their policy.)
    "notify_phone_policy": "off",
    # Hours when no push may arrive except security events, e.g. "08:30-17:00".
    # Empty = no quiet window.
    "notify_quiet_hours": "",
    # Other chat channels (assistant/channels/). Both are opt-in and silent
    # until someone in that chat writes first; unknown senders are guests.
    # channel_peers: [{"channel": "whatsapp"|"sms", "from": "+91...",
    #                  "role": "owner"|"family"|"guest"}]
    "whatsapp_enabled": False,
    "whatsapp_access_token": "",
    "whatsapp_phone_number_id": "",
    "whatsapp_verify_token": "",
    # Meta app secret: verifies X-Hub-Signature-256 on inbound WhatsApp
    # posts (raw-body HMAC). Vault-only once migrated; empty disables inbound.
    "whatsapp_app_secret": "",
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
    # the same quiet policy decides what may buzz the phone.
    # VAPID keys are generated on first enable (needs pywebpush + py_vapid)
    # or can be set here manually.
    "web_push_enabled": False,
    "web_push_vapid_public": "",
    "web_push_vapid_private": "",
    "web_push_vapid_subject": "mailto:vave@localhost",
    # Optional ntfy push relay (assistant/control/notifier.py NtfyChannel) for
    # instant Android lock-screen wakeups even if OS kills background sockets.
    "ntfy_enabled": False,
    "ntfy_topic": "",
    "ntfy_server": "https://ntfy.sh",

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
    # How long the pointer's arrow stays after it lands, in milliseconds.
    # Long enough to look across the screen and find it, short enough not to
    # sit over the app.
    "point_hold_ms": 5200,
    # The arrow normally stays until you click or press a key, with
    # `point_hold_ms` only as the backstop for walking away.
    "point_hold_until_dismissed": True,
    # A point is also spoken and, on Windows, raised as the OS alert screen
    # readers listen for - the arrow alone says nothing to a blind user.
    "point_announce_spoken": True,
    "point_announce_events": True,
    # `/teach` notes the spots you click as steps, so a demonstration can be
    # replayed with the same clicks through the normal guard.
    "teach_record_clicks": True,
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
    # How long that ring stays. It self-clears even when an end event never
    # arrives, and a colour-key window is invisible in a screenshot, so a
    # stuck one looked like a stray overlay on the desktop.
    "guidance_hold_ms": 15000,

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

    # Workspace shortcuts: "start <name>" opens these together. Each entry
    # is {"app": "code", "folder": "...", "notes": "data/notes.txt",
    # "tabs": ["https://..."]}; every key is optional. Each step goes
    # through the safety guard and one failed step does not stop the rest.
    "workspaces": {},

    # Downloads inbox: map a file kind (images, documents, archives, audio,
    # video, installers, other) to a folder inside `file_shares`. Empty means
    # each kind goes to its usual folder under the first shared folder.
    "downloads_inbox_folders": {},

    # Speech recognition. "auto" uses faster-whisper offline when installed and
    # only uses Google Web STT if the owner explicitly enables
    # `online_stt_allowed` (independent of `online_speech_allowed` for TTS) and
    # `cloud_routing_mode` is not "local_only". "whisper" stays strictly offline.
    "stt_engine": "auto",
    "whisper_model": "base.en",

    # Set true by the first-run setup wizard (or by dismissing it) so it
    # shows exactly once on a fresh install.
    "setup_complete": False,

    # The first five minutes: a Home card with real commands to try. It hides
    # itself after three recorded commands, or when the person clicks Hide.
    "try_it_dismissed": False,

    # Push the daily brief to the phone once a day (local hour, 0-23). Off
    # unless enabled; sends through ntfy when configured.
    "daily_brief_push_enabled": False,
    "daily_brief_push_hour": 18,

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
    "coding_test_command": "",
    "coding_test_timeout_seconds": 300,

    # Orchestration budget (Phase 2E, ADR-0003): one root request's shared
    # limits, inherited by every child it spawns. Nonpositive values use safe defaults. Defaults
    # sit ~2-3x above the largest legitimate chain (interactive agent ->
    # workflow -> sub-agents, or PM -> workflow -> sub-agents) so existing
    # workflows are unaffected; rationale in FOUNDATION_CONTRACTS.
    "orchestration_max_depth": 4,
    "orchestration_max_child_tasks": 64,
    "orchestration_max_concurrent": 8,
    "orchestration_max_model_calls": 400,
    "orchestration_max_hosted_requests": 24,
    "orchestration_max_hosted_retries": 6,
    "orchestration_max_tool_calls": 600,
    "orchestration_max_retries": 12,
    "orchestration_max_subprocesses": 32,
    "orchestration_max_side_effects": 120,
    "orchestration_deadline_seconds": 3600,  # bounded production root
    "swarm_max_parallel": 4,

    # Background health sweep cadence in seconds. 0 disables it.
    "health_sweep_seconds": 60,

    # Reliability supervisor. It runs lightweight checks in long-lived modes;
    # `vave doctor` adds network and hardware probes on demand.
    "reliability_supervisor_interval_seconds": 60,
    "reliability_failure_threshold": 3,
    "reliability_recovery_seconds": 300,
    "doctor_probe_timeout_seconds": 3,

    # Smart home bridge. Empty URL disables the Home Assistant tools; the
    # long-lived access token lives in the secret store as "homeassistant_token"
    # (or legacy alias "homeassistant").
    "home_assistant_url": "",
    "homeassistant_token": "",

    # GitHub and GitLab API bridges (credentials live in config.local.json / vault).
    "github_url": "https://api.github.com",
    "github_token": "",
    "gitlab_url": "https://gitlab.com",
    "gitlab_token": "",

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
        # Phase 2E WP6: scheduled routines execute unattended, so they
        # must not inherit a present-human's authority: sensitive and
        # destructive work asks first, and an unanswered ask does not
        # run. A config.json
        # with its own routine block keeps that block (user config is
        # preserved); this default governs configs without one.
        "routine": {
            "mode": "allow",
            "allow_safe": True,
            "allow_sensitive": False,
            "allow_destructive": False,
            "confirm_sensitive": True,
            "confirm_destructive": True
        },
        # Phase 2D (ADR-0002): every producer origin has an explicit
        # block. Remote origins mirror mobile's limits; an older
        # config.json without these blocks gets the same limits from
        # the guard's inline deny-safe default, so nothing widens by
        # omission. "mcp" additionally resolves confirmations as
        # plane-grant-or-immediate-deny in the broker (no 60 s stall).
        "mcp": {
            "mode": "allow",
            "allow_safe": True,
            "allow_sensitive": False,
            "allow_destructive": False,
            "confirm_sensitive": True,
            "confirm_destructive": True
        },
        "sms": {
            "mode": "allow",
            "allow_safe": True,
            "allow_sensitive": False,
            "allow_destructive": False,
            "confirm_sensitive": True,
            "confirm_destructive": True
        },
        "whatsapp": {
            "mode": "allow",
            "allow_safe": True,
            "allow_sensitive": False,
            "allow_destructive": False,
            "confirm_sensitive": True,
            "confirm_destructive": True
        },
        "voice_call": {
            "mode": "allow",
            "allow_safe": True,
            "allow_sensitive": False,
            "allow_destructive": False,
            "confirm_sensitive": True,
            "confirm_destructive": True
        },
        # The overwatch engine clicks only elements matching the user's
        # own rules, behind a kill switch and a rate limiter; that
        # scoping is its confirmation. Destructive stays denied.
        "overwatch": {
            "mode": "allow",
            "allow_safe": True,
            "allow_sensitive": True,
            "allow_destructive": False,
            "confirm_sensitive": False,
            "confirm_destructive": True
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
