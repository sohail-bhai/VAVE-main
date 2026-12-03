"""SQLite persistence for the control plane.

One file, one connection, guarded by a lock. Tasks survive a restart, which is
what makes checkpoints and recovery possible.

SQLite is deliberate for the prototype: no server to run, no extra moving
parts. The store is the only place that knows about SQL, so swapping in
PostgreSQL later means rewriting this module and nothing else.
"""

import os
import re
import sqlite3
import threading
import time
from pathlib import Path

from assistant.control.models import (
    ActivityEvent,
    Approval,
    ApprovalStatus,
    Decision,
    Device,
    DeviceStatus,
    EventType,
    Helper,
    HelperStatus,
    Permission,
    PermissionStatus,
    PolicyRule,
    RiskLevel,
    StepStatus,
    Task,
    TaskStatus,
    TaskStep,
    dumps,
    loads,
    now,
)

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
]

from assistant import paths as _paths
import logging

logger = logging.getLogger(__name__)

# A table or column name SQLite will accept, and nothing that could end the
# statement or start another one. Identifiers cannot be bound as parameters,
# so the shape is checked before the name is interpolated.
_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
DEFAULT_DB_PATH = _paths.data_root() / "control.db"


def get_default_db_path() -> Path:
    override = os.environ.get("VAVE_DATA_DIR")
    if override:
        return Path(override) / "control.db"
    # Resolved per call through the writable profile: an installed copy
    # under Program Files keeps the database in the per-user folder, so a
    # standard Windows user can actually write to it (see assistant/paths).
    from assistant import paths
    return paths.data_root() / "control.db"


class ControlStore:
    """Thread-safe SQLite storage for control-plane records."""

    def __init__(self, db_path=None):
        self.db_path = Path(db_path or get_default_db_path())
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

        # check_same_thread=False because worker threads share this connection;
        # every access is serialised through _lock.
        self._connection = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._connection.execute("PRAGMA journal_mode = WAL")
        self._lock = threading.RLock()
        self._last_rate_limit_prune = 0.0

        with self._lock:
            self._migrate()

    def close(self):
        with self._lock:
            if self._connection:
                try:
                    self._connection.close()
                except Exception:
                    logger.debug("Best-effort step failed; continuing.", exc_info=True)
                self._connection = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()

    # -- migrations ---------------------------------------------------------

    def _migrate(self):
        """Bring the database up to date, one named migration at a time.

        A migration is either a SQL script or a list of column additions,
        each guarded by the column it adds so re-running is harmless.
        """
        self._connection.execute(
            "CREATE TABLE IF NOT EXISTS schema_version ("
            "  name TEXT PRIMARY KEY,"
            "  applied_at REAL NOT NULL"
            ")")

        applied = {row["name"] for row in
                   self._connection.execute("SELECT name FROM schema_version")}

        for name, migration in MIGRATIONS:
            if name in applied:
                continue

            if isinstance(migration, str):
                self._connection.executescript(migration)
            else:
                for table, column, statement in migration:
                    if not self._has_column(table, column):
                        self._connection.execute(statement)

            self._connection.execute(
                "INSERT INTO schema_version (name, applied_at) VALUES (?, ?)",
                (name, time.time()))

        self._connection.commit()

    def _has_column(self, table, column):
        # SQLite cannot bind an identifier, so it is interpolated. Migrations
        # pass constants, but a name that is not one must never reach the
        # query: this is the one place a bad name could become SQL.
        for name in (table, column):
            if not _IDENTIFIER.fullmatch(str(name or "")):
                raise ValueError(f"Not a table or column name: {name!r}")
        rows = self._connection.execute(f"PRAGMA table_info({table})").fetchall()
        return any(row["name"] == column for row in rows)

    def schema_versions(self):
        """Migrations applied to this database, oldest first."""
        return [row["name"] for row in
                self._rows("SELECT name FROM schema_version ORDER BY applied_at")]

    # -- low level ----------------------------------------------------------

    def _write(self, sql, params=()):
        with self._lock:
            cursor = self._connection.execute(sql, params)
            self._connection.commit()
            return cursor

    def _rows(self, sql, params=()):
        with self._lock:
            return self._connection.execute(sql, params).fetchall()

    def _row(self, sql, params=()):
        with self._lock:
            return self._connection.execute(sql, params).fetchone()

    # -- devices ------------------------------------------------------------

    def save_device(self, device):
        self._write(
            "INSERT INTO devices (id, name, kind, platform, status, last_seen, "
            "token_hash, paired_at, capabilities, token_expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET name=excluded.name, kind=excluded.kind, "
            "platform=excluded.platform, status=excluded.status, "
            "last_seen=excluded.last_seen, token_hash=excluded.token_hash, "
            "paired_at=excluded.paired_at, capabilities=excluded.capabilities, "
            "token_expires_at=excluded.token_expires_at",
            (device.id, device.name, device.kind, device.platform,
             device.status.value, device.last_seen, device.token_hash,
             device.paired_at, dumps(device.capabilities),
             getattr(device, "token_expires_at", 0.0)),
        )
        return device

    def get_device_by_token(self, token_hash):
        """Look a device up by the hash of its token. Never by the token itself."""
        if not token_hash:
            return None
        return _to_device(self._row("SELECT * FROM devices WHERE token_hash = ?",
                                    (token_hash,)))

    def get_device(self, device_id):
        row = self._row("SELECT * FROM devices WHERE id = ?", (device_id,))
        return _to_device(row)

    def delete_device(self, device_id):
        """Forget a device. Its token hash goes with it, so the row is the
        only way to keep the credential valid.

        Rows that only exist while the device does are removed too. Tasks and
        token rotations stay on purpose: they are history, and deleting the
        audit trail would make a forgotten device look like it never existed.
        """
        removed = self._write("DELETE FROM devices WHERE id = ?",
                              (device_id,)).rowcount > 0
        if not removed:
            return False
        self._write("DELETE FROM helpers WHERE device_id = ?", (device_id,))
        self._write("DELETE FROM permissions WHERE device_id = ?", (device_id,))
        return True

    def list_devices(self):
        return [_to_device(row) for row in self._rows("SELECT * FROM devices ORDER BY name")]

    # -- helpers ------------------------------------------------------------

    def save_helper(self, helper):
        self._write(
            "INSERT INTO helpers (id, name, framework, device_id, status, capabilities, "
            "current_task_id, last_active, version, endpoint, metadata, enabled, "
            "last_heartbeat, success_count, error_count, latencies) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET name=excluded.name, framework=excluded.framework, "
            "device_id=excluded.device_id, status=excluded.status, "
            "capabilities=excluded.capabilities, current_task_id=excluded.current_task_id, "
            "last_active=excluded.last_active, version=excluded.version, "
            "endpoint=excluded.endpoint, metadata=excluded.metadata, "
            "enabled=excluded.enabled, last_heartbeat=excluded.last_heartbeat, "
            "success_count=excluded.success_count, error_count=excluded.error_count, "
            "latencies=excluded.latencies",
            (helper.id, helper.name, helper.framework, helper.device_id,
             helper.status.value, dumps(helper.capabilities),
             helper.current_task_id, helper.last_active, helper.version,
             helper.endpoint, dumps(helper.metadata), int(helper.enabled),
             helper.last_heartbeat, helper.success_count, helper.error_count,
             dumps(helper.latencies)),
        )
        return helper

    def get_helper(self, helper_id):
        return _to_helper(self._row("SELECT * FROM helpers WHERE id = ?", (helper_id,)))

    def list_helpers(self):
        return [_to_helper(row) for row in self._rows("SELECT * FROM helpers ORDER BY name")]

    # -- agent credentials --------------------------------------------------

    def add_agent_token(self, agent_id, name, token_hash, capabilities="",
                        expires_at=0.0):
        """Store a hash for one agent. Re-issuing replaces the previous token."""
        now_ts = time.time()
        with self._lock:
            self._connection.execute(
                "DELETE FROM agent_tokens WHERE agent_id = ?", (agent_id,))
            self._connection.execute(
                "INSERT INTO agent_tokens (agent_id, name, token_hash, capabilities, "
                "created_at, expires_at) VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(token_hash) DO UPDATE SET agent_id=excluded.agent_id",
                (agent_id, name, token_hash, capabilities, now_ts,
                 float(expires_at or 0.0)))
            self._connection.commit()

    def agent_for_token(self, token_hash):
        """The agent a presented token belongs to, or None. Marks it used.

        An expired row is reported with ``expired`` set rather than deleted
        here: deciding what to do about it - revoke and record an event - is
        the control plane's job, and this layer has no ledger.
        """
        row = self._row(
            "SELECT agent_id, name, capabilities, created_at, expires_at "
            "FROM agent_tokens WHERE token_hash = ?", (token_hash,))
        if row is None:
            return None
        expires_at = float(row["expires_at"] or 0.0)
        expired = bool(expires_at) and time.time() >= expires_at
        if not expired:
            self._write(
                "UPDATE agent_tokens SET last_used = ? WHERE token_hash = ?",
                (time.time(), token_hash))
        capabilities = [name for name in str(row["capabilities"] or "").split(",")
                        if name]
        return {"agent_id": row["agent_id"], "name": row["name"],
                "capabilities": capabilities, "created_at": row["created_at"],
                "expires_at": expires_at, "expired": expired}

    def agent_token_status(self, agent_id):
        """What the owner should be able to see about an agent's credential."""
        row = self._row(
            "SELECT agent_id, name, capabilities, created_at, last_used, "
            "expires_at FROM agent_tokens WHERE agent_id = ?", (agent_id,))
        if row is None:
            return None
        expires_at = float(row["expires_at"] or 0.0)
        return {
            "agent_id": row["agent_id"],
            "name": row["name"],
            "capabilities": [name for name in
                             str(row["capabilities"] or "").split(",") if name],
            "created_at": row["created_at"],
            "last_used": row["last_used"],
            "expires_at": expires_at,
            "expired": bool(expires_at) and time.time() >= expires_at,
        }

    def revoke_agent_tokens(self, agent_id):
        self._write("DELETE FROM agent_tokens WHERE agent_id = ?", (agent_id,))

    # -- tasks --------------------------------------------------------------

    def save_task(self, task):
        self._write(
            "INSERT INTO tasks (id, goal, status, helper_id, device_id, summary, "
            "origin, checkpoint, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET goal=excluded.goal, status=excluded.status, "
            "helper_id=excluded.helper_id, device_id=excluded.device_id, "
            "summary=excluded.summary, origin=excluded.origin, "
            "checkpoint=excluded.checkpoint, updated_at=excluded.updated_at",
            (task.id, task.goal, task.status.value, task.helper_id, task.device_id,
             task.summary, str(getattr(task, "origin", "") or ""),
             dumps(task.checkpoint), task.created_at, task.updated_at),
        )
        return task

    def get_task(self, task_id):
        return _to_task(self._row("SELECT * FROM tasks WHERE id = ?", (task_id,)))

    def transition_task(self, task_id, status, summary=None):
        """Move a task's status only while it is not already terminal.

        The loser of a race must not replace the winner's ending: when the
        task has already completed, failed or been cancelled, this writes
        nothing and returns False. `summary=None` leaves the summary alone,
        so a late writer cannot overwrite it either.
        """
        terminal = [s.value for s in TaskStatus if s.is_terminal]
        sets = "status = ?, updated_at = ?"
        params = [status.value, now()]
        if summary is not None:
            sets += ", summary = ?"
            params.append(str(summary))
        params.append(task_id)
        params.extend(terminal)
        cursor = self._write(
            f"UPDATE tasks SET {sets} WHERE id = ? "
            f"AND status NOT IN ({','.join('?' * len(terminal))})",
            tuple(params))
        return bool(cursor.rowcount)

    def save_task_checkpoint(self, task_id, checkpoint):
        """Persist progress context without touching status or summary.

        A full save_task would write the status the caller last saw, which
        resurrects a task that was cancelled while the worker was busy.
        """
        self._write(
            "UPDATE tasks SET checkpoint = ?, updated_at = ? WHERE id = ?",
            (dumps(checkpoint), now(), task_id))

    def list_tasks(self, limit=50, active_only=False):
        sql = "SELECT * FROM tasks"
        params = []
        if active_only:
            active = (TaskStatus.PENDING.value, TaskStatus.RUNNING.value,
                      TaskStatus.WAITING_APPROVAL.value)
            sql += f" WHERE status IN ({','.join('?' * len(active))})"
            params.extend(active)
        sql += " ORDER BY updated_at DESC LIMIT ?"
        params.append(limit)
        return [_to_task(row) for row in self._rows(sql, tuple(params))]

    def claim_task(self, task_id, owner, lease_until, now):
        """Take a task for `owner` unless someone else holds a live lease.

        One conditional UPDATE, so two processes sharing the database cannot
        both win. A lease that has run out (its owner crashed) can be taken.
        """
        return self._write(
            "UPDATE tasks SET owner = ?, lease_until = ? WHERE id = ? AND "
            "(owner = '' OR owner = ? OR lease_until < ?)",
            (owner, lease_until, task_id, owner, now)).rowcount == 1

    def renew_task_claim(self, task_id, owner, lease_until):
        """Extend a lease. False when this owner no longer holds the task."""
        return self._write(
            "UPDATE tasks SET lease_until = ? WHERE id = ? AND owner = ?",
            (lease_until, task_id, owner)).rowcount == 1

    def release_task_claim(self, task_id, owner):
        self._write("UPDATE tasks SET owner = '', lease_until = 0 "
                    "WHERE id = ? AND owner = ?", (task_id, owner))

    # -- steps --------------------------------------------------------------

    def save_step(self, step):
        self._write(
            "INSERT INTO task_steps (id, task_id, position, label, status, detail, "
            "depends_on, agent_id, capability, fallback_label, fallback_capability, "
            "used_fallback, attempts, artifacts) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET label=excluded.label, "
            "status=excluded.status, detail=excluded.detail, "
            "depends_on=excluded.depends_on, agent_id=excluded.agent_id, "
            "capability=excluded.capability, fallback_label=excluded.fallback_label, "
            "fallback_capability=excluded.fallback_capability, "
            "used_fallback=excluded.used_fallback, attempts=excluded.attempts, "
            "artifacts=excluded.artifacts",
            (step.id, step.task_id, step.position, step.label,
             step.status.value, step.detail, dumps(step.depends_on),
             step.agent_id, step.capability, step.fallback_label,
             step.fallback_capability, int(bool(step.used_fallback)),
             step.attempts, dumps(step.artifacts)),
        )
        return step

    def get_step(self, step_id):
        return _to_step(self._row("SELECT * FROM task_steps WHERE id = ?", (step_id,)))

    def list_steps(self, task_id):
        return [_to_step(row) for row in self._rows(
            "SELECT * FROM task_steps WHERE task_id = ? ORDER BY position", (task_id,))]

    # -- permissions --------------------------------------------------------

    def save_permission(self, permission):
        self._write(
            "INSERT INTO permissions (id, task_id, resource, actions, device_id, "
            "status, granted_at, expires_at, agent_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET status=excluded.status, "
            "expires_at=excluded.expires_at",
            (permission.id, permission.task_id, permission.resource,
             dumps(permission.actions), permission.device_id,
             permission.status.value, permission.granted_at, permission.expires_at,
             permission.agent_id),
        )
        return permission

    def get_permission(self, permission_id):
        return _to_permission(
            self._row("SELECT * FROM permissions WHERE id = ?", (permission_id,)))

    def list_permissions(self, active_only=False, task_id=None, agent_id=None):
        sql = "SELECT * FROM permissions"
        clauses, params = [], []
        if active_only:
            clauses.append("status = ?")
            params.append(PermissionStatus.ACTIVE.value)
        if task_id:
            clauses.append("task_id = ?")
            params.append(task_id)
        if agent_id:
            clauses.append("agent_id = ?")
            params.append(agent_id)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY granted_at DESC"
        return [_to_permission(row) for row in self._rows(sql, tuple(params))]

    # -- approvals ----------------------------------------------------------

    def save_approval(self, approval):
        self._write(
            "INSERT INTO approvals (id, task_id, action, question, reason, impact, "
            "status, created_at, resolved_at, capability, resource, risk, agent_id, "
            "seconds) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET status=excluded.status, "
            "resolved_at=excluded.resolved_at",
            (approval.id, approval.task_id, approval.action, approval.question,
             approval.reason, approval.impact, approval.status.value,
             approval.created_at, approval.resolved_at, approval.capability,
             approval.resource, approval.risk.value, approval.agent_id,
             approval.seconds),
        )
        return approval

    # -- secrets ------------------------------------------------------------
    # Only ciphertext is stored here. The key lives outside the database, in
    # assistant/control/secrets.py.

    def save_secret(self, name, ciphertext, description="", allowed_capabilities=None, updated_at=None):
        existing = self.get_secret(name)
        created_at = existing["created_at"] if existing else (updated_at or 0.0)
        caps = (
            allowed_capabilities
            if allowed_capabilities is not None
            else (existing.get("allowed_capabilities", "") if existing else "")
        )
        self._write(
            "INSERT INTO secrets (name, ciphertext, description, allowed_capabilities, created_at, "
            "updated_at) VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(name) DO UPDATE SET ciphertext=excluded.ciphertext, "
            "description=excluded.description, "
            "allowed_capabilities=excluded.allowed_capabilities, "
            "updated_at=excluded.updated_at",
            (name, ciphertext, description, caps, created_at, updated_at or 0.0),
        )
        return self.get_secret(name)

    def get_secret(self, name):
        row = self._row("SELECT * FROM secrets WHERE name = ?", (name,))
        return dict(row) if row is not None else None

    def list_secrets(self):
        return [dict(row) for row in
                self._rows("SELECT * FROM secrets ORDER BY name")]

    def delete_secret(self, name):
        secret = self.get_secret(name)
        if secret is not None:
            self._write("DELETE FROM secrets WHERE name = ?", (name,))
        return secret

    # -- secret grants ------------------------------------------------------

    def save_secret_grant(
        self,
        grant_id,
        task_id,
        agent_id,
        secret_name,
        token_hash,
        status,
        capability="",
        approval_id="",
        created_at=0.0,
        expires_at=0.0,
    ):
        self._write(
            "INSERT INTO secret_grants (id, task_id, agent_id, secret_name, "
            "token_hash, status, capability, approval_id, created_at, expires_at, redeemed_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)",
            (grant_id, task_id, agent_id, secret_name, token_hash, status,
             capability, approval_id, created_at, expires_at),
        )
        return self.get_secret_grant(grant_id)

    def get_secret_grant(self, grant_id):
        row = self._row("SELECT * FROM secret_grants WHERE id = ?", (grant_id,))
        return dict(row) if row is not None else None

    def get_secret_grant_by_approval(self, approval_id):
        if not approval_id:
            return None
        row = self._row("SELECT * FROM secret_grants WHERE approval_id = ?", (approval_id,))
        return dict(row) if row is not None else None

    def set_secret_grant_status(self, grant_id, expected_status, new_status):
        cursor = self._write(
            "UPDATE secret_grants SET status = ? WHERE id = ? AND status = ?",
            (new_status, grant_id, expected_status),
        )
        return cursor.rowcount == 1

    def consume_secret_grant(self, grant_id, agent_id, token_hash, at):
        with self._lock:
            cursor = self._connection.execute(
                "UPDATE secret_grants SET status = 'consumed', redeemed_at = ? "
                "WHERE id = ? AND agent_id = ? AND token_hash = ? "
                "AND status = 'approved' AND expires_at > ?",
                (at, grant_id, agent_id, token_hash, at),
            )
            self._connection.commit()
            if cursor.rowcount != 1:
                return None
            return self.get_secret_grant(grant_id)

    # -- notifications ------------------------------------------------------

    def save_notification(self, data):
        self._write(
            "INSERT INTO notifications (id, type, urgency, message, task_id, "
            "agent_id, capability, risk, approval_id, needs_answer, read, timestamp) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET read=excluded.read",
            (data["id"], data["type"], data["urgency"], data["message"],
             data.get("task_id", "") or "", data.get("agent_id", "") or "",
             data.get("capability", "") or "", data.get("risk", "") or "",
             data.get("approval_id", "") or "", 1 if data.get("needs_answer") else 0,
             1 if data.get("read") else 0, data.get("timestamp", 0.0)),
        )
        return data

    def list_notifications(self, limit=50, unread_only=False):
        sql = "SELECT * FROM notifications"
        params = []
        if unread_only:
            sql += " WHERE read = 0"
        # Timestamps are floating-point wall-clock values and can tie on fast
        # consecutive inserts (especially on Windows). rowid preserves SQLite
        # insertion order, making newest-first deterministic for equal times.
        sql += " ORDER BY timestamp DESC, rowid DESC LIMIT ?"
        params.append(limit)
        return [dict(row) for row in self._rows(sql, tuple(params))]

    def mark_notification_read(self, notification_id):
        self._write("UPDATE notifications SET read = 1 WHERE id = ?", (notification_id,))
        row = self._row("SELECT * FROM notifications WHERE id = ?", (notification_id,))
        return dict(row) if row is not None else None

    # -- drive sync state ---------------------------------------------------

    def save_drive_sync_file(self, file_id, name, mime_type, modified_time, last_indexed_at,
                             chunk_count=0, etag="", web_view_link=""):
        self._write(
            "INSERT INTO drive_sync_state (file_id, name, mime_type, modified_time, "
            "last_indexed_at, chunk_count, etag, web_view_link) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(file_id) DO UPDATE SET name=excluded.name, "
            "mime_type=excluded.mime_type, modified_time=excluded.modified_time, "
            "last_indexed_at=excluded.last_indexed_at, chunk_count=excluded.chunk_count, "
            "etag=excluded.etag, web_view_link=excluded.web_view_link",
            (file_id, name, mime_type, modified_time, float(last_indexed_at),
             int(chunk_count), str(etag or ""), str(web_view_link or "")),
        )
        return self.get_drive_sync_file(file_id)

    def get_drive_sync_file(self, file_id):
        row = self._row("SELECT * FROM drive_sync_state WHERE file_id = ?", (file_id,))
        return dict(row) if row is not None else None

    def list_drive_sync_files(self):
        return [dict(r) for r in self._rows("SELECT * FROM drive_sync_state ORDER BY name ASC")]

    def delete_drive_sync_file(self, file_id):
        existing = self.get_drive_sync_file(file_id)
        if existing:
            self._write("DELETE FROM drive_sync_state WHERE file_id = ?", (file_id,))
        return existing

    def get_drive_sync_summary(self):
        row = self._row("SELECT COUNT(*) as total_files, COALESCE(SUM(chunk_count), 0) as total_chunks, "
                        "COALESCE(MAX(last_indexed_at), 0.0) as last_sync_at FROM drive_sync_state")
        return dict(row) if row is not None else {"total_files": 0, "total_chunks": 0, "last_sync_at": 0.0}

    # -- policy rules -------------------------------------------------------

    def save_policy_rule(self, rule):
        self._write(
            "INSERT INTO policy_rules (id, capability, decision, agent_id, task_id, "
            "resource, reason, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET capability=excluded.capability, "
            "decision=excluded.decision, agent_id=excluded.agent_id, "
            "task_id=excluded.task_id, resource=excluded.resource, "
            "reason=excluded.reason",
            (rule.id, rule.capability, rule.decision.value, rule.agent_id,
             rule.task_id, rule.resource, rule.reason, rule.created_at),
        )
        return rule

    def get_policy_rule(self, rule_id):
        return _to_policy_rule(
            self._row("SELECT * FROM policy_rules WHERE id = ?", (rule_id,)))

    def list_policy_rules(self):
        return [_to_policy_rule(row) for row in
                self._rows("SELECT * FROM policy_rules ORDER BY created_at")]

    def delete_policy_rule(self, rule_id):
        rule = self.get_policy_rule(rule_id)
        if rule is not None:
            self._write("DELETE FROM policy_rules WHERE id = ?", (rule_id,))
        return rule

    def get_approval(self, approval_id):
        return _to_approval(
            self._row("SELECT * FROM approvals WHERE id = ?", (approval_id,)))

    def list_approvals(self, pending_only=False):
        sql = "SELECT * FROM approvals"
        params = ()
        if pending_only:
            sql += " WHERE status = ?"
            params = (ApprovalStatus.PENDING.value,)
        sql += " ORDER BY created_at DESC"
        return [_to_approval(row) for row in self._rows(sql, params)]

    # -- activity -----------------------------------------------------------

    def save_event(self, event):
        self._write(
            "INSERT INTO activity_events (id, task_id, type, message, actor, "
            "device_id, timestamp, metadata, agent_id, capability, risk, "
            "approval_id, result) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (event.id, event.task_id, event.type.value, event.message, event.actor,
             event.device_id, event.timestamp, dumps(event.metadata),
             event.agent_id, event.capability, event.risk, event.approval_id,
             event.result),
        )
        return event

    def list_events(self, limit=100, task_id=None, types=None):
        sql = "SELECT * FROM activity_events"
        params = []
        clauses = []
        if task_id:
            clauses.append("task_id = ?")
            params.append(task_id)
        if types:
            placeholders = ", ".join("?" for _ in types)
            clauses.append(f"type IN ({placeholders})")
            params.extend(types)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        # Use insertion order when two events share one wall-clock timestamp.
        sql += " ORDER BY timestamp DESC, rowid DESC LIMIT ?"
        params.append(limit)
        return [_to_event(row) for row in self._rows(sql, tuple(params))]

    def get_rate_limit(self, key: str):
        """Retrieve rate limit bucket state for identity/key."""
        row = self._row("SELECT key, tokens, last_updated, window_seconds FROM rate_limit_buckets WHERE key = ?", (key,))
        return dict(row) if row else None

    def update_rate_limit(self, key: str, tokens: float, last_updated: float, window_seconds: float = 60.0):
        """Persist updated rate limit bucket tokens and timestamp."""
        with self._lock:
            self._connection.execute(
                """
                INSERT INTO rate_limit_buckets (key, tokens, last_updated, window_seconds)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    tokens = excluded.tokens,
                    last_updated = excluded.last_updated,
                    window_seconds = excluded.window_seconds
                """,
                (key, tokens, last_updated, window_seconds)
            )
            # Buckets nobody has touched for an hour are dead callers. They are
            # pruned at most once every five minutes so the hot path stays one
            # small write.
            if last_updated - self._last_rate_limit_prune >= 300.0:
                self._connection.execute(
                    "DELETE FROM rate_limit_buckets WHERE last_updated < ?",
                    (last_updated - 3600.0,)
                )
                self._last_rate_limit_prune = last_updated
            self._connection.commit()

    def record_token_rotation(self, device_id: str, reason: str = "", ip_address: str = "") -> str:
        """Record a token rotation event in the audit trail."""
        import uuid
        rot_id = f"rot_{uuid.uuid4().hex[:12]}"
        with self._lock:
            self._connection.execute(
                """
                INSERT INTO token_rotations (id, device_id, rotated_at, reason, ip_address)
                VALUES (?, ?, ?, ?, ?)
                """,
                (rot_id, device_id, time.time(), reason, ip_address)
            )
            self._connection.commit()
        return rot_id

    def list_token_rotations(self, device_id=None, limit: int = 50):
        """List token rotation audit logs ordered by recent timestamp."""
        if device_id:
            rows = self._rows(
                "SELECT id, device_id, rotated_at, reason, ip_address FROM token_rotations WHERE device_id = ? ORDER BY rotated_at DESC LIMIT ?",
                (device_id, limit)
            )
        else:
            rows = self._rows(
                "SELECT id, device_id, rotated_at, reason, ip_address FROM token_rotations ORDER BY rotated_at DESC LIMIT ?",
                (limit,)
            )
        return [dict(r) for r in rows]

    def record_command_usage(self, command_pattern: str, category: str = "general") -> None:
        """Record usage count and timestamp of recognized command patterns."""
        with self._lock:
            self._connection.execute(
                """
                INSERT INTO command_usage (command_pattern, call_count, last_used, category)
                VALUES (?, 1, ?, ?)
                ON CONFLICT(command_pattern) DO UPDATE SET
                    call_count = call_count + 1,
                    last_used = excluded.last_used,
                    category = excluded.category
                """,
                (command_pattern, time.time(), category)
            )
            self._connection.commit()

    def get_frequent_commands(self, limit: int = 10):
        """Retrieve most frequent commands for personalization and fast shortcuts."""
        rows = self._rows(
            "SELECT command_pattern, call_count, last_used, category FROM command_usage ORDER BY call_count DESC LIMIT ?",
            (limit,)
        )
        return [dict(r) for r in rows]

    def save_command_shortcut(self, trigger: str, expansion: str) -> bool:
        """Create or replace a personal shortcut: trigger -> expansion."""
        trigger = str(trigger or "").strip().lower()
        expansion = str(expansion or "").strip()
        if not trigger or not expansion:
            return False
        with self._lock:
            self._connection.execute(
                """
                INSERT INTO command_shortcuts (trigger, expansion, created_at, use_count, last_used)
                VALUES (?, ?, ?, 0, NULL)
                ON CONFLICT(trigger) DO UPDATE SET
                    expansion = excluded.expansion
                """,
                (trigger, expansion, time.time())
            )
            self._connection.commit()
        return True

    def get_command_shortcut(self, trigger: str):
        """The expansion for an exact trigger, or None."""
        trigger = str(trigger or "").strip().lower()
        row = self._row(
            "SELECT trigger, expansion, created_at, use_count, last_used FROM command_shortcuts WHERE trigger = ?",
            (trigger,)
        )
        return dict(row) if row else None

    def list_command_shortcuts(self):
        """All shortcuts, most recently created first."""
        rows = self._rows(
            "SELECT trigger, expansion, created_at, use_count, last_used FROM command_shortcuts ORDER BY created_at DESC"
        )
        return [dict(r) for r in rows]

    def delete_command_shortcut(self, trigger: str) -> bool:
        """Remove one shortcut. Returns True when a row was actually removed."""
        trigger = str(trigger or "").strip().lower()
        with self._lock:
            cursor = self._connection.execute(
                "DELETE FROM command_shortcuts WHERE trigger = ?", (trigger,)
            )
            self._connection.commit()
        return cursor.rowcount > 0

    def record_command_shortcut_use(self, trigger: str) -> None:
        """Bump a shortcut's use count without creating it."""
        trigger = str(trigger or "").strip().lower()
        with self._lock:
            self._connection.execute(
                "UPDATE command_shortcuts SET use_count = use_count + 1, last_used = ? WHERE trigger = ?",
                (time.time(), trigger)
            )
            self._connection.commit()


# -- row -> dataclass -------------------------------------------------------

def _to_device(row):
    if row is None:
        return None
    keys = row.keys()
    return Device(id=row["id"], name=row["name"], kind=row["kind"],
                  capabilities=loads(row["capabilities"] if "capabilities" in keys else None, []),
                  platform=row["platform"] or "",
                  status=DeviceStatus(row["status"]), last_seen=row["last_seen"],
                  token_hash=(row["token_hash"] or "") if "token_hash" in keys else "",
                  paired_at=(row["paired_at"] or 0.0) if "paired_at" in keys else 0.0,
                  token_expires_at=(row["token_expires_at"] or 0.0) if "token_expires_at" in keys else 0.0)


def _to_helper(row):
    if row is None:
        return None
    keys = row.keys()

    def value(name, fallback=None):
        return row[name] if name in keys and row[name] is not None else fallback

    return Helper(id=row["id"], name=row["name"], framework=row["framework"],
                  device_id=row["device_id"] or "",
                  status=HelperStatus(row["status"]),
                  capabilities=loads(row["capabilities"], []),
                  current_task_id=row["current_task_id"] or "",
                  last_active=row["last_active"],
                  version=value("version", ""), endpoint=value("endpoint", ""),
                  metadata=loads(value("metadata"), {}),
                  enabled=bool(value("enabled", 1)),
                  last_heartbeat=value("last_heartbeat", 0.0),
                  success_count=value("success_count", 0),
                  error_count=value("error_count", 0),
                  latencies=loads(value("latencies"), []))


def _to_task(row):
    if row is None:
        return None
    return Task(id=row["id"], goal=row["goal"], status=TaskStatus(row["status"]),
                helper_id=row["helper_id"] or "", device_id=row["device_id"] or "",
                summary=row["summary"] or "",
                origin=(row["origin"] or "") if "origin" in row.keys() else "",
                checkpoint=loads(row["checkpoint"], {}),
                created_at=row["created_at"], updated_at=row["updated_at"])


def _to_step(row):
    if row is None:
        return None
    keys = row.keys()
    return TaskStep(id=row["id"], task_id=row["task_id"], position=row["position"],
                    label=row["label"], status=StepStatus(row["status"]),
                    detail=row["detail"] or "",
                    depends_on=loads(row["depends_on"] if "depends_on" in keys else None, []),
                    agent_id=(row["agent_id"] or "") if "agent_id" in keys else "",
                    capability=(row["capability"] or "") if "capability" in keys else "",
                    fallback_label=(row["fallback_label"] or "") if "fallback_label" in keys else "",
                    fallback_capability=(row["fallback_capability"] or "") if "fallback_capability" in keys else "",
                    used_fallback=bool(row["used_fallback"]) if "used_fallback" in keys else False,
                    attempts=(row["attempts"] or 0) if "attempts" in keys else 0,
                    artifacts=loads(row["artifacts"] if "artifacts" in keys else None, []))


def _to_permission(row):
    if row is None:
        return None
    return Permission(id=row["id"], task_id=row["task_id"] or "",
                      resource=row["resource"], actions=loads(row["actions"], []),
                      device_id=row["device_id"] or "",
                      status=PermissionStatus(row["status"]),
                      granted_at=row["granted_at"], expires_at=row["expires_at"],
                      agent_id=(row["agent_id"] or "")
                      if "agent_id" in row.keys() else "")


def _to_approval(row):
    if row is None:
        return None
    keys = row.keys()

    def value(name, fallback=""):
        return (row[name] or fallback) if name in keys else fallback

    return Approval(id=row["id"], task_id=row["task_id"] or "", action=row["action"],
                    question=row["question"], reason=row["reason"] or "",
                    impact=row["impact"] or "", status=ApprovalStatus(row["status"]),
                    created_at=row["created_at"], resolved_at=row["resolved_at"] or 0.0,
                    capability=value("capability"), resource=value("resource"),
                    risk=RiskLevel(value("risk", RiskLevel.MEDIUM.value)),
                    agent_id=value("agent_id"), seconds=int(value("seconds", 0)))


def _to_policy_rule(row):
    if row is None:
        return None
    return PolicyRule(id=row["id"], capability=row["capability"],
                      decision=Decision(row["decision"]),
                      agent_id=row["agent_id"] or "", task_id=row["task_id"] or "",
                      resource=row["resource"] or "", reason=row["reason"] or "",
                      created_at=row["created_at"])


def _to_event(row):
    if row is None:
        return None
    keys = row.keys()

    def value(name):
        return (row[name] or "") if name in keys else ""

    return ActivityEvent(id=row["id"], task_id=row["task_id"] or "",
                         type=EventType(row["type"]), message=row["message"],
                         actor=row["actor"] or "VAVE",
                         device_id=row["device_id"] or "",
                         timestamp=row["timestamp"],
                         metadata=loads(row["metadata"], {}),
                         agent_id=value("agent_id"), capability=value("capability"),
                         risk=value("risk"), approval_id=value("approval_id"),
                         result=value("result"))
