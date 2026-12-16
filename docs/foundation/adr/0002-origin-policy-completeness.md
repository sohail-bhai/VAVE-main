# ADR-0002: Closed origin enum, deny-safe unknown origins — Accepted (implemented Phase 2D, 2026-12-15)

Implementation: census + contracts `342beda`; enforcement `dfca680`
(closed enum, deny-safe unknown, per-origin blocks, mcp immediate-deny,
voice_call rename); MCP pinning `795096f`; overwatch classification
`3fd8535`; auto_confirm semantics `5655aaa`; security matrix `5926fa4`
(`tests/test_origin_isolation.py`, 46 tests). Deviations from the
original proposal below are recorded in FOUNDATION_CONTRACTS §3
(`executor` dropped as an origin; `voice_call` added; deny-safe is an
inline guard block, not a config entry; operator-written config blocks
for unlisted names are honored). Scheduler entries still dispatch as
`voice` via the controller entry default — known limitation, 2E.

## Context
`guard._evaluate_policy` falls back to the **voice** block for origins
without one (`guard.py:236-242`). Voice allows sensitive tier outright —
correct for a person at the machine, wrong as a default for new/local
clients. `mcp` already inherits it (no block in `config_defaults.py:426+`);
its own RISKY gate narrows but does not close the gap (F-02). Overwatch's
pseudo-tool shows the same ambient-origin pattern (F-03).

## Decision
Closed origin enum — `voice, desktop, mobile, routine, mcp, sms,
whatsapp, voice_call, overwatch` (`telegram` removed in 2C.1;
`executor` is not an origin — the executor passes the task's origin) —
each with a policy block in config defaults **and** a confirmation
channel (contracts §3 table). Unknown/missing origin → deny-safe
inline block (allow safe, confirm sensitive+destructive); the guard's
voice fallback and the `call_context` "voice" default are deleted, so
nothing inherits the local user's allowances implicitly. `mcp` gets an
explicit mobile-mirror block; confirmations resolve plane/stored
grant or immediate deny (no 60 s stall). `overwatch_auto_click` is
classified (`system.input.control`, sensitive tier, origin
`overwatch`) without becoming a model tool. `auto_confirm` is
redefined as conversational-only (F-08): it never carried authority,
and its prompt text now says so.

## Alternatives considered
- **Keep voice fallback, document it**: rejected — silence is the hazard;
  the next origin author won't read the comment.
- **Deny-all for unknown origins**: rejected — breaks forward-compat for
  internal callers; deny-safe (confirm-tier) preserves function, removes
  silent permissiveness.

## Consequences
The census (contracts §3) grep-completed every `set_origin` site
before the default flipped. `tests/test_origin_isolation.py` pins:
unknown/missing/legacy deny-safe, producer literals ⊆ enum (source
scan), voice assigned only by the controller entry, MCP enumeration ≠
permission, overwatch scope, approval single-use/expiry/tier-binding
(found + fixed: `approvals._prune` dropped grant tier), taint
escalation, kill-switch revocation, API origin spoofing, and positive
controls. Live-condition proof (real MCP host, real UIA click) remains
D-13 debt; fixture evidence is not claimed as live proof.
