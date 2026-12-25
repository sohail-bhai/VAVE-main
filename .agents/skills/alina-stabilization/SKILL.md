---
name: alina-stabilization
description: Execute ALINA Phase 3 stabilization work packages cleanly from PHASE_3_TODO.md with defect reproduction, scope control, and preserved capabilities. Use when implementing a WP-3B..WP-3H package.
---

# ALINA Stabilization Workflow

1. Run `python scripts/dev.py phase --current` and read only the active WP block in `docs/phase3/PHASE_3_TODO.md` and its `DEF-*` rows in `ROOT_CAUSE_REGISTER.md`.
2. Reproduce the defect with a focused test or probe before editing.
3. Keep scope strictly to the assigned WP; defer unrelated findings to their owning WP.
4. Preserve existing safety tiers, approval gates, capabilities, and owner `config.json` (never modify live config).
5. Update `PHASE_3_TODO.md`, `ROOT_CAUSE_REGISTER.md`, and `docs/IDE_HANDOFF.md` with exact evidence before reporting completion.
