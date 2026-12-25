# Phase 3A.1 Correction Report

> **ALINA follow-up, 2026-12-24.** Counts below describe the historical audit. [Current matrix](FEATURE_HEALTH_MATRIX.md) and [report](../ALINA_REPORT.md) supersede them. The 463 registry entries plus four matrix additions give 467 rows. Current tests mention all but 20 tool names. Exact guarded voice controls exist for T-038, T-039, T-043 and T-044. Three tools still lack demonstrated product routes. F-07 remains open. R-23 reproduced in a Tk harness with a zero deadline. A distinct `EVENT_CONFIRM_EXPIRED` now retires the stale card on the next poll. Late resolution fails and cancellation still denies. R-22 remains source-blocked.

**Date:** 2026-12-23 · **Branch:** `deepai-code/stabilization-baseline` · **Base HEAD:** `5ab6358`
**Scope:** audit correction only. No runtime, feature, config or authorization change.

## 1. Independent review findings

23 findings were reconciled. 19 are ACCEPTED, 1 is PARTIALLY ACCEPTED (the reported count of 45
self-name selection misses could not be reproduced), 1 is REJECTED WITH EVIDENCE (the proposed
approval race is already fixed and pinned by passing tests) and 2 REQUIRE FURTHER VERIFICATION
(the full review text was absent; the GUI card lifetime after a timeout was not observed).
Exact source evidence and the resulting correction for each finding are in
`PHASE_3A_REVIEW_RESOLUTION.md`.

## 2. Registry health before and after

| Status | Phase 3A | Phase 3A.1 | Change |
|---|---:|---:|---:|
| VERIFIED WORKING | 302 | 228 | -74 |
| PARTIALLY WORKING | 19 | 19 | 0 |
| BROKEN | 7 | 7 | 0 |
| UNVERIFIED | 41 | 115 | +74 |
| BLOCKED BY ENVIRONMENT | 38 | 38 | 0 |
| BLOCKED BY OWNER ACTION | 49 | 49 | 0 |
| DECOMMISSIONED | 5 | 5 | 0 |
| **Total** | **461** | **461** | 0 |

74 previously VERIFIED WORKING rows were overstated and are now UNVERIFIED (E1 static or
registration-only evidence). Two rows (P-02, G-10) were briefly set to PARTIALLY WORKING on the
review's approval-race finding, then restored to VERIFIED WORKING when
`ConfirmationRacePhase2HTests` showed the race is already fixed and tested. The first mechanical
pass was strict: it trusted only the old evidence cell, which understated 54 tools that a
call-position scan showed are called inside assertion-bearing tests. Those tools are now E2 with
the test file named. The result is a conservative 228, not 302 and not 174. API rows: 88 were VERIFIED; 47 remain verified on `tests/test_api.py` assertions and
41 are UNVERIFIED because the only support was route registration plus a 401 probe.

## 3. Evidence-level distribution

| Level | Rows | Share |
|---|---:|---:|
| E0 - no meaningful evidence | 14 | 3.0% |
| E1 - static / registration only | 156 | 33.8% |
| E2 - isolated or mocked unit test | 231 | 50.1% |
| E3 - integration test | 60 | 13.0% |
| E4 - genuine end-to-end | 0 | 0% |

E0 includes the 5 decommissioned rows and `scripts/coverage_report.py` (no test). E3 is almost
entirely API routes exercised against the real FastAPI app. E2 proves a unit, never a workflow.

## 4. Capability totals

96 families, aggregated worst-first (`CAPABILITY_HEALTH_MATRIX.md`):

| Bucket | Capabilities |
|---|---:|
| End-to-end verified (E4) | 0 |
| Integration-tested (best E3) | 4 |
| Unit-tested only (best E2) | 43 |
| Partially working | 10 |
| Broken | 2 |
| Unverified | 28 |
| Environment-blocked | 3 |
| Owner-blocked | 6 |
| **Total** | **96** |

## 5. Genuinely end-to-end verified capabilities

**0.** No capability has live proof with its real dependency. All external accounts, desktop
automation, hardware, audio and local models remain mock-, skip- or environment-gated.

## 6. Overstated classifications

**74 rows** were overstated and downgraded. The capability count is not a row downgrade: Phase 3A
never measured the end-to-end workflow, so all 96 were implicitly overstated when read as
"working". Four families are integration-tested, 43 unit-tested only, and the rest carry a
functional or blocked weakness.

## 7. Corrected defects

20 defects, 12 root causes.

| Priority | Defects | Count |
|---|---|---:|
| P0 | DEF-01, DEF-02 | 2 |
| P1 | DEF-03, DEF-04, DEF-05, DEF-06 | 4 |
| P2 | DEF-07..DEF-16, DEF-20 | 11 |
| P3 | DEF-17, DEF-18, DEF-19 | 3 |

New: **DEF-20** self-evolution fail-open on a config read error. **The proposed approval
request/resolution race was rejected with evidence**: `tests/test_approvals.py::
ConfirmationRacePhase2HTests` already pins timeout-then-resolve, late resolve and concurrent
resolution, and all three pass in the gate. Corrected: DEF-05 (six
callers, PRIVATE-TOKEN included), DEF-08 (no browser TLS claim), DEF-10 (name mention is not
behaviour), DEF-12 (webhook signatures exist; idempotency missing), DEF-15 (no skip telemetry
store; generated history is not evidence), DEF-18 (40 usefulness cases). Row counts per defect
are computed from the matrix and verified by the audit check.

## 8. Audit utility validation

`python scripts/phase3_audit.py --check` validates 461 rows, unique IDs, status/evidence rules,
totals against the actual rows, defect references, work-package syntax, registry tool coverage,
route coverage, capability references and capability mappings. It prints the computed totals and
**exits 1 on any failed invariant**. No fixed expected totals are hard-coded; the check compares
the document against the live tree. Focused tests are in `tests/test_phase3_audit.py`.

Result on this tree: `CHECK OK`, exit 0.

## 9. Remaining uncertainties

- The approval broker race claim is rejected; only the GUI card lifetime after a timeout is
  unobserved. WP-3B.0A checks that with an isolated desktop.
- The reported 45 selection misses cannot be reproduced. A name-only probe misses for all 142
  tools, so it measures the probe, not the product. The 16 static omissions and 7 unreachable
  tools are reproduced.
- E2/E3 classification uses an assertion-aware heuristic over the test tree. Borderline cases are
  listed with their Scope and can be re-graded only by reading the test. No row was upgraded.
- Live status of every external integration is unknown until `2H-12`/`2H-13` run.
- The full independent review text was not available; only the findings in the assignment were
  reconciled (R-22).

## 10. Revised implementation roadmap

| Order | WP | Title | Why now |
|---:|---|---|---|
| 0 | Owner | `2H-09`, `2H-10` | Rotation and vault migration are P0 and need no code. Start immediately. |
| 1 | WP-3B.0A | Approval synchronization and state consistency | Every destructive tool depends on a correct answer lifecycle. |
| 2 | WP-3B.0B | Credential-bearing HTTP redirect hardening | Small, local, security-relevant; no owner input. |
| 3 | WP-3B.1 | Tool registry, selection and reachability | Unblocks browser, desktop, Google and Overwatch work. |
| 4 | WP-3B.4 | Execution integrity, approvals and result contracts | Honest results and terminal approval states for all later WPs. |
| 5 | WP-3B.3 | Self-evolution safeguards | Closes default-on and fail-open gates before more code. |
| 6 | WP-3B.2 | Routing, chains and duplicate execution paths | Needs stable selection and execution contracts. |
| 7 | WP-3C.1 | Browser and web access | After selection is stable. |
| 8 | WP-3F.1 | Google Workspace honesty (moved earlier) | P1 trust defect; demo labelling should land before integration demos. |
| 9 | WP-3F.2 | Developer/smart-home/REST redirects | Continues 3B.0B on the remaining callers. |
| 10 | WP-3C.4, 3C.2, 3C.3, 3C.5 | Files, desktop, vision, overwatch | Isolated desktop work. |
| 11 | WP-3D.3, 3D.1, 3D.2, 3E.1-3E.4 | Conversation, voice, models, memory, tasks | Can run beside 3F. |
| 12 | WP-3G.2, 3G.1, 3G.3, 3G.4 | API/auth, GUI, mobile, remote/MCP | After core behaviour is stable. |
| 13 | WP-3H.1-3H.4 | Coverage, live verification, release gate | 3H.4 stays last and owner-driven. |

All Phase 2H owner and release blockers stay open and in WP-3H.4: `2H-09`..`2H-14`; `F-07` remains
the P0 production release blocker.

## 11. WP-3B.0A implementation plan (approval lifecycle verification)

**Objective:** confirm in the running product that the approval lifecycle already pinned by
`ConfirmationRacePhase2HTests` behaves the same way through the GUI, and make the dashboard card's
terminal state match the broker's. **No broker race is known:** timeout, late resolve, duplicate
record prevention and concurrent resolution are covered and green.

**Defect:** none confirmed. R-04 (race) is rejected with evidence; R-23 (GUI card lifetime after
timeout) is an unverified observation and the only possible change.

**Files likely affected:** `gui` approvals modal and toast handler, `assistant/confirm.py` only if
an event must be emitted on timeout, new `tests/test_approval_gui_state.py`.

**Step 1 - confirm the existing guarantees (no code change):**

1. Run `tests/test_approvals.py::ConfirmationRacePhase2HTests` and record the three results.
2. Confirm that `resolve()` after a timeout returns False and that no second approval record is
   written (`test_late_resolve_winning_lock_prevents_timeout_duplicate_record`).
3. Confirm exactly one concurrent resolver wins.

**Step 2 - observe the GUI on an isolated desktop (deterministic, no sleeps):**

| Case | Expected observation |
|---|---|
| Approve immediately | Card closes, action runs once, `EVENT_CONFIRM_RESOLVED` received. |
| Decline immediately | Card closes, nothing runs. |
| Cancel while pending | Card closes, waiter returns denied. |
| Timeout with no answer | Card does not outlive the request; the stored approval is visible in the queue. |
| Answer after timeout | Clear refusal, not silence; no second action. |
| Two pending approvals | Resolving one leaves the other untouched. |
| Two concurrent answers | One wins; the other shows the terminal state. |

Use an injected deadline or fake clock; do not add `time.sleep()` to production code.

**Step 3 - change only if the observation fails:** emit `EVENT_CONFIRM_RESOLVED` on timeout and
cancel, and have the modal close on that event. Add a deterministic test for the event. If the
modal already polls and closes, no code changes and the WP closes as verification evidence.

**Acceptance criteria:** the seven observations above match; approval is applied at most once; a
late answer cannot run an action; existing boundaries (one-use grant, tool/tier/origin, toast
nonce) are unchanged; gate green.

**Rollback:** revert the WP commit; any event addition is additive and ignored by older listeners.
