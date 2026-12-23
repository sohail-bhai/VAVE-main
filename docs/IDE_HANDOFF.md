# VAVE — IDE Handoff Guide (Cloud Intelligence RC1)

Last updated: `2026-12-23`  
Branch: `feature/cloud-intelligence-rc1` (branched from `deepai-code/stabilization-baseline` @ `5ab6358`)  
Default cloud state for fresh installs: **`cloud_brain_enabled: false`**, **`cloud_zero_cost_only: true`**.

---

## 1. Current Architecture & Implementation Status

VAVE is a Windows-first Python personal AI assistant and local control plane:
- **Desktop / voice entry**: `main.py`, `vave_gui.py`, `gui/`, `assistant/controller.py`, `assistant/commands.py`, `assistant/fast_path.py`
- **Brain & orchestration**: `assistant/ai_brain.py` (`ask_ai`, `run_task_step`, `chat_with_fallback`), `assistant/agent_loop.py`, `assistant/brain_prompts.py`, `assistant/model_router.py`, `assistant/model_selection.py`, `assistant/tool_registry.py`, `assistant/tool_schemas.py`
- **Multi-provider cloud intelligence**: `assistant/cloud_brain.py` (OpenAI-compatible dispatch, 9-state health, HTTP `410` permanent retirement, Retry-After/backoff, privacy/endpoint guards), `assistant/cloud_usage.py` (atomic `data/cloud_usage.json`, per-provider UTC/local resets, Cloudflare Neurons, reasoning tokens, rolling RPM, cooldowns), `assistant/cloud_setup.py` (hidden interactive onboarding & catalogue discovery), `assistant/cloud_plan.py` (manual JSON planner routed through sensitivity/origin checks), `gui/pages/settings_cloud.py`
- **Control plane & safety**: `assistant/control/`, `assistant/api/`, `assistant/guard.py`, `assistant/confirm.py`, `assistant/audit.py`, `assistant/shell_guard.py`, `assistant/approvals.py`, `assistant/overwatch/`, `assistant/self_evolution/`
- **Remote companion**: `mobile/` (Expo/React Native, separate tree) and `mobile/pwa/`

---

## 2. Completed Stabilisation Phases

- **Phases 0–2H**: Feature inventory, architecture/ADRs, canonical execution contracts, authorization/origin isolation, orchestration budgets, runtime lifecycle, credential vault/redaction, and Track A acceptance baseline (`a2b4ba1`).
- **Phase 3A** (`5daa415`, `76ae01d`, `5ab6358`): Read-only reconciliation inventory (`scripts/phase3_audit.py`), audit docs, and stabilization plan. *(Note: Phase 3A.1 follow-up docs remain uncommitted in the original worktree and are intentionally excluded from this RC branch.)*
- **Cloud Intelligence RC1** (this branch):
  - Multi-provider free-tier integration (Cloudflare Workers AI, Z.AI, NVIDIA NIM) with local Ollama fallback.
  - Structural conversation-mode classification (`pure_chat`, `meta_explanation`, `negated_action`, `session_recall`, `operational`) and compact `_NO_TOOLS_SYSTEM_PROMPT` (~92–96% input token reduction on chat/explanations).
  - Test environment isolation fix (`_audit_env()` context manager in `scripts/phase3_audit.py`).
  - NVIDIA Nemotron short non-tool chat thinking control (`chat_template_kwargs: {"enable_thinking": False}`, cutting fallback latency from 10.07s to 1.37s).
  - Non-HTTP exception and transport secret redaction.
  - 61-case offline behavioural acceptance suite + 15-test cloud acceptance suite + release candidate doc (`docs/cloud-release-candidate-2026-12-23.md`).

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

Before commit (working tree with Phase 3A.1 + RC1):
- `python -m compileall -q main.py assistant gui vave_gui.py tests scripts` → exit `0`
- `python main.py --smoke-test` (isolated `VAVE_DATA_DIR`) → **11/11 OK**
- `python -m unittest tests.test_cloud_behavioural_eval` → **61/61 OK**
- `python -m unittest tests.test_cloud_acceptance` → **15/15 OK**
- `python -m unittest tests.test_phase3_audit tests.test_self_evolution` (forward & reverse) → **43/43 OK** both orders
- Security/secrets/config/doctor suites → **177/177 OK**
- `python scripts/run_tests.py --strict-warnings` → **3,326 tests, `OK (skipped=3)`, `real config unchanged: True`, exit `0`**
  - Skipped (3, environment-gated): `test_netflix_playback.test_real_model_chooses_between_eligible_titles_after_navigation` and both `test_notepad_workflow` interactive-desktop tests.

*(See final report / clean worktree verification for the post-commit disposable-worktree gate run.)*

---

## 7. Outstanding Issues & Known Limitations

- **F-07 release blocker** (documented under `docs/foundation/`) remains open; production deployment is **not** ready.
- **Provider-side billing**: Always maintain \$0 spending caps in Cloudflare, Z.AI, and NVIDIA consoles.
- **Z.AI overload**: Free Flash models intermittently return `429/1305`; Cloudflare primary + failover absorbs this.
- **Ambiguous operational requests**: Intentionally retain 12 `mixed_floor` desktop tools (and `select_tools("")` stays non-empty for backwards compatibility).
- **Live desktop verification**: Interactive voice/mic, real Notepad/GUI flows, and real mobile pairing remain separate from automated tests.
- **Phase 3A.1 docs**: Uncommitted in the original worktree (`docs/phase3/*`, `tests/test_phase3_audit.py`, and `--check` additions in `scripts/phase3_audit.py`).

---

## 8. Development Roadmap

1. **Controlled opt-in cloud soak** on personal machine (`cloud_provider="cloudflare"`, `cloud_routing_mode="auto"`, monitor `data/cloud_usage.json`).
2. **Coordinate & land Phase 3A.1 docs** (`docs/phase3/*`, `tests/test_phase3_audit.py`, and `--check` additions in `scripts/phase3_audit.py`).
3. **Phase 3B stabilization packages** per `docs/phase3/PHASE_3_MASTER_PLAN.md` (tool reliability, browser automation, Google integrations, credential rotation / F-07).
4. **Live desktop & mobile QA gate** (interactive Notepad, Netflix, mic/wake word, remote pairing).
5. **Merge RC1 to `main`** only after owner review.

---

## 9. Continuing in Another IDE

```powershell
# Clone or fetch the RC1 branch (do not merge into main yet)
git fetch origin feature/cloud-intelligence-rc1
git checkout -B feature/cloud-intelligence-rc1 origin/feature/cloud-intelligence-rc1

# Activate existing venv (from main checkout or worktree)
& "D:\F drive Backup\sohail\jarvis\JarvisAssistant_V1_2_Config\venv\Scripts\Activate.ps1"

# Verify safe baseline (clear proxy vars if corporate/local proxy interferes)
Remove-Item Env:HTTP_PROXY,Env:HTTPS_PROXY,Env:ALL_PROXY,Env:http_proxy,Env:https_proxy,Env:all_proxy -ErrorAction SilentlyContinue
$env:NO_PROXY='*'
python -m compileall -q main.py assistant gui vave_gui.py tests scripts
python main.py --smoke-test
python -m unittest tests.test_cloud_behavioural_eval tests.test_cloud_acceptance tests.test_cloud_multi_provider
python scripts/run_tests.py --fast

# Launch desktop GUI manually (do not launch continuous voice loop automatically)
python vave_gui.py

# Opt-in cloud activation (Settings > Free cloud brain or config.json)
#   "cloud_brain_enabled": true, "cloud_provider": "cloudflare", "cloud_routing_mode": "auto"
# Instant rollback:
#   "cloud_brain_enabled": false  (or "cloud_routing_mode": "local_only")
```
