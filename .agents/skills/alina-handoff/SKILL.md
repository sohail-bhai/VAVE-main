---
name: alina-handoff
description: Produce compact, model-independent continuation handoffs across Antigravity, Helium, Astra, DeepSeek, and Codex. Use when switching models/IDEs or ending a milestone.
---

# ALINA Cross-IDE Handoff

1. Run `python scripts/dev.py handoff` to emit a compact snapshot (branch, HEAD, RC1/RC2 refs, dirty count, open blockers, doc links, next WP).
2. Ensure `docs/IDE_HANDOFF.md` records: active branch/HEAD, completed scope, exact test command + latest pass/skip counts, unresolved `F-07` and pending owner decisions, cloud default-off state, and next concrete action.
3. Keep instructions provider-independent (use `scripts/dev.py` and plain `python` commands; do not assume every IDE loads `.agents/skills/` automatically).
4. Use portable placeholders (`$env:ALINA_VOICE_PACK`, `<main-checkout>`) rather than private absolute paths.
