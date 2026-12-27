# ALINA — Independent Post-Overnight Implementation Audit

- **Audit Date:** 2026-12-27
- **Audited Range:** `34e402f1315b86258b4554988dc63a34098ed501..09cb0ae88d2668b663aac93250ebaed3157618b8`
- **Branch:** `work/alina-overnight-intelligence-integration` (local only — **NOT pushed**, **NOT merged to `main`**, **NO RC6 created**)
- **Preserved Remote Checkpoint:** `origin/feature/alina-intelligence-routing-hardening-wp3e1` @ `34e402f`
- **Owner `config.json` SHA-256:** `B0BC0F15D39A5C3BEF6979AD7DB074F749B6192BB4C25AAAB1EB07F590EA0942` (verified unchanged)
- **Clean-Worktree Verification:** Detached checkout of `09cb0ae` on `E:\tmp\`, `HF_HUB_OFFLINE=1`, `VAVE_DISABLE_SELF_MODIFICATION=1`, proxy cleared (`NO_PROXY=127.0.0.1,localhost,::1`)

---

## 1. Packages Actually Completed (Verified Against Git Diff)

| Package | Commits | Verdict | Key Verification Notes |
|---|---|---|---|
| **WP-3E.2** (Memory, Docs, Folder Knowledge, `DEF-10`, `DEF-19`, `3.25B` scoping) | `f4ab05a`, `e063b0a`, `16dc60d`, `7a81970`, `cce4645`, `449d08a`, `09cb0ae` | **COMPLETE (offline)** | Provenance, dedupe, superseding, secret refusal, doc shrink pruning, `chat_memory`/`site_memory` v1 envelopes, `3.25B` tolerance scoped solely to `qwen2.5:3b`. Found & fixed `P1` secret leak in `folder_knowledge.py` and `P2` session-starvation slice in `memory.py`. |
| **WP-3E.4** (Task Control Plane & Orchestration) | `284c4e0`, `6744d93`, `334e36a`, `09cb0ae` | **COMPLETE (offline)** | Strict `StepResult.of`, `HttpAdapter` status propagation, planner bool-dep/index-remap hardening, remote timeout ambiguous-stop, notifier event-ID dedupe & `delivery_stats`, `A-096`/`A-097` E3 tests, late `finish_step` guard. Found & fixed `P2` immutability gap on `COMPLETED` tasks and `cloud:` prefix normalization in `planner.py`. |
| **WP-3E.3** (Coding Workflow, Swarm, PM, Self-Evolution, `T-086`, `F-11`) | `d5d07eb`, `9117e88`, `219abce`, `09cb0ae` | **COMPLETE (offline)** | `propose_new_feature` delegates to canonical capability gaps (no unredacted `docs/plan.md` writes), `scaffold_code`/`scrape_project_ideas`/`coding_supervisor` enforce `<=3B`, `T-004` f-string fix, `T-028` stats & traversal tests, `F-11` decision recorded. Found & fixed `P2` `cloud:` prefix check consistency in `coding_supervisor.py` and `dev_tools.py`. |
| **WP-3F.1** (Google Workspace Reliability & `DEF-04`) | `5f6b495`, `d796737`, `09cb0ae` | **COMPLETE (offline)** | Unified `WorkspaceList`/envelope (`result.py`), default `demo_commands_enabled=False`, zero silent mock fallbacks on live errors, partial Doc/Slides reporting, `drive_indexer` disconnect safety, honest `routes_workspace.py` recording. **Audit caught & fixed critical `P0` false-success reporting in `assistant/email_tasks.py` (wired into `tool_registry.py`) and `P2` demo `not_found` returning `ok=True`.** |

**Test diff audit (checked for weakened assertions):** Existing Workspace tests (`test_drive_indexer.py`, `test_workspace_refinements.py`, `test_workspace_gateway.py`, `test_gmail_verified.py`, `test_google_api.py`) were **strengthened**, not weakened — they now explicitly opt into `demo_commands_enabled=True` and assert `demo=True`, `live=False`, and `verified=False` instead of asserting fake live `"sent"`/`"verified": True`.

---

## 2. Findings & Root Causes Fixed in `09cb0ae`

| Severity | File / Area | Finding & Root Cause | Fix Implemented | Regression Test |
|---|---|---|---|---|
| **P0** | `assistant/email_tasks.py` (`send_email`, `draft_email`, wired at `tool_registry.py:195`) | Caller layer ignored `res["ok"]`/`res["demo"]` from `assistant.workspace.gmail` and returned `"Email sent to <addr>: ...not_configured..."`, `"Draft created: ...not_configured..."`, or `"Sent email to <addr>"` on live API failures without `verified=True`. | Added explicit `ok is False` → `"Error: ..."`, `demo and not live` → `"[Demo Mode] ..."`, verified live → `"Successfully sent and verified..."`, unverified live → `"Email submitted..."` (`_format_workspace_send_result` & `draft_email`). | `EmailTasksHonestyTests` (`tests/test_post_overnight_audit.py`) |
| **P1** | `assistant/folder_knowledge.py` (`index_folder`) | Unlike `memory.ingest_document()`, `folder_knowledge.index_folder()` persisted raw text chunks into ChromaDB `vave_documents` without redacting API keys, passwords, bearer tokens, or private keys. | Applied `memory._redact_secret_values()` before chunking/upserting and stored `redacted_secrets` boolean in metadata. | `FolderKnowledgeSecretRedactionTests` |
| **P2** | `assistant/memory.py` (`get_relevant_memories_text`) | Initial vector query fetched `min(n_results * 3, total)`; when foreign-session or superseded rows occupied the top slice, valid active matches in the caller's session were starved and reported missing. | Added a single bounded expansion pass (`min(total, max(fetch_n * 4, 50))`) when `len(kept) < target_n and fetch_n < total`. | `MemorySessionStarvationTests` |
| **P2** | `assistant/control/plane_tasks.py`, `assistant/api/routes_tasks.py` | `finish_step()` rejected `failed=False` on `CANCELLED`/`FAILED` tasks, but still allowed `failed=True` (or any call) to mutate steps on an already `COMPLETED` task. | Rejected all `finish_step()` mutations on `TaskStatus.COMPLETED` (`None` / HTTP `409`). | `CompletedTaskImmutabilityTests` |
| **P2** | `assistant/control/planner.py`, `assistant/coding_supervisor.py`, `assistant/dev_tools.py` | Used raw `not model.startswith("cloud:")` instead of `cloud_brain.is_cloud_model(model)`, inconsistent with `ai_brain.py` normalization for uppercase/whitespace variants. | Replaced with `not cloud_brain.is_cloud_model(...)`. | Covered via existing + audit unit runs |
| **P2** | `assistant/workspace/gmail.py`, `assistant/workspace/drive.py` | Demo-mode `read_email()` / `read_drive_file()` returned `ok=True` placeholder dicts when the requested ID did not exist in demo fixtures. | Returned `workspace_result(live=False, demo=True, ok=False, status="not_found", ...)` with explicit notice/error. | `DemoNotFoundHonestyTests` |

---

## 3. Remaining Defects & Open Findings (Not Fixed Here — Out of Scope / Deferred)

| Severity | Area | Finding | Recommended Owner / Package |
|---|---|---|---|
| **P2** | `assistant/tool_registry.py` (`select_tools`) | Offline reachability probe showed `list my drive files` missed `list_drive_files`, `summarize my unread emails` missed `summarize_emails`, and `what is on my calendar today` returned only `create_google_calendar_event` (missing `get_upcoming_events`). | Small targeted change with `tests/test_wp3b1_reachability.py` golden review before WP-3F.2. |
| **P2** | Test runner `data/` isolation (`scripts/run_tests.py`) | Even with `VAVE_DATA_DIR=E:\tmp\...`, full gate flagged `audit.jsonl`, `control.db`, `control.db-shm`, `control.db-wal`, `eval_ab.json`, `latency.json`, `model_ledger.jsonl`, `model_stats.json`, `notify_digest.json`, `receipts.jsonl`, `usefulness_eval.json` written into the worktree's `data/` folder (pre-existing test modules importing/caching path before env override). | `WP-3F.4` persistence & test-isolation cleanup. |
| **P3** | `assistant/control/notifier.py` | `_seen_event_ids` deduplication is in-memory only; duplicate events emitted across process restarts are not durably suppressed. | Optional future SQLite table if duplicate pushes occur across restarts. |
| **P3** | `assistant/chat_memory.py`, `assistant/site_memory.py` | Unknown future `schema_version > 1` is read permissively without emitting a version-skew warning. | `WP-3F.4` JSON store hygiene. |
| **P3** | `assistant/memory.py` (`recall_memories`) | Empty-query `recall_memories(query="", session_id="B")` calls `list_memories(limit=10, session_id="B")`, which omits global (`session_id=""`) facts, whereas non-empty `get_relevant_memories_text` includes global facts. | Clarify/unify contract in follow-up if session-scoped UI listings expand. |
| **P3** | `assistant/api/routes_tasks.py` (`delegate_step`) | `if authenticated_agent is not None and request.capability.strip():` skips the capability check if an agent passes empty `capability=""` (mitigated by agent-token route middleware, which blocks `/delegate` for agent tokens). | Keep defense-in-depth note; verify during `WP-3F.4` security pass. |

No **P0** or **P1** defects remain open in the audited diff `34e402f..09cb0ae`.

---

## 4. Clean Isolated Worktree Verification Evidence (`09cb0ae`)

Executed in a fresh detached worktree (`E:\tmp\alina-audit-clean-*`, deleted immediately after):

- **`compileall`:** `COMPILEALL_EXIT=0`
- **`python main.py --smoke-test`:** `11/11 passed` (`SMOKE_EXIT=0`)
- **`python -m assistant.capability_sheet --check`:** `current` (`CAP_SHEET_EXIT=0`)
- **`python scripts/phase3_audit.py --check`:** `CHECK OK` (`rows=467`, `PHASE3_AUDIT_EXIT=0`)
- **`python scripts/run_tests.py --strict-warnings`:** **`GATE_EXIT=0` — `Ran 3709 tests in 1158.659s — OK (skipped=3)`**
  - Expected skips (3): interactive Notepad window tests (2) and live-model Netflix playback test (1).
  - Unclosed socket `ResourceWarning` noise disappeared completely once shell proxy env vars were cleared for loopback tests.
  - Real `config.json` unchanged: `True`.

---

## 5. Performance, Token Efficiency & Capability Health

- **Token efficiency (WP-3E.2):** Empty RAG memory queries now return `None` (`0` wasted tokens, zero false personal-context cloud blocks). Scoped top-3 retrieval (`max_chars=1200`) cuts a 50-fact store from `939` → `70` est. tokens (`92.5%` reduction).
- **Hardware `<=3B` constraint:** Strictly enforced at runtime across `model_selection.py`, `planner.py`, `coding_supervisor.py`, `dev_tools.py`, `ai_brain.py`, `ask_document`, and `model_probe.py`; `3.25B` metadata tolerance applies strictly to owner-approved `qwen2.5:3b` only.
- **Capability matrix (`scripts/phase3_audit.py --check`):**
  - Total rows: `467`
  - Evidence: `E0=14`, `E1=124`, `E2=266`, `E3=63`
  - Status: `VERIFIED WORKING=256`, `PARTIALLY WORKING=31`, `UNVERIFIED=86`, `BLOCKED BY ENVIRONMENT=39`, `BLOCKED BY OWNER ACTION=49`, `DECOMMISSIONED=5`, `BROKEN=1`
  - Consistency check: `CHECK OK: matrix, capability map, totals, registry, routes and mappings agree`

---

## 6. RC6 Readiness Recommendation & Next Sequence

- **Recommendation:** **CONDITIONAL GO for owner review → RC6 tag** once the owner approves pushing `work/alina-overnight-intelligence-integration` (`09cb0ae` + this audit doc). Offline code quality, `DEF-04` honesty, `<=3B` enforcement, and the full **3,709-test clean-worktree `--strict-warnings` gate (`EXIT=0`)** are all green.
- **Do NOT tag/push/merge yet** until the owner reviews this report and decides on the two small `P2` items above.
- **Recommended next implementation sequence:**
  1. Quick `select_tools` read/summarize keyword fix for Google Workspace (`list_drive_files`, `summarize_emails`, `get_upcoming_events`) + `test_wp3b1_reachability.py` check.
  2. **WP-3F.2** — Developer, Smart-Home & Generic REST (`DEF-05` centralized redirect-hardened HTTP opener).
  3. **WP-3F.3** — Channels, Notifications, Briefs & Reminders (`DEF-12` webhook idempotency).
  4. **WP-3F.4** — Background Services, Credentials, Backup, Doctor & Persistence (incl. `VAVE_DATA_DIR` test-leak cleanup, `DEF-13`, remaining `DEF-19`).
  5. **WP-3H** — Owner-authorized live verification (Ollama `qwen2.5:3b` doc QA, read-only Google OAuth, interactive desktop/voice gates).
