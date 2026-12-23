# Phase 2H — Foundation Closure Audit & Implementation Checklist

- **Audit date:** 2026-12-18
- **Target branch / worktree:** `deepai-code/stabilization-baseline` (`.deepai-code/worktrees/JarvisAssistant_V1_2_Config/t3-dc591636`)
- **Audited HEAD:** `5619530` (docs commit over candidate `21ab48a`)
- **Reported candidate gate (`21ab48a`):** `3,223` tests in `715.044s`, `OK (skipped=3)`, exit `0`; isolated smoke `11/11`, exit `0`; `config.json` SHA-256 unchanged (`b0bc0f15d39a5c3bef6979ad7db074f749b6192bb4c25aaab1eb07f590ea0942`).
- **Audit scope & rules:** Independent architecture and QA audit across Phases 0–2G (`AS_IS_ARCHITECTURE.md`, `TARGET_ARCHITECTURE.md`, `FOUNDATION_CONTRACTS.md`, `EXECUTION_PATHS.md`, `RUNTIME_LIFECYCLE.md`, `STATE_AND_PERSISTENCE.md`, `THREAT_MODEL.md`, `DEPENDENCY_MAP.md`, `TELEGRAM_PARITY.md`, `TECHNICAL_DEBT.md`, `FOUNDATION_ACCEPTANCE_MATRIX.md`, `PHASE_2G_TODO.md`, `FOUNDATION_ACCEPTANCE_REPORT.md`, `adr/0001..0006`, `docs/feature-registry-2026-12-15.md`, `docs/stabilization-baseline-2026-12-15.md`, `t3-dc591636/data/test_history.json`, and inspected implementation/test files). No production code or personal configuration was modified.

---

## 1. Executive Verdict & Classification of Remaining Issues

Phase 2C–2G landed substantial architectural contracts (`ActionResult`, closed origin enum, unified `OrchestrationBudget`, `lifecycle.start_thread` + bounded queues, `SecretStore` vault + capability scoping + `secrets_backup` v2 + fail-closed webhooks). **However, Phase 2G is NOT cleanly closed for Phase 3 stabilization start without targeted local Phase 2H remediation.**

Direct source inspection and a targeted `tests.test_mobile_pwa` run surfaced concealed lifecycle/thread teardown defects (`11` leaked `vave-notifier` daemon threads, an uncaught background `TaskExecutor` thread `AttributeError` against a closed `ControlStore` hidden from `TEARDOWN_MARKERS`, and `SelectorEventLoop` + `gc.get_objects()` test masking over `ProactorEventLoop` + `15s` SSE teardown), concrete credential/policy mismatches (`homeassistant_token` vs `"homeassistant"`, dead `openai_api_key`/`anthropic_api_key` keys absent from `DEFAULT_CONFIG`, unexcluded `push_subscriptions.json` in `data_backup.py`, missing protected-path hard-denies in `guard.py`, `cloud_brain.legacy_active()` checking raw refs), confirmation/GUI resync bugs (`confirm.py` resolve-vs-timeout TOCTOU, GUI dropping concurrent modals and lacking bus-overflow resync), and unverified 2G `cloud_brain.py` behavior where only `+11/-3` of the lost `+28/-6` pre-update edit was recovered.

### Classification Matrix

| Bucket | Items (Task IDs) | Summary |
|---|---|---|
| **Blocks feature-level stabilization** | `2H-01`, `2H-02`, `2H-03`, `2H-04`, `2H-05`, `2H-06`, `2H-07`, `2H-08` | Mobile/API `Notifier` & `TaskExecutor` teardown leaks + `run_tests.py` missing `"Exception in thread"` detection + Windows SSE Proactor teardown (`2H-01`, `2H-02`); `homeassistant_token`/`DEFAULT_CONFIG`/census drift (`2H-03`); `guard._is_hard_denied` + `data_backup` `push_subscriptions.json` + `EventBus` redaction gaps (`2H-04`); `cloud_brain` unrecovered `legacy_active()` + custom redirect protection + `set_key` row cleanup (`2H-05`); `ConfirmationBroker` TOCTOU race + GUI concurrent modal/resync (`2H-06`); L9/L11 cross-phase security/lifecycle verification incl. `workspace.auth` refresh-vs-disconnect lock, `guard` non-task global grant check, `bootstrap.shutdown_runtime` closing `_shared_store`, and canary leak scan (`2H-07`); `test_notepad_workflow` focus flakiness + `run_tests.py` skipped-test reporting (`2H-08`). |
| **Blocks production release only** | `2H-09`, `2H-10`, `2H-11`, `2H-12` (subset), `2H-13` (subset) | `F-07` historical leaked token/credential rotation (`2H-09`); real owner `config.json`/OAuth migration + legacy token deletion + offline-editor / `WARN`→`FAIL` readiness gate (`2H-10`); second consecutive full gate on final HEAD + Windows packed installer/clean-machine VM cold-restore drill (`2H-11`). |
| **Requires owner participation** | `2H-09`, `2H-10`, `2H-12` (account-bound items) | Revoking/rotating historical `afdae0f2` Telegram bot token and email/cloud keys (`F-07`); approving real `config.json` / `config.local.json` migration and deleting legacy `token.json` / `token_workspace.json` (`creds` migration); supplying real Google Workspace / Twilio / Meta / Home Assistant / GitHub / GitLab accounts and physical phone/hardware for live checks (`2H-12`). |
| **Requires live integration verification** | `2H-12`, `2H-13` | End-to-end live proof for Google OAuth + APIs, SMS/WhatsApp/Voice webhooks on public HTTPS/Tailscale, PWA `sw.js` Web Push & ntfy on a real phone, Home Assistant/GitHub/GitLab live calls, desktop live-apps + live Ollama/VLM + mic/GPU Speech/Wakeword (`D-13` debt, `2H-12`, `2H-13`). |
| **Deferrable technical debt** | `2H-14` | `coding_supervisor` (`F-11`, ADR-0003 deferred), duplicate transport consolidation (`D-06` calendar/IMAP/OpenClaw/`propose_new_feature`→`F-12`), Expo RN `/m` parity gaps (`TELEGRAM_PARITY.md` §3 #1–#8, remote tap/scroll, vision photo, voice note, family/guest roles, in-app reminders), `credentials.json` OAuth client storage inside vault, `push_subscriptions.json` field-level vault encryption, `cloud_brain`/external adapter custom-URL redirect hardening beyond SSRF where caller-trusted, `browser_fill_form` non-text inputs (`F-10`/`D-01..D-04`), unverified low-risk tools (`D-05`), `tool_usage_report.py` docstring (`D-07`). |

---

## 2. Phase 2G Task Reconciliation (`L1, L3, L5, L6, L8, L9, L10, L11`)

| Task | 2G Verdict | Implemented | Missing / Defective / Unverified | Disposition |
|---|---|---|---|---|
| **L1** | Partially implemented | `secrets.CONFIG_SECRETS` (`16` keys + `cloud_api_keys` map + `RETIRED_CONFIG_SECRETS`), `config.SECRET_KEYS`, `settings_transfer.is_secret_key`. | **Defective:** `openai_api_key`, `anthropic_api_key`, `gitlab_token`, `github_token`, `homeassistant_token` are in `SECRET_KEYS`/`CONFIG_SECRETS` but **missing from `DEFAULT_CONFIG`**; `openai_api_key`/`anthropic_api_key` have **0 runtime readers**; `github_url`/`gitlab_url` also lack `DEFAULT_CONFIG` entries; `doctor_selftest.check_config_drift()` checks `set(data) - set(DEFAULT_CONFIG)` without excluding `SECRET_KEYS`, triggering false drift warnings while `doctor.repair()` excludes `SECRET_KEYS`; `homeassistant_token` vs `"homeassistant"` (`home.py:54`, `config_defaults.py:379`) is split across two names. **Missing:** exhaustive owner/reader/writer/restore/export census table covering unvaulted secrets (`push_subscriptions.json`, `credentials.json`, pairing/token hashes, `.vault`, `.bak`, `secret_recovery`). | Fixed by `2H-03` + `2H-14` (inventory/client secret) |
| **L3** | Partially implemented | `credential_migration.py` (`migrate_profile_config`, `_migrate_profile_locked`, `stage_setting`), `secrets.import_from_config` + `preview_config_secrets`, `0026_secret_recovery`, `config.repair_config()`. | **Defective/Deviation:** `doctor_selftest.check_shared_config_secrets()` returns `WARN` instead of `FAIL` (contradicting ADR-0005 p.14 release gate). **Missing:** no CLI/admin command to inspect or prune orphaned `secret_recovery` rows after aborted operations; `update_setting(secret, "")` / `cloud_brain.set_key(p, "")` drops references without deleting stale `control.db` rows (`credential_migration.py:203` UUID-suffixed staged rows accumulate on rotation). **Owner-blocked:** real user `config.json` migration + 2 cold restarts. | Fixed by `2H-05`, `2H-10` |
| **L5** | Partially implemented | `resolve_setting(..., capability=...)` wired in `sms_twilio.py`, `whatsapp.py`, `app.py` webhooks, `cloud_brain.py`, `github_agent.py`, `gitlab_agent.py`, `home.py`, `email_tasks.py`, `remote.py`, `web_push.py`, `notifier.py`; `agent_loop._resolve_scoped` inspects signature cleanly. | **Defective:** `home.py:54,71` checks vault `"homeassistant"` instead of `"homeassistant_token"`; `cloud_brain.legacy_active()` checks raw `_setting("featherless_api_key")` truthiness (true even when `secret://` is unresolvable); `cloud_brain.py`, `github_agent.py`, `gitlab_agent.py`, `home.py`, `remote.py` use bare `urlopen` (redirects with `Authorization`/`PRIVATE-TOKEN` unchecked, unlike `web_api._CheckedRedirectHandler`); `web_push.py` stores endpoint/`p256dh`/`auth` in plaintext `push_subscriptions.json`. **Unverified:** broker `secret_grants` concurrency race under 2G shared-store locking; live external endpoints. | Fixed by `2H-03`, `2H-04`, `2H-05`, `2H-07`, `2H-12` |
| **L6** | Partially implemented | `workspace/auth.py` single owner (`google_workspace_oauth`, scope `google.*`); verified-copy `migrate_legacy_token()`; `_save_token_secret`/`disconnect` write/delete vault without plaintext fallback; `calendar_sync.py` delegates to `workspace.auth`. | **Defective:** `_try_refresh()` (`auth.py:215-247`) runs `creds.refresh` + `_save_token_secret()` without holding `_lock` against `disconnect()` (`auth.py:393-417`), allowing a concurrent `disconnect()` to be overwritten by an in-flight refresh; `load_saved_credentials()` compatibility fallback (`auth.py:178-192`) leaves un-refreshed legacy tokens unable to refresh until explicit migration; `credentials.json` OAuth client secret stays plaintext in project root. **Owner/Live:** legacy token deletion + live consent/refresh/Workspace proof. | Fixed by `2H-07`, `2H-10`, `2H-12`, `2H-14` |
| **L8** | Partially implemented | `data_backup.py` excludes `secret.key`, `config.local.json`, `credentials.json`, `token*.json`, `browser_profile/` and scrubs `secrets`/`secret_recovery` tables; `secrets_backup.py` v2 PBKDF2-SHA256 bundle; `settings_transfer._backup_active_config()` sanitizes pre-import backup; `/api/secrets/import-config` previews by default. | **Defective:** `data_backup._SKIP_NAMES` (`data_backup.py:43-45`) **fails to exclude `push_subscriptions.json`** (leaking Web Push auth keys/endpoints into ordinary archives); `guard._PROTECTED_READ_NAMES`/`_is_hard_denied` (`guard.py:160-173,216-225`) omits `config.local.json`, `credentials.json`, `token*.json`, `push_subscriptions.json`, `*.vault`, and `config.pre-import.*.bak`; `EventBus.emit()` (`events.py:39-44`) does not apply `audit.redact` to payloads; no automated canary-secret grep across `audit.jsonl`, `task_journal`, SQLite `activity_events`/`notifications`, `doctor`, and exceptions. **Missing:** installer/clean-VM cold restore verification. | Fixed by `2H-04`, `2H-07`, `2H-11` |
| **L9** | Implemented, insufficiently verified | Existing `test_execution_result_guard`, `test_origin_isolation`, `test_orchestration_budget`, `test_executor`, `test_api_auth`, `test_api_hardening` pass. | **Defective:** `guard._plane_grant_allows()` (`guard.py:366-369`) falls back to global `plane.has_capability(capability)` outside an executor `task_grant_scope`, letting any non-task-scoped `permissions` grant bypass static origin tiers across non-executor origins (`voice`, `mcp`, `mobile`, `routine`, channels). **Unverified:** no combined cross-phase regression test joining `ActionResult` + `origin` + taint + `secret://` resolution + `OrchestrationBudget` exhaustion inside `executor`/`swarm`/`coding_workflow` with effect-journal assertions. | Fixed by `2H-07` |
| **L10** | Partially implemented | `QueueCapacityTests` (16 threads × 100 calls) pins `channels/base.py:MAX_QUEUED_COMMANDS=20`; prior bounds on `EventBus(2000)`, `speech(64)`, `ui_queue(1024)`, `browser(32)`, `notifier(256)`. | **Defective:** `ConfirmationBroker.resolve()` (`confirm.py:214-237`) releases `_lock` between fetching `q = _pending.get(req_id)` and calling `q.put_nowait(approved)`, racing `_ask_async_channel()`'s `queue.Empty` timeout → returns HTTP 200 `{resolved: True}` and emits `EVENT_CONFIRM_RESOLVED` even when timeout already rejected & persisted to `pending_approvals.json`; `gui/app.py:1089-1095` drops concurrent `EVENT_CONFIRM_REQUEST` modals if one modal is already open; `gui/app.py:1046-1064` never reconciles `self._pending_confirms` / `_approval_modal` against `confirm.list_pending()` if `EVENT_CONFIRM_RESOLVED` drops during `EventBus` overflow. | Fixed by `2H-06` |
| **L11** | Implemented, insufficiently verified | Prior `2F` runtime lifecycle (`start_thread`, `shutdown_runtime`), `test_phase2f_runtime`, `test_speech_lifecycle`, `test_browser`, `test_notifier`, `test_recovery`, `test_chaos_recovery` pass. | **Defective:** `TaskExecutor` has no `.shutdown()`/`.close()` to join active `_threads` before `ControlStore.close()` (triggered uncaught `AttributeError` on `task-72a1d6cc` during `test_mobile_pwa` run); `bootstrap.shutdown_runtime()` (`bootstrap.py:170-185`) resets executor/control-plane singletons **without calling `secrets.reset_shared_store()`**, leaving `_shared_store`'s SQLite handle open; `LocalServer` / `create_app` leaves `Notifier` threads alive if `lifespan` does not run (`test_mobile_pwa`), and `routes_events.sse_activity_stream` sleeps in `asyncio.wait_for(..., timeout=15.0)` vs `timeout_graceful_shutdown=3` (`server.py:124`). **Unverified:** post-2G uncertain-effect recovery + vault reopen soak & API+SSE+Notifier shutdown stress test. | Fixed by `2H-01`, `2H-02`, `2H-07` |

---

## 3. Flaky Tests (`8`), Skipped Tests (`3`), & Mobile Fixture Inspection

### 3.1 The 8 Previously Flaky Tests (`data/test_history.json` `lookback=10` ending at `21ab48a`)

| # | Test ID | Last Failed Run & Error | True Root Cause | Recommended Fix / Disposition |
|---|---|---|---|---|
| 1 | `tests.test_notepad_workflow.NotepadWorkflowTests.test_a_look_alike_dialog_from_another_app_is_rejected` | `run[27]` (also `MAIN_DATA` `runs[45..48]`): `desktop_execution.py:447 DesktopBlocked: I could not verify the target window` | **Genuine intermittent desktop focus/timing flakiness:** fixed `time.sleep(2.0)` after `open_app("notepad")` (`test_notepad_workflow.py:331-345`), Windows 11 single-instance Notepad tab restoration, and foreground focus contention during full suite runs. | Keep test assertions (`DesktopBlocked`), replace blind sleep with deterministic HWND-polling bind anchored to launched PID/title, isolate Notepad launch args/temp file so session tabs don't bleed, and close via `WM_CLOSE` (`2H-08`). |
| 2 | `tests.test_notepad_workflow.NotepadWorkflowTests.test_open_notepad_type_save_as_verifies_exact_contents` | `run[27]` (also `MAIN_DATA` `runs[38..48]`): `desktop_execution.py:447 DesktopBlocked: I could not verify the target window` | Same genuine desktop focus/timing race before/during `open_app("notepad")` + Ctrl+Shift+S Save As window attachment (`test_notepad_workflow.py:247-293`), plus `[test harness]` terminating Notepad at exit leaving restore tabs for next run. | Same deterministic HWND-polling bind + clean `WM_CLOSE` teardown (`2H-08`). |
| 3 | `tests.test_no_new_silent_handlers.NoNewSilentHandlersTests.test_no_new_bare_except_pass_handlers` | `run[27]` (`2026-12-17T13:19:58`): bare `except` in WIP `credential_migration.py:126` & `workspace/auth.py:101` | **Pre-commit WIP artifact** prior to `0910a6e`; handlers already replaced by explicit logging in `0910a6e`. | **Justified aging-out:** no product defect remains; verify cleared once 10+ clean runs flush `run[27]`. |
| 4 | `tests.test_no_silent_errors.NoSilentExceptionsTests.test_no_except_exception_is_silently_passed` | `run[27]` (`2026-12-17T13:19:58`) | Same pre-`0910a6e` WIP bare `except` handlers. | **Justified aging-out:** cleared once clean gate history rolls past `run[27]`. |
| 5 | `tests.test_security.SecretStorageTests.test_a_secret_is_written_to_the_local_file` | `run[27]` (`2026-12-17T13:19:58`): `config.py:733 ValueError: decommissioned integration` | **Pre-`0910a6e` test-contract skew** after `RETIRED_CONFIG_SECRETS` rejection landed in `config.py`. | **Already fixed in `0910a6e`:** passes reliably (`runs[28..34]`). |
| 6 | `tests.test_security.SecretStorageTests.test_telegram_chat_identity_is_written_to_the_local_file` | `run[27]` (`2026-12-17T13:19:58`): `config.py:733 ValueError: decommissioned integration` | Same pre-`0910a6e` test-contract skew. | **Already fixed in `0910a6e`:** passes reliably (`runs[28..34]`). |
| 7 | `tests.test_roadmap_features.BackupSideEffectTests.test_backup_does_not_create_a_database` | `run[29]` (`2026-12-18T19:32:21`): `secrets_backup.py:178 ValueError: not a valid Fernet key` | **Test-contract break introduced in `0910a6e`** (dummy `secret.key` rejected by new Fernet key check) and fixed in `1786055`. | **Already fixed in `1786055`:** passes reliably (`runs[30..34]`). |
| 8 | `tests.test_security.SecretStorageTests.test_a_repair_leaves_no_secret_key_in_the_shared_file` | `run[29]` (`2026-12-18T19:32:21`): `FileNotFoundError: config.local.json` | **Test-setup break in `0910a6e`**, fixed in `1786055`. | **Already fixed in `1786055`:** passes reliably (`runs[30..34]`). |

*(Note: `runs[30..32]` exited `1` with `failed=0` due to `ResourceWarning: unclosed` teardown noise from `test_mobile_pwa.py` before `5ecb5fe` and `21ab48a` landed.)*

### 3.2 The 3 Skipped Tests in the `3,223`-Test Gate

**Tooling defect identified:** `scripts/run_tests.py` invokes `unittest` without capturing `-v` skip lines and neither prints nor stores skipped test IDs or reasons in `test_history.json` (`2H-08`).

Verification on this machine (`yaml=openpyxl=playwright=pystray=tkinter=win32gui=True`, `symlink=ok`):
1. **Runtime-verified skip (1):** `tests.test_netflix_playback.NetflixPlaybackTests.test_real_model_chooses_between_eligible_titles_after_navigation` (`tests/test_netflix_playback.py:127`) — `@unittest.skipUnless(os.environ.get("VAVE_DESKTOP_LIVE_MODEL"), "run via the live desktop gate")`. Observed directly during our `289`-test isolated skip-candidate run (`OK (skipped=1)`). **Disposition:** Justified CI/offline skip; must be run in live `--model` desktop gate (`2H-13`).
2. **Statically deduced skips by exhaustive elimination (2):** Having executed all other `--fast` skip-containing modules (`386` tests across `task-6300` and `task-6323`, yielding only the `1` skip above) and noting baseline `--slow` has `0` skips (`stabilization-baseline-2026-12-15.md` §3), the remaining `2` skips match the two real-window tests in **`tests/test_notepad_workflow.py`** (`test_open_notepad_type_save_as_verifies_exact_contents` at `lines 252/264`, and `test_a_look_alike_dialog_from_another_app_is_rejected` at `lines 336/344`), which call `self.skipTest(...)` whenever another Notepad window is open or Windows 11 Notepad restores a previous tab (`[test harness]` terminating prior Notepad processes preserves restore state). *(These two tests were not executed directly during this read-only audit because they launch desktop GUI windows.)* **Disposition:** Do NOT keep silently skipping in offline gates; fix root cause in `2H-08` and make `run_tests.py` record skipped test IDs.

### 3.3 Independent Inspection of Mobile Fixture Cleanup (`5ecb5fe`, `21ab48a`, `tests/test_mobile_pwa.py`)

Running `unittest` on `tests.test_mobile_pwa` directly during this audit (`8 tests in 16.446s`, `OK`) empirically established that **`5ecb5fe` and `21ab48a` fix two genuine fixture issues while concealing two serious lifecycle bugs**:

1. **Genuine fixes in `21ab48a`:**
   - Calling `reset_shared_store()` in `tearDown()` genuinely drops the process-global SQLite singleton (`assistant/control/secrets.py:_shared_store`) opened during API calls. *(However, production `bootstrap.shutdown_runtime()` in `assistant/bootstrap.py:170-185` omits `secrets.reset_shared_store()`, leaving that SQLite handle open on shutdown — tracked in `2H-07`.)*
   - Closing the initial `self.client.close()` before replacing `self.client` at `test_mobile_pwa.py:146` fixes a real test-fixture overwrite leak.
2. **Concealed defect #1 — `11` leaked `vave-notifier` threads + uncaught `task-72a1d6cc` background crash:**
   - Live thread census immediately after `tests.test_mobile_pwa` finished showed:
     `ALIVE_AFTER_MOBILE_PWA: ['vave-health-sweep', 'vave-reliability-supervisor', 'vave-notifier' x11]`.
   - Why: `MobilePwaTests.setUp()` (`line 68`) and `line 147` instantiate `TestClient(create_app(...))` without entering `TestClient`'s context manager (`with TestClient(...)`), and the two Playwright tests pass `lifespan="off"` (`lines 208, 291`) without closing `app.state.notifier`. Thus FastAPI's `lifespan` `finally` (`assistant/api/app.py:183-187`: `app_watcher.stop_all()`, `alerts.close()`) **never runs** across all 8 tests (`9` `TestClient` + `2` Playwright apps = `11` live `vave-notifier` threads and `lifecycle` entries).
   - Simultaneously, `test_phone_preview_approval_and_verified_artifact` (`lines 179-187`) polls `/api/tasks/{id}` until `status == "completed"` and runs `tearDown()` -> `self.store.close()` (`_connection = None`) **before** `TaskExecutor` worker thread `task-72a1d6cc` exits `finally: self.plane.release_claim(...)` (`executor.py:379`), printing an uncaught `Exception in thread task-72a1d6cc: AttributeError: 'NoneType' object has no attribute 'execute'` (`store.py:182`)! Because `scripts/run_tests.py:157-161` (`TEARDOWN_MARKERS`) only checks `"Exception ignored in"`, `"Tcl_AsyncDelete"`, and `"ResourceWarning: unclosed"` — **missing `"Exception in thread"`** and live daemon thread checks — the gate stayed exit `0`! (`2H-01`, `2H-02`).
3. **Concealed defect #2 — `5ecb5fe` test-only `SelectorEventLoop` + `gc.get_objects()` workaround masks `ProactorEventLoop` + SSE shutdown behavior:**
   - `tests/test_mobile_pwa.py:21-59` runs uvicorn on `SelectorEventLoop` + `http="h11"` + blind `time.sleep(0.5)` + scanning `gc.get_objects()` to force-close open `asyncio.BaseTransport` instances on test teardown while passing `lifespan="off"`.
   - Meanwhile production `LocalServer.start()` (`assistant/api/server.py:123-135`) runs uvicorn's default Windows `ProactorEventLoop` with `timeout_graceful_shutdown=3`, while `sse_activity_stream` (`assistant/api/routes_events.py:172`) waits up to `15.0s` inside `asyncio.wait_for(queue.get(), timeout=15.0)` with no shutdown-signal awareness. Test-only socket sweeping hid SSE stream cancellation/teardown latency rather than giving SSE generators an explicit app shutdown wakeup (`2H-01`).

---

## 4. Lost Pre-Update Edits & Cross-Phase Compatibility Review

### 4.1 Unrecoverable Pre-Update Edits (`FOUNDATION_ACCEPTANCE_REPORT.md` §1)

Comparing `git diff be8d908..5619530` against the lost pre-update local counts:
1. **`assistant/channels/sms_twilio.py` (lost `+2/-2` vs applied `0910a6e` `+2/-2`):**
   - `0910a6e` restored `capability="channels.sms.send"` on both `resolve_setting` calls (`lines 25-26`). `test_channels.py` + `test_phase2g_credentials.py:217-218` cover `_config()` and `/api/webhooks/sms`, **except** `test_channels.py:278,300` mocks `validate_signature` during endpoint tests, leaving real Twilio HMAC-over-URL end-to-end verification and `sms_twilio.send()` unresolved-`secret://` guard (`line 36`) unpinned (`2H-07`). No SMS webhook replay window / `MessageSid` idempotency exists (live limitation, `2H-12`).
2. **`assistant/channels/whatsapp.py` (lost `+2/-2` vs applied `0910a6e` `+9/-5`):**
   - `0910a6e` restored `capability="channels.whatsapp.send"` & `"channels.whatsapp.verify"` (`lines 23, 25`) AND hardened `check_verify_token` (`lines 77-80`: `hmac.compare_digest` + rejecting unresolved `secret://`). **Gaps:** `check_verify_token` rejection when `expected` starts with `secret://`, `whatsapp.send()` unresolved-`secret://` refusal (`line 35`), and disabled `whatsapp_app_secret` vs empty `phone_number_id` edge cases need direct tests; `whatsapp_inbound` lacks message-ID idempotency and runs `route_text` synchronously on the ASGI event loop (`2H-07`, `2H-14`).
3. **`assistant/cloud_brain.py` (lost `+28/-6` vs applied `0910a6e` `+11/-3` — ~17–22 net lost lines unrecovered):**
   - `0910a6e` recovered only `resolve_setting(..., capability="model.cloud.chat")` in `keys()` (`lines 219-236`) and reordered `update_setting("cloud_api_key", "")` after `update_setting("cloud_api_keys", mapping)` (`lines 260-262`).
   - Direct inspection of `assistant/cloud_brain.py` shows concrete behavioral risks matching the missing hardening (`2H-05`):
     - `legacy_active()` (`line 179`) tests truthiness of raw `_setting("featherless_api_key", "")` (`"secret://..."` is always truthy even when missing/corrupt in vault!), misleading `enabled()`, `_primary_name()`, and `status()`.
     - `_post()` (`lines 572-608`) checks only URL scheme (`http`/`https`) then calls bare `urllib.request.urlopen` — following 301/302/307/308 redirects on custom/untrusted `cloud_base_url` while forwarding `Authorization: Bearer <key>`, unlike `web_api.py`'s `_CheckedRedirectHandler`.
     - `set_key(provider, "")` / key rotation (`lines 255-262`, `credential_migration.py:203`) drops the reference from `config.local.json` while leaving stale/orphaned encrypted rows in `control.db`.
     - `_number()` (`line 162`) uses `or default` instead of rejecting booleans/malformed config values consistently with `config.get_float_setting`.

### 4.2 Cross-Phase Compatibility Audit (`2C` Contracts ↔ `2D` Origins ↔ `2E` Budgets ↔ `2F` Lifecycle ↔ `2G` Credentials & State)

- **Contracts (`2C`) × Executor (`2E`/`2F`) × Guard (`2D`):** `guard.call` mirrors `ActionResult` into `call_context`, and `agent_loop` resolves secrets scoped per `capability_for_tool(func_name)` via `_resolve_scoped`. **Gap (`2H-07`):** `guard._plane_grant_allows()` (`guard.py:366-369`) checks `scoped(capability)` when inside `executor._call_runner`, **but falls back globally to `plane.has_capability(capability)` outside executor steps** — any unscoped `grant` silently bypasses origin tier restrictions for `voice`, `mobile`, `mcp`, `routine`, and channels. Also, deterministic handlers in `commands.py` bypass `guard.call` and report unverified `CommandOutcome`.
- **Budgets (`2E`) × Credentials (`2G`):** `OrchestrationBudget` propagates cleanly through `spawn_thread` and `Executor` pool `base_ctx.copy()`; `cloud_brain._post` honors `call_context.bounded_timeout`. **Gap (`2H-07`):** No combined test asserts `BudgetExceeded` / `ToolDenied("budget")` interaction with `secret://` resolution, `desktop` taint cleanup (`clear_taint()`), and `TaskExecutor` ambiguous-failure `effects` tracking.
- **Lifecycle (`2F`) × Vault & API (`2G`):** **Critical mismatch (`2H-01`, `2H-07`):** `bootstrap.shutdown_runtime()` calls `lifecycle.shutdown_all()` -> `reset_executor()` -> `reset_control_plane()`, **omitting `secrets.reset_shared_store()`**, and `TaskExecutor` has no `.shutdown()` waiting for active step threads before `ControlStore.close()`. Meanwhile `EventBus.emit()` (`events.py:39-57`) omits `audit.redact` on payload dictionaries, and `ConfirmationBroker.resolve()` + `gui/app.py` lack race-safe completion and overflow resync (`2H-06`).
- **State / Hard-Deny (`2F`/`2G`):** `data_backup._SKIP_NAMES` omits `push_subscriptions.json`; `guard._PROTECTED_READ_NAMES` / `_is_hard_denied` omits `config.local.json`, `credentials.json`, `token*.json`, `push_subscriptions.json`, `*.vault`, and `config.pre-import.*.bak` (`2H-04`).

---

## 5. Dependency-Ordered Phase 2H Implementation Checklist

### Track A — Local Stabilization Blockers (Must Close Before Phase 3 Begins)

- [x] **2H-01: Fix API/Notifier Lifecycle Shutdown, Executor Thread Teardown, and Windows SSE Drain (`L11` + Mobile Fixture Audit)**
  - **Status:** Completed (`1b30325`)
  - **Problem and evidence:** Running `tests.test_mobile_pwa` leaked `11` live `vave-notifier` threads (`ALIVE_AFTER_MOBILE_PWA`) and triggered an uncaught background thread traceback `Exception in thread task-72a1d6cc: AttributeError: 'NoneType' object has no attribute 'execute'` (`executor.py:379` -> `store.py:182`) because `TestClient` did not run lifespan, Playwright tests used `lifespan="off"`, and `self.store.close()` ran before `TaskExecutor` exited `release_claim()`. Meanwhile `5ecb5fe` masked Windows `ProactorEventLoop` + `15s` SSE shutdown hangs via test-only `SelectorEventLoop`, `time.sleep(0.5)`, and `gc.get_objects()` socket closing.
  - **Changed files:**
    - `assistant/control/store.py` (`on_close`, re-entrancy-safe hook draining in `close` before clearing `_connection`)
    - `assistant/control/service.py` (`register_cleanup`, pre-close cleanup drain in `ControlPlane.close`)
    - `assistant/control/executor.py` (`TaskExecutor.shutdown`, `reset_executor` calling `shutdown`)
    - `assistant/control/notifier.py` (cleanup registration on `ControlPlane`)
    - `assistant/api/routes_events.py` (`ShutdownSignal`, immediate SSE/WS wake-up on shutdown)
    - `assistant/api/app.py` (`app.state.shutdown_signal` / `signal_shutdown`, joining `api-task-auto-resume` and owned runner/notifier in `lifespan`)
    - `assistant/api/server.py` (`LocalServer._signal_stop` / `stop` signalling app shutdown and closing notifier)
    - `tests/test_mobile_pwa.py` (context-managed `TestClient`, `lifespan="on"`, platform default event loop without `gc.get_objects()` sweep or `time.sleep(0.5)`, `tearDownClass` leaked-thread assertion)
    - `tests/test_phase2f_runtime.py` (`test_local_server_with_open_sse_stream_drains_promptly_on_stop`, `test_executor_shutdown_prevents_release_claim_after_store_close`)
  - **Implementation summary:** Added `TaskExecutor.shutdown(timeout=5.0)` and pre-close cleanup hooks on `ControlPlane` and `ControlStore` so active task and notifier worker threads stop and drain cleanly before SQLite `_connection` closes; wired `ShutdownSignal` into `create_app`, `LocalServer`, `sse_activity_stream`, and `_receive_or_disconnect` so open SSE/WS streams exit promptly on Windows `ProactorEventLoop` without hitting `timeout_graceful_shutdown`; removed `SelectorEventLoop`/`gc.get_objects()` workarounds from `MobilePwaTests`.
  - **Test evidence:** `compileall -q assistant tests` passed (`exit 0`); `121` focused tests across `tests.test_mobile_pwa`, `tests.test_phase2f_runtime`, `tests.test_executor`, `tests.test_events`, `tests.test_notifier`, `tests.test_control_plane`, and `tests.test_sse_ticket` passed under `-W error::ResourceWarning` (`NO_PROXY=127.0.0.1,localhost`) with zero leaked `vave-notifier`/`task-*`/`lease-*`/`mobile-pwa-uvicorn` threads (`ALIVE_NON_MAIN: ['vave-health-sweep', 'vave-reliability-supervisor']`).
  - **Commit hash:** `1b30325`
  - **Remaining limitations:** In sandboxed environments injecting `HTTP_PROXY` without `NO_PROXY`, pre-existing `test_live_loopback_disconnect_and_shutdown` hits the proxy unless `NO_PROXY=127.0.0.1,localhost` is set; legacy `TestClient` suites outside `test_mobile_pwa` rely on `store.close()`/`plane.close()` cleanup hooks rather than context-managed `with TestClient(...)`.
  - **Dependencies:** None (root prerequisite for reliable teardown across Phase 2H).
  - **Rollback procedure:** Revert commit `1b30325` (`git revert 1b30325`); `5ecb5fe`/`21ab48a` baseline remains at `5619530`.

- [x] **2H-02: Teach `scripts/run_tests.py` to Catch `"Exception in thread"` & Enforce Teardown Thread Cleanliness**
  - **Status:** Completed (`75b38bc`)
  - **Problem and evidence:** `scripts/run_tests.py:157-161` (`TEARDOWN_MARKERS`) checked only `"Exception ignored in"`, `"Tcl_AsyncDelete"`, and `"ResourceWarning: unclosed"`. Background thread tracebacks (`Exception in thread task-72a1d6cc: ...` observed in `tests.test_mobile_pwa`) bypassed `teardown_noise()` and allowed a corrupted teardown run to exit `0`.
  - **Changed files:**
    - `scripts/run_tests.py` (`TEARDOWN_MARKERS` adding `"Exception in thread "` and `"Leftover managed threads:"`)
    - `assistant/reliability/lifecycle.py` (`active_names()`)
    - `tests/__init__.py` (`_report_and_stop_managed_threads()` registered first in `atexit` so LIFO checks run after `bootstrap.shutdown_runtime`)
    - `tests/test_test_runner.py` (`test_thread_exception_and_leftover_managed_threads_are_detected`, `test_thread_exception_flips_green_suite_to_failure_unless_allowed`, `test_lifecycle_active_names_reports_live_managed_threads`)
  - **Implementation summary:** Added `"Exception in thread "` and `"Leftover managed threads:"` to `TEARDOWN_MARKERS` so background thread crashes and unclosed managed threads fail the gate (unless `--allow-teardown-noise` is explicitly passed); added `lifecycle.active_names()` and an `atexit` check in `tests/__init__.py` under `VAVE_TEST_UNDER_RUNNER`.
  - **Test evidence:** `compileall -q scripts assistant tests` passed (`exit 0`); `52` focused tests across `tests.test_test_runner` and `tests.test_crash_report` passed (`OK` in `5.766s`) with targeted tests proving `"Exception in thread worker-1:"` flips exit status to `1` unless `--allow-teardown-noise` is passed.
  - **Commit hash:** `75b38bc`
  - **Remaining limitations:** Non-lifecycle plain daemon threads without `lifecycle` registration must be caught via thread-exception output or per-suite assertions (such as `MobilePwaTests.tearDownClass`). Full-gate compatibility against every existing test module will be verified in the final acceptance gate (`2H-11`).
  - **Dependencies:** Completed immediately after `2H-01`.
  - **Rollback procedure:** Revert commit `75b38bc` (`git revert 75b38bc`).

- [x] **2H-03: Reconcile Secret/Config Census Drift (`L1` Code Alignment)**
  - **Status:** Completed (`3e31741`)
  - **Problem and evidence:** (1) `home.py:4,54,71` and `config_defaults.py:379` named the vault secret `"homeassistant"`, whereas `secrets.py:51` (`CONFIG_SECRETS`) and `home.py:45` used `"homeassistant_token"`; (2) `openai_api_key`, `anthropic_api_key`, `gitlab_token`, `github_token`, `homeassistant_token` existed in `config.SECRET_KEYS` & `secrets.CONFIG_SECRETS` while missing from `DEFAULT_CONFIG`, and `openai_api_key`/`anthropic_api_key` had `0` runtime consumers anywhere in `assistant/`; (3) `github_url`/`gitlab_url` were read without `DEFAULT_CONFIG` entries; (4) `doctor_selftest.check_config_drift()` (`line 86`) flagged keys in `SECRET_KEYS` absent from `DEFAULT_CONFIG` while `doctor.repair()` (`doctor.py:235`) kept them.
  - **Changed files:**
    - `assistant/control/secrets.py` (moved zero-consumer `openai_api_key` and `anthropic_api_key` from `CONFIG_SECRETS` into `RETIRED_CONFIG_SECRETS`)
    - `assistant/config_defaults.py` (added `homeassistant_token`, `github_url`, `github_token`, `gitlab_url`, `gitlab_token`; updated `home_assistant_url` comment)
    - `assistant/config.py` (added `github_url` and `gitlab_url` to `_STRING_LIMITS` and `_URL_KEYS`)
    - `assistant/home.py` (`_token()` now checks canonical `"homeassistant_token"` then legacy `"homeassistant"` alias under capability `capability`, updated docstring)
    - `assistant/github_agent.py` & `assistant/gitlab_agent.py` (`_host()` falls back cleanly on empty string values)
    - `assistant/doctor_selftest.py` (`check_config_drift()` subtracts `SECRET_KEYS` from unknown and `LOCAL_SETTING_KEYS` from missing, agreeing with `doctor.repair()`)
    - `tests/test_config_contract.py` (`test_every_active_secret_and_url_reconciles_with_defaults`)
    - `tests/test_home_assistant.py` (`test_migrated_homeassistant_token_and_vault_key_resolve_scoped`)
    - `tests/test_doctor.py` (`ConfigDriftSecretAgreementTests`)
  - **Implementation summary:** Reconciled active integration settings (`homeassistant_token`, `github_url`, `github_token`, `gitlab_url`, `gitlab_token`) into `DEFAULT_CONFIG`, retired dead `openai_api_key`/`anthropic_api_key` keys into `RETIRED_CONFIG_SECRETS`, aligned `home.py:_token()` with both canonical `"homeassistant_token"` and legacy `"homeassistant"` vault entries, and aligned `check_config_drift()` with `doctor.repair()`.
  - **Test evidence:** `compileall -q assistant tests` passed (`exit 0`); `310` focused tests across `15` modules (`test_config_contract`, `test_home_assistant`, `test_doctor`, `test_doctor_cli`, `test_doctor_unified`, `test_followups`, `test_security`, `test_secrets`, `test_phase2g_credentials`, `test_gitlab_agent`, `test_config`, `test_config_reliability`, `test_stability_guards`, `test_origin_isolation`, `test_report_architecture`) passed (`OK` in `33.116s`) from worktree CWD with proxy vars cleared.
  - **Commit hash:** `3e31741`
  - **Remaining limitations:** Full exhaustive census/migration of non-config credential files (`push_subscriptions.json`, `credentials.json`) remains deferred to `2H-14` per `2H-03`/`L1`. Live Home Assistant / GitHub / GitLab account calls stay in Track C (`2H-12`).
  - **Dependencies:** None.
  - **Rollback procedure:** Revert commit `3e31741` (`git revert 3e31741`).

- [x] **2H-04: Close Storage & Hard-Deny Security Gaps (`L8` + Cross-Phase Boundary)**
  - **Status:** Completed (`936163e`)
  - **Problem and evidence:** (1) `assistant/data_backup.py:43-45` (`_SKIP_NAMES`) omitted `push_subscriptions.json` (so Web Push `endpoint`, `p256dh`, and `auth` keys were exported plaintext into ordinary backups); (2) `assistant/guard.py:160-173,216-225` (`_PROTECTED_READ_NAMES`, `_is_hard_denied`) did not block reading/mutating/archiving `config.local.json`, `credentials.json`, `token.json`, `token_workspace.json`, `push_subscriptions.json`, `*.vault`, or `config.pre-import.*.bak`; (3) `assistant/events.py:39-44` (`EventBus.emit`) stored unredacted payload dicts directly, relying on callers instead of enforcing `audit` / vault redaction at the bus boundary per `FOUNDATION_CONTRACTS.md` §7.
  - **Changed files:**
    - `assistant/data_backup.py` (`_SKIP_SUFFIXES`, `_SKIP_NAMES`, `_is_skippable`, warning note in `main`)
    - `assistant/guard.py` (`_READ_EXFIL_REGEX`, `_PROTECTED_READ_NAMES`, `_protected_basename`)
    - `assistant/control/secrets.py` (`redact_if_initialized`)
    - `assistant/events.py` (`_scrub_text`, `_scrub_payload`, `EventBus.emit` redaction excluding high-frequency `EVENT_AUDIO_LEVEL`)
    - `tests/test_phase2g_credentials.py` (`BackupBoundaryTests` extended for `push_subscriptions.json`, `.vault`, `.pre-import.*.bak`, `.bad-1`, `.corrupt`)
    - `tests/test_safety_hardening.py` (`test_hard_deny_blocks_reading_writing_zipping_or_shell_exfil_of_credential_artifacts`)
    - `tests/test_events.py` (`test_event_bus_redacts_canary_secrets_in_message_and_payload`)
  - **Implementation summary:** Excluded `push_subscriptions.json`, `*.vault`, `config.pre-import.*.bak`, `*.corrupt`, and `*.bad*` residue from ordinary `data_backup` archives; expanded `guard` read/mutation/zip/shell-exfil hard-denies across `config.local.json`, `credentials.json`, `token*.json`, `push_subscriptions.json`, `*.vault`, and `config.pre-import.*.bak`; enforced `EventBus.emit` message and recursive payload scrubbing via `audit._redact_value` plus zero-side-effect `secrets.redact_if_initialized`.
  - **Test evidence:** `compileall -q assistant tests` passed (`exit 0`); `197` focused tests across `10` modules (`test_phase2g_credentials`, `test_backup_publish`, `test_backup_restore_drill`, `test_safety_hardening`, `test_events`, `test_report_security`, `test_workflow_execution_fixes`, `test_files`, `test_build_release`, `test_gui`) passed (`OK` in `33.753s`).
  - **Commit hash:** `936163e`
  - **Remaining limitations:** Non-config plaintext files (`credentials.json`, `push_subscriptions.json` field encryption) remain in Track D (`2H-14`); canary end-to-end sweep across `audit.jsonl`, journal, SQLite tables, and `doctor` follows in `2H-07`.
  - **Dependencies:** `2H-03` completed cleanly.
  - **Rollback procedure:** Revert commit `936163e` (`git revert 936163e`).

- [x] **2H-05: Remediate Unrecovered `cloud_brain.py` Hardening & Orphaned Secret Cleanup (`L4`/`L5`/Lost Edit)** — **Completed (`55f9e9d`)**
  - **Problem and evidence:** Only `+11/-3` of the lost `+28/-6` edit to `assistant/cloud_brain.py` was recovered in `0910a6e`. Direct inspection found: (1) `legacy_active()` (`cloud_brain.py:179`) tests truthiness of raw `_setting("featherless_api_key")` rather than resolved validity, reporting Featherless active when the vault entry is missing/corrupt; (2) `_post()` (`cloud_brain.py:572-608`, noted in `PHASE_2G_TODO.md` L4) uses bare `urllib.request.urlopen`, following HTTP redirects on custom `cloud_base_url` while forwarding `Authorization: Bearer <key>`; (3) `set_key(provider, "")` and rotated staged secrets (`credential_migration.py:203`) leave orphaned ciphertext rows in `control.db`; (4) `cloud_brain._number()` (`line 162`) lacks bool rejection (`True` becomes `1.0`).
  - **Relevant files and code locations:**
    - `assistant/cloud_brain.py` (`_number`, `legacy_active`, `keys`, `set_key`, `_CloudRedirectHandler`, `_post`)
    - `assistant/web_api.py` (`_CheckedRedirectHandler` pattern lines `68-105`)
    - `tests/test_cloud_brain.py`, `tests/test_phase2g_credentials.py`
  - **Implementation summary (`55f9e9d`):**
    1. Updated `cloud_brain._number()` to reject `bool`, `None`, and whitespace-only strings cleanly while preserving `0.0`.
    2. Updated `legacy_active()` to resolve `featherless_api_key` via `secrets.resolve_setting(..., capability="model.cloud.chat")` so missing or unpermitted vault references evaluate `False`.
    3. Updated `set_key()` to prune orphaned `cloud_api_key` / `cloud_api_keys/*` ciphertext rows in `control.db` after publishing updated config references when no active map entry still references that secret name.
    4. Added `_CloudRedirectHandler` in `_post()` blocking HTTPS->HTTP downgrades, non-HTTP(S) schemes, and metadata/private redirects (while honoring `allow_private` only for `provider == "custom"`), and stripping `Authorization` on cross-origin redirects, while preserving the `urllib.request.urlopen` mock test seam.
    5. Added `CloudHardeningPhase2HTests` (4 regression tests) in `tests/test_cloud_brain.py` including a live loopback HTTP 302 -> `169.254.169.254` redirect test and cross-origin `Authorization` stripping verification.
  - **Changed files:** `assistant/cloud_brain.py`, `tests/test_cloud_brain.py`.
  - **Test evidence:** `compileall -q assistant tests` exit `0`; `python -W error::ResourceWarning -m unittest tests.test_cloud_brain tests.test_phase2g_credentials tests.test_web_api -v` ran `98` tests in `3.662s`, `OK` (exit `0`).
  - **Remaining limitations:** Historical orphaned staging rows created before `55f9e9d` on live owner profiles are deferred to owner migration (`2H-10`).

- [x] **2H-06: Fix Confirmation Broker Timeout-vs-Resolve Race & GUI Concurrent/Overflow Resync (`L10`)** — **Completed (`b11a2eb`)**
  - **Problem and evidence:** (1) `ConfirmationBroker.resolve()` (`assistant/confirm.py:214-237`) read `q = self._pending.get(req_id)` under `_lock`, released `_lock`, and then called `q.put_nowait(approved)`. If `_ask_async_channel()` (`line 196`) timed out (`queue.Empty`) and wrote to `pending_approvals.json` in the gap, `resolve()` still returned `True` and emitted `EVENT_CONFIRM_RESOLVED` while no caller received the decision; (2) `gui/app.py:1089-1095` (`_show_approval_modal`) silently ignored a second `EVENT_CONFIRM_REQUEST` while an approval modal was open; (3) `gui/app.py:1046-1064` tracked `self._pending_confirms` strictly from bus events with no reconciliation against `confirm.list_pending()`, leaving orphaned modals or stale attention state when resolved remotely or dropped.
  - **Relevant files and code locations:**
    - `assistant/confirm.py` (`ConfirmationBroker._ask_async_channel`, `resolve`, `list_pending`)
    - `gui/widgets/approval_modal.py` (`ApprovalModal.dismiss_remote`, `_handled` guard)
    - `gui/app.py` (`_clear_confirm_attention`, `_dismiss_pending_confirm`, `_reconcile_pending_confirms`, `_poll_events`, `_show_approval_modal`, `_show_next_approval_modal`)
    - `tests/test_approvals.py`, `tests/test_gui_headless_approvals.py`, `tests/test_events.py`, `tests/test_gui.py`
  - **Implementation summary (`b11a2eb`):**
    1. Serialized `ConfirmationBroker.resolve()` and `_ask_async_channel()` timeout claiming atomically under `self._lock` with a per-request `{queue, state, approved}` entry so timeout closure and late resolution are strictly mutually exclusive (`resolve()` returns `False` once timeout claims it, and late `resolve()` winning `_lock` right at `queue.Empty` delivers the answer without writing `pending_approvals.json`).
    2. Added FIFO queueing (`_approval_queue`) and same-`req_id` deduplication in `gui/app.py:_show_approval_modal()`, advancing via `_show_next_approval_modal()` on local click or remote resolution.
    3. Added `ApprovalModal.dismiss_remote()` (and double-click/double-close `_handled` guard) so `EVENT_CONFIRM_RESOLVED` or broker reconciliation closes open modals cleanly without triggering a spurious denial via `confirm.resolve(..., False)`.
    4. Added `_reconcile_pending_confirms()` triggered whenever `EventBus.dropped_events` increases or every periodic badge tick in `_poll_events()`.
    5. Added 3 deterministic threading barrier/race tests (`ConfirmationRacePhase2HTests` in `tests/test_approvals.py`) and 3 headless GUI queueing/remote-dismiss/drop-resync tests (`GuiConfirmQueueAndResyncTests` in `tests/test_gui_headless_approvals.py`).
  - **Changed files:** `assistant/confirm.py`, `gui/widgets/approval_modal.py`, `gui/app.py`, `tests/test_approvals.py`, `tests/test_gui_headless_approvals.py`.
  - **Test evidence:** `compileall -q assistant gui tests` exit `0`; `68` tests across `tests.test_approvals`, `tests.test_gui_headless_approvals`, `tests.test_events`, `tests.test_control_hardening` passed in `18.308s` (`OK`); `9` tests in `tests.test_gui` passed in `12.715s` (`OK`, exit `0`).
  - **Remaining limitations:** None for Track A; multi-process desktop approval toast delivery stays under manual desktop notification coverage.

- [x] **2H-07: Cross-Phase Verification & Hardening Closure (`L5`, `L6`, `L8`, `L9`, `L11`, Lost Channel Test Gaps)** — **Completed (`29293d8`)**
  - **Problem and evidence:** Independent review of 2C–2G interfaces identified remaining cross-phase seams lacking enforcement or verification:
    - `guard._plane_grant_allows()` (`guard.py:366-369`) used global `plane.has_capability(capability)` outside an executor `task_grant_scope`, and `plane_access.check()` allowed task-bound permissions (`permission.task_id != ""`) to match `task_id=""`, permitting global/task grants to bypass origin tiers for unknown, legacy, or unattended origins and explicit tier denies.
    - `workspace/auth.py:_try_refresh()` (`lines 215-247`) could overwrite a concurrent `disconnect()` (`lines 393-417`) because refresh did not synchronize deletion/generation under `_lock`.
    - `bootstrap.shutdown_runtime()` (`bootstrap.py:170-185`) did not call `secrets.reset_shared_store()`, leaving the shared vault SQLite handle open.
    - `audit.py` did not scrub live vaulted secrets in `redact()` / `append()`, `ControlPlane.record()` did not redact `metadata`, and no automated canary scan or concurrent redeem/unmocked-channel/L9/L11 tests covered those seams.
  - **Relevant files and code locations:**
    - `assistant/guard.py`, `assistant/control/plane_access.py`
    - `assistant/workspace/auth.py`
    - `assistant/bootstrap.py`, `assistant/audit.py`, `assistant/control/service.py`
    - `tests/test_report_architecture.py`, `tests/test_origin_isolation.py`, `tests/test_workspace_auth.py`, `tests/test_phase2f_runtime.py`, `tests/test_channels.py`, `tests/test_phase2g_credentials.py`, `tests/test_chaos_recovery.py`
  - **Implementation summary (`29293d8`):**
    1. Fixed `plane_access.ControlPlane.check()` so task-bound permissions (`permission.task_id != ""`) only satisfy checks for that `task_id` and never leak into non-task `task_id=""` checks.
    2. Scoped `guard._plane_grant_allows()` so outside `task_grant_scope`, only interactive/client origins (`voice`, `desktop`, `mobile`, `mcp`) may consult non-task global grants, and enforced explicit operator tier denies (`not allow_{tier} and not confirm_{tier}`) against all grants. Updated legacy `"telegram"` -> `"mobile"` in `Arch01GrantAwareGuardTests` (`test_report_architecture.py`) to align with `2C.1`/`UnknownOriginTests`.
    3. Added `_auth_generation` serialization under `_lock` in `assistant/workspace/auth.py` (`load_saved_credentials`, `_try_refresh`, `authorize`, `disconnect`) so `disconnect()` invalidates any in-flight refresh before `_save_token_secret()` can re-persist the revoked token.
    4. Wired `secrets.reset_shared_store()` into `bootstrap.shutdown_runtime()`.
    5. Wired live vaulted-secret redaction into `audit._redact_value()`, `audit.append()`, and `ControlPlane.record(..., metadata=...)`.
    6. Added regression suites: `PlaneGrantIsolationAndL9MatrixTests` (`test_origin_isolation.py`), `WorkspaceAuthConcurrencyPhase2HTests` (`test_workspace_auth.py`), `test_shutdown_runtime_closes_and_resets_shared_secret_store` (`test_phase2f_runtime.py`), `ChannelUnmockedSecurityPhase2HTests` (`test_channels.py`), `CanaryLeakageSweepTests` + `SecretGrantConcurrencyTests` (`test_phase2g_credentials.py`), and `UncertainStepAndVaultReloadTests` (`test_chaos_recovery.py`).
  - **Changed files:** `assistant/control/plane_access.py`, `assistant/guard.py`, `assistant/workspace/auth.py`, `assistant/bootstrap.py`, `assistant/audit.py`, `assistant/control/service.py`, `tests/test_report_architecture.py`, `tests/test_origin_isolation.py`, `tests/test_workspace_auth.py`, `tests/test_phase2f_runtime.py`, `tests/test_channels.py`, `tests/test_phase2g_credentials.py`, `tests/test_chaos_recovery.py`.
  - **Test evidence:** `compileall -q assistant tests` exit `0`; `204` tests across `test_origin_isolation`, `test_report_architecture`, `test_workspace_auth`, `test_phase2f_runtime`, `test_channels`, `test_phase2g_credentials`, `test_chaos_recovery`, `test_execution_result_guard`, `test_control_hardening`, `test_control_plane` passed in `25.878s` (`OK`, exit `0`).
  - **Remaining limitations:** Real Google Workspace OAuth consent and real Twilio/WhatsApp cloud endpoints require live owner credentials and external accounts (`Track C`).

- [x] **2H-08: Fix Flaky Notepad Window Binding (`2` Flaky Tests) and Record Skipped Test IDs in Runner** — **Completed (`2d61e83`)**
  - **Problem and evidence:** (1) `NotepadWorkflowTests.test_open_notepad_type_save_as_verifies_exact_contents` and `test_a_look_alike_dialog_from_another_app_is_rejected` (`tests/test_notepad_workflow.py`) previously flaked with `DesktopBlocked: I could not verify the target window` and skipped whenever Windows 11 Notepad restored prior tabs. Root-cause diagnosis found four compounding bugs: (a) `assistant/tasks_common.py:_ensure_com()` unconditionally called `SetThreadDesktop(OpenInputDesktop(...))` and leaked `hdesk`, tearing sandboxed/isolated threads (`exebox-*`) off the desktop where child windows launched; (b) `assistant/tasks_apps.py:open_app()` broke out of its polling loop without checking whether `activate_window()` actually returned `True` / bound `execution.window`; (c) `tests/test_notepad_workflow.py` rejected `"Untitled - Notepad"` because of a stale `"VAVE draft "` exclusive check (`ff2aef8b`) and used blind `time.sleep(2.0)` waits; (d) `tests/__init__.py:_close_apps_opened_by_the_run()` called `process.terminate()` immediately instead of graceful `WM_CLOSE`, accumulating crash-restored Windows 11 Notepad tabs (`*abt k - Notepad` + 5 `Untitled` tabs). (2) `scripts/run_tests.py` ran unittest without `-v`, hiding skipped test names and reasons and omitting `skipped` from `test_history.json`.
  - **Relevant files and code locations:**
    - `assistant/tasks_common.py` (`_ensure_com`)
    - `assistant/tasks_apps.py` (`open_app`)
    - `tests/__init__.py` (`_post_wm_close_for_pids`, `_close_apps_opened_by_the_run`)
    - `tests/test_notepad_workflow.py` (`_is_own_notepad_title`, `_wm_close_handle`, `_close_notepad_window`, `_poll_notepad_pinned`, `_poll_save_as_controls`, `_is_input_desktop`, `NotepadWorkflowTests`)
    - `scripts/run_tests.py` (`_TEST_HEADER_RE`, `_SKIP_TAIL_RE`, `skipped_tests`, `record_run`, `main`)
    - `tests/test_test_runner.py` (`SkipTelemetryTests`)
  - **Implementation summary (`2d61e83`):**
    1. Updated `_ensure_com()` to preserve any already-attached interactive/sandbox desktop (only switching when `cur_name` is empty, `"winlogon"`, or `"disconnect"`) and close opened `hdesk` handles with `CloseDesktop`.
    2. Updated `tasks_apps.open_app()` to only break out of its activation polling loop once `activate_window()` returns `True` (preventing premature unbound return).
    3. Switched `_close_apps_opened_by_the_run()` and `_close_notepad_window()` to send `WM_CLOSE` first and wait up to `2.0s` before falling back to `terminate()` / `close_window()`.
    4. Replaced blind `time.sleep(2.0)` waits in `test_notepad_workflow.py` with bounded HWND/dialog polling, accepted `"Untitled"` / `"*Untitled"` / `"VAVE draft "` prefixes (keeping `DesktopBlocked` / look-alike / `AmbiguousWindow` checks intact), and added `_is_input_desktop()` so non-input isolated sandbox desktops skip the 2 real-window tests cleanly rather than failing with `GetForegroundWindow() == 0`.
    5. Added verbose `-v` default invocation, `skipped_tests()` parsing (single-line and multi-line interleaved stdout), `[tests] skipped:` summary output, and `skipped: [...]` persistence in `record_run()` / `test_history.json` in `scripts/run_tests.py`, plus `SkipTelemetryTests` in `tests/test_test_runner.py`.
  - **Changed files:** `assistant/tasks_common.py`, `assistant/tasks_apps.py`, `tests/__init__.py`, `tests/test_notepad_workflow.py`, `scripts/run_tests.py`, `tests/test_test_runner.py`.
  - **Test evidence:** `compileall -q assistant scripts tests` exit `0`; `124` tests across `test_test_runner`, `test_window_lookup`, `test_desktop_native`, `test_command_routing` passed in `46.743s` (`OK`, exit `0`); `5` consecutive runs of `tests.test_notepad_workflow` all exited `0` (`Ran 8 tests`, `OK (skipped=2)` — 6 ownership tests passed, 2 real-window tests honestly skipped on isolated `exebox-*` desktop).
  - **Remaining limitations:** Executing the 2 real-window `NotepadWorkflowTests` end-to-end (without skipping) requires an idle interactive `Default` Windows desktop with no pre-existing/restored Notepad tabs (`*abt k - Notepad` is present in the owner's Windows 11 Notepad session cache and was never modified). Ten consecutive clean full runs to clear historical `test_history.flaky_tests()` accumulate over subsequent CI/local runs.

---

### Track B — Owner-Blocked Tasks (Decoupled from Local Phase 3 Stabilization)

- [ ] **2H-09: Rotate Historical Leaked Credentials (`F-07` — Release Blocker, Owner Only)**
  - **Problem and evidence:** `FOUNDATION_ACCEPTANCE_REPORT.md` §3, `ADR-0006` line `77`, `TECHNICAL_DEBT.md` `F-07`: commit `afdae0f2` (and pushed history) exposed a format-real Telegram bot token plus email/cloud keys. Decommissioning Telegram code (`2C.1`) removed code, not git-history exposure.
  - **Relevant files and code locations:** Git commit `afdae0f2`; owner credential stores (`config.json` / external providers: BotFather, Google/Gmail app passwords, cloud provider consoles).
  - **Required implementation:** **Owner-only action:** revoke/regenerate the Telegram bot token at `@BotFather` (or delete bot), rotate any email app password or cloud/channel API keys ever present in working-tree backups/history, and record revocation date (without secrets) in `FOUNDATION_ACCEPTANCE_MATRIX.md`.
  - **Regression tests:** Verify local `vave` health/doctor after updating local vault entries.
  - **Acceptance criteria:** Written owner confirmation that all exposed keys from `afdae0f2` and pre-vault backups have been revoked/rotated. **Mandatory P0 production release gate.**
  - **Dependencies:** None (owner-executed asynchronously; must NOT block local automated Phase 3 stabilization).
  - **Rollback procedure:** Issue fresh provider keys in owner vault if a rotation disrupts a desired channel.

- [ ] **2H-10: Execute Owner Live Profile Credential Migration & Strict `FAIL` Doctor Gate (`L3`/`L6` Completion — Release Blocker)**
  - **Problem and evidence:** Owner `config.json` (`b0bc0f15...`), local backups, and any live `token_workspace.json`/`token.json` remain unmigrated (`PHASE_2G_TODO.md` L3/L6/L13). Moreover, `doctor_selftest.check_shared_config_secrets()` (`lines 102-136`) returns `WARN` instead of `FAIL` while plaintext secrets/legacy tokens remain (`ADR-0005` requires a failing doctor check once profile migration completes).
  - **Relevant files and code locations:**
    - `assistant/credential_migration.py` (`migrate_profile_config`)
    - `assistant/workspace/auth.py` (`migrate_legacy_token`, `disconnect`)
    - `assistant/doctor_selftest.py` (`check_shared_config_secrets` lines `102-136`)
    - `assistant/secrets_backup.py`
  - **Required implementation:**
    1. With owner present: run pre-migration offline backup (`secrets_backup.export_bundle` after dry preview), run explicit migration (`migrate_profile_config`, `workspace.auth.migrate_legacy_token`), verify/scrub retired Telegram residue (`config.repair_config()`), delete legacy `token*.json` after verifying Workspace calls, export verified encrypted vault backup (`secrets_backup`), and prove survival across two cold process restarts.
    2. Upgrade `check_shared_config_secrets()` (or add `--release` / post-migration enforcement flag aligned with ADR-0005) from `WARN` to `FAIL` when plaintext secret keys or legacy OAuth token files remain in the active profile.
  - **Regression tests:** Update `tests/test_doctor.py` / `tests/test_phase2g_credentials.py` to assert `FAIL` on plaintext `SECRET_KEYS` or legacy `token.json` once switched on.
  - **Acceptance criteria:** Owner `vave --doctor` reports `OK` on `Shared config secrets`; zero plaintext credentials in `config.json`/`config.json.bak` or legacy root token files; two cold restarts succeed cleanly.
  - **Dependencies:** `2H-03`, `2H-04`, `2H-05`, `2H-09`.
  - **Rollback procedure:** Per `FOUNDATION_ACCEPTANCE_REPORT.md` D1–D3: retain pre-migration encrypted backup/recovery pair, forward-repair `config.local.json` references from `secret_recovery`, or restore verified bundle into a clean `VAVE_DATA_DIR`; never downgrade secrets back to plaintext `config.json`.

---

### Track C — Live Integration & Release Gate Verification

- [ ] **2H-11: Dual-Run Final Stabilization Gate & Clean-VM / Installer Cold Restore Drill (`L8`/`L13` Release Gate)**
  - **Problem and evidence:** `FOUNDATION_ACCEPTANCE_REPORT.md` §6–§7 shows only **1** full gate run (`3223` tests) executed directly on `21ab48a` (not 2 consecutive identical-revision runs per `PHASE_2G_TODO.md` §7 Gate `F`), weekly `--strict-warnings` has not passed across full suite, and packed Windows installer / fresh VM cold restore (`data_backup` + `secrets_backup`) remains unverified.
  - **Relevant files and code locations:** `scripts/run_tests.py`, `assistant/data_backup.py`, `assistant/secrets_backup.py`, `build/installer.iss`, `build.bat`, `docs/foundation/FOUNDATION_ACCEPTANCE_REPORT.md`
  - **Required implementation:**
    1. After `2H-01..2H-08` land, run `scripts/run_tests.py` twice consecutively on the **same final Phase 2H commit** (`compileall`, `check_version.py`, `lock_requirements.py --check`, full gate ×2, `--smoke-test` with `VAVE_DISABLE_SELF_MODIFICATION=1`, plus `--strict-warnings` run).
    2. For release readiness: run cold-profile restore (`data_backup.restore` + `secrets_backup.restore_bundle` into empty `VAVE_DATA_DIR`/`VAVE_STATE_ROOT`), boot `main --smoke-test` & `main --doctor` cleanly, and test `build.bat --installer` + Inno Setup clean install on non-dev Windows account.
  - **Regression tests:** Gate itself (`2×` exit `0`, zero teardown noise, zero new flaky IDs in `test_history.json`, owner `config.json` SHA-256 unchanged).
  - **Acceptance criteria:** `2/2` identical-revision full runs exit `0` with `0` teardown/thread warnings and `0` flaky tests in lookback; installer/clean-VM cold restore verified before v1.x release tag.
  - **Dependencies:** `2H-01..2H-08` (for Phase 2H local close); `2H-10` (before installer/release verdict).
  - **Rollback procedure:** Docs/verification only; rollback target stays last green commit.

- [ ] **2H-12: Live Integration Verification Pass — Cloud, Phone/Push, Channels, Google, HA/Git (`D-13` Release/Feature Verification)**
  - **Problem and evidence:** `docs/feature-registry-2026-12-15.md` §1/§3/§7 records 23+ integrations marked `Unstable` under `D-13` because mocked tests never prove live provider protocols: Google Workspace (`credentials.json` + OAuth + Drive/Gmail/Calendar/Docs/Slides), Cloud LLM/VLM failover chain (11 providers), Web Push (`pywebpush` + PWA `sw.js` push delivery on mobile Chrome/Android), `ntfy` brief delivery, Twilio SMS/Voice webhooks + WhatsApp Cloud API webhooks, Home Assistant, GitHub/GitLab live endpoints, and Tailscale/Expo RN phone control.
  - **Relevant files and code locations:** `assistant/workspace/*`, `assistant/cloud_brain.py`, `assistant/web_push.py`, `assistant/control/notifier.py`, `assistant/channels/*`, `assistant/home.py`, `assistant/github_agent.py`, `assistant/gitlab_agent.py`, `mobile/pwa/*`, `mobile/app/*`
  - **Required implementation:** Execute a structured, owner-supervised live verification checklist (recording timestamp, endpoint, redacted outcome — zero tokens logged) in Phase 3 feature stabilization / release verification:
    1. Pair real phone via PWA `/m` (over Tailscale TLS) -> trigger `notify_policy` test push (`WebPush` + `ntfy`) -> verify browser `sw.js` delivery and approval resolution round-trip.
    2. Authorize real Google test account -> verify Drive/Gmail/Calendar/Docs read & draft/event write + refresh token persistence in vault + `disconnect()` cleanup.
    3. Exercise `cloud_brain --test` / `--test-vision` against configured live free-tier keys.
    4. Exercise opted-in Twilio/WhatsApp/HomeAssistant/GitHub/GitLab integrations if enabled by owner.
  - **Regression tests:** Capture deterministic wire-shape anomalies found during live checks back into offline unit test fixtures.
  - **Acceptance criteria:** Recorded proof log for each owner-enabled integration; feature registry `Unstable` rows promoted with date only after real run passes.
  - **Dependencies:** `2H-03`, `2H-05`, `2H-07`, `2H-09`, `2H-10`.
  - **Rollback procedure:** Disable broken integration flag (`web_push_enabled`, `cloud_brain_enabled`, `sms_enabled`, `whatsapp_enabled`) via `config.local.json`; no code rollback needed.

- [ ] **2H-13: Live Hardware, Desktop App, Overwatch UIA, & Local Model Gate (`D-13` Hardware Verification)**
  - **Problem and evidence:** Audio hardware (PyAudio mic capture, faster-whisper STT, Edge/Piper TTS playback, openWakeWord `hey_jarvis`, barge-in), local Ollama LLM (`--eval` usefulness) + VLM (`moondream`), idle-desktop live apps (`scripts/run_desktop_gate.py --live` + `test_netflix_playback.py:127` with `VAVE_DESKTOP_LIVE_MODEL=1`), and Overwatch live UIA click loop remain `Unstable`/`Unverified` in mocked suites.
  - **Relevant files and code locations:** `scripts/run_desktop_gate.py`, `assistant/usefulness_eval.py`, `assistant/speech.py`, `assistant/wakeword.py`, `assistant/barge_in.py`, `assistant/overwatch/engine.py`, `tests/test_netflix_playback.py:127`
  - **Required implementation:** Run `scripts/run_desktop_gate.py` live tier + `VAVE_DESKTOP_LIVE_MODEL=1`, `main --eval`, hardware voice/wakeword/barge-in check, and live Overwatch click smoke test on an idle Windows desktop with Ollama running.
  - **Regression tests:** Convert any UIA/Ollama timing or window-focus defect discovered into fixture-level tests before patching.
  - **Acceptance criteria:** Recorded baseline numbers (`usefulness_eval`, live desktop gate pass, speech/wakeword/UIA proof) in `docs/stabilization-baseline-*.md` / feature registry.
  - **Dependencies:** `2H-08` (for desktop test hygiene); independent of `2H-09`/`2H-10`.
  - **Rollback procedure:** Disable flaky hardware toggle (`wake_word_enabled`, `overwatch`) until fixed.

---

### Track D — Deferrable Technical Debt (Scheduled for Phase 3+ / Explicit Backlog)

- [ ] **2H-14: Tracked Structural & Feature Debt Backlog (Non-Blocking for Phase 2H Closure)**
  - **Problem and evidence:** Multiple documented items in `TECHNICAL_DEBT.md`, `ADR-0003`, `ADR-0005`, `TELEGRAM_PARITY.md`, and `docs/feature-registry-2026-12-15.md` are structural enhancements or post-decommission parity gaps rather than foundation blockers:
    1. `F-11` (`ADR-0003`): `coding_supervisor.Workflow` remains unwired pending transactional apply redesign in `coding_workflow`.
    2. `D-06` / `F-12`: Duplicate transports (`calendar_sync.py` vs Workspace Calendar; IMAP vs Gmail API; `ask_openclaw` vs `run_openclaw_command`; `propose_new_feature` -> `docs/plan.md` vs `record_capability_gap`).
    3. `TELEGRAM_PARITY.md` §3 gaps #1–#8 (phone remote tap/scroll, photo->vision, voice-note transcription, family/guest mobile roles, in-app reminder list/cancel UI, mobile `approve_gap` flow, RN `/kill` verification, first-class digest/policy UI).
    4. `F-10` / `D-01..D-04`, `D-14`, `D-15`: `browser_fill_form` select/checkbox/radio/date support, ambiguous-match warnings, read-back verification, cancellable `_BrowserThread` calls.
    5. `D-05` & `D-07`: Direct behavioral tests for the ~24 zero-test-mention tools (`browser_press`, `write_clipboard`, `tell_date`, `write_to_screen_line`, `start`/`stop_overwatch`, `ingest_document`, Google wrapper set, etc.) and updating `scripts/tool_usage_report.py` docstring (`138/49` -> `142/143`).
    6. Deep credential consolidation for remaining non-config files (`web_push` `push_subscriptions.json` field encryption, `credentials.json` OAuth client vaulting instead of repo-root file), custom-URL redirect hardening in `github_agent.py` / `gitlab_agent.py` / `home.py` / `remote.py`, and webhook replay windows (`twilio` `MessageSid` / Meta `id` dedup + async offload of `whatsapp_inbound`).
  - **Relevant files and code locations:** As indexed per item above (`docs/foundation/TECHNICAL_DEBT.md`, `docs/foundation/TELEGRAM_PARITY.md`, `docs/feature-registry-2026-12-15.md` §11).
  - **Required implementation:** Triage per feature wave in Phase 3+ according to feature stabilization priority (start with `browser_fill_form`, `D-05` unverified tools, and duplicate transport convergence).
  - **Regression tests:** Required per touched feature (`tests/test_browser.py`, `tests/test_web_probes.py`, etc.).
  - **Acceptance criteria:** Tracked in Phase 3 plan without blocking Phase 2H foundation closure.
  - **Dependencies:** Track A (`2H-01..2H-08`) closed first.
  - **Rollback procedure:** Standard per-feature PR revert on stabilization branch.

---

## 6. Automated Verification vs. Real-World Verification

| Concern | Automated Verification (Offline CI / Local Runner) | Real-World Verification (Owner / Hardware / Live Accounts) |
|---|---|---|
| **Mobile PWA & API Lifecycle** | `TestClient` + Playwright headless Chromium against localhost uvicorn with mocked screen/Ollama/Tailscale + `2H-01` thread-leak & SSE shutdown checks (`exit 0`, zero leaked threads). | Live iOS/Android phone browser & Expo RN app paired over Tailscale TLS; background Web Push wake-up (`pywebpush` + `sw.js`); LAN drop/reconnect survival. |
| **Vault, Migration & Backups** | Synthetic SQLite/Fernet profiles (`test_secrets`, `test_phase2g_credentials`, `test_secrets_backup`, `test_backup_restore_drill`) + `2H-04`/`2H-07` canary sweep. | Owner's real `config.json` / `config.local.json` migration, 2 cold process restarts, deletion of legacy root `token*.json`, and packed Inno Setup clean-VM cold restore (`2H-10`, `2H-11`). |
| **Guard, Origin & Budgets** | Offline unit + matrix tests across all closed-enum origins, hard-deny paths (`2H-04`), taint forcing, `OrchestrationBudget` limits, and executor authorizer (`2H-07`). | End-to-end live voice/GUI/MCP/channel sessions proving confirmations (spoken nonce, GUI card queue, phone push) work cleanly under real timing. |
| **Channels & Cloud Brain** | Local signed Twilio/Meta HMAC HTTP fixtures (`test_channels`), mocked `urlopen` cloud failover/redirect tests (`2H-05`). | Real Twilio SMS/Voice numbers, Meta WhatsApp webhook tunnel, real API keys across cloud presets (`cloud_brain --test` / `--test-vision`). |
| **Desktop Automation, Overwatch & Speech** | Fake window trees (`test_window_lookup`), isolated Chromium localhost fixtures (`test_web_probes`), mocked speech backends, stabilized `test_notepad_workflow` (`2H-08`). | Real hardware microphone, wake-word ONNX false-accept/recall check, Piper/Edge audio output, idle-desktop live apps (`--live` + `VAVE_DESKTOP_LIVE_MODEL`), real Ollama + VLM, Overwatch UIA clicks (`2H-13`). |

---

## 7. Measurable Foundation Exit Criteria & Phase 3 Recommendation

### Foundation Exit Criteria (All Must Hold Before Declaring Phase 2H Closed)

1. **Zero Thread or DB Teardown Leaks (`2H-01`, `2H-02`):** Running `tests.test_mobile_pwa`, `tests.test_api*`, and the full suite leaves `0` leaked `vave-notifier` / `task-*` daemon threads, produces `0` `"Exception in thread"` / `"Exception ignored in"` / `"ResourceWarning: unclosed"` / `"Tcl_AsyncDelete"` lines (`TEARDOWN_MARKERS` updated), and passes `--strict-warnings`.
2. **Clean Credential & Boundary Consistency (`2H-03`, `2H-04`, `2H-05`):**
   - `DEFAULT_CONFIG`, `SECRET_KEYS`, `CONFIG_SECRETS`, and consumer keys (`home.py`, `cloud_brain.py`, `github_agent.py`, `gitlab_agent.py`) reconcile with zero orphaned/dead keys or split secret names.
   - `push_subscriptions.json` and `*.vault`/`*.bak` are excluded from `data_backup`; `guard._is_hard_denied` protects all local secret artifacts; `EventBus` emits zero raw vaulted secrets; `cloud_brain.legacy_active()` & `_post()` handle unresolvable refs and redirects safely.
3. **Race-Free Confirmations & Cross-Phase Contracts (`2H-06`, `2H-07`):** `ConfirmationBroker` resolve-vs-timeout barrier test passes deterministically; GUI modal queues concurrent requests & resyncs against `confirm.list_pending()`; `workspace.auth` refresh-vs-disconnect race is closed; `shutdown_runtime()` closes `_shared_store`; canary leak sweep and combined `2C+2D+2E+2G` matrix pass.
4. **Flake & Skip Transparency (`2H-08`):** `test_notepad_workflow.py` passes `5/5` consecutive isolated runs without `DesktopBlocked` focus flakes; `scripts/run_tests.py` logs exact skipped test IDs/reasons into output & `test_history.json`; `flaky_tests(lookback=10)` count drops to `0` after clean gate runs.
5. **Reproducible Clean Gate (`2H-11` partial):** **Two** consecutive full runs of `scripts/run_tests.py` on the exact final Phase 2H commit exit `0` alongside `compileall`, `check_version.py`, `lock_requirements.py --check`, and isolated `--smoke-test` (`11/11`), with owner `config.json` SHA-256 byte-identical.
6. **Separate Release Criteria (Not Blocking Isolated Phase 3 Work):** `2H-09` (`F-07` historical key rotation), `2H-10` (owner live migration + strict `FAIL` secret check), `2H-11` (installer + clean-VM restore), `2H-12` (live external accounts), and `2H-13` (live hardware/model proof) are `100%` satisfied before production release.

### Phase 3 Readiness Recommendation

- **Historical Pre-Track-A Verdict (as of `5619530` / candidate `21ab48a`):** NO-GO for Phase 3 until Track A (`2H-01` through `2H-08`) was closed.
- **Current Verdict (as of 2026-12-23, candidate `bba97a1` / `bba97a152b631639f56a5688e8744e05776fc772`):** **READY for isolated local Phase 3 feature-level stabilization; NOT ready for production release.**
  - Track A (`2H-01..2H-08`) plus three post-freeze gate stabilization fixes (`6fd5ff1`, `7d8268c`, `bba97a1`) are complete and verified by two consecutive identical-revision `--strict-warnings` full regression gates (`3,257` tests, `OK (skipped=3)`, exit `0` both times, `0` teardown/thread/resource warnings).
  - Tracks B (`2H-09` `F-07`, `2H-10`), C (`2H-11` installer/clean-VM cold restore, `2H-12`, `2H-13`), and D (`2H-14`) remain unchecked and deferred. `F-07` historical exposure remains an unresolved, owner-blocked P0 production release blocker. Phase 3 has NOT been started.

### Track A Acceptance Evidence (`bba97a1`, 2026-12-23)

- **Branch / worktree:** `deepai-code/stabilization-baseline` (`C:\Users\shaik sohail ahmed\.deepai-code\worktrees\JarvisAssistant_V1_2_Config\t3-dc591636`)
- **Base commit:** `5619530`
- **Track A commits (`2H-01..2H-08` + post-freeze stabilization):**
  - `1b30325` (`2H-01`), `75b38bc` (`2H-02`), `3e31741` (`2H-03`), `936163e` (`2H-04`), `55f9e9d` (`2H-05`), `b11a2eb` (`2H-06`), `29293d8` (`2H-07`), `2d61e83` (`2H-08`), `652239c` (Track A docs freeze #1)
  - `6fd5ff1` — resolved 9 Gate #1 (`652239c`) regressions: silent `RuntimeError` handler in `assistant/api/routes_events.py`, unbound `SimpleNamespace` modal calls in `gui/app.py`, `_FakeProcess` missing `.pid` in `tests/__init__.py`, and `-v` placement in `scripts/run_tests.py` + `sys.argv` isolation in `tests/test_main_cli.py` and `tests/test_pilot_fixes.py`
  - `7d8268c` — fixed Windows CPython 3.13 `ProactorBasePipeTransport._call_connection_lost` `WinError 10054` socket-close/detach leak via `create_api_event_loop()` in `assistant/api/server.py`, wired into `LocalServer`, `assistant/api/app.py`, and `tests/test_mobile_pwa.py`, plus deterministic regression test in `tests/test_phase2f_runtime.py`
  - `bba97a1` — drained `Content-Length` POST body and set `Connection: close` in `RedirectToMetadata.do_POST` (`tests/test_cloud_brain.py`) to avoid Windows `WinError 10053` TCP RST (25/25 stress runs passed)
- **Frozen candidate:** `bba97a152b631639f56a5688e8744e05776fc772` (`bba97a1`)
- **Compile / version / lock / isolated smoke:**
  - `python -m compileall -q main.py assistant gui vave_gui.py tests scripts` — exit `0`
  - `python scripts/check_version.py` — `Version 1.8.0 matches across pyproject.toml and installer.iss.`, exit `0`
  - `python scripts/lock_requirements.py --check` — `requirements.lock is current (44 packages)`, exit `0`
  - Isolated `main.py --smoke-test` (`VAVE_DISABLE_SELF_MODIFICATION=1`, temp `VAVE_STATE_ROOT`) — `Smoke test summary: 11/11 passed.`, exit `0`
- **Dual consecutive full regression gates (`scripts/run_tests.py --strict-warnings`, zero edits between runs):**
  - Gate #1: `Ran 3257 tests in 653.469s`, `OK (skipped=3)`, exit `0`, strict teardown/noise count `0`, `[tests] real config unchanged: True`, `[test harness] closed apps opened during the run: ['CalculatorApp.exe']`, informational flaky count `12`
  - Gate #2: `Ran 3257 tests in 663.403s`, `OK (skipped=3)`, exit `0`, strict teardown/noise count `0`, `[tests] real config unchanged: True`, `[test harness] closed apps opened during the run: ['CalculatorApp.exe']`, informational flaky count `10`
- **Skipped tests (3, identical across both gates, enumerated verbatim):**
  1. `tests.test_netflix_playback.NetflixPlaybackTests.test_real_model_chooses_between_eligible_titles_after_navigation` — `run via the live desktop gate`
  2. `tests.test_notepad_workflow.NotepadWorkflowTests.test_a_look_alike_dialog_from_another_app_is_rejected` — `real-window Notepad test requires the interactive input desktop; current thread desktop is isolated`
  3. `tests.test_notepad_workflow.NotepadWorkflowTests.test_open_notepad_type_save_as_verifies_exact_contents` — `real-window Notepad test requires the interactive input desktop; current thread desktop is isolated`
- **Lookback flaky list (`data/test_history.json`, `lookback=10`, `40` total runs):** `10` entries remaining, all intermediate failures from pre-`bba97a1` Track A Gate #1 candidates already fixed by `6fd5ff1` and `bba97a1` and passing in both consecutive gates (`0` pre-existing Phase 2G flakes remain).
- **Owner `config.json` SHA-256:** `b0bc0f15d39a5c3bef6979ad7db074f749b6192bb4c25aaab1eb07f590ea0942` (byte-identical before and after all changes and both gates; `git status --short` shows only ` M config.json`).
- **Remaining limitations / deferred items:** `F-07` (`2H-09`), owner live migration + `WARN->FAIL` check (`2H-10`), installer + clean-VM cold restore (`2H-11`), live integrations/hardware (`2H-12`, `2H-13`), structural debt (`2H-14`), and executing the 2 real-window Notepad tests on an idle interactive `Default` desktop without restored tabs.
