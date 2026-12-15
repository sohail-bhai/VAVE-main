# ADR-0002: Closed origin enum, deny-safe unknown origins — Proposed

## Context
`guard._evaluate_policy` falls back to the **voice** block for origins
without one (`guard.py:236-242`). Voice allows sensitive tier outright —
correct for a person at the machine, wrong as a default for new/local
clients. `mcp` already inherits it (no block in `config_defaults.py:426+`);
its own RISKY gate narrows but does not close the gap (F-02). Overwatch's
pseudo-tool shows the same ambient-origin pattern (F-03).

## Decision (proposed)
Closed origin enum — `voice, desktop, mobile, telegram, routine, mcp,
executor, overwatch` — each requiring a policy block **and** a
confirmation channel. Unknown origin → deny-safe (allow safe, confirm
sensitive+destructive). `mcp` gets an explicit mobile-mirror block with
plane approval instead of the 60 s async stall (F-08).

## Alternatives considered
- **Keep voice fallback, document it**: rejected — silence is the hazard;
  the next origin author won't read the comment.
- **Deny-all for unknown origins**: rejected — breaks forward-compat for
  internal callers; deny-safe (confirm-tier) preserves function, removes
  silent permissiveness.

## Consequences
2D must grep-complete every `set_origin` site before flipping the default;
contract tests pin each origin's behaviour.
