# ALINA Development Skills, Token Efficiency & Provenance

**Date:** 2026-12-25 · **Baseline:** RC2 (`5dbce90`) · **Workspace skills path:** `.agents/skills/<name>/SKILL.md` (verified against `https://antigravity.google/docs/skills/`).

> **Scope note:** This document governs the **development-agent workflow** (separate from ALINA's runtime cloud AI token budget).

## 1. Existing Infrastructure Audit

| Surface | Size / State | Finding |
| --- | --- | --- |
| `AGENTS.md` | 37,401 B (~9.4k est. tokens) | Very large; overlaps with `AGENTS.override.md` and `CLAUDE.md`. Contains stale text ("roughly 57 registered functions"). |
| `CLAUDE.md` | 29,826 B (~7.5k est. tokens) | Duplicates much of `AGENTS.md`. |
| `AGENTS.override.md` | 3,212 B (~0.8k est. tokens) | Compact, accurate summary loaded by DeepAI Code instead of `AGENTS.md`. |
| `docs/IDE_HANDOFF.md` | 16,630 B (~4.2k est. tokens) | Authoritative continuity guide; keep updated per WP. |
| `scripts/` | 25 scripts | Rich benches/audits/probes (`phase3_audit.py`, `run_tests.py`, `bench_*`), but lacked one unified read-only AST index / failure extractor / changed-test selector. |
| `.agents/skills/` | Did not exist | Created with 10 compact, non-overlapping ALINA-native skills. |
| Installed global plugins (ECC) | Present on host | Already provides `tdd-workflow`, `security-review`, `verification-loop`, `git-workflow`, `codebase-onboarding`, `architecture-decision-records`, `delivery-gate`, `agent-self-evaluation`. |

## 2. Third-Party Skill Repository Evaluation

All four requested repositories were evaluated via documentation/web inspection. **No unreviewed third-party installation scripts were executed and no third-party skill files were vendored**, avoiding duplication with installed ECC skills, incompatible test-framework assumptions, and share-alike licensing obligations.

| Repository | License | Skills Evaluated | Disposition & Reason |
| --- | --- | --- | --- |
| `obra/superpowers` | MIT | `systematic-debugging`, `test-driven-development`, `verification-before-completion` | **Not vendored (overlap).** Core workflows already covered by installed ECC plugin (`tdd-workflow`, `verification-loop`, `delivery-gate`) and custom `alina-stabilization` / `alina-regression`. |
| `wshobson/agents` | MIT | `python-testing-patterns`, Python arch/async/perf | **Not vendored (framework mismatch & bloat).** Assumes `pytest` fixtures/`monkeypatch`; ALINA's regression gate and 240+ test modules use stdlib `unittest`. Full collection would inflate skill-metadata overhead. |
| `trailofbits/skills` | CC BY-SA 4.0 | `differential-review`, `property-based-testing` | **Not vendored (license & scope).** Share-alike `CC BY-SA 4.0` requires attribution/same-license redistribution; ALINA does not use `hypothesis` in its core test harness, and offensive security skills are out of scope. Defensive diff-review concepts are captured natively in `alina-security-review`. |
| `anthropics/skills` | Varies (MIT / CC-BY-4.0) | Generic docs/workflows | **Not vendored (overlap & unpinned).** Generic templates duplicate ECC and lack ALINA-specific invariants (`guard.call`, `VAVE_DISABLE_SELF_MODIFICATION`, non-input desktop gate, `config.json` isolation). |

## 3. Custom Workspace Skills Created (`.agents/skills/`)

Every skill uses valid YAML frontmatter (`name`, concise task-specific `description`) for Antigravity progressive disclosure:

1. `alina-project-context` — state recovery & entry points
2. `alina-token-efficiency` — bounded reads, `scripts/dev.py`, budget separation
3. `alina-stabilization` — Phase 3 WP execution & scope control
4. `alina-regression` — targeted `unittest`, log extraction, isolated desktop gate
5. `alina-security-review` — credentials, fail-closed gates, redirects, `F-07`
6. `alina-capability-audit` — `phase3_audit.py --check`, `E1..E4` honesty
7. `alina-git-checkpoint` — selective staging, secret scan, clean worktree verify
8. `alina-handoff` — provider-independent cross-IDE continuity
9. `alina-performance` — runtime vs dev-context measurements
10. `alina-agent-architecture` — contracts, budgets, privacy, cloud/local routing

*(Skill status honesty: files created, structurally validated by `scripts/dev.py health` and `tests/test_dev_cli.py`, and placed in the official `.agents/skills/` workspace path. Automatic IDE router activation is not asserted without live IDE telemetry.)*

## 4. Unified Static Dev Utility (`scripts/dev.py`)

Pure Python stdlib, Windows-safe, zero app imports, secret-redacting, incremental temp-dir AST index (`%TEMP%/alina_dev_index_<hash>.json`, never dirties Git; auto-invalidates on file mtime/size, branch, HEAD, worktree, deletions, or schema bump).

Commands:
```powershell
python scripts/dev.py context
python scripts/dev.py changes
python scripts/dev.py map
python scripts/dev.py dependencies assistant.config
python scripts/dev.py impact
python scripts/dev.py inspect self_modification_disabled
python scripts/dev.py tests --changed
python scripts/dev.py failures path\to\verified.log
python scripts/dev.py phase --current
python scripts/dev.py health
python scripts/dev.py handoff
```

## 5. Cross-IDE Compatibility

- **Antigravity:** Discovers `.agents/skills/*/SKILL.md` automatically via progressive disclosure.
- **Helium / Astra / DeepSeek / Codex / others:** Rely directly on `python scripts/dev.py <cmd>`, `AGENTS.override.md`, and `docs/IDE_HANDOFF.md` (zero dependency on automatic skill loaders).

## 6. Removal & Rollback

To cleanly remove this tooling workstream without touching ALINA application code or RC2:
```powershell
Remove-Item -Recurse -Force .agents\skills, scripts\dev.py, tests\test_dev_cli.py, docs\DEV_SKILLS_AND_EFFICIENCY.md
Remove-Item -Force "$env:TEMP\alina_dev_index_*.json" -ErrorAction SilentlyContinue
```
