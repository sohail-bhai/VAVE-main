---
name: alina-capability-audit
description: Maintain ALINA capability registry, evidence tracker, tool reachability, and drift checks via scripts/phase3_audit.py. Use when adding/modifying tools, routes, capabilities, or matrix rows.
---

# ALINA Capability Audit

- Run `python scripts/phase3_audit.py --check` (checks matrix, `CAPABILITY_HEALTH_MATRIX.md`, totals, `evidence_tracker.json`, registry IDs, route drift, capability mappings, and `check_tool_reachability()`).
- Run `python -m assistant.capability_sheet --check` (and `--write` only when capability mappings legitimately change).
- **Evidence honesty:** static reachability or mocked unit tests are `E1`/`E2`, never `E4`. Do not promote rows to `VERIFIED WORKING` without genuine supporting evidence.
- Keep `evidence_tracker.json` and `FEATURE_HEALTH_MATRIX.md` strictly synchronized row-for-row.
