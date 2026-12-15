# ADR-0001: Canonical ToolResult at the guard boundary — Proposed

## Context
144 tools return strings (~106), None (8), bool (1), dicts (2), or mixed
shapes (36) — AST census, AS_IS §4. The router adds a second dialect
(`True`="handled" discarding handler results), so chains and learned
routines consume "handled" as "succeeded" (F-01). The agent loop already
has typed outcomes nobody else reuses.

## Decision (proposed)
`ToolResult{status: ok|error|denied, summary, detail, effects}` normalised
once in `guard.call`; legacy returns adapt during migration. Router gets
`CommandOutcome{handled, ok, replies}`; learned routines require effect-ok.

## Alternatives considered
- **Status quo + lint**: rejected — the confusion is semantic, not stylistic.
- **Big-bang rewrite of 144 tools**: rejected — risk/startup cost; guard
  normalisation makes migration incremental and reversible.
- **Promote agent-loop strings only**: rejected — strings are the disease
  (swarm `_swarm_failed` heuristics).

## Consequences
2C lands the type + normaliser + router outcome; tools migrate
opportunistically. `denied≠error` lets models stop retrying refusals.
