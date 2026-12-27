# ALINA — Overnight Engineering Report (2026-12-28)

## 1. Executive Summary
This overnight autonomous engineering session advanced ALINA cleanly from the verified **WP-3F.2** checkpoint (`b6eb24d90af8b5bbd8c6db3d034e5d7ea33f71df` on `feature/alina-wp3f2-integrations`) through **every remaining offline-eligible Phase 3 work package**:
- **WP-3F.3** — Channels, Webhooks, Push & Reminders (`DEF-12`, `DEF-13`, `DEF-19`) — **DONE & PUSHED**
- **WP-3F.4** — Security & Persistence (`DEF-19`, `DEF-13`) — **DONE & PUSHED**
- **WP-3G (3G.1..3G.4)** — Desktop GUI redaction (`G-21`), Local API docs gating (`DEF-17`), Mobile PWA & `TELEGRAM_PARITY` §3 checklist (`DEF-14`), MCP/Remote/Utilities & README/AGENTS drift (`DEF-18`) — **DONE & VERIFIED**
- **WP-3H.1** — Automated Test Coverage Closure (`24 -> 0` zero-mention LLM tools, `phase3_audit.py --check` test, `run_tests.py --json-report` for `DEF-15`) — **DONE & VERIFIED**

Every code checkpoint passed strict-warnings verification without leaking resources, without touching owner `config.json`, without accessing live accounts or hardware, and with **0 secret hits** across all scanned outgoing commits.

---

## 2. Starting & Final Repository State
- **Starting checkpoint (session entry):** `origin/feature/alina-wp3f2-integrations` @ `b6eb24d90af8b5bbd8c6db3d034e5d7ea33f71df`
- **Preserved earlier checkpoints (all untouched, verified via `git ls-remote`):**
  - `origin/main` @ `c94f218f2232351ad333c56b3446ec2a607356ed`
  - `origin/feature/alina-intelligence-routing-hardening-wp3e1` @ `34e402f1315b86258b4554988dc63a34098ed501`
  - `origin/feature/alina-rc6-independent-review` @ `8582d8c6cb4520456b5b04d0a742750cb57f94be`
  - `origin/feature/alina-wp3f2-integrations` @ `b6eb24d90af8b5bbd8c6db3d034e5d7ea33f71df`
- **New branches created & pushed this session:**
  - `origin/feature/alina-wp3f3-channels-reminders` @ `076a0ba93a0c2e6bf592c67070db127c6d821e54`
  - `origin/feature/alina-wp3f4-security-persistence` @ `50500447e8e61b576cff02071ea083cc104d729f`
  - `origin/feature/alina-wp3g-api-mcp-hygiene` — code-verified at `e25b6f859a99d3c5553494dc824a8fab592f900f` (final docs/test-isolation commit recorded in GitHub branch summary below)
- **Owner `config.json` SHA-256:** `B0BC0F15D39A5C3BEF6979AD7DB074F749B6192BB4C25AAAB1EB07F590EA0942` (verified unchanged before and after every gate; never staged or committed).
- **No merges into `main`, no release tags created, no branches deleted, no history rewritten, no review ZIP generated.**

---

## 3. Work Packages Completed vs. Remaining

| Work Package | Status | Branch / SHA | Key Verification |
|---|---|---|---|
| WP-3F.3 (Channels, Webhooks, Push, Reminders) | **DONE (offline)** | `feature/alina-wp3f3-channels-reminders` @ `076a0ba` | `74/74` focused OK + included in final full gate `3,782` OK |
| WP-3F.4 (Security & Persistence) | **DONE (offline)** | `feature/alina-wp3f4-security-persistence` @ `5050044` | `99/99` existing + `7/7` new OK + included in final full gate `3,782` OK |
| WP-3G.1 (Desktop GUI, headless) | **DONE (offline)** | `feature/alina-wp3g-api-mcp-hygiene` | `G-21` central redaction + `test_gui_*` green; live visual walkthrough deferred to `WP-3H.3` |
| WP-3G.2 (Local API & Auth, `DEF-17`) | **DONE (offline)** | `feature/alina-wp3g-api-mcp-hygiene` | `117` routes + WS pinned; `/docs`, `/redoc`, `/openapi.json` gated; `WP-3H.2` live Tailscale deferred |
| WP-3G.3 (Mobile PWA & `TELEGRAM_PARITY` §3, `DEF-14`) | **PARTIAL (offline checklist + PWA done)** | `feature/alina-wp3g-api-mcp-hygiene` | PWA `8/8` OK; §3 gaps 1–8 checklist recorded; RN build/new UI UX backlog & live phone TLS deferred |
| WP-3G.4 (MCP, Remote Host & Utilities, `DEF-18`) | **DONE (offline)** | `feature/alina-wp3g-api-mcp-hygiene` | MCP/remote/release_notes green; README/AGENTS/docstring drift fixed; external MCP host deferred to `WP-3H.2` |
| WP-3H.1 (Automated Coverage Closure, `DEF-15`) | **DONE** | `feature/alina-wp3g-api-mcp-hygiene` | `ZERO_MENTION` LLM tools `24 -> 0`; `phase3_audit.py --check` test; `run_tests.py --json-report` |
| WP-3H.2 (Live External Services) | **REMAINING (owner-only)** | — | Requires live Google, Cloud/Ollama, GitHub/GitLab/HA/weather, push, phone/Tailscale, MCP host |
| WP-3H.3 (Live Hardware/Desktop/Models) | **REMAINING (owner-only)** | — | Requires interactive desktop, UIA, Overwatch, OCR/VLM, mic/speaker/TTS, local Ollama |
| WP-3H.4 (Release Gate, `2H-09`/`2H-10`, Installer) | **REMAINING (owner-only)** | — | `F-07` (`2H-09` rotation), `2H-10` live profile migration, clean-VM installer build, release sign-off |

---

## 4. Defects Discovered, Reproduced, and Corrected

| ID | Package | Finding & Root Cause | Fix & Evidence |
|---|---|---|---|
| **DEF-12** | WP-3F.3 | Webhooks lacked durable replay idempotency; WhatsApp handled inbound messages synchronously on the webhook path. | SQLite migration `0028_webhook_idempotency` + `claim/release/prune_webhook_events` in `store.py`; bounded async worker (`MAX_INBOUND_QUEUE=128`) in `whatsapp.py`; wired to `/api/webhooks/whatsapp` and `/api/webhooks/sms`. Regression: `tests/test_wp3f3_channels_reminders.py`. |
| **DEF-13 / DEF-19** | WP-3F.3 / WP-3F.4 | Generated VAPID private key stored outside vault; DNS-rebind push targets (`BlockedAddress`) not dropped; side JSON stores (`reminders`, `web_push`, `brief_push`) lacked shared schema versioning and forward-version skew warnings. | Vaulted VAPID key (`secret://web_push_vapid_private`), dropped `BlockedAddress` push targets as `"dead"`, added shared `read_versioned_json` / `write_versioned_json` with skew warning and PID+thread atomic fsync in `store_recovery.py`, adopted across `reminders.py`, `web_push.py`, `brief_push.py`. Regressions: `tests/test_wp3f3_channels_reminders.py`, `tests/test_wp3f4_security_persistence.py`, updated `tests/test_push_delivery.py`. |
| **DEF-17** | WP-3G.2 | `/docs`, `/redoc`, `/openapi.json` were unconditionally open even to non-loopback unauthenticated callers. | Kept `OPEN_PATHS` pinned for contract compatibility; gated docs routes inside `authenticate_and_limit()` to trusted loopback callers or authenticated device tokens, and added `api_docs_enabled` default (`True`) to `config_defaults.py` (`404` when `False`). Regression: `tests/test_wp3g_wp3h1.py::ApiDocsExposureTests`. |
| **G-21 (new catch)** | WP-3G.1 | `gui/redaction.py` used a standalone limited regex list instead of `assistant.secret_redaction.sanitize_text`, missing numeric JSON PINs (`{"pin": 1234}`), spaced quoted passwords, and multiline PEM private keys. | Unified `gui/redaction.py::redact()` with `assistant.secret_redaction.sanitize_text(..., placeholder=REDACTED)`, retained defense-in-depth regexes, and failed closed to `REDACTED` on sanitizer exceptions. Regression: `tests/test_wp3g_wp3h1.py::GuiRedactionHardeningTests`. |
| **DEF-15** | WP-3H.1 | Gate skip reasons lacked an explicit standalone machine-readable JSON report artifact. | Added optional `--json-report <path>` flag to `scripts/run_tests.py` outputting atomic JSON (`ran`, `status`, `failed`, `skipped` with reasons, `flaky`, `teardown_noise_count`, `config_unchanged`, recursive `isolation`). Also caught and fixed a test-stdout pollution issue in `test_run_tests_json_report_records_skip_reasons` where synthetic `Ran 2 tests` output leaked into the parent runner's parser. |
| **DEF-18** | WP-3G.4 / WP-3H.1 | Stale counts and aspirational helper-mesh claims in `AGENTS.md`, `scripts/tool_usage_report.py`, and `README.md`. | Updated `AGENTS.md` (`142` tools / `144` capability mappings, `40` eval cases, ADR-0006 Telegram note), `scripts/tool_usage_report.py` docstring, and qualified `README.md` Helper Registry / Host API descriptions. Historical `feature-registry-2026-12-15.md` left intact as a dated snapshot. |
| **DEF-14 (checklist)** | WP-3G.3 | `TELEGRAM_PARITY` §3 gaps 1–8 were prose rather than a tracked checklist. | Captured actionable 8-item checklist in `docs/phase3/WP3G_ACCEPTANCE.md`; new mobile/RN UI implementation deferred pending owner prioritization. |

---

## 5. Engineering Decisions & Rationale
1. **Keep `OPEN_PATHS` pinned for `DEF-17`:** Enforcing loopback/token checks inside `authenticate_and_limit()` protects non-loopback exposure immediately while preserving the reviewed contract pinned by `tests/test_api_route_surface.py::test_the_open_list_is_pinned`.
2. **Fail-closed GUI redaction (`G-21`):** Reusing `assistant.secret_redaction.sanitize_text` eliminates drift between memory/Drive redaction and the desktop System Log drawer.
3. **Standalone `--json-report` instead of mutating `data/test_history.json` (`DEF-15`):** Keeps CI/gate reports cleanly isolated on `E:\tmp\` or caller-specified paths without polluting owner data.
4. **Honest documentation over marketing claims (`DEF-18`):** Qualified README statements about LangGraph/CrewAI swarms and cross-machine GPU routing so external reviewers and users see accurate implemented behavior.
5. **Strict test isolation & TLS integrity:** All pushes used command-scoped `git -c http.sslBackend=openssl -c http.sslVerify=true` (zero verification bypasses); all loopback tests cleared proxy env vars and restored them in clean shells; all temp worktrees/logs stayed on `E:\tmp\`.

---

## 6. Verification Evidence (Distinguishing Evidence Tiers)

| Evidence Tier | What Was Verified | Result |
|---|---|---|
| **Source inspection** | `assistant/api/app.py`, `gui/redaction.py`, `scripts/run_tests.py`, `scripts/tool_usage_report.py`, `AGENTS.md`, `README.md`, `TELEGRAM_PARITY.md`, `assistant/tool_schemas/` vs `tests/` | Confirmed `LLM_TOOLS=142`, `TOOL_CAPABILITIES=144`, `usefulness_eval.CASES=40`, `ZERO_MENTION: 2 -> 0` |
| **Automated verification (full isolated clean detached-worktree gate on `e25b6f8`)** | `compileall`, `main.py --smoke-test`, `capability_sheet --check`, `phase3_audit.py --check`, `run_tests.py --strict-warnings --json-report` | `COMPILEALL_EXIT=0`, `SMOKE_EXIT=0` (`11/11`), `CAP_EXIT=0` (`current`), `AUDIT_EXIT=0` (`CHECK OK`), **`279` modules, `Ran 3782 tests in 1180.225s`, `OK (skipped=3)`**, `teardown_noise_count=0`, `isolation.ok=true`, `SENTINEL_HASH_MATCH=True`, `CFG_UNCHANGED=True`, `GATE_EXIT=0` |
| **Simulated integration** | Mocked HTTP servers (WP-3F.2), fake Twilio/WhatsApp webhook deliveries & replay tests (WP-3F.3), temp SQLite/JSON/VAPID stores (WP-3F.3/3F.4), FastAPI `TestClient` non-loopback docs gating (WP-3G.2), PWA client suite (`8/8 OK`) | All passing under `PYTHONWARNINGS=error::ResourceWarning` |
| **Actual live verification** | Google accounts, cloud LLM providers, Ollama inference, GitHub/GitLab/HA/weather live calls, phone TLS/push, real desktop UIA/mic/speakers | **NOT PERFORMED** (explicitly prohibited offline; deferred to `WP-3H.2` / `WP-3H.3`) |

### The 3 Expected Skips (`DEF-07` — unchanged)
1. `tests.test_netflix_playback.NetflixPlaybackTests.test_real_model_chooses_between_eligible_titles_after_navigation` — `run via the live desktop gate`
2. `tests.test_notepad_workflow.NotepadWorkflowTests.test_a_look_alike_dialog_from_another_app_is_rejected` — `real-window Notepad test requires the interactive input desktop; current thread desktop is isolated`
3. `tests.test_notepad_workflow.NotepadWorkflowTests.test_open_notepad_type_save_as_verifies_exact_contents` — `real-window Notepad test requires the interactive input desktop; current thread desktop is isolated`

### Secret Scan
- Outgoing range `b6eb24d..e25b6f8` (8 commits, 25 files, `+1062 / -103`): **`SECRET_HITS: 0`**, zero forbidden files (`config.json`, `.env`, keys, DBs, weights, `data/`).

### Gate-Catch Note on `--json-report`
During the full gate run on `e25b6f8`, the JSON report captured the synthetic `Ran 2 tests` / `test_sample_skip.S.test_skip` lines printed by `test_run_tests_json_report_records_skip_reasons` because that unit test invoked `rt.main()` without mocking `rt.run_suite` and suppressing stdout. This was immediately fixed (mocking `rt.run_suite` and `sys.stdout`) and verified cleanly with `rt.main(['--strict-warnings', '--json-report', ...])` producing exact `ran=12`, `skipped=[]`, `status=0`.

---

## 7. Matrix Health Snapshot (unchanged — no fabricated live promotions)
From `scripts/phase3_audit.py --check`:
- `rows=467`, `evidence={'E0': 14, 'E1': 124, 'E2': 266, 'E3': 63}`
- `status={'BLOCKED BY ENVIRONMENT': 39, 'BLOCKED BY OWNER ACTION': 49, 'BROKEN': 1, 'DECOMMISSIONED': 5, 'PARTIALLY WORKING': 31, 'UNVERIFIED': 86, 'VERIFIED WORKING': 256}`
*(Offline tests do not promote rows requiring live external/hardware proof.)*

---

## 8. Remaining Risks, Blockers & Decisions Requiring Owner Review
1. **`F-07` (`2H-09`) — Open:** Owner secret rotation must be performed by the owner directly.
2. **`2H-10` — Open:** Owner live profile migration + `doctor` check + backup confirmation.
3. **`WP-3G.3` (`DEF-14`) UX backlog:** Prioritize which of the 8 `TELEGRAM_PARITY` §3 gaps (e.g., reminders UI, mobile gap approval, digest/policy controls, family/guest roles) you want built next, and provide RN/Android toolchain verification when ready.
4. **Live verification (`WP-3H.2`, `WP-3H.3`):** Supervised checks for Google read-only, Ollama `qwen2.5:3b` + cloud opt-in, GitHub/GitLab/HA/weather, push/phone/Tailscale, external MCP host, isolated desktop UIA, Overwatch, OCR/VLM, and mic/speaker/TTS.
5. **Release readiness (`WP-3H.4`):** Clean-VM installer build/smoke/uninstall, residual debt acceptance, final owner sign-off, and merge/tag decision.

---

## 9. Honest Readiness Assessment & Recommended Next Sequence
**Readiness Assessment:** ALINA's **offline-verifiable codebase is substantially hardened and clean** — `3,782` tests pass under `--strict-warnings` in an isolated clean worktree with `0` teardown leaks, `0` data-isolation mutations, `0` zero-mention LLM tools, `0` secret hits, unified secret redaction across memory/Drive/GUI logs, durable account-scoped Drive isolation, hardened HTTP/webhook/persistence boundaries, and loopback/auth-gated API docs. It is **ready for owner GitHub review and supervised live verification**, **NOT yet ready for final release tagging** until `F-07` (`2H-09`), `2H-10`, `WP-3H.2`, `WP-3H.3`, and `WP-3H.4` are signed off by the owner.

**Recommended Next Sequence:**
1. Review each dedicated GitHub branch (`rc6`, `wp3f2`, `wp3f3`, `wp3f4`, `wp3g`) and merge/tag only after approval.
2. Complete `2H-09` (`F-07`) rotation and `2H-10` live profile migration with backup + doctor confirmation.
3. Run supervised `WP-3H.2` (live external read-only checks) and `WP-3H.3` (isolated desktop gate + hardware/model checks), promoting matrix rows strictly from real evidence.
4. Decide which `DEF-14` mobile/PWA parity items to schedule for post-release UX polish.
5. Complete `WP-3H.4` clean-VM installer validation and final release sign-off.
