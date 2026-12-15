# ADR-0001: Canonical ToolResult at the guard boundary — **Accepted, implemented in Phase 2C** (commits `2c4be75`…`de3f6a9`)

Implementation deviations from the proposal, recorded per brief §8:
the type is named ``ActionResult`` (status axis separate from
``verification`` evidence axis); ``guard.call`` keeps its raw-return
contract and ``guard.call_result`` is the additive typed door; the
executor still consumes the legacy ``run_task_step`` string/dict
through the tested adapter rather than a flag-day migration.

## Context
144 tools return strings (~106 by overlapping count), None (8), bool (1),
dicts (2), or mixed shapes (36) — AST census, AS_IS §4. Phase 2C
preflight reconciled this into a mutually exclusive classification
summing to 144: 111 str-shaped (incl. 3 manually resolved:
``ask_document``, ``ask_my_files``, ``send_telegram_screenshot``),
22 mixed/other, 8 none-only, 2 dict-returning, 1 pure-bool. The router adds a second dialect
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
