# WP-3E.4 — Task Control Plane & Orchestration Acceptance Report

**Status:** Implemented, reviewed & verified locally on `work/alina-overnight-intelligence-integration`.
**Scope:** 19 rows (`A-089..A-099`, `B-24`, `B-25`, `P-06..P-09`, `P-21`, `P-23`).
**Constraints honoured:** Temp SQLite DBs only, fake HTTP transports, zero live network calls, zero owner credentials or `config.json` mutations.

## 1. Hardening Summary

- **`assistant/control/models.py` (`StepResult.of`)**: Strict parsing for `ok`/`status`/`outcome` — rejects string `"false"`/`"0"`/`"no"` and negative statuses (`failed`, `error`, `denied`, `blocked`, `cancelled`, `timeout`, `uncertain`) instead of coercing non-empty strings to `True`.
- **`assistant/control/adapters.py` (`HttpAdapter`)**: Forwards `ok`/`status`/`outcome` strictly through `StepResult.of`; raises `AgentUnavailable` when an error accompanies an otherwise-ok response.
- **`assistant/control/planner.py`**: Hardened `_first_json_array` (skips prose brackets), rejects boolean step dependencies, remaps dependency indices after skipped entries, and uses eligible `<=3B` auto-model selection.
- **`assistant/control/plane_tasks.py`**: Rejects boolean dependencies in `_validate_steps()`; enforces emergency-stop, terminal-task, and `after` dependency validation in `delegate()`; prevents late `finish_step(failed=False)` from marking steps `DONE` after cancellation or failure.
- **`assistant/api/routes_tasks.py`**: Enforces agent capability authorization on `/delegate`, maps `RuntimeError`→`409` / `ValueError`→`422`, and returns `409` on late `finish_step(failed=False)` for cancelled/failed tasks.
- **`assistant/control/executor.py`**: Treats remote HTTP timeouts on mutating capabilities as `_ambiguous_failure` (no blind replay).
- **`assistant/control/notifier.py`**: Deduplicates repeated `event.id` notifications and tracks honest `delivery_stats` (`delivered`, `failed`, `deduped`, `overflow`).

## 2. Verification Evidence

- Existing + new WP-3E.4 suites: `tests/test_control_plane.py`, `tests/test_control_hardening.py`, `tests/test_task_claims.py`, `tests/test_task_resume.py`, `tests/test_store_migrations.py`, `tests/test_task_journal.py`, `tests/test_task_progress.py`, `tests/test_receipts.py`, `tests/test_journal_reply.py`, `tests/test_wp3e4_control_orchestration.py`.
- `A-096` (`POST /api/tasks/{id}/delegate`) and `A-097` (`POST /api/tasks/{id}/run`) upgraded from `E1` auth-gate-only to `E3` FastAPI `TestClient` behavioural tests.
- Isolated submit → cancel → late-finish rejection → honest `TASK_CANCELLED` event timeline verified end-to-end.
- Lease expiry/takeover, lost-lease renew rejection, and pending approval preservation across `WAITING_APPROVAL` verified.

## 3. Remaining Live / Deferred Notes

- External remote HTTP agent hosts and live mobile/WebPush delivery remain `WP-3H` live verification items.
- Cross-module `DEF-11` legacy path tracking stays documented in `WP3B2_ROUTING_AND_DUPLICATES.md`.
