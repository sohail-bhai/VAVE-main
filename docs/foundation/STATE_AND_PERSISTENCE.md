# State & Persistence (Phase 2A)

Rooting: `assistant/paths.py` — `state_root()` (`VAVE_STATE_ROOT` →
`%LOCALAPPDATA%\VAVE` / `~/.local/share/VAVE`), `data_root()`, `log_root()`;
`VAVE_DATA_DIR` is the top override in modules that already honour it
(`paths.py:12-20,101-131`). Installed-copy detection (`_installed_copy`,
`_install_writable`) keeps a packaged app from writing beside the exe.
Installer excludes `config.json, config.local.json, data\*, logs\*`
(`build/installer.iss:51`) — user state is never shipped.

## 1. Store inventory

| Store | Location | Format/mechanism | Cross-process safe? | Recovery |
|---|---|---|---|---|
| Config | `config.json` + `config.local.json` overlay (`config.py:26`) | mtime-cache reads (:391-398 reload when mtime changes — GUI/server coherence); saves tmp+`os.replace` (:323) | read-coherent; writes last-writer-wins (no cross-process lock found) | backup file kept (`_backup_mtime`); validation issues surfaced |
| Control plane DB | `control.db` in data root | SQLite WAL (`store.py:81`), `check_same_thread=False` (:78), single shared connection + RLock discipline; WAL checkpoint on close/size (`store.py:89-116`) | **Yes** — atomic `claim_task` SQL + leases (:400-417), owner `pid:uuid` | resume logic refuses unsafe re-runs (executor) |
| Approvals | `data/pending_approvals.json` | `approvals.py`: threading.Lock + `filelock.hold` (:63) | **Yes** (file lock) | one-use grants by (message,tool,tier) match |
| JSON stores (~20) | data root | tmp+`os.replace` publish: `chat_memory` (:133), `site_memory` (:65), `brief_push` (:51), `focus_mode` (:58), `web_push` push_subscriptions (:266), `reminders` (:210), `cloud_usage` (:45), `notify_policy` digest (:207 "atomic on Windows too"), `routines` state | mostly single-writer by design; `routines` adds filelock across due+exec | `store_recovery.read_json` (:51): corrupt → **quarantine** (moved aside, evidence kept) + default; missing → default |
| Capability gaps | `data/capability_gaps.json` (`gaps.py:84`) | JSON list, pending/approved status | single-process assumption | — |
| Learned routines | learned-routines store (`learned_routines.py`) | counts handled-chains, threshold 3 | in-process | — |
| Vector memory | `chroma_db/` (`memory.py:39 PersistentClient`) | Chroma embedded, two collections | single process (embedded client) | reset via `reset_chroma` |
| Browser profile | `browser_profile/` (`session.py:28`) | Playwright persistent context (:207) — cookies/logins persist | single browser worker | relaunch on 120 s timeout (D-04) |
| Secrets vault | `secret.key` (data root) + `secrets` table | Fernet-style encryption (`cryptography`); `secrets.put(name,value,allowed_capabilities)` (:145), `resolve` replaces `secret://name` refs capability-scoped (:219) | yes (in control.db) | backup warns archive contains `secret.key` (`data_backup.py:283`) |
| Google OAuth | **project root**: `token_workspace.json` (preferred) / legacy `token.json`, `credentials.json` (`workspace/auth.py:74-88`, `calendar_sync.py:45-46`) | plaintext OAuth tokens at rest in repo dir; `.gitignore:59-63` covers them | n/a | none — see F-07 |
| Audit ledger | `logs/audit.jsonl` (`bootstrap.py` log_root; 5 MB × 20 rotating) | append JSONL, `audit.redact` (:80) strips secrets | append-mostly | rotation |
| Clipboard history | **memory only** (`clipboard_history.py:35 _entries` list, capped) | volatile by design | n/a | lost on restart (documented behaviour, privacy-positive) |
| Coding lessons | `coding_lessons.jsonl` (`coding_workflow.py:131`) | append-only JSONL | single-writer | — |
| Backup archive | user-chosen path | `_snapshot_sqlite` (:60) → verify → `_publish` tmp+replace (:74); restore integrity-checks (:228) | n/a | verify-before-publish |

## 2. Config system (154 top-level keys, 205 incl. nested)

`config_defaults.DEFAULT_CONFIG`: 154 top-level keys (registry §12);
nested `safety` (per-origin blocks) and `overwatch` bring the leaf count
to ~205. Phase 2 enum (mechanical, `vave-phase2-enum.json`): **zero unused
keys in production code** — every key is referenced somewhere.

Precedence (highest first): `config.local.json` overlay → `config.json` →
`DEFAULT_CONFIG`; env vars override at point-of-use, not in the cache
(`VAVE_DATA_DIR`, `VAVE_STATE_ROOT`, `VAVE_DOWNLOADS_DIR`,
`VAVE_DISABLE_SELF_MODIFICATION`, `VAVE_TEST_QUIET`, `VAVE_ALLOW_MULTI`,
`OLLAMA_MODELS`, `PLAYWRIGHT_BROWSERS_PATH`, `LOCALAPPDATA`,
`XDG_DATA_HOME` — full mechanical list in DEPENDENCY_MAP §4).

**Sensitive keys live plaintext in `config.json`** (migratable to vault via
`secret://` references, `secrets.resolve_setting` :278): `cloud_api_key`,
`cloud_api_keys`, `email_app_password`, `telegram_bot_token` (legacy scrub-only since 2C.1),
`twilio_auth_token`, `whatsapp_access_token`, `web_push_vapid_private`
(visible in the `DEFAULT_CONFIG` key list). `config.py:506` already keeps
empty secret keys out of the shared file. F-07 covers consolidation.

Guard hard-deny also refuses programmatic edits to `safety*`/`overwatch*`
settings and any mutation of `config.json`/`secret.key`/codebase paths
(`guard.py:173-230`) — config writes by tools are therefore bounded to
non-safety keys through `update_setting` (`config.py:631`).

## 3. Concurrency & coherence model (as-is)

- **In-process**: `threading.RLock` around shared structures (executor,
  store connection, confirm broker pending map); `call_context`
  (contextvars/thread-local — spawn_thread propagation, registry B-31)
  carries origin/taint/grants/cancellation.
- **Cross-process**: file locks where it matters most (approvals, routines,
  instance guard `instance_guard.py` OS-held `.vave-<channel>.lock` files,
  `VAVE_ALLOW_MULTI` opt-out); SQLite WAL + claims for the plane;
  mtime polling for config reads. Known gap: two processes saving config
  concurrently = last-writer-wins (no lock around `save_config`).
- **Eventual**: EventBus queue (2000) drops/blocks per `emit` semantics;
  GUI drains ≤100 callbacks per 100 ms poll from an **unbounded** queue
  (`gui/ui_queue.py:24`) — a wedged UI thread grows memory, not correctness.

## 4. Versioning / migration

No schema-version field was found in the JSON stores or `control.db`
creation path audited here; compatibility rests on `store_recovery`
quarantine + defaults and on the config validation-issues surface.
Backup/restore (`data_backup.py`) is the only whole-state migration path,
and it integrity-checks before publishing. F-09 proposes explicit version
stamps in Phase 2F (proposal only).

## 5. Data the user can lose / leak

- **Lose**: clipboard history (by design), in-flight executor steps at
  crash (mitigated: unsafe-step refusal + journal), queued speech/UI work.
- **Leak surface**: plaintext Google OAuth tokens in repo root; plaintext
  API keys in `config.json` until migrated to the vault; backup archives
  contain `secret.key` by design (warned at create *and* restore);
  `diagnostics.py` redacts known-secret keys before sharing config dumps.
