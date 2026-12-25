# VAVE Cloud Intelligence Release Candidate — 2026-12-23

Status: **Stabilised release candidate** (cloud routing remains **disabled by default**: `cloud_brain_enabled: false`, `cloud_zero_cost_only: true`).

> **Checkpoint clarification.** RC1 at `1de1563` had 3,313 tests in the clean checkout. The 3,326 result below includes 13 tests in the then-untracked `tests/test_phase3_audit.py`. Both prior runs reported three skips. Neither count is the current ALINA gate. See the [working report](ALINA_REPORT.md).

## 1. Scope & Baseline

- Worktree: `E:/deepai/Desktop/home/worktrees/JarvisAssistant_V1_2_Config/t3-dc591636`
- Branch / HEAD: `deepai-code/stabilization-baseline` @ `5ab6358`
- Runtime config: `config.json` unchanged (SHA-256 `b0bc0f15d39a5c3bef6979ad7db074f749b6192bb4c25aaab1eb07f590ea0942`); `config.local.json`, `config.local.json.lock`, and `data/cloud_usage.json` remain gitignored.
- Providers: Cloudflare Workers AI, Z.AI, NVIDIA NIM, and local Ollama (no new providers added).

## 2. Root Causes Fixed

1. **Test environment contamination** (`scripts/phase3_audit.py`): `_prepare_env()` leaked `VAVE_DISABLE_SELF_MODIFICATION=1`, `VAVE_STATE_ROOT`, and `sys.dont_write_bytecode=True` into later tests (`tests/test_self_evolution.py`: 7 FAIL + 1 ERROR when run after `tests/test_phase3_audit.py`). Replaced with `_audit_env()` context manager that preserves externally supplied values and restores caller state even on exception; added 4 regression tests in `tests/test_phase3_audit.py`.
2. **Conversation & tool over-offering** (`assistant/model_router.py`, `assistant/tool_registry.py`, `assistant/brain_prompts.py`, `assistant/agent_loop.py`):
   - Added structural `classify_conversation_mode()` returning `pure_chat`, `meta_explanation`, `negated_action`, `session_recall`, or `operational` (preserving `mixed_floor`, operational verbs, live/personal/file targets, `"do not let me forget..."` reminders, and affirmative pivots like `"Don't close Chrome, open Edge instead"`).
   - `select_tools()` returns `[]` for non-empty `pure_chat`, `meta_explanation`, `negated_action`, and `session_recall` requests (keeping `select_tools("")` backwards compatible).
   - `get_system_prompt_for_tools([])` serves a 434-char `_NO_TOOLS_SYSTEM_PROMPT` instead of the 8,475-char desktop/browser/GitLab prompt; `agent_loop` applies it on outgoing copies without mutating `conversation_history[0]`, skips tool-nudging when no tools are offered, and retries once in plain text if a model returns an empty/tool-only response on a no-tools turn.
   - `skip_memory_for()` reuses `classify_conversation_mode()` to skip ChromaDB RAG lookup on `pure_chat`, `meta_explanation`, and `negated_action`.
3. **NVIDIA Nemotron fallback reasoning overhead** (`assistant/cloud_brain.py`): Added `chat_template_kwargs: {"enable_thinking": False}` on short non-tool NVIDIA Nemotron chat calls (`max_tokens <= 1024 and not offered`), preserving reasoning for tool-calling and large-output requests.
4. **Error-log secret redaction** (`assistant/cloud_brain.py`, `assistant/ai_brain.py`): Routed transport and unexpected non-HTTP exception messages through `_sanitize_error_text()` before logging or persisting `error_detail`.

## 3. Provider & Model Portfolio

| Workload | Target |
| --- | --- |
| Exact desktop commands (Tier 0) | Deterministic fast paths / local `qwen2.5:3b` |
| Lightweight chat (Tier 1) | Cloudflare `@cf/ibm-granite/granite-4.0-h-micro` |
| General reasoning / explanations (Tier 2) | Cloudflare `@cf/openai/gpt-oss-20b` |
| Tool calling & planning | Cloudflare `@cf/openai/gpt-oss-120b` |
| Coding | Cloudflare `@cf/openai/gpt-oss-120b` → Z.AI `glm-4.7-flash` |
| Vision (Tier 4, `privacy_sensitive=True`) | Cloudflare `@cf/meta/llama-4-scout-17b-16e-instruct` (NVIDIA excluded) |
| Non-private fallback capacity | NVIDIA `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` |
| Sensitive text / memories / tool results | Local Ollama only (`local_only_sensitive=True`) |

## 4. Privacy & Budget Rules

- `cloud_zero_cost_only`: `True` (blocks paid and unverified model IDs locally; provider console billing caps remain mandatory for guaranteed \$0 spend).
- `cloud_background_allowed`: `False` (`routine`/`overwatch` origins blocked in both `complete()` and `look()`).
- `cloud_allow_private_to_trial_providers`: `False` (NVIDIA trial tier excluded from screenshots, permanent memories, and sensitive requests).
- `local_only_sensitive=True`: Sensitive markers across instruction, conversation history, retrieved memories, and tool results stay on local Ollama across primary, retry, and fallback.
- `cloud_plan.plan()` passes `select_cloud_options()` and `call_context.get_origin()` and returns `[]` for sensitive prompts.
- Retries (`attempt > 0`) reserve quota via `_reserve_one()`, concurrent reservations are lock-protected, Cloudflare Neurons and `reasoning_tokens` persist atomically to `data/cloud_usage.json`, UTC vs local daily resets stay independent, and HTTP `410` permanently retires models without retrying.

## 5. Before-and-After Performance (Live Synthetic Probes)

Executed in an isolated temp `VAVE_DATA_DIR` with real vault keys (`config.json` unchanged, zero side-effecting tools):

| Prompt | Before | After | Delta |
| --- | --- | --- | --- |
| `"Say hi briefly"` | 12 tools, 1,341 in / 34 out, 4.25s, 2.418 N, spurious tool call / empty reply | 0 tools, 102 in / 3 out, 0.93s API (2.07s loop), 0.188 N, `"Hi!"` | -92.4% in tokens, -92.2% N, -78.1% API latency |
| `"Compare SSD vs HDD in two short points"` | 12 tools, 862 in / 83 out, 1.03s, 17.937 N | 0 tools, 160 in / 98 out, 1.26s API (1.29s loop), 5.582 N | -81.4% in tokens, -68.9% N |
| `"Don't open Chrome"` | 12 tools (`tier=0 desktop`), ~3,371 est tokens | 0 tools, 244 in / 16 out, 1.26s, 0.540 N, acknowledged | No desktop tool exposed |
| `"Explain how to restart Windows"` | 12 tools (`restart_laptop`), ~3,336 est tokens | 0 tools, 157 in / 302 out, 2.03s, 11.091 N | `restart_laptop` not exposed |
| NVIDIA live fallback (injected CF `401` + Z.AI `1305` + real backoff) | 10.07s, 24 in / 251 out (245 reasoning tokens) | 1.37s total (0.63s API + 0.74s backoff), 24 in / 6 out (0 reasoning tokens) | -86.4% total latency, -97.6% output tokens |

Note: Earlier standalone NVIDIA Nemotron probes returned empty `content: ""` at `max_tokens=128` under both default (`1.88s`, 128 reasoning tokens) and `reasoning_effort: "low"` (`1.53s`, 128 reasoning tokens), whereas `chat_template_kwargs: {"enable_thinking": False}` returned valid text in `0.58s` with `0` reasoning tokens.

## 6. Verification Evidence

- Test-order isolation: `test_phase3_audit` + `test_self_evolution` forward `43/43 OK` (`FWD_EXIT=0`) and reverse `43/43 OK` (`REV_EXIT=0`).
- Behavioural acceptance (`tests/test_cloud_behavioural_eval.py`): **61 / 61** synthetic cases pass offline (`python -m tests.test_cloud_behavioural_eval --report`).
- Targeted security, secrets, config-contract & doctor suites: **177 / 177 OK**.
- Targeted cloud acceptance (`tests/test_cloud_acceptance.py`): **15 / 15 OK**.
- Compile check (`compileall -q main.py assistant gui vave_gui.py tests scripts`): exit `0`.
- Isolated smoke test (`main.py --smoke-test`): **11 / 11 OK** (exit `0`).
- Full regression gate (`scripts/run_tests.py --strict-warnings`, 240 modules): **3,326 tests, OK (skipped=3)**, `real config unchanged: True`, exit `0`.
  - Skipped (3, environment-gated): `test_netflix_playback.test_real_model_chooses_between_eligible_titles_after_navigation` (live desktop gate); `test_notepad_workflow.test_a_look_alike_dialog_from_another_app_is_rejected` and `test_open_notepad_type_save_as_verifies_exact_contents` (interactive input desktop required).

## 7. Known Limitations

- Client-side `cloud_zero_cost_only` cannot replace provider-side \$0 billing caps.
- Z.AI free Flash models (`glm-4.7-flash`, `glm-4.6v-flash`) experience intermittent provider overload (`429/1305`); Cloudflare remains primary and Z.AI acts as failover.
- `tool_registry.select_tools()` still offers `mixed_floor` (12 tools) on genuinely ambiguous operational requests (by design) and on empty string `""` (backwards compatibility pinned by `test_command_routing`).
- Live desktop/GUI end-to-end verification (real microphone, real Notepad, real mobile pairing) and owner-side credential rotation remain separate from automated verification.
- Pre-existing `F-07` release blocker documented in `docs/foundation/` remains unaffected by cloud integration.

## 8. Credential Setup, Activation & Rollback

- Credential onboarding (hidden interactive prompt, never in CLI args or chat):
  ```powershell
  python -m assistant.cloud_setup --provider cloudflare
  python -m assistant.cloud_setup --provider zai
  python -m assistant.cloud_setup --provider nvidia
  python -m assistant.cloud_brain --test
  python -m assistant.cloud_setup --discover-models
  ```
- Opt-in activation (`Settings > Free cloud brain` or `config.json`):
  - `cloud_brain_enabled`: `true`
  - `cloud_provider`: `"cloudflare"`
  - `cloud_routing_mode`: `"auto"`
  - Keep `cloud_zero_cost_only: true`, `cloud_allow_private_to_trial_providers: false`, `cloud_background_allowed: false`.
- Instant rollback: set `cloud_brain_enabled: false` (or `cloud_routing_mode: "local_only"`).
