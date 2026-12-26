# ALINA engineering handoff

Work from `feature/alina-intelligence-routing-wp3e1` (built on `RC5` @ `cc6fa37`, `WP-3D.1` @ `a619a0e`, `WP-3D.3` @ `e8747fb`, `RC4` @ `3e96938`, `WP-3C.4` @ `5bd0ae4`, `WP-3C.3` @ `7dc254b`, `WP-3C.2` @ `6298c93`, `WP-3C.1` @ `ee71deb`, `RC3` @ `6d48344`, `RC2` @ `5dbce90`, `RC1` @ `1de1563`). Read [WP3E1_INTELLIGENCE_ACCEPTANCE.md](phase3/WP3E1_INTELLIGENCE_ACCEPTANCE.md), [RC5_PHASE3D_ACCEPTANCE.md](phase3/RC5_PHASE3D_ACCEPTANCE.md), [WP3D3_CONVERSATION_ACCEPTANCE.md](phase3/WP3D3_CONVERSATION_ACCEPTANCE.md), [WP3D3_PERSONALITY_REVIEW.md](phase3/WP3D3_PERSONALITY_REVIEW.md), [WP3D1_VOICE_INPUT_ACCEPTANCE.md](phase3/WP3D1_VOICE_INPUT_ACCEPTANCE.md), [WP3D2_SPEECH_OUTPUT_ACCEPTANCE.md](phase3/WP3D2_SPEECH_OUTPUT_ACCEPTANCE.md), and [PHASE_3C_RC4_READINESS.md](phase3/PHASE_3C_RC4_READINESS.md). Do not overwrite personal configuration (`config.json` / `config.local.json`). **F-07 credential rotation remains open.** `DEF-18` (P-17 active docs), `DEF-26`, `DEF-27`, and `DEF-28` are fixed in `WP-3E.1`. `T-086` (`propose_new_feature`) remains tracked for `WP-3E.3`. Cloud routing remains opt-in (`false` by default); `cloud_allow_personal_context` defaults to `false` (stored personal memories/files/clipboard/OCR local-only unless explicitly opted in). Owner hardware constraint: max local LLM size **3B** (`qwen2.5:3b` retained; do NOT load/benchmark/auto-select `qwen3:4b`, `qwen3.5:9b`, or `phi4`). Both `online_speech_allowed` (TTS) and `online_stt_allowed` (STT) default to `false` independently. Recommended next package (wait for owner go-ahead): **WP-3E.2** (Memory, Documents & Folder Knowledge).

## Historical RC1 handoff

> **Checkpoint clarification.** RC1 at `1de1563` had 3,313 tests in the clean checkout. The 3,326 result below includes 13 tests in the then-untracked `tests/test_phase3_audit.py`. Both prior runs reported three skips. Neither count is the current RC2 gate. See the [working report](ALINA_REPORT.md).

Last updated: `2026-12-26`  
Previous checkpoint: `origin/feature/alina-core-stabilization-rc3` @ `6d48344` (`RC2` @ `5dbce90`, `RC1` @ `1de1563` preserved)  
Target checkpoint branch: `origin/feature/alina-browser-stabilization-wp3c1` (three logical commits on top of `6d48344`)  
Default cloud state for fresh installs: **`cloud_brain_enabled: false`**, **`cloud_zero_cost_only: true`**.  
Voice quality experimentation: **frozen** (`Kokoro v1.0` opt-in integrated; optional voice assets live outside Git via `$env:ALINA_VOICE_PACK`).

---

## 0. RC2 Scope & Status Since Cloud RC1 (`1de1563`)

1. **Phase 3A.1 audit & capability reconciliation**:
   - Matrix reconciled to **`467` rows** across **`96` capability families** (`E0=14, E1=153, E2=237, E3=63, E4=0`); `scripts/phase3_audit.py --check` passed (`CHECK OK`).
   - Statuses: `229` VERIFIED WORKING, `114` UNVERIFIED, `49` BLOCKED BY OWNER ACTION, `38` BLOCKED BY ENVIRONMENT, `29` PARTIALLY WORKING, `5` DECOMMISSIONED, `3` BROKEN.
   - R-23 approval timeout expiry separated into `EVENT_CONFIRM_EXPIRED` so stale Tk cards retire cleanly without conflating timeout with consent or denial.
2. **ALINA identity, personality, optional local voice & speech refinement**:
   - `assistant/identity.py`, `assistant/personality.py`, `assistant/local_voice.py`, `assistant/speech_text.py`, `assistant/delivery.py`, `scripts/preview_alina.py`.
   - Legacy identifiers (`vave_gui.py`, `VAVE_*`, actor IDs, encrypted storage paths) retained for compatibility.
   - **Optional voice runtime & dependencies**: `Kokoro v1.0` is lazy-loaded only when explicitly selected and `$env:ALINA_VOICE_PACK` points to local `kokoro-v1.0.int8.onnx` and `voices-v1.0.bin` (with optional `kokoro-onnx` and `soundfile` installed). No downloads and no bundled model weights; when unavailable, ALINA falls back cleanly to installed system speech.
3. **WP-3B.1 — Tool Registry, Selection & Reachability (closed locally)**:
   - All 16 previously missing tools added to `assistant/tool_groups.py` (`142/142` static coverage, `0` signature mismatches, `19/19` probes up from `1/19`).
   - Fixed `schedule_meeting` schema parameter mismatch (`time_str` → `start_time_str` in `assistant/tool_schemas/google.py`).
   - Integrated `check_tool_reachability()` drift/parity/signature/selector gate into `scripts/phase3_audit.py --check`.
   - Added `tests/test_wp3b1_reachability.py` (`8/8 OK`).
4. **WP-3B.0B — Credential-Bearing HTTP Redirect Hardening (`DEF-05`, closed locally)**:
   - Hardened `assistant/web_api.py::_CheckedRedirectHandler` and added `open_checked()` + `sanitize_http_error()` (`block_downgrade=True`, `reject_cross_origin_credentials=True`, effective-port check, `allowed_hosts`, bounded loops, fail-closed URL parse, `unredirected_hdrs` stripping).
   - Routed all 6 documented callers (`github_agent.py`, `gitlab_agent.py`, `home.py`, `remote.py`, `channels/sms_twilio.py`, `channels/whatsapp.py`) plus additional caller `control/agent_auth.py::_post_json` through `open_checked()`.
   - Added `tests/test_redirect_credentials.py` (`14/14 OK`, real loopback server + synthetic credentials).
5. **Security boundaries preserved**:
   - Guard/policy/origin isolation, approval broker expiry separation, `cloud_zero_cost_only: true`, `cloud_background_allowed: false`, `cloud_allow_private_to_trial_providers: false`, credential redaction and `config.json` isolation remain enforced.
   - `tests/__init__.py` skips closing user desktop apps when `ALINA_ISOLATED_TEST_DESKTOP=1`.
6. **WP-3B.2, WP-3B.3 & WP-3B.4 (consolidated in RC3, see [PHASE_3B_ACCEPTANCE_REPORT.md](phase3/PHASE_3B_ACCEPTANCE_REPORT.md))**:
   - **WP-3B.3 closed:** Fixed **`DEF-20`** fail-closed `self_modification_disabled()`; applied owner-approved **`DEF-16`** (`self_evolution_enabled = False` default in `config_defaults.py`, owner `config.json` untouched); applied Owner Decision 2 (immediate local `voice`/`desktop` mute & disable without confirmation while keeping `DESTRUCTIVE_TOOLS` enforced for remote/untrusted/tainted origins); hardened `config.py`, `guard.py`, `settings_transfer.py`, `speech.py`, `system_tasks.py`, `commands.py`.
   - **WP-3B.4 (`P-27` execution result normalisation):** Normalised `assistant/execution_result.py` (added real ALINA failure/cancelled/approval/timeout string prefixes incl. `"I couldn't save..."`, dict/agent statuses, `TimeoutError`/`TimeoutExpired` → `UNCERTAIN`, secret redaction in `_summary_of()` and `from_exception()`) and `assistant/guard.py` audit error redaction. Zero new enum values or competing abstractions.
   - **WP-3B.2 (`DEF-11` routing, chains, routines & guard coverage):** Fixed `open_website` ordering before `handle_app_command` + `_open_url_safely()` honest error/False handling; blocked pronoun hijacks in `handle_app_command` and local-search hijacks in `google_search`; preserved self-corrections and negation+pronoun clauses in `command_chain.split_chain()`; added `MAX_SHORTCUT_DEPTH=3` + chain dispatch in `command_shortcuts.py`; added mid-routine cancellation (`ActionStatus.CANCELLED`) **and prevented restricted origins (`mobile`, `mcp`, `sms`, `whatsapp`, `overwatch`, `""`) from escalating to `origin="routine"`** in `command_routines.py`; routed 5 previously unguarded commands (`take_screenshot`, `lock_laptop`, `git_auto_commit_and_push`, `deep_test_project`, `scrape_project_ideas`) through `guard.call()`. Duplicate map & custom `safety.routine` findings in `docs/phase3/WP3B2_ROUTING_AND_DUPLICATES.md`.
   - **Dev tooling:** Added `.agents/skills/` (10 workspace skills), `scripts/dev.py`, `tests/test_dev_cli.py` (`4/4 OK`), and `docs/DEV_SKILLS_AND_EFFICIENCY.md`.
   - **Tests:** `tests/test_wp3b2_routing_chains_routines.py` (`10/10 OK`), `tests/test_wp3b3_config_controls.py` (`13/13 OK`), `tests/test_wp3b4_execution_contracts.py` (`8/8 OK`), `tests/test_dry_run.py` (`21/21 OK`).
   - **Full isolated strict-warnings gate (2026-12-25, pre-RC3 commit):** **`3,409` tests in `1146.237s`, `OK (skipped=3)`, exit `0`, `real config unchanged: True`**. (Clean-worktree RC3 gate run on the committed RC3 SHA including the routine origin-preservation fix.)
7. **Isolated full regression gate (2026-12-25, RC2 baseline `5dbce90`)**:
   - `scripts/run_tests.py --strict-warnings` on disposable non-input desktop (`SDL_AUDIODRIVER=dummy`): **`3,375` tests, `OK (skipped=3)`, `599.202s`, exit `0`, `real config unchanged: True`** (`1` Netflix live gate skip + `2` interactive-desktop Notepad skips).
8. **`F-07` (`DEF-01` / `DEF-02`)**: Remains **open** (owner credential rotation & live vault migration). Local `config.json` custom `safety.routine` (allows destructive without confirmation) flagged for owner review (left untouched).

---

## 1. Current Architecture & Implementation Status

ALINA (legacy package/CLI identifiers `vave_gui.py` / `VAVE_*` retained) is a Windows-first Python personal AI assistant and local control plane:
- **Desktop / voice entry**: `main.py`, `vave_gui.py`, `gui/`, `assistant/controller.py`, `assistant/commands.py`, `assistant/fast_path.py`, `assistant/identity.py`, `assistant/personality.py`, `assistant/speech.py`, `assistant/speech_text.py`, `assistant/delivery.py`, `assistant/local_voice.py`
- **Brain & orchestration**: `assistant/ai_brain.py` (`ask_ai`, `run_task_step`, `chat_with_fallback`), `assistant/agent_loop.py`, `assistant/brain_prompts.py`, `assistant/model_router.py`, `assistant/model_selection.py`, `assistant/tool_registry.py`, `assistant/tool_groups.py`, `assistant/tool_schemas/`
- **Multi-provider cloud intelligence**: `assistant/cloud_brain.py` (OpenAI-compatible dispatch, 9-state health, HTTP `410` permanent retirement, Retry-After/backoff, privacy/endpoint guards), `assistant/cloud_usage.py` (atomic `data/cloud_usage.json`, per-provider UTC/local resets, Cloudflare Neurons, reasoning tokens, rolling RPM, cooldowns), `assistant/cloud_setup.py` (hidden interactive onboarding & catalogue discovery), `assistant/cloud_plan.py` (manual JSON planner routed through sensitivity/origin checks), `gui/pages/settings_cloud.py`
- **Control plane & safety**: `assistant/control/`, `assistant/api/`, `assistant/guard.py`, `assistant/confirm.py`, `assistant/audit.py`, `assistant/shell_guard.py`, `assistant/approvals.py`, `assistant/overwatch/`, `assistant/self_evolution/`, `assistant/web_api.py` (`open_checked`)
- **Remote companion**: `mobile/` (Expo/React Native, separate tree) and `mobile/pwa/`

---

## 2. Completed Stabilisation Phases

- **Phases 0–2H**: Feature inventory, architecture/ADRs, canonical execution contracts, authorization/origin isolation, orchestration budgets, runtime lifecycle, credential vault/redaction, and Track A acceptance baseline (`a2b4ba1`).
- **Phase 3A** (`5daa415`, `76ae01d`, `5ab6358`): Read-only reconciliation inventory (`scripts/phase3_audit.py`), audit docs, and stabilization plan.
- **Cloud Intelligence RC1** (`1de1563`, preserved on `origin/feature/cloud-intelligence-rc1`):
  - Multi-provider free-tier integration (Cloudflare Workers AI, Z.AI, NVIDIA NIM) with local Ollama fallback.
  - Structural conversation-mode classification (`pure_chat`, `meta_explanation`, `negated_action`, `session_recall`, `operational`) and compact `_NO_TOOLS_SYSTEM_PROMPT` (~92–96% input token reduction on chat/explanations).
  - Test environment isolation fix (`_audit_env()` context manager in `scripts/phase3_audit.py`).
  - NVIDIA Nemotron short non-tool chat thinking control (`chat_template_kwargs: {"enable_thinking": False}`, cutting fallback latency from 10.07s to 1.37s).
  - Non-HTTP exception and transport secret redaction.
  - 61-case offline behavioural acceptance suite + 15-test cloud acceptance suite + release candidate doc (`docs/cloud-release-candidate-2026-12-23.md`).
- **ALINA Stabilisation RC2** (`origin/feature/alina-stabilization-rc2`, on top of `1de1563`):
  - Phase 3A.1 reconciliation + R-23 approval timeout retirement.
  - ALINA identity migration, personality guidance, opt-in local Kokoro voice loader and speech refinement.
  - WP-3B.1 tool reachability (`142/142`), `schedule_meeting` schema fix, and audit drift gate.
  - WP-3B.0B (`DEF-05`) credential-bearing HTTP redirect hardening across 7 callers.

---

## 3. Cloud Provider Configuration & Defaults

Keys live in `config_defaults.py` (all safe by default for fresh installs):
- `cloud_brain_enabled`: `false` (opt-in only)
- `cloud_provider`: `"groq"` default preset (`"cloudflare"` recommended once onboarded)
- `cloud_routing_mode`: `"auto"` (`"local_only"` forces Ollama)
- `cloud_zero_cost_only`: `true` (blocks paid/unverified model IDs locally)
- `cloud_background_allowed`: `false` (`routine`/`overwatch` blocked on `complete()` and `look()`)
- `cloud_allow_private_to_trial_providers`: `false` (NVIDIA trial excluded from screenshots, permanent memories, sensitive prompts)
- Secrets are stored encrypted in `config.local.json` (gitignored); **never** commit `config.json`, `config.local.json`, `config.local.json.lock`, or `data/cloud_usage.json`.

---

## 4. Model Routing Strategy

| Workload | Route |
| --- | --- |
| Deterministic commands (Tier 0) | Local fast paths / `qwen2.5:3b` |
| Lightweight chat (Tier 1, 0 tools) | Cloudflare `@cf/ibm-granite/granite-4.0-h-micro` |
| General reasoning / explanations (Tier 2, 0 tools) | Cloudflare `@cf/openai/gpt-oss-20b` |
| Planning & explicit tool calls | Cloudflare `@cf/openai/gpt-oss-120b` |
| Coding | Cloudflare `@cf/openai/gpt-oss-120b` → Z.AI `glm-4.7-flash` |
| Vision (Tier 4, `privacy_sensitive=True`) | Cloudflare `@cf/meta/llama-4-scout-17b-16e-instruct` (NVIDIA excluded) |
| Non-private fallback capacity | NVIDIA `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` |
| Sensitive text / memories / tool results | Local Ollama only (`local_only_sensitive=True`) |

---

## 5. Credential Onboarding (No Secrets)

Run locally (prompts hide input; never pass keys on CLI or in chat):
```powershell
python -m assistant.cloud_setup --provider cloudflare
python -m assistant.cloud_setup --provider zai
python -m assistant.cloud_setup --provider nvidia
python -m assistant.cloud_brain --test
python -m assistant.cloud_setup --discover-models
```
Keep hard \$0 spending limits configured in each provider console (client-side gating cannot enforce billing limits alone).

---

## 6. Test Commands & Latest Results

Pre-commit RC2 working tree (2026-12-25):
- `python -m compileall -q main.py assistant gui vave_gui.py tests scripts` → exit `0`
- `python -m assistant.capability_sheet --check` → `current` (exit `0`)
- `python scripts/phase3_audit.py --check` → `CHECK OK` (exit `0`)
- `python main.py --smoke-test --no-speech` (isolated `VAVE_DATA_DIR`) → **11/11 OK**
- `python -m unittest tests.test_wp3b1_reachability` → **8/8 OK**
- `python -m unittest tests.test_redirect_credentials` → **14/14 OK**
- `python -m unittest tests.test_alina tests.test_conversational_speech` → verified in full gate
- `python -m unittest tests.test_cloud_behavioural_eval` → **61/61 OK** (from RC1 baseline, re-verified in full gate)
- `python -m unittest tests.test_cloud_acceptance` → **15/15 OK** (from RC1 baseline, re-verified in full gate)
- `python scripts/run_tests.py --strict-warnings` (disposable non-input desktop, `SDL_AUDIODRIVER=dummy`) → **`3,375` tests, `OK (skipped=3)`, `634.960s`, `real config unchanged: True`, exit `0`**
  - Skipped (3, environment-gated): `test_netflix_playback.test_real_model_chooses_between_eligible_titles_after_navigation` and both `test_notepad_workflow` interactive-desktop tests.

*(Historical RC1 counts: `3,313` in clean `1de1563`, `3,326` with untracked `test_phase3_audit.py`.)*

---

## 7. Outstanding Issues & Known Limitations

- **`F-07` release blocker (`DEF-01` / `DEF-02`, P0)**: Remains explicitly **open** pending owner-controlled credential rotation and live vault migration; production deployment is **not** ready.
- **`DEF-20`**: Self-evolution fail-closed config read (fixed in WP-3B.3 / RC3).
- **`DEF-16`**: Self-evolution fresh-install default set to `False` (fixed in WP-3B.3 / RC3; owner `config.json` untouched).
- **`DEF-13`**: Plaintext push subscriptions / local residue.
- **`DEF-12`**: Webhook idempotency.
- **`DEF-04`**: Google Workspace demo/honesty reporting (WP-3F.1).
- **`DEF-08`**: Browser automation limits / TLS & element matching (WP-3C.1).
- **Provider-side billing**: Always maintain \$0 spending caps in Cloudflare, Z.AI, and NVIDIA consoles.
- **Z.AI overload**: Free Flash models intermittently return `429/1305`; Cloudflare primary + failover absorbs this.
- **Ambiguous operational requests**: Intentionally retain 12 `mixed_floor` desktop tools (and `select_tools("")` stays non-empty for backwards compatibility).
- **Live desktop verification**: Interactive voice/mic, real Notepad/GUI flows, real mobile pairing, and external provider redirect checks (WP-3H.2) remain separate from automated tests.

---

## 8. Development Roadmap (Upcoming Order)

1. **Phase 3B consolidated checkpoint (`RC3`)** — All Phase 3B implementation packages (`3B.0A`, `3B.0B`, `3B.1`, `3B.2`, `3B.3`, `3B.4`) accepted on `feature/alina-core-stabilization-rc3` (`3B.0B`/`3B.1` previously pushed in RC2 `5dbce90`; `3B.2`/`3B.3`/`3B.4`, dev tooling, and acceptance docs committed in RC3). See [PHASE_3B_ACCEPTANCE_REPORT.md](phase3/PHASE_3B_ACCEPTANCE_REPORT.md).
2. **Phase 3C (`WP-3C.1` Browser & Web Access + Reliability Addendum `DEF-21`..`DEF-25`)** — Checkpointed on `feature/alina-browser-stabilization-wp3c1` (batch DOM scan `2,245.6 ms → 44.5 ms`, `BrowserToolText` + `agent_tools._result_ok` structured propagation, capped-scan full-DOM duplicate check, in-place label mutation check, rich forms, URL/TLS/login/site-memory hardening, strict dict/bool contracts, fail-closed redaction, truthful guard audit, quote-aware command chains). See [WP3C1_BROWSER_ACCEPTANCE.md](phase3/WP3C1_BROWSER_ACCEPTANCE.md). Deferred: `DEF-26`/`DEF-27`/`DEF-28` (`WP-3E.1`), `DEF-29` (`WP-3E.4`). Next package: **`WP-3C.2 — Desktop App, Window & Input Automation`**.
3. **Remaining Phase 3 master roadmap** — `docs/phase3/PHASE_3_MASTER_PLAN.md` (WP-3C desktop/vision, WP-3F Google/integrations, WP-3H live acceptance, owner-gated `F-07` rotation & local `safety.routine` review).

---

## 9. Continuing in Another IDE

```powershell
# Fetch and switch to the RC3 checkpoint branch (do not merge into main yet)
git fetch origin feature/alina-core-stabilization-rc3
git checkout -B feature/alina-core-stabilization-rc3 origin/feature/alina-core-stabilization-rc3

# Activate your existing Python 3.13 virtual environment
# & "<main-checkout>\venv\Scripts\Activate.ps1"

# Verify safe baseline (clear proxy vars if local proxy interferes with tests)
Remove-Item Env:HTTP_PROXY,Env:HTTPS_PROXY,Env:ALL_PROXY,Env:http_proxy,Env:https_proxy,Env:all_proxy -ErrorAction SilentlyContinue
$env:NO_PROXY='*'
$env:SDL_AUDIODRIVER='dummy'
$env:ALINA_ISOLATED_TEST_DESKTOP='1'
python -m compileall -q main.py assistant gui vave_gui.py tests scripts
python -m assistant.capability_sheet --check
python scripts/phase3_audit.py --check
python main.py --smoke-test --no-speech
python -m unittest tests.test_alina tests.test_conversational_speech tests.test_wp3b1_reachability tests.test_redirect_credentials tests.test_cloud_behavioural_eval tests.test_cloud_acceptance

# Launch desktop GUI manually (do not launch continuous voice loop automatically)
python vave_gui.py

# Optional Kokoro local voice (assets live outside Git; falls back to system speech if unset)
#   $env:ALINA_VOICE_PACK = "<path-to-voice-pack>"

# Opt-in cloud activation (Settings > Free cloud brain or config.json)
#   "cloud_brain_enabled": true, "cloud_provider": "cloudflare", "cloud_routing_mode": "auto"
# Instant rollback:
#   "cloud_brain_enabled": false  (or "cloud_routing_mode": "local_only")
```
