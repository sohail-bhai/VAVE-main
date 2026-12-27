# WP-3E.3 — Coding Workflow, Swarm, Project Manager & Self-Evolution Acceptance Report

**Status:** Implemented, reviewed & verified locally on `work/alina-overnight-intelligence-integration`.
**Scope:** 17 rows (`T-004`, `T-028`, `T-037`, `T-055`, `T-068`, `T-069`, `T-076`, `T-086`, `T-096`, `T-101..106`, `T-108`, `T-110`, `B-32`, plus adapter references `I-28..I-30`).
**Constraints honoured:** Synthetic temp repos/dirs only, fake LLM replies, zero writes to `docs/plan.md`, zero external CLI launches, self-evolution remains disabled by default (`DEF-16`), `<=3B` local text LLM cap enforced everywhere.

## 1. Hardening Summary

- **`assistant/system_tasks.py` (`T-086`, `propose_new_feature`)**: Compatibility adapter now delegates to `self_evolution.record_capability_gap()`, which redacts secrets, deduplicates pending entries, and never appends unredacted text to `docs/plan.md`.
- **`assistant/dev_tools.py` (`T-108`, `T-110`)**: `scaffold_code` validates inputs, enforces `<=3B` local eligibility, strips real markdown fences safely, creates parent dirs, and handles model failures honestly. `scrape_project_ideas` validates directory existence, frames repository excerpts as untrusted data, and enforces `<=3B` local eligibility.
- **`assistant/coding_supervisor.py` (`<=3B`)**: `OllamaRunner.propose()` now enforces `check_local_model_eligibility(..., purpose="text")` before calling Ollama.
- **`assistant/self_evolution/__init__.py` (`T-004`)**: Fixed missing `f`-string prefix on `approve_and_implement_gap_tool()` error message so callers see actual status (`current status: 'pending'`) rather than literal `'{gap.status}'`.

## 2. `F-11` Decision — `assistant/coding_supervisor.py`

- **Decision:** Keep `assistant/coding_supervisor.py` as an isolated, disposable-repo sandbox reference/test harness (`repo.apply`, approval-gated, sandbox-tested before apply, covered by `tests/test_coding_supervisor.py`, now enforcing `<=3B`). Do **not** wire it as a second live tool surface and do **not** delete it.
- **Canonical user-facing coding orchestrator:** `assistant/coding_workflow.py` (`run_coding_workflow`, `list_coding_agents`, `coding_workflow_stats`).

## 3. Verification Evidence

- Existing + new WP-3E.3 suites: `test_coding_workflow`, `test_coding_supervisor`, `test_project_manager`, `test_self_evolution`, `test_swarm`, `test_dry_run`, `test_git_tool`, `test_antigravity_integration`, `test_opencode_integration`, `test_openclaw_integration`, `test_wp3e3_coding_self_evolution`.
- `T-028` (`coding_workflow_stats_text`) upgraded with behavioural test asserting run/success/incomplete counts and top failure reasons plus `_safe_project_path` traversal refusal.
- `T-004` verified fail-closed when config is missing/disabled (`DEF-16`/`DEF-20`) and verified pending gap refusal formats real status.
- Antigravity unavailable path reports honestly (`ok=False`, `"not found"`).

## 4. Remaining Live / Deferred Notes

- Real external CLI integrations (`agy`, `opencode`, `openclaw`) remain `BLOCKED BY ENVIRONMENT` until installed/authorized (`WP-3F.2` / `WP-3H`).
- Self-evolution remains frozen/disabled by default pending explicit owner decision.
