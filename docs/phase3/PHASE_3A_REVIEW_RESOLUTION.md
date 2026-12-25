# Phase 3A Independent Review - Resolution Record

> **ALINA follow-up, 2026-12-24.** Counts below describe the historical audit. [Current matrix](FEATURE_HEALTH_MATRIX.md) and [report](../ALINA_REPORT.md) supersede them. The 463 registry entries plus four matrix additions give 467 rows. Current tests mention all but 20 tool names. Exact guarded voice controls exist for T-038, T-039, T-043 and T-044. Three tools still lack demonstrated product routes. F-07 remains open. R-23 reproduced in a Tk harness with a zero deadline. A distinct `EVENT_CONFIRM_EXPIRED` now retires the stale card on the next poll. Late resolution fails and cancellation still denies. R-22 remains source-blocked.

**Date:** 2026-12-23 · **HEAD:** `5ab6358` · **Scope:** Phase 3A audit corrections only

This record answers the independent review finding by finding. Each finding was checked against
the source before a decision was made. "Accepted" means the source supports the review and the
documentation was corrected. "Rejected with evidence" means the source contradicts the review.
"Requires further verification" means the claim may be true but cannot be reproduced from the
material available in this workspace.

**Availability limit:** the prompt said the full review was supplied alongside it, but no review
file or document reached this workspace (the only attachment is a source update ZIP). The findings
reconciled below are the ones enumerated in the assignment text. Any review item not listed there
could not be checked. This is recorded as finding R-22.

## 1. Resolution table

| # | Finding | Decision | Source evidence | Correction made |
|---:|---|---|---|---|
| R-01 | 302 VERIFIED WORKING entries overstate the evidence. | ACCEPTED | Re-check of all 302 rows: 123 had named tests, 98 generic or route-only evidence, 80 file-count mentions, 1 none. Only 60 rows have integration evidence after correction and none have live E4 evidence. | Added an evidence level to every row. 74 rows were downgraded to UNVERIFIED. VERIFIED WORKING is now 228. |
| R-02 | The 88 verified API entries rest on generic "API suite" evidence. | ACCEPTED | `tests/test_api_route_surface.py` only pins the route list and probes 401 without a credential. `tests/test_api.py` asserts real bodies for a subset. | 41 API rows are now E1/UNVERIFIED; 47 keep E3 because `test_api.py` asserts their response or state. Evidence cells now name the test. |
| R-03 | An evidence-level field (E0-E4) is required. | ACCEPTED | No such field existed. | `FEATURE_HEALTH_MATRIX.md` has Ev, Scope and Remaining verification columns; `evidence_tracker.json` is machine-readable. |
| R-04 | DEF-20: approval request/resolution synchronization race. | REJECTED WITH EVIDENCE | `tests/test_approvals.py::ConfirmationRacePhase2HTests` already pins timeout-then-resolve (resolve returns False), late resolve versus timeout duplicate record, and exactly one concurrent winner. All three pass in the gate. The broker deliberately emits no resolved event after a timeout. | No defect added. The residual GUI-card lifetime is a verification item in WP-3B.0A, not a defect. The DEF-20 slot is used for the fail-open defect. |
| R-05 | DEF-05 scope is too narrow; more credential-bearing callers exist. | ACCEPTED | Six callers add credentials to a bare `urlopen`: `github_agent.py:65-73`, `gitlab_agent.py:68-75`, `home.py:85-91`, `remote.py:107-115`, `channels/sms_twilio.py:47-52`, `channels/whatsapp.py:44-49`. | DEF-05 rewritten for six callers; WP-3B.0B created. |
| R-06 | Authorization and PRIVATE-TOKEN handling must be covered. | ACCEPTED | `web_api._CheckedRedirectHandler._CREDENTIAL_HEADERS` already strips `authorization`, `private-token`, `x-api-key` on origin or scheme change. `control/adapters.py` extends it. | DEF-05 records that the helper is correct and that the six callers bypass it; WP-3B.0B requires reuse, not a new scheme. |
| R-07 | CORE_TOOL_NAMES count conflicts with MAX_TOOLS_PER_CALL. | ACCEPTED | `tool_groups.py:271` defines 13 core names; `MAX_TOOLS_PER_CALL = 12` at line 307. The core set can never be offered whole. | DEF-03 records 13 vs 12. WP-3B.1 must reconcile them without raising the cap blindly. |
| R-08 | 45 self-name selection misses were reported. | PARTIALLY ACCEPTED / FURTHER VERIFICATION | A probe that passes each tool's own name to `select_tools()` misses for all 142 tools, so "misses" depend entirely on the probe method. The 16 static-selector omissions and 7 tools with no call path are reproducible. | Report states both facts and does not adopt the number 45. Selection miss is separated from unreachability. |
| R-09 | Selection misses must be separated from actual unreachability. | ACCEPTED | 16 tools are absent from the static selector; only 7 have no product path (`T-038`, `T-039`, `T-043`, `T-044`, `T-086`, `T-126`, `T-128`). The other 9 are reachable through voice, API or GUI wrappers. | Matrix and DEF-03 use the two categories separately. |
| R-10 | tool_groups.py and tool_registry.py references are wrong or vague. | ACCEPTED | `CORE_TOOL_NAMES` and `MAX_TOOLS_PER_CALL` are in `assistant/tool_groups.py`; `select_tools` and the dispatch mapping are in `assistant/tool_registry.py`. | DEF-03 and WP-3B.1 name each file and line. |
| R-11 | The audit read browser `verify=False` as a TLS problem. | ACCEPTED | `assistant/browser/session.py:450`: `_fill_text(self, target, text, submit=False, verify=False)`; `verify=True` at line 561 asks the method to re-read the field after filling. It is unrelated to TLS. | DEF-08 no longer claims a browser TLS defect. |
| R-12 | Webhook authentication is documented incorrectly. | ACCEPTED | Twilio signature check at `app.py:548-561`, WhatsApp `X-Hub-Signature-256` at `app.py:563-582`, verify-token handshake at `app.py:613-615`; `test_channels` covers them. | DEF-12 now states signatures are implemented; the real gap is idempotency and reminder routing. |
| R-13 | Skip telemetry claims are wrong. | ACCEPTED | There is no skip telemetry store. The 3 skips are named in test code. `data/test_history.json` is generated owner data and was polluted by an invalid Phase 3A env-flag run. | DEF-15 and `TEST_COVERAGE_GAPS.md` corrected; the polluted history is excluded as evidence. |
| R-14 | Email and Telegram decommissioning are conflated. | ACCEPTED | `assistant/email_tasks.py` is active IMAP/SMTP code. Only Telegram is decommissioned (ADR-0006, `T-118`, `T-119`, `I-21`, `B-13`, `B-14`). | Matrix and TODO distinguish active email transport from decommissioned Telegram. |
| R-15 | The usefulness evaluation case count is wrong. | ACCEPTED | `assistant/usefulness_eval.CASES` has 40 entries, pinned by `test_usefulness_palette_latency`. The registry said about 20. | DEF-18 now records 40. |
| R-16 | Defect IDs and priorities are inconsistent. | ACCEPTED | Legacy parenthetical IDs (`DEF-02 (F-07`, `DEF-07 (D-13)`) broke machine parsing. | Defect cells normalised to `DEF-xx, F-xx, 2H-xx`; DEF-20 added; priority summary and row counts regenerated. |
| R-17 | Several test citations are inaccurate. | ACCEPTED | File-count mentions (`6 files (e.g. capability_risk)`) came from name search, not from behavioural tests. | Evidence cells rewritten; E2/E3 require a named assertion-bearing test; the checker rejects E2+ evidence without a named test. |
| R-18 | auto_implementer fails open on a config read exception. | ACCEPTED | `self_evolution/auto_implementer.py:74-82`: `except Exception: logger.debug(...); return False, ""` treats a read error as "not disabled". | DEF-20 added; linked to T-004 and B-32; WP-3B.3 owns the fail-closed change and its exception-path test. |
| R-19 | A capability must not inherit VERIFIED WORKING from one component. | ACCEPTED | Phase 3A had no capability-level evidence model. | `CAPABILITY_HEALTH_MATRIX.md` uses worst-first aggregation, reports the weakest dependency and the highest evidence separately, and gives 0 end-to-end verified families. |
| R-20 | The audit utility needs deterministic invariant checks. | ACCEPTED | The utility only printed an inventory with no pass/fail. | `scripts/phase3_audit.py --check` validates IDs, status/evidence rules, totals, defect refs, work packages, registry entries, routes, capability refs and mappings; it exits 1 on failure. |
| R-21 | The implementation order must change. | ACCEPTED | Approval integrity and redirect hardening gate every later tool and integration WP. | Roadmap order is now 3B.0A, 3B.0B, 3B.1, 3B.4, 3B.3, 3B.2; Google honesty moved earlier in 3F.1. |
| R-22 | The complete independent review is available in the workspace. | REQUIRES FURTHER VERIFICATION | No review file, PDF or document is present. The only attachment is a source update package. | This record covers the findings listed in the assignment and states the limitation. |
| R-23 | A timed-out approval leaves the dashboard card open. | REQUIRES FURTHER VERIFICATION | Source emits no `EVENT_CONFIRM_RESOLVED` on timeout, by test design; whether the GUI polls and closes the card was not observed. | WP-3B.0A verifies with an isolated desktop and adds an event only if the card outlives its request. |

## 2. Findings rejected with evidence

**R-04 is rejected with evidence.** The proposed approval race is already fixed and pinned by
three passing tests in `tests/test_approvals.py::ConfirmationRacePhase2HTests`; a defect would
have been a false positive. R-08 is only partly accepted: the reported number 45 cannot be
reproduced, but the underlying selector problem is real and is recorded with the counts that can
be reproduced. No correction was made on the strength of a number alone.

## 3. Net effect

| Measure | Phase 3A | Phase 3A.1 |
|---|---:|---:|
| Rows | 461 | 461 |
| VERIFIED WORKING | 302 | 228 |
| UNVERIFIED | 41 | 115 |
| PARTIALLY WORKING | 19 | 19 |
| Evidence E4 | not recorded | 0 |
| Defects | 19 | 20 |
| Root causes | 11 | 12 |
| Capability families | 96 | 96 |
| End-to-end verified capabilities | not measured | 0 |

The downgrades are not a new product failure. They remove claims the evidence never supported.
