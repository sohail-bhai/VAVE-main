"""The shape of the control-plane database: schema and ordered migrations.

Split out of store.py. The store is the code that talks SQL; the shape of
the data is a list, not behaviour, and it is long enough to hide the code
behind it. Tests pin that the migration names only ever grow - see
tests/test_store_migrations.py.
"""

SCHEMA = """
CREATE TABLE IF NOT EXISTS devices (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    platform TEXT,
    status TEXT NOT NULL,
    last_seen REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS helpers (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    framework TEXT NOT NULL,
    device_id TEXT,
    status TEXT NOT NULL,
    capabilities TEXT NOT NULL,
    current_task_id TEXT,
    last_active REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    goal TEXT NOT NULL,
    status TEXT NOT NULL,
    helper_id TEXT,
    device_id TEXT,
    summary TEXT,
    checkpoint TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS task_steps (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    position INTEGER NOT NULL,
    label TEXT NOT NULL,
    status TEXT NOT NULL,
    detail TEXT,
    FOREIGN KEY (task_id) REFERENCES tasks (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS permissions (
    id TEXT PRIMARY KEY,
    task_id TEXT,
    resource TEXT NOT NULL,
    actions TEXT NOT NULL,
    device_id TEXT,
    status TEXT NOT NULL,
    granted_at REAL NOT NULL,
    expires_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS approvals (
    id TEXT PRIMARY KEY,
    task_id TEXT,
    action TEXT NOT NULL,
    question TEXT NOT NULL,
    reason TEXT,
    impact TEXT,
    status TEXT NOT NULL,
    created_at REAL NOT NULL,
    resolved_at REAL
);

CREATE TABLE IF NOT EXISTS activity_events (
    id TEXT PRIMARY KEY,
    task_id TEXT,
    type TEXT NOT NULL,
    message TEXT NOT NULL,
    actor TEXT,
    device_id TEXT,
    timestamp REAL NOT NULL,
    metadata TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_steps_task ON task_steps (task_id, position);
CREATE INDEX IF NOT EXISTS idx_events_time ON activity_events (timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_events_task ON activity_events (task_id);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks (status, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_approvals_status ON approvals (status, created_at DESC);
"""

# Ordered, named migrations. Every schema change goes here rather than into
# SCHEMA, so an existing data/control.db is upgraded in place instead of
# silently missing columns. Names are permanent; never renumber or reorder.
MIGRATIONS = [
    ("0001_baseline", SCHEMA),
    ("0002_device_pairing", [
        ("devices", "token_hash", "ALTER TABLE devices ADD COLUMN token_hash TEXT"),
        ("devices", "paired_at", "ALTER TABLE devices ADD COLUMN paired_at REAL"),
    ]),
    ("0003_policy_rules", """
        CREATE TABLE IF NOT EXISTS policy_rules (
            id TEXT PRIMARY KEY,
            capability TEXT NOT NULL,
            decision TEXT NOT NULL,
            agent_id TEXT,
            task_id TEXT,
            resource TEXT,
            reason TEXT,
            created_at REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_rules_capability ON policy_rules (capability);
    """),
    ("0004_approval_capabilities", [
        ("approvals", "capability", "ALTER TABLE approvals ADD COLUMN capability TEXT"),
        ("approvals", "resource", "ALTER TABLE approvals ADD COLUMN resource TEXT"),
        ("approvals", "risk", "ALTER TABLE approvals ADD COLUMN risk TEXT"),
        ("approvals", "agent_id", "ALTER TABLE approvals ADD COLUMN agent_id TEXT"),
        ("approvals", "seconds", "ALTER TABLE approvals ADD COLUMN seconds INTEGER"),
    ]),
    ("0005_agent_health", [
        ("helpers", "version", "ALTER TABLE helpers ADD COLUMN version TEXT"),
        ("helpers", "endpoint", "ALTER TABLE helpers ADD COLUMN endpoint TEXT"),
        ("helpers", "metadata", "ALTER TABLE helpers ADD COLUMN metadata TEXT"),
        ("helpers", "enabled", "ALTER TABLE helpers ADD COLUMN enabled INTEGER DEFAULT 1"),
        ("helpers", "last_heartbeat", "ALTER TABLE helpers ADD COLUMN last_heartbeat REAL"),
        ("helpers", "success_count", "ALTER TABLE helpers ADD COLUMN success_count INTEGER DEFAULT 0"),
        ("helpers", "error_count", "ALTER TABLE helpers ADD COLUMN error_count INTEGER DEFAULT 0"),
        ("helpers", "latencies", "ALTER TABLE helpers ADD COLUMN latencies TEXT"),
    ]),
    ("0006_device_capabilities", [
        ("devices", "capabilities", "ALTER TABLE devices ADD COLUMN capabilities TEXT"),
    ]),
    ("0007_permission_agent", [
        ("permissions", "agent_id", "ALTER TABLE permissions ADD COLUMN agent_id TEXT"),
    ]),
    ("0008_step_graph", [
        ("task_steps", "depends_on", "ALTER TABLE task_steps ADD COLUMN depends_on TEXT"),
        ("task_steps", "agent_id", "ALTER TABLE task_steps ADD COLUMN agent_id TEXT"),
        ("task_steps", "capability", "ALTER TABLE task_steps ADD COLUMN capability TEXT"),
    ]),
    ("0009_step_attempts", [
        ("task_steps", "attempts", "ALTER TABLE task_steps ADD COLUMN attempts INTEGER DEFAULT 0"),
        ("task_steps", "artifacts", "ALTER TABLE task_steps ADD COLUMN artifacts TEXT"),
    ]),
    ("0010_event_details", [
        ("activity_events", "agent_id", "ALTER TABLE activity_events ADD COLUMN agent_id TEXT"),
        ("activity_events", "capability", "ALTER TABLE activity_events ADD COLUMN capability TEXT"),
        ("activity_events", "risk", "ALTER TABLE activity_events ADD COLUMN risk TEXT"),
        ("activity_events", "approval_id", "ALTER TABLE activity_events ADD COLUMN approval_id TEXT"),
        ("activity_events", "result", "ALTER TABLE activity_events ADD COLUMN result TEXT"),
    ]),
    ("0011_secrets", """
        CREATE TABLE IF NOT EXISTS secrets (
            name TEXT PRIMARY KEY,
            ciphertext TEXT NOT NULL,
            description TEXT,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        );
    """),
    ("0012_device_token_expiry", [
        ("devices", "token_expires_at", "ALTER TABLE devices ADD COLUMN token_expires_at REAL DEFAULT 0.0"),
    ]),
    ("0013_persistent_notifications", """
        CREATE TABLE IF NOT EXISTS notifications (
            id TEXT PRIMARY KEY,
            type TEXT NOT NULL,
            urgency TEXT NOT NULL,
            message TEXT NOT NULL,
            task_id TEXT,
            agent_id TEXT,
            capability TEXT,
            risk TEXT,
            approval_id TEXT,
            needs_answer INTEGER NOT NULL DEFAULT 0,
            read INTEGER NOT NULL DEFAULT 0,
            timestamp REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_notifications_time ON notifications (timestamp DESC);
    """),
    ("0014_secret_scopes", [
        ("secrets", "allowed_capabilities", "ALTER TABLE secrets ADD COLUMN allowed_capabilities TEXT DEFAULT ''"),
    ]),
    ("0015_drive_sync_state", """
        CREATE TABLE IF NOT EXISTS drive_sync_state (
            file_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            mime_type TEXT NOT NULL,
            modified_time TEXT NOT NULL,
            last_indexed_at REAL NOT NULL,
            chunk_count INTEGER DEFAULT 0,
            etag TEXT DEFAULT '',
            web_view_link TEXT DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_drive_sync_indexed ON drive_sync_state (last_indexed_at DESC);
        CREATE INDEX IF NOT EXISTS idx_drive_sync_name ON drive_sync_state (name);
    """),
    ("0016_rate_limits", """
        CREATE TABLE IF NOT EXISTS rate_limit_buckets (
            key TEXT PRIMARY KEY,
            tokens REAL NOT NULL,
            last_updated REAL NOT NULL,
            window_seconds REAL NOT NULL DEFAULT 60.0
        );
        CREATE INDEX IF NOT EXISTS idx_rate_limit_updated ON rate_limit_buckets (last_updated);
    """),
    ("0017_token_rotation_audit", """
        CREATE TABLE IF NOT EXISTS token_rotations (
            id TEXT PRIMARY KEY,
            device_id TEXT NOT NULL,
            rotated_at REAL NOT NULL,
            reason TEXT DEFAULT '',
            ip_address TEXT DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_rotations_device ON token_rotations (device_id, rotated_at DESC);
    """),
    ("0018_command_shortcuts", """
        CREATE TABLE IF NOT EXISTS command_usage (
            command_pattern TEXT PRIMARY KEY,
            call_count INTEGER NOT NULL DEFAULT 1,
            last_used REAL NOT NULL,
            category TEXT DEFAULT 'general'
        );
        CREATE INDEX IF NOT EXISTS idx_cmd_usage_count ON command_usage (call_count DESC);
    """),
    ("0019_command_shortcuts_table", """
        CREATE TABLE IF NOT EXISTS command_shortcuts (
            trigger TEXT PRIMARY KEY,
            expansion TEXT NOT NULL,
            created_at REAL NOT NULL,
            use_count INTEGER NOT NULL DEFAULT 0,
            last_used REAL
        );
    """),
    # Where the goal came from. The executor used to assume every control
    # plane task was remote, so a goal typed into the dashboard's Web page ran
    # under the phone's stricter policy. The column lets the caller say.
    ("0020_task_origin", [
        ("tasks", "origin", "ALTER TABLE tasks ADD COLUMN origin TEXT DEFAULT ''"),
    ]),
    ("0021_task_claims", [
        ("tasks", "owner", "ALTER TABLE tasks ADD COLUMN owner TEXT DEFAULT ''"),
        ("tasks", "lease_until", "ALTER TABLE tasks ADD COLUMN lease_until REAL DEFAULT 0"),
    ]),
    # A helper used to borrow a paired device's token, so every remote worker was
    # the owner. One hashed credential per agent fixes that; the plaintext token
    # is returned once, at issue time, and never stored.
    ("0022_agent_tokens", """
        CREATE TABLE IF NOT EXISTS agent_tokens (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            agent_id TEXT NOT NULL,
            name TEXT NOT NULL DEFAULT '',
            token_hash TEXT NOT NULL UNIQUE,
            capabilities TEXT NOT NULL DEFAULT '',
            created_at REAL NOT NULL,
            last_used REAL
        );
        CREATE INDEX IF NOT EXISTS idx_agent_tokens_agent
            ON agent_tokens (agent_id);
    """),
    ("0023_step_fallback", [
        ("task_steps", "fallback_label", "ALTER TABLE task_steps ADD COLUMN fallback_label TEXT DEFAULT ''"),
        ("task_steps", "fallback_capability", "ALTER TABLE task_steps ADD COLUMN fallback_capability TEXT DEFAULT ''"),
        ("task_steps", "used_fallback", "ALTER TABLE task_steps ADD COLUMN used_fallback INTEGER DEFAULT 0"),
    ]),
    ("0024_secret_grants", """
        CREATE TABLE IF NOT EXISTS secret_grants (
            id TEXT PRIMARY KEY,
            task_id TEXT DEFAULT '',
            agent_id TEXT NOT NULL,
            secret_name TEXT NOT NULL,
            token_hash TEXT NOT NULL,
            status TEXT NOT NULL,
            capability TEXT DEFAULT '',
            approval_id TEXT DEFAULT '',
            created_at REAL NOT NULL,
            expires_at REAL NOT NULL,
            redeemed_at REAL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS idx_secret_grants_agent ON secret_grants (agent_id, status);
        CREATE INDEX IF NOT EXISTS idx_secret_grants_approval ON secret_grants (approval_id);
    """),
    # A credential with no end date is the same as a lost one: it keeps working
    # after the agent was retired or the machine changed hands. Expiry is
    # checked on use, and 0 still means "no expiry" for a deliberate setup.
    ("0025_agent_token_expiry", [
        ("agent_tokens", "expires_at",
         "ALTER TABLE agent_tokens ADD COLUMN expires_at REAL DEFAULT 0"),
    ]),
    # Phase 2G (ADR-0005): encrypted originals held only for the duration of
    # one config->vault migration operation. Rows are deleted on verified
    # publication or abort; a leftover row means the operation was
    # interrupted and the stage is resumable, never silently dropped.
    ("0026_secret_recovery", """
        CREATE TABLE IF NOT EXISTS secret_recovery (
            operation_id TEXT NOT NULL,
            name TEXT NOT NULL,
            ciphertext TEXT NOT NULL,
            created_at REAL NOT NULL,
            PRIMARY KEY (operation_id, name)
        );
    """),
    # RC6 final integrity (DEF-53 / DEF-55): durable Google account ownership,
    # live/demo source marker, sync status, and pending-delete state so failed
    # vector deletions never masquerade as deleted or remain searchable.
    ("0027_drive_sync_ownership", [
        ("drive_sync_state", "account_id",
         "ALTER TABLE drive_sync_state ADD COLUMN account_id TEXT NOT NULL DEFAULT ''"),
        ("drive_sync_state", "pending_delete",
         "ALTER TABLE drive_sync_state ADD COLUMN pending_delete INTEGER NOT NULL DEFAULT 0"),
        ("drive_sync_state", "sync_status",
         "ALTER TABLE drive_sync_state ADD COLUMN sync_status TEXT NOT NULL DEFAULT 'active'"),
        ("drive_sync_state", "source_mode",
         "ALTER TABLE drive_sync_state ADD COLUMN source_mode TEXT NOT NULL DEFAULT 'live'"),
    ]),
    # WP-3F.3 (DEF-12): durable webhook deduplication keyed by provider + event id
    # with TTL expiry so retried Twilio/WhatsApp webhooks never execute twice.
    ("0028_webhook_idempotency", """
        CREATE TABLE IF NOT EXISTS webhook_idempotency (
            provider TEXT NOT NULL,
            event_id TEXT NOT NULL,
            created_at REAL NOT NULL,
            expires_at REAL NOT NULL,
            PRIMARY KEY (provider, event_id)
        );
        CREATE INDEX IF NOT EXISTS idx_webhook_idempotency_expires
            ON webhook_idempotency (expires_at);
    """),
    # WP-3F.3B: durable SQLite-backed inbound job queue so webhooks never return
    # HTTP 200 before persistent acceptance, and crashes recover cleanly without
    # re-running completed or outbound-failed side effects.
    ("0029_channel_inbound_queue", """
        CREATE TABLE IF NOT EXISTS channel_inbound_queue (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            provider TEXT NOT NULL,
            event_id TEXT NOT NULL,
            sender TEXT NOT NULL,
            body TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            attempts INTEGER NOT NULL DEFAULT 0,
            max_attempts INTEGER NOT NULL DEFAULT 3,
            next_attempt_at REAL NOT NULL DEFAULT 0,
            lease_until REAL NOT NULL DEFAULT 0,
            last_error TEXT NOT NULL DEFAULT '',
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL,
            expires_at REAL NOT NULL,
            UNIQUE(provider, event_id)
        );
        CREATE INDEX IF NOT EXISTS idx_channel_inbound_status_next
            ON channel_inbound_queue (provider, status, next_attempt_at);
    """),
]
