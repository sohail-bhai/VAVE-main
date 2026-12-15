# ADR-0004: Register-or-exempt lifecycle for every service — Proposed

## Context
`reliability/lifecycle.shutdown_all` is sound (reverse-order stop, 5 s
joins) but only 6 of 32 services register; `controller.stop()` covers a
different partial subset. Five queues are unbounded. Only the browser
worker has an abandon-on-timeout policy, undocumented as policy (F-06).

## Decision (proposed)
Every B-01…B-32 service registers `(name, thread, stop)` in the existing
registry at start and unregisters on stop, or carries a written exemption
(one-shot threads). Every queue declares `maxsize` + drop policy in its
module docstring. Browser-worker abandonment becomes documented policy
plus a cancel token (with F-10 in 2F).

## Alternatives considered
- **New service framework**: rejected — registry exists and works; the
  debt is adoption, not design.
- **Join-all-threads manager**: rejected — cooperative stop (events/flags)
  is the codebase idiom and safer at 5 s budgets.

## Consequences
2F; shutdown test joins every registered thread. Entry-point subsets
(voice/GUI/API) become explicit in RUNTIME_LIFECYCLE, not emergent.
