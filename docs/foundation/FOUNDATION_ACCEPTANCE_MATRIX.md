# Foundation Acceptance Matrix (Phase 2A/2B exit criteria)

Phase 2A/2B is complete when every row below is satisfied by the docs in
`docs/foundation/` plus the Phase 0/1 record they cite. Implementation
rows (2C–2G) are deferred by design — this matrix approves the *plan*,
not the code.

| # | Requirement (from brief) | Evidence | Status |
|---|---|---|---|
| 1 | As-is architecture: components, dependencies, entry points, module ownership | AS_IS_ARCHITECTURE §1–2 (mermaid + ownership table) | ✅ doc |
| 2 | Execution pathways: voice, text, LLM task, control task, API, MCP, Telegram, routine, learned replay, coding workflow, PM, swarm, self-evolution, browser form D-01…D-04, GUI | EXECUTION_PATHS P1–P15 (browser form via F-10/registry Partial; GUI via P2 desktop origin) | ✅ doc |
| 3 | Orchestration ownership & nesting/bounds | EXECUTION_PATHS §3 table; AS_IS §3 | ✅ doc |
| 4 | Result/error contracts as-is (bool/None/str/dict census of 144) | AS_IS §4 (AST method + counts); F-01 | ✅ measured |
| 5 | Canonical contracts proposed | FOUNDATION_CONTRACTS §1–9; ADR-0001 | ✅ Proposed |
| 6 | State/persistence: config layers, SQLite, JSON stores, Chroma, profile, vault, volatile data | STATE_AND_PERSISTENCE §1–5 | ✅ doc |
| 7 | Runtime lifecycle for all 32 services: owner, start, stop, failure | RUNTIME_LIFECYCLE table B-01…B-32 | ✅ doc |
| 8 | Threat model: assets, actors, boundaries, controls, residuals | THREAT_MODEL §1–5; residuals → F-02…F-09 | ✅ doc |
| 9 | Technical debt register with severity + evidence + completion criteria | TECHNICAL_DEBT F-01…F-12 (+ inherited D-01…D-15) | ✅ doc |
| 10 | Duplicates identified, canonical picks proposed (not executed) | AS_IS §6; TARGET §3; ADR-0003/0005 | ✅ Proposed |
| 11 | Target architecture & principles | TARGET_ARCHITECTURE §1–5 | ✅ Proposed |
| 12 | Dependency-ordered Phase 2C–2G backlog with exit criteria & rollback | PHASE_2_IMPLEMENTATION_PLAN | ✅ doc |
| 13 | ADRs for contested decisions | adr/0001–0005 (all Proposed) | ✅ doc |
| 14 | Baseline reproducibility (Phase 0 exit carried in) | docs/stabilization-baseline-2026-12-15.md (tag `phase0-baseline-2026-12-15`, 3,082 green, startup/latency recorded) | ✅ gate |
| 15 | Feature inventory completeness (Phase 1 exit carried in) | docs/feature-registry-2026-12-15.md (457 rows reconciled) | ✅ doc |
| 16 | No production code modified in 2A/2B; no status upgraded on mock evidence; D-13 carried openly | commit scope = docs/foundation/ + stability-plan pointer only | ✅ by construction (verify at commit) |
| 17 | Stop after report; implementation only on approval | final report to user; 2C not started | ⏳ at delivery |

## Verification run for this documentation drop

- `python -m compileall -q main.py assistant gui vave_gui.py` — docs only,
  but run to keep the gate honest.
- Doc-consistency tests: `test_readme_sync`, `test_report_architecture`,
  `test_config_contract`, `test_tool_schemas` (targeted, fast).
- `python main.py --smoke-test` with `VAVE_DISABLE_SELF_MODIFICATION=1`.
- Mechanical re-checks cited in findings were re-runnable greps/AST scans;
  scripts under `%TEMP%\vave-phase2-*` (kept out of the repo by design).
