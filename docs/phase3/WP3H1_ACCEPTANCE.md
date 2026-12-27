# WP-3H.1 Acceptance — Automated Test Coverage Closure

## Status
Complete on branch `feature/alina-wp3g-api-mcp-hygiene`. Final full isolated clean-worktree `--strict-warnings` gate evidence is recorded in `OVERNIGHT_ENGINEERING_REPORT.md`.

## Completed items
- **3H.1-01 (zero-mention LLM tools):** Mechanical scan against `assistant.tool_schemas.LLM_TOOLS` (142 unique tools) found only 2 remaining zero-mention tools: `tell_date` and `approve_and_implement_gap`. Added real behavior tests for both (including registry wiring `AVAILABLE_FUNCTIONS["approve_and_implement_gap"]`, refusal for missing/pending gaps without calling `implement_capability`, and delegation for approved gaps) in `tests/test_wp3g_wp3h1.py::ZeroMentionToolBehaviorTests`. **Zero-mention LLM tools: 24 -> 0.**
- **3H.1-03 (`phase3_audit.py --check` regression test):** Added `Phase3AuditAndJsonReportTests.test_phase3_audit_check_passes` asserting exit code `0`.
- **3H.1-04 (doc-drift corrections, `DEF-18`):** Updated `AGENTS.md`, `scripts/tool_usage_report.py`, and `README.md` to match live source (`142` LLM tools, `144` `TOOL_CAPABILITIES`, `40` `usefulness_eval.CASES`, Telegram decommissioned per ADR-0006, realistic adapter-based helper registry description). Historical snapshot `docs/foundation/feature-registry-2026-12-15.md` intentionally preserved as a dated artifact.
- **3H.1-05 (machine-readable skip/gate report, `DEF-15`):** Added optional `--json-report <path>` flag to `scripts/run_tests.py` writing atomic JSON containing `when`, `set`, `ran`, `status`, `failed`, `skipped` (with exact test IDs and reasons), `flaky`, `teardown_noise_count`, `config_unchanged`, and recursive `isolation` results without polluting `data/test_history.json`. Verified by `test_run_tests_json_report_records_skip_reasons`.

## Remaining items (owner-dependent / out of offline scope)
- `WP-3H.2` (live external services), `WP-3H.3` (live hardware/desktop/mic/models), `WP-3H.4` (owner `2H-09`/`2H-10` migration, installer clean-VM build, release sign-off).
- `3` expected skips remain (`DEF-07`), now emitted in machine-readable JSON when `--json-report` is passed.
