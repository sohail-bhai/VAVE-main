# WP-3F.1 — Google Workspace Reliability & Honesty (`DEF-04`) Acceptance Report

**Status:** Implemented, reviewed & verified locally on `work/alina-overnight-intelligence-integration`.
**Scope:** 36 Google Workspace capability rows across Gmail, Calendar, Docs/Sheets, Slides, Drive, Drive Semantic Indexer, Gateway, and `/api/google/*` routes.
**Constraints honoured:** Zero live Google accounts accessed, zero real emails/events/files created, `demo_commands_enabled` default remains `False`, owner `config.json` untouched.

## 1. DEF-04 Root-Cause Resolution

- **Unified result envelope (`assistant/workspace/result.py`)**: Every Google Workspace dict/list response (`WorkspaceList` preserves `isinstance(x, list)`) carries `live`, `demo`, `status`, `notice`, `ok`, and sanitized `error`.
- **No silent mock fallback (`gmail.py`, `calendar.py`, `docs_sheets.py`, `drive.py`, `slides.py`)**:
  - Disconnected calls with `demo_commands_enabled=False` (default) return `live=False, demo=False, ok=False` with explicit `not_configured` / `needs_auth` / `auth_expired` and zero fabricated mail/events/files/links.
  - Explicit opt-in demo mode (`demo_commands_enabled=True`) returns `live=False, demo=True, status="demo", verified=False` and a clear `[Demo Mode]` notice.
  - Live Google API errors (`401`, `403`, `429`, `TimeoutError`, generic exceptions) **never** fall back to mock fixtures even when demo mode is enabled. Timeouts on mutating calls set `uncertain=True`.
  - Partial creations (Docs/Slides created, subsequent `batchUpdate` failed) report `status="partial", ok=False` with the created ID.
  - Invalid Calendar ISO timestamps are rejected loudly instead of silently scheduling `now+1h`.
  - `sanitize_error_text()` redacts bearer tokens, API keys, and credential substrings.
- **Drive Semantic Indexer (`assistant/workspace/drive_indexer.py`)**:
  - `sync_drive_index()` aborts cleanly when `list_drive_files()` returns `ok=False`, preventing deletion of previously indexed SQLite records during disconnects or outages.
  - `semantic_search()` only falls back to `_mock_drive_files` when `demo_commands_enabled=True`.
  - `export_to_drive()` propagates `live`, `demo`, `status`, `notice`, `ok` honestly.
- **Workspace Gateway (`assistant/workspace/gateway.py`)**:
  - `get_status()` returns `"mode": "live"` (live), `"mode": "demo"` (disconnected + demo opted in), or `"mode": "unavailable"` with exact service auth state (default disconnected).
  - Dry-run results carry `live=False, demo=False, status="dry_run", notice`.
- **HTTP Routes (`assistant/api/routes_workspace.py`)**:
  - `_google_payload()` preserves `live`, `demo`, `status`, `notice` from `WorkspaceList`.
  - Mutating routes (`/gmail/draft`, `/gmail/send`, `/calendar/events`, `/docs`, `/slides`, `/drive/upload`, `/drive/sync`, `/drive/export`) no longer record `"Sent an email"` / `"Created..."` or return `"status": "sent"` when the underlying call returned `demo=True` or `ok=False`.
- **Execution Result Mapping (`assistant/execution_result.py`)**:
  - Maps `demo=True, live=False` → `ActionStatus.DRY_RUN`; `not_configured`/`unavailable` → `UNSUPPORTED`; `needs_auth`/`auth_expired`/`permission_denied` → `BLOCKED`; `quota_exceeded`/`rate_limited` → `FAILED`.

## 2. Updated & Added Tests

- Updated existing demo-fixture tests to explicitly opt into `demo_commands_enabled=True` and assert honest `demo=True, verified=False, status="demo"` (never claiming fake live sends): `tests/test_drive_indexer.py`, `tests/test_workspace_refinements.py`, `tests/test_workspace_gateway.py`, `tests/test_gmail_verified.py`, `tests/test_google_api.py`.
- Added `tests/test_wp3f1_google_workspace.py` covering default disconnected honesty, revoked token `auth_expired`, live API error no-mock-fallback, timeout ambiguity, partial Doc/Slides creation, invalid Calendar timestamp rejection, `drive_indexer` disconnect safety, `routes_workspace.py` honest recording, error secret redaction, and `execution_result` mapping.

## 3. Known Findings & Remaining Work

- **Tool-selector reachability gap (`3F.1-06`):** Offline probe showed `select_tools('list my drive files')`, `select_tools('summarize my unread emails')`, and `select_tools('what is on my calendar today')` miss the canonical read/summarize tools (`list_drive_files`, `summarize_emails`, `get_upcoming_events`). Recorded for morning audit rather than perturbing existing `test_wp3b1_reachability.py` goldens unprompted.
- **Live OAuth verification (`3F.1-07`):** Remains pending owner-authorized read-only live verification in `WP-3H.2`.
