---
name: alina-token-efficiency
description: Reduce unnecessary dev-agent context waste using scripts/dev.py, bounded reads, and collapsed failure logs without weakening reasoning, tests, or security review. Use during large multi-file work or log triage.
---

# ALINA Token Efficiency

- Separate **dev-agent token budget** from ALINA's runtime cloud AI budget.
- Prefer `python scripts/dev.py <cmd>` (`context`, `changes`, `dependencies <mod>`, `inspect <sym>`, `impact`, `tests --changed`, `failures <log>`) before reading full files.
- Never load entire `AGENTS.md` (37 KB), `CLAUDE.md` (30 KB), `FEATURE_HEALTH_MATRIX.md`, or raw full-gate logs into context; read targeted line ranges only.
- Combine independent read-only commands in one turn; keep progress updates concise.
- Never skip security checks, edge-case inspection, or required acceptance gates to save tokens.
