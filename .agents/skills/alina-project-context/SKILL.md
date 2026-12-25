---
name: alina-project-context
description: Recover ALINA architecture, branch state, checkpoints, and authoritative doc links without reading full repository specs. Use when starting a session or resuming after compaction.
---

# ALINA Project Context

1. Run `python scripts/dev.py context` first for branch, HEAD, RC1/RC2 refs, dirty count, and entry points.
2. Run `python scripts/dev.py map` for package/symbol counts (static AST only, zero app imports).
3. Open only the specific section needed from authoritative docs:
   - `docs/IDE_HANDOFF.md` — continuity, cloud defaults, next WP
   - `docs/ALINA_REPORT.md` — identity, voice freeze, personality, legacy compatibility
   - `docs/phase3/PHASE_3_TODO.md` — work packages and checklist status
   - `docs/phase3/ROOT_CAUSE_REGISTER.md` — `DEF-01`..`DEF-20`
4. Preserve legacy identifiers (`vave_gui.py`, `VAVE_*`, actor IDs, encrypted storage paths) and never print `config.json` or `config.local.json`.
