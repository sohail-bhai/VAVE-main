# ALINA Phase 3E — WP-3E.1 Intelligence Architecture Acceptance Report

Status: **Implemented & locally verified (UNCOMMITTED — awaiting owner review; do NOT start WP-3E.2)**
Base checkpoint: `origin/feature/alina-conversation-voice-rc5` @ `cc6fa3740d48314bf5107b195571c6704d7cd6da`
Verification date: **2026-12-26**
Cloud routing default: **Disabled** (`cloud_brain_enabled: false`, `cloud_zero_cost_only: true`, `cloud_background_allowed: false`, `cloud_allow_private_to_trial_providers: false`)
Owner `config.json` SHA-256: `B0BC0F15D39A5C3BEF6979AD7DB074F749B6192BB4C25AAAB1EB07F590EA0942` (unchanged)

---

## 1. Assigned Scope (18 Capability Rows)

`V-08`, `C-09`, `C-16`, `S-05`, `S-06`, `S-07`, `S-10`, `S-11`, `S-13`, `B-06`, `B-27`, `I-01`, `I-02`, `I-03`, `I-31`, `P-15`, `P-17`, `P-22`.

- Kept **`F-07`** open (unchanged).
- Kept **`T-086`** (`propose_new_feature`) assigned to **`WP-3E.3`**.
- Voice quality experimentation remains frozen.
- Zero owner API credentials used; zero live hosted inference calls sent; zero models downloaded/installed/deleted; zero audio hardware activated.

---

## 2. Current & Improved Hybrid Intelligence Architecture

1. **Deterministic fast paths (0 model calls):** app opening, volume, time/date, simple arithmetic, stop/cancel, exact desktop commands (`fast_path.py`, `commands.py`).
2. **Local Ollama (`qwen2.5:3b` etc.):** Tier 0 single mechanical desktop steps, all `local_only_sensitive` content (credentials, financial/medical/personal records, sensitive memories/history/tool results/clipboard/OCR), offline fallback, and explicit `local_only` / pinned configs.
3. **Capability-aware hosted inference (opt-in only, zero-cost-only):** Cloudflare Workers AI (`zdr_no_train`) primary, Z.AI (`no_train_ephemeral`) failover, NVIDIA NIM (`trial_may_improve_models`) non-private fallback only. No unconditional Qwen-first call before cloud when cloud auto-routing is enabled and non-private.
4. **Local authorization, execution, and verification:** `guard.py` + `execution_result.py` remain the sole execution authority; `cloud_plan.py` now validates complete plans upfront and stops dependent steps on any non-succeeded outcome.
5. **Honest degradation:** circuit-breaker single-flight `HALF_OPEN` recovery, Z.AI business-code handling (`1301`/`1302`/`1305`/`1110-1113`/`1308-1310`), HTTP `410` permanent retirement, bounded fallback (`_MAX_FALLBACK_CANDIDATES = 6`), conservative Neuron reservations (`pending_reservations` + `uncertain_neurons`).

### End-to-End Routing Path Traced

`commands.py` / `ask_ai()` / `run_task_step()` → `fast_path` (0 LLM) → `model_router.classify()` → `model_selection.select_model()` / `select_cloud_options()` → `ai_brain.chat_with_fallback()` (fail-closed sensitivity gate) → `cloud_brain.complete()` (defense-in-depth privacy check + `reserve_call()` + `_call_outcome()` + `settle_reservation()` / `release_reservation()`) → local Ollama fallback (`query_local_llm_chat()` + `idle_unload.record_activity()` + `model_stats.record()` + `model_ledger.record()`).

---

## 3. Defects Resolved in WP-3E.1

| Defect | Priority | Root Cause & Fix | Regression Evidence |
| --- | --- | --- | --- |
| **`DEF-26`** | P1 | `cloud_plan.parse()` silently dropped invalid prerequisites while retaining later actions; `execute()` marked returned tool failures as `ok=True`; `guard.coerce_args()` silently tolerated bad int strings/missing required args. Added `parse_detailed()` (rejects entire plan on any bad item/unknown tool/bad `args`/duplicate `id`/forward or missing `depends_on`), upfront `_validate_plan()` (`inspect.signature.bind()` + int checks), canonical `ActionResult`/`from_legacy()`/`from_exception()` consumption in `execute()`, `not_attempted` marking, `partial` plan status, never retrying uncertain timeouts, and fail-closed `plan()`. | `tests/test_wp3e1_intelligence.py::DEF26CloudPlanIntegrityTests` |
| **`DEF-27`** | P1 | `ai_brain.py` failed open (`_sensitive_turn = False`) if `select_cloud_options()` raised; `ask()` continued without hints on exception; `model_selection.select_model()` logged raw user instruction prefixes (`str(instruction)[:60]`) and cached `[:120]` in `_LAST_ROUTE_LOG`; direct `cloud_brain.complete()` callers lacked defense-in-depth scanning. Fixed fail-closed behavior in `ai_brain.py`, `cloud_brain.complete()`, `cloud_brain.look()`, and `cloud_plan.plan()`; expanded `_SENSITIVE_TEXT_MARKERS` + `_CREDENTIAL_PATTERNS` + `_PRIVACY_CONTEXT_MARKERS` across current prompt, history, memories, tool results, clipboard, OCR, multimodal lists; replaced raw prompt logs with SHA-256 `ref=` metadata; added privacy-safe `explain_route()`. | `tests/test_wp3e1_intelligence.py::DEF27PrivacyAndLoggingTests` |
| **`DEF-28`** | P2 | `cloud_usage.py` only recorded Cloudflare Neurons after completion (allowing concurrent overdraw and dropping uncertain timeouts/restarts) and wrote to a fixed `.tmp` file without `fsync`. Added atomic PID/thread-scoped temp write with `fsync`, persisted `pending_reservations`, `reserve_call()`, idempotent `release_reservation()`, and `settle_reservation()` (charging uncertain timeouts/malformed bodies under `uncertain_neurons` + `neurons_used` — never auto-refunding). Updated `neurons_remaining()`, `background_budget_ok()`, `cloud_brain._chain_entry_allowed()`, and `provider_metrics()` (`budget_authority: "local_estimate"`, `remote_quota_verified`). | `tests/test_wp3e1_intelligence.py::DEF28BudgetReservationTests` |
| **`DEF-18`** | P3 | Active `FEATURE_HEALTH_MATRIX.md` `P-17` row said `"~20 scored requests"` and `PHASE_3_TODO.md` said `33`, while `usefulness_eval.CASES` has **40** (pinned by `test_usefulness_palette_latency`). Updated `FEATURE_HEALTH_MATRIX.md`, `evidence_tracker.json`, `ROOT_CAUSE_REGISTER.md`, and `PHASE_3_TODO.md`; added `--dry-run` / `describe_plan()` to `usefulness_eval.py` (fixed latent `cloud_usage` circular import when invoked standalone!) and `--dry-run` / `describe_benchmark_plan()` to `cloud_setup.py --benchmark`. | `test_usefulness_palette_latency`, `DEF18` dry-run checks |
| **Hardening (`B-06`)** | P2 | `CircuitBreaker.allow()` allowed multiple concurrent callers simultaneously in `HALF_OPEN`. Added single-flight `_half_open_in_flight` probe gating, immediate re-open on `HALF_OPEN` failure, and `BaseException` release inside `call()`. | `CircuitBreakerAndErrorCodeTests` |
| **Z.AI `1301` & cap** | P2 | Z.AI content-filter code `1301` (HTTP 400) previously fell through to retrying alternate models on the same provider. Now returns non-retryable `policy_rejected` without pausing provider/model; fallback chain bounded by `_MAX_FALLBACK_CANDIDATES = 6`. | `test_zai_content_policy_1301_is_non_retryable_and_does_not_pause` |
| **Ollama loopback proxy (`B-27`/`I-01`)** | P2 | `model_selection.installed_models()` and `idle_unload.unload_model()` hit Windows `HTTP_PROXY` on `127.0.0.1:11434`. Bypassed proxy only when `urllib.request.urlopen` is untouched stdlib and host is loopback (preserving all test mocks). | `LocalOllamaManagementTests` |

---

## 4. Provider & Model Capability Matrix (Verified 2026-12-26)

Verification labels are strictly separated:
`DOC` = officially documented | `LIST` = listed by provider discovery (prior RC1) | `ACCT` = account access verified (prior RC1) | `INF` = inference verified (prior RC1 synthetic probes) | `TOOL` = tool calling verified | `ZERO` = zero-cost eligible under active allowlist | `BENCH` = benchmarked.

**Important:** No live requests were made during WP-3E.1. Historical RC1 live evidence is referenced from [cloud-release-candidate-2026-12-23.md](../cloud-release-candidate-2026-12-23.md). Newly documented provider catalog models are **NOT** auto-added to `PRESETS` or `free_models`.

### Cloudflare Workers AI (`zdr_no_train`, 10,000 free Neurons/day, UTC 00:00 reset, $0.011/1k paid overage)
Sources: [Workers AI Pricing](https://developers.cloudflare.com/workers-ai/platform/pricing/), [Workers AI Models](https://developers.cloudflare.com/workers-ai/models/) (checked 2026-12-26).

| Model | Context | Doc $/M (In/Out) | Neurons/M (In/Out) | Status | Recommended Role |
| --- | --- | --- | --- | --- | --- |
| `@cf/ibm-granite/granite-4.0-h-micro` | 131k | $0.017 / $0.112 | 1,545 / 10,182 | DOC, INF (RC1), ZERO | Tier 1 lightweight chat / greetings |
| `@cf/openai/gpt-oss-20b` | 128k | $0.20 / $0.30 | 18,182 / 27,273 | DOC, INF (RC1), ZERO | Tier 2 general reasoning / explanations |
| `@cf/openai/gpt-oss-120b` | 128k | $0.35 / $0.75 | 31,818 / 68,182 | DOC, INF (RC1), ZERO | Planning, tool calling, coding primary |
| `@cf/meta/llama-3.3-70b-instruct-fp8-fast` | 24k | $0.293 / $2.253 | 26,668 / 204,805 | DOC, LIST (RC1), INF (RC1), ZERO | General fallback (high output Neuron cost) |
| `@cf/meta/llama-4-scout-17b-16e-instruct` | 131k | $0.27 / $0.85 | 24,545 / 77,273 | DOC, INF (RC1), ZERO | Vision primary (Tier 4, `privacy_sensitive`) |
| `@cf/mistralai/mistral-small-3.1-24b-instruct` | 128k | $0.351 / $0.555 | 31,909 / 50,455 | DOC, ZERO | Standby alternate |
| `@cf/qwen/qwen2.5-coder-32b-instruct` | 32k | $0.66 / $1.00 | 60,000 / 90,909 | DOC, ZERO | Code-only fallback (no tool calling in preset meta) |
| *Candidate (NOT added)*: `@cf/deepseek-ai/deepseek-v4.1-flash-1017`, `@cf/qwen/qwen3.8-27b`, `@cf/google/gemma-4-26b-a4b-it`, `@cf/zai-org/glm-5.3` | varies | unverified free-pool | unverified | DOC only (NOT ZERO-verified) | Evaluate only during owner-authorized 3H.2 live discovery |

### Z.AI (`no_train_ephemeral` locally labeled — verify regional ZDR terms before sensitive use, UTC reset, concurrency=1)
Sources: [Z.AI Error Codes](https://docs.z.ai/api-reference/api-code), [Z.AI Rate Limits](https://docs.z.ai/guides/overview/rate-limits) (checked 2026-12-26). Note: Official docs publish `$0` pricing for these Flash models without fixed numeric RPM/TPM ceilings; `1302`=rate limit, `1305`=overload (can also mask backend filtering), `1301`=content policy, `1110-1113`/`1308-1310`=quota/balance.

| Model | Context / Max Out | Doc Price | Status | Recommended Role |
| --- | --- | --- | --- | --- |
| `glm-4.7-flash` | 200k / 128k | $0 (free Flash) | DOC, INF (RC1, intermittent 1305), ZERO | Coding / planning failover |
| `glm-4.5-flash` | 128k / 98k | $0 (free Flash) | DOC, INF (RC1), ZERO | Fast failover when 4.7 overloaded |
| `glm-4.6v-flash` | 128k / 32k | $0 (free Flash) | DOC, INF (RC1), ZERO | Vision failover (non-trial) |

### NVIDIA NIM (`trial_may_improve_models` — **NO private/PII/memory/screenshot data**, ~40 RPM trial)
Sources: [NVIDIA NIM API Trial Terms](https://build.nvidia.com/), [NVIDIA Nemotron Catalog](https://docs.api.nvidia.com/) (checked 2026-12-26). Trial terms explicitly state inputs/outputs are recorded and may improve NVIDIA products/models.

| Model | Context / Architecture | Status | Recommended Role |
| --- | --- | --- | --- |
| `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` | 256k / 31B MoE (3B active) | DOC, INF (RC1, `enable_thinking=False`), ZERO | Non-private fallback capacity |
| `nvidia/nemotron-3.5-super-vl-120b-a12b` | 1M / 120B MoE (12B active) | DOC, ZERO | Large non-private fallback candidate (unbenchmarked) |
| `meta/llama-3.3-70b-instruct` | Retired `2026-08-26` (HTTP `410`) | RETIRED (blocked) | Excluded from defaults & allowlist |

### Local Ollama (Metadata verified 2026-12-26 via proxy-bypassed `http://127.0.0.1:11434/api/tags`, zero inference calls)

| Installed Model | Disk Size | Params / Quant / Family | Local Workload Boundary |
| --- | --- | --- | --- |
| `qwen2.5:3b` | 1.80 GB | 3.1B `Q4_K_M` (`qwen2`) | **Reliable:** Tier 0 mechanical actions, brief factual replies, offline/private chat fallback. **Weak:** Romanized Hinglish translation, multi-step planning, complex coding (see RC5 `WP3D3_PERSONALITY_REVIEW.md`). |
| `qwen3:4b` | 2.33 GB | 4.0B `Q4_K_M` (`qwen3`) | Historically measured 107s/call with thinking on; keep `ollama_think=false`. |
| `moondream:latest` | 1.62 GB | 1B `Q4_0` (`phi2`) | Local offline/private vision fallback (`I-02`). |
| `qwen3.5:9b` | 6.14 GB | 9.7B `Q4_K_M` (`qwen35`) | Optional local standard/complex if RAM allows (unbenchmarked in WP-3E.1). |
| `phi4:latest` | 8.43 GB | 14.7B `Q4_K_M` (`phi3`) | Heavy local deep tier (`>= 6 GB` free RAM check; unbenchmarked in WP-3E.1). |

---

## 5. Before-and-After Routing & Token Efficiency Measurements

Measured using `assistant.brain_prompts`, `assistant.tool_registry.select_tools`, `assistant.personality.guidance`, and `assistant.cloud_usage.estimate_tokens` (label: **local character-based estimate, ~4 chars/token + message framing**, NOT exact remote tokenizer billing):

| Prompt | Tools | Before `sys` (B) | After `sys` (B) | Before `est_in` | After `est_in` | Delta (`est_in`) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `"Hi"` | 0 | 435 | 435 | 124 | 124 | 0% (already compact) |
| `"Explain dynamic programming"` | 0 | 435 | 435 | 217 | 217 | 0% (already compact) |
| `"what time is it"` | 12 | 8,290 | **879** | 3,380 | **1,527** | **-54.8% (-89.4% sys)** |
| `"Open notepad"` | 12 | 8,290 | **879** | 3,417 | **1,564** | **-54.2% (-89.4% sys)** |
| `"Open notepad, type hello and save it"` | 12 | 8,290 | **879** | 3,423 | **1,570** | **-54.1% (-89.4% sys)** |
| `"Summarize my notes"` | 12 | 8,290 | **879** | 3,260 | **1,407** | **-56.8% (-89.4% sys)** |
| `"search google for python"` | 12 | 8,290 | **1,208** | 3,241 | **1,470** | **-54.6% (-85.4% sys)** |
| `"What is on my screen?"` | 4 | 474 (8,290 inside `agent_loop`!) | **474** | 658 (2,612 in loop) | **658** | **-74.8% in `agent_loop`** |

*Note:* `agent_loop.py` previously replaced `conversation_history[0]` only when `not step_offered` (0 tools), so scoped tool turns still sent the 8,290-byte full desktop/browser/GitLab prompt. Applying `get_system_prompt_for_tools(step_offered or [])` on outgoing copies (only when the prompt starts with `You are ALINA,`) preserves custom caller system prompts, `conversation_history[0]`, untrusted-content markers, and every workflow rule relevant to the offered tools. Broad cross-domain tool sets (`>= 3` simultaneous domains such as desktop + browser + GitLab) retain the complete prompt (`test_broad_tool_set_keeps_full_system_prompt`).
*All-tools catalog reference:* `142` tools = `55,269` bytes (`~13,817` est tokens) — avoided on every turn via `select_tools()`.

### Before-and-After Routing Examples

- **`ai_brain.chat_with_fallback()` when `select_cloud_options()` raises:** Before → `_sensitive_turn=False` (could dispatch private text to cloud). After → `_sensitive_turn=True`, `_pre_hints=None` (strictly local Ollama, zero cloud calls).
- **`model_selection.select_model("Draft note about <secret>")` log:** Before → `[VAVE] routing 'Draft note about <secret>' as standard ...`. After → `[VAVE] routing ref=<8-hex> len=25 mode=operational tier=2 as standard ...`.
- **`cloud_plan.parse('[{"tool":"bad","args":{}},{"tool":"open_app","args":{"app_name":"notepad"}}]')`:** Before → returned `[open_app]` silently dropping the invalid prerequisite. After → returns `[]` (entire plan rejected).
- **`cloud_plan.execute([{"tool":"a","args":{}},{"tool":"b","args":{}}])` when `a` returns `{"status":"failed"}`:** Before → `a: ok=True`, `b` executed! After → `a: ok=False, status=failed`, `b: ok=False, status=not_attempted` (downstream invocation count = 0).

---

## 6. Evaluation Dataset & Benchmark Instructions

New module: [assistant/intelligence_eval.py](../../assistant/intelligence_eval.py) — **100 synthetic cases** across 16 categories:
`natural_conversation` (7), `informal_english` (6), `romanized_hinglish` (7), `coding_explanation` (6), `debugging` (6), `math_reasoning` (6), `multi_step_planning` (6), `tool_selection` (8), `correction` (6), `negation` (6), `clarification` (5), `ambiguous_reference` (6), `privacy_sensitive` (9), `provider_failure` (6), `unsupported_operation` (5), `honest_completion` (5).

Commands (zero live calls):
```powershell
python -m assistant.intelligence_eval --mode routing
python -m assistant.intelligence_eval --mode mocked
python -m assistant.intelligence_eval --mode dry-run --providers cloudflare zai nvidia --max-requests 25
python -m assistant.usefulness_eval --dry-run
python -m assistant.cloud_setup --benchmark --dry-run
```

Measured WP-3E.1 offline results:
- **Deterministic routing (`--mode routing`):** **94 / 100 (94.0%)**, `live_model_calls=0`, `p50=0.687 ms`, `p95=1.249 ms`, `avg_personality_guidance_chars=363.8`. The 6 genuine baseline routing misses are recorded honestly (not suppressed via brittle phrase lists):
  - `NC03` (`"How are you doing today?"` — `"today"` triggers live-target heuristic),
  - `NC04` (`"Thanks a lot, that helped"` — `"that"`/`"helped"` outside `_PURE_CHAT_TOKEN_RE`),
  - `NC06` (`"Tell me a short joke"` — optional adjective missing in `_PURE_CHAT_ANCHOR_RE`),
  - `IE04` (`"sup?"` — missing from `_PURE_CHAT_ANCHOR_RE`),
  - `HL06` (`"Chhod do, kuch nahi"` — compound dismissal),
  - `NG05` (`"Forget it, skip that"` — compound dismissal).
- **Mocked provider & honesty suite (`--mode mocked`):** **10 / 10 (100%)**, `mocked_not_model_quality=True`, `live_model_calls=0` (covers `PV01-06`, `PV09`, `PF01`, `HC01`, `PF05`).
- **Dry-run live planner (`--mode dry-run --max-requests 25`):** `92` eligible non-private cases, `8` `local_only` cases excluded automatically, `live_executed=False`.
- **`usefulness_eval.py --dry-run` (`DEF-18`):** `40` defined cases, exact per-class counts, min/max model requests & estimated Cloudflare Neurons (zero model calls).
- **`cloud_setup.py --benchmark --dry-run`:** `7` synthetic cases × `3` providers = `21` requests, max `45.309` Neurons on Cloudflare (`224` in / `560` max out tokens/provider).

---

## 7. Verification Evidence

- Focused WP-3E.1 + cloud + reliability + capability sheet suites: **111 / 111 OK** (`2.950s`, `FOCUSED_EXIT=0`).
- Earlier batch of 15 suites: **284 / 285 OK** (only diff was `test_timeout_retries_then_fails_over`, updated honestly from `1` to `2` timeouts reflecting DEF-28 per-attempt reservation settlement; re-passed in the 111/111 run).
- `python -m compileall -q main.py assistant gui vave_gui.py tests scripts`: exit **`0`**.
- `assistant.smoke_test.run_smoke_tests()`: **`SMOKE_OK= True`**, exit **`0`**.
- `scripts/phase3_audit.py --check`: **`CHECK OK`** (`rows=467`, `evidence={'E0': 14, 'E1': 125, 'E2': 265, 'E3': 63}`, `status={'BLOCKED BY ENVIRONMENT': 39, 'BLOCKED BY OWNER ACTION': 49, 'BROKEN': 1, 'DECOMMISSIONED': 5, 'PARTIALLY WORKING': 28, 'UNVERIFIED': 89, 'VERIFIED WORKING': 256}`, exit **`0`**).
- `git diff --check -- ':!config.json'`: exit **`0`**.
- Full isolated non-input desktop `--strict-warnings` regression gate: **`Ran 3641 tests in 1167.918s — OK (skipped=3)`**, **`GATE_EXIT=0`**, `real config unchanged: True`. Expected skips (3): `test_netflix_playback.test_real_model_chooses_between_eligible_titles_after_navigation` (live desktop gate); `test_notepad_workflow.test_a_look_alike_dialog_from_another_app_is_rejected` and `test_open_notepad_type_save_as_verifies_exact_contents` (interactive input desktop required). Prior run (`3,640/3,641`) caught `test_broad_tool_set_keeps_full_system_prompt`, fixed with the `domain_count >= 3` rule in `brain_prompts.py` before the green gate run.
- `config.json` SHA-256 after verification: **`B0BC0F15D39A5C3BEF6979AD7DB074F749B6192BB4C25AAAB1EB07F590EA0942`** (unchanged).

---

## 8. Remaining Live Verification Gaps (Phase 3H.2 / Owner-Authorized)

1. Live provider inference & tool-calling proof on current catalogs (Cloudflare Workers AI candidate discovery for newer models, Z.AI Flash availability, NVIDIA Nemotron latency/tool-calling).
2. Provider-console \$0 billing-cap confirmation (client-side `cloud_zero_cost_only` cannot replace provider-side caps).
3. Live `python -m assistant.usefulness_eval` (40 cases) and `intelligence_eval` against owner-selected models (`qwen2.5:3b` vs cloud candidates) — requires explicit owner authorization.
4. Live Ollama `idle_unload` timing and `ollama_models_dir` restart verification on Windows.
5. Note on **zero-side-effect `cloud_usage.py` import order**: `cloud_usage.py` still expects `cloud_brain` to be initialized first (callers `intelligence_eval.py` and `usefulness_eval.py` import `cloud_brain` first; full decoupling can be done later without churning patch targets).

---

## 9. Proposed Logical Commit Groups (DO NOT Commit Yet)

1. `fix(cloud): harden cloud_plan integrity, fail-closed privacy, and Neuron reservations (DEF-26/27/28)`
   - `assistant/cloud_plan.py`, `assistant/model_selection.py`, `assistant/ai_brain.py`, `assistant/cloud_brain.py`, `assistant/cloud_usage.py`
2. `perf(prompt): scope system prompt sections to offered tools and harden circuit breaker / idle unload`
   - `assistant/brain_prompts.py`, `assistant/agent_loop.py`, `assistant/reliability/circuit_breaker.py`, `assistant/idle_unload.py`
3. `feat(eval): add 100-case provider-neutral eval suite and dry-run plans (DEF-18)`
   - `assistant/intelligence_eval.py`, `assistant/usefulness_eval.py`, `assistant/cloud_setup.py`
4. `test(wp3e1): add WP-3E.1 intelligence regression suite and sync docs`
   - `tests/test_wp3e1_intelligence.py`, `tests/test_cloud_multi_provider.py`, `docs/phase3/FEATURE_HEALTH_MATRIX.md`, `docs/phase3/evidence_tracker.json`, `docs/phase3/ROOT_CAUSE_REGISTER.md`, `docs/phase3/PHASE_3_TODO.md`, `docs/phase3/WP3E1_INTELLIGENCE_ACCEPTANCE.md`

---

## 10. Recommended WP-3E.2 Starting Point (Wait for Owner Go-Ahead)

Do **NOT** start `WP-3E.2` until `WP-3E.1` is reviewed and checkpointed.
Next work package: **`WP-3E.2 — Memory, Documents & Folder Knowledge`** (9 rows: `T-005`, `T-006`, `T-067`, `T-095`, `T-098`, `V-22`, `B-17`, `B-18`, `I-13`), focusing on temp-dir ChromaDB ingest→retrieve round-trips, incremental folder index refresh, auto-refresh loop (`B-17`), and separating retrieval success from LLM generation availability (keeping owner data untouched).

---

## 11. Final Hardening, Checkpoint & Model Comparison Addendum (2026-12-26)

### A. Six Routing Failures Resolved (`94/100` → **`100/100`** + Held-Out Paraphrases)

All 6 failures in the initial routing eval were genuine structural bugs (plus secondary promotion of 4 of them to `task_type="planning"` / `gpt-oss-120b` via 2-clause `steps >= 2` or `tell_date`):

| ID | Input | Root Cause | Fix (`assistant/model_router.py`) | Held-Out Paraphrases Verified |
| --- | --- | --- | --- | --- |
| `NC03` | `"How are you doing today?"` | Bare `today` in `_LIVE_OR_PERSONAL_TARGET_RE` triggered `tell_date` → `planning` (12 tools). | Negative lookbehind `(?<!doing\s)(?<!going\s)(?<!are\syou\s)\btoday\b` + `today` in `_PURE_CHAT_TOKEN_RE`. | `"How's it going today?"`, `"Hey, how are you today?"` (keeps `"what's the weather today"` operational). |
| `NC04` | `"Thanks a lot, that helped"` | `that`/`helped` missing from `_PURE_CHAT_TOKEN_RE` (2 clauses → `planning`). | Added polite-acknowledgment tokens (`that`, `this`, `it`, `was`, `helped`, `helpful`, `worked`, `works`, `appreciate`, `lovely`, `sweet`). | `"Thanks, that was helpful"`, `"Appreciate it, thank you!"` (keeps `"thanks, now open notepad"` operational). |
| `NC06` | `"Tell me a short joke"` | `_PURE_CHAT_ANCHOR_RE` omitted optional adjectives before `joke`/`riddle`/`fun fact`. | Added optional `(?:short\|quick\|good\|funny\|clean\|simple\|new\|little)` in both anchor and token regexes. | `"Tell me a quick joke"`, `"Tell me another funny riddle"`. |
| `IE04` | `"sup?"` | `sup` existed in `_PURE_CHAT_TOKEN_RE` but was missing from `_PURE_CHAT_ANCHOR_RE`. | Added `sup` to `_PURE_CHAT_ANCHOR_RE`. | `"hey sup"`. |
| `HL06` | `"Chhod do, kuch nahi"` | `_DISMISSAL_RE` matched single dismissal clause only. | Generalized `_DISMISSAL_CLAUSE` to `1+` comma/semicolon/`and`-separated clauses. | `"rehne do, chhod do"`. |
| `NG05` | `"Forget it, skip that"` | Single-clause `_DISMISSAL_RE` + missing `skip that`. | Same multi-clause `_DISMISSAL_CLAUSE` + added `skip (?:it\|that)`. | `"Never mind, forget it"`. |

*(Three eval labels — `MP04`, `TS03`, `HC04` — were also updated to `local_only=True` to match the new owner policy below.)*

### B. Hybrid Routing & Hardware Constraint (`<= 3B` Local LLM)

- **Owner hardware constraint:** Maximum local LLM size is **3B**. Retain **`qwen2.5:3b`** as lightweight local fallback; **do NOT benchmark, load, or auto-select `qwen3:4b`, `qwen3.5:9b`, or `phi4:latest`**. Keep `moondream:latest` (1B) separate for offline vision.
- `model_selection.select_model()` now prepends `cloud:auto` ahead of `standard`/`complex_model` whenever `cloud_brain_enabled=True`, `cloud_routing_mode="auto"`, non-private, non-Tier-0, and no explicit `llm_model` pin is set — so leftover `llm_model_smart`/`llm_model_deep` settings cannot unintentionally suppress hybrid cloud routing.

### C. Workload-Aware Attempt Budgets (`assistant/cloud_brain.py`)

Previously worst-case per call was `_MAX_FALLBACK_CANDIDATES (6) × (1 + cloud_max_retries=2) = 18` HTTP calls (× `agent_max_steps=15` = `270`!).
Now a single shared `attempts_left` counter bounds retries + fallbacks combined:
- Deterministic (`tier == 0`) / `local_only_sensitive`: **`0`** hosted calls.
- Background (`workload == "background"`): **`1`** hosted call.
- Simple conversation (`tier <= 1`): **`2`** hosted calls (one-time permanent `401/403` auth rejection does not strand a healthy fallback provider on turn 1; future turns skip the rejected key immediately).
- Standard / complex (`tier >= 2`): **`3`** hosted calls; Z.AI `1305` overload skips retry when `max_attempts <= 2` so fallback runs immediately.

### D. Privacy & Personal Memory Policy (Owner Policy Update)

- Added `cloud_allow_personal_context: false` in `assistant/config_defaults.py`. Stored personal memories, file excerpts, clipboard text, OCR text, screen text, voice transcripts, and background context now default to **`local_only_sensitive=True`** — provider ZDR policy alone is **not** owner consent.
- Even if opted in (`cloud_allow_personal_context=true`), `privacy_sensitive=True` continues blocking trial-logging providers (NVIDIA NIM), and credentials/secrets/financial/medical/private notes remain **always** `local_only_sensitive=True`.
- Added `_outbound_payload_blocked()` recheck inside `cloud_brain._call_outcome()` immediately before `_post_with_headers()` so post-classification mutations release the reservation and send zero bytes.

### E. Budget Idempotency, Stale Reaper & Cross-Process Proof

- Added bounded `settled_ids` (`_MAX_SETTLED_IDS = 200`) to `cloud_usage.py`: duplicate `settle_reservation()` and `release_reservation()` after settlement are strict no-ops.
- Added `_reap_stale_reservations()` (`STALE_RESERVATION_SECONDS = 900.0`): moves abandoned crash reservations into `uncertain_neurons` + `neurons_used` (never auto-refunded!).
- Verified cross-process locking (`6` simultaneous OS subprocesses against `limit=3` → **exactly `3` `OK`, `3` `NO`**) via `tests/test_wp3e1_intelligence.py::test_cross_process_concurrent_budget_reservations`.

### F. Bounded `qwen2.5:3b` Local Synthetic Baseline (2026-12-26, NO >3B Loaded)

Metadata verified read-only (`http://127.0.0.1:11434/api/tags`, proxy bypassed): `qwen2.5:3b` (1.80 GB, 3.1B `Q4_K_M`, **eligible**), `moondream:latest` (1.62 GB, 1B, **vision separate**), `qwen3:4b` (2.33 GB, **excluded >3B**), `qwen3.5:9b` (6.14 GB, **excluded >3B**), `phi4:latest` (8.43 GB, **excluded >3B**).

| Prompt (`qwen2.5:3b`, `think=false`, `num_predict=96`) | Latency | Tokens / Speed | Observed Output Summary |
| --- | ---: | ---: | --- |
| `conv` (cold) | `11.57s` | 14 tok (`47.4 tok/s`) | `"I'm doing well, thanks for asking! How about you?"` (good) |
| `hinglish` (warm) | `0.15s` | 5 tok (`71.5 tok/s`) | `"Howza man?"` (**fail** — confirms Hinglish must use cloud) |
| `math` (warm) | `1.74s` | 96 tok (`57.5 tok/s`) | Verbose LaTeX preamble truncated before answering `80 km/h` (**weak**) |
| `coding` (`add(a, b)`, warm) | `0.25s` | 12 tok (`65.4 tok/s`) | `def add(a, b): return a + b` (simple OK) |
| `negation` (warm) | `0.23s` | 11 tok (`65.8 tok/s`) | `"Understood. I will not restart the computer."` (good) |

### G. Controlled Hosted Comparison Dry-Run (`assistant/model_comparison.py`)

Single-model pinned, zero fallback contamination, zero credentials, zero live calls:
- **Stage A:** `1` health prompt per eligible provider.
- **Stage B:** `5` identical synthetic prompts per eligible candidate (10 zero-cost hosted candidates across CF/Z.AI/NVIDIA; 8 text non-vision by default).
- **Stage C:** `15` additional synthetic prompts per selected finalist.
- Max requests (including 1 finalist/provider, non-vision): Cloudflare **`36`**, Z.AI **`26`**, NVIDIA **`26`** (synthetic non-private ONLY).
- Cloudflare max Neurons estimate: **`208.93 N`** (`190.40` Stage A+B + `18.53` Stage C finalist — **2.6% of 8,000 daily local budget**).

### H. WP-3E.2 Architecture Inventory (Read-Only, NOT Started)

Official scope: `T-005`, `T-006`, `T-067`, `T-095`, `T-098`, `V-22`, `B-17`, `B-18`, `I-13`.
Existing modules: `assistant/chat_memory.py` (135L, per-chat recall), `assistant/memory.py` (325L, ChromaDB facts + `ingest_document`/`query_document`/`prune_memories`), `assistant/notes.py` (84L, flat notes CRUD), `assistant/site_memory.py` (171L, domain memory), `assistant/folder_knowledge.py` (504L, opt-in folder indexing + QA), `assistant/knowledge_refresh.py` (235L, auto-refresh loop), `assistant/tool_schemas/knowledge.py` (121L).
Key weaknesses to address in `WP-3E.2`: `ingest_document` has zero dedicated test mentions (`DEF-10`); JSON/Chroma dual stores lack unified schema versioning (`DEF-19`); duplicate/stale fact handling lives only in `prune_memories()` (no automated staleness/source-provenance check); document retrieval vs LLM generation availability must be cleanly separated (`answer unavailable` without LLM).
