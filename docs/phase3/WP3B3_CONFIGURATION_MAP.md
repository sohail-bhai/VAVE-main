# WP-3B.3 — Configuration Lifecycle, Runtime Controls & DEF-16 Proposal

**Date:** 2026-12-25 · **Baseline:** RC2 (`5dbce90`) · **Status:** Implemented locally (uncommitted)

## 1. Configuration Precedence & Lifecycle

Effective read order (highest precedence first):

1. **Process environment overrides** (e.g., `VAVE_DISABLE_SELF_MODIFICATION=1` always disables self-modification; `0`/`false`/`no`/`off` explicitly unfreezes the process).
2. **`config.local.json`** (machine-local credentials/vault references and machine-specific keys in `LOCAL_SETTING_KEYS`; read errors now record a `local.config` validation issue instead of failing silently).
3. **`config.json`** (primary user configuration, validated via `validate_config`; corrupt primary falls back to sanitized `config.json.bak`, then defaults, recording `config_source()` and validation issues).
4. **`DEFAULT_CONFIG`** (`assistant/config_defaults.py`, deep-copied before merge).

Writes use `threading.RLock` + cross-process file lock (`assistant/filelock.py`) and atomic temp-file `os.replace`. `update_setting()` rejects unknown keys, wrong types (including Python-equal mismatched types such as `1` vs `True` or `170.0` vs `170`), and out-of-range values before saving. Backups strip credentials via `_sanitized_config_backup()`.

## 2. Compact Behaviour Map (WP-3B.3 Settings)

| Setting | Default | Persists in | Generic `update_setting` tool | Settings Transfer | Runtime Consumer & Restart Behaviour |
| --- | --- | --- | --- | --- | --- |
| `microphone_muted` | `False` | `config.json` | **Hard-denied** (use explicit mic controls) | Excluded | Immediate: checked in `speech.listen()`, `controller`, `gui/app.py`; `disable_voice_input` stops `barge_in` and pauses wake word. |
| `speech_enabled` | `True` | `config.json` | Allowed (guarded) | Transferable | Immediate: synced via `speech.set_speech_enabled()` on save and checked in `speech.speak()` directly. |
| `online_speech_allowed` | `False` | `config.json` | **Hard-denied** (owner Settings only) | Excluded | Immediate: online TTS check. |
| `microphone_index` | `-1` | `config.json` | Allowed (guarded, range `-1..1024`) | Excluded | Next listen / wake-word stream open. |
| `require_wake_phrase` | `False` | `config.json` | **Hard-denied** | Excluded | Immediate: transcript gate. |
| `self_evolution_enabled` | `True` *(pending DEF-16)* | `config.json` | **Hard-denied** | Excluded | Immediate: checked fail-closed by `self_modification_disabled()` (`DEF-20`). |
| `cloud_brain_enabled`, `cloud_zero_cost_only`, `cloud_background_allowed`, `cloud_allow_private_to_trial_providers`, `cloud_routing_mode`, `cloud_base_url` | Safe defaults (cloud off, zero-cost on) | `config.json` | **Hard-denied** | Excluded | Immediate per request. |
| `api_require_auth`, `api_trust_localhost`, `api_host`, `api_port`, `api_cors_origins`, `api_sse_query_token`, `api_tls_enabled`, `device_token_ttl_seconds`, `agent_token_ttl_seconds` | Secure defaults | `config.json` | **Hard-denied** | Excluded | Restart required for bind/TLS changes; auth/TTL immediate on next request. |
| `safety.*`, `overwatch.*` | Safe defaults | `config.json` | **Hard-denied** | Excluded | Immediate. |
| `LOCAL_SETTING_KEYS` / `SECRET_KEYS` / `is_secret_key()` | `""` / `{}` | `config.local.json` (vault refs) | **Hard-denied** | Excluded | Immediate. |
| `voice_rate`, `voice_volume`, `conversation_style`, `humour_enabled`, `user_name`, `assistant_name` | See `config_defaults.py` | `config.json` | Allowed (validated) | Transferable | Immediate. |

## 3. Four Independent Voice / Speech Runtime States

| `microphone_muted` | `speech_enabled` | Behaviour |
| --- | --- | --- |
| `False` | `True` | Normal voice interaction (listens + speaks). |
| `False` | `False` | Listens and replies in text only (no audio playback). |
| `True` | `True` | Does not open mic; accepts text input and speaks replies. |
| `True` | `False` | Full text-only mode (no mic capture, no audio playback). |

Toggles are idempotent, never auto-start microphone capture on enable, cancel active/queued speech on disable, and report `"I couldn't save that setting. Your previous preference is unchanged."` if persistence fails.

## 4. DEF-20 — Fail-Closed Self-Evolution Gate

`assistant/self_evolution/auto_implementer.py::self_modification_disabled()` now fails closed on:
- `VAVE_DISABLE_SELF_MODIFICATION` truthy (`1`/`true`/`yes`/`on`) — always wins over config.
- Missing `config.json` (checked before `load_config()` so checking never auto-creates a file).
- Malformed JSON, permission error, or any exception while reading config.
- Non-primary `config_source()` (backup or default fallback).
- Validation issues on `config`, `local.config`, or `self_evolution_enabled`.
- Omitted `self_evolution_enabled` key in raw `config.json`.
- Any non-boolean value (`None`, `"true"`, `1`, `0`, `[]`, `{}`) or explicit `False`.

`VAVE_DISABLE_SELF_MODIFICATION=0` (`false`/`no`/`off`) remains the documented explicit process-level override. Enabling `self_evolution_enabled` never grants per-gap approval (`gap.status == "approved"` is still required).

## 5. DEF-16 — Owner Decision Pending (`DEF16_PROPOSED_DEFAULT.patch`)

`DEFAULT_CONFIG["self_evolution_enabled"]` remains `True` in source pending explicit owner approval. The isolated 1-line proposal is stored at [DEF16_PROPOSED_DEFAULT.patch](DEF16_PROPOSED_DEFAULT.patch).

**Compatibility implications if applied:**
- **Fresh installations:** Self-modification starts disabled (explicit opt-in required).
- **Existing profiles with explicit `true`/`false`:** Unchanged (owner's `config.json` is never rewritten).
- **Existing profiles omitting the key:** Already disabled under `DEF-20` fail-closed semantics; `DEF-16` aligns the default table with that posture.
- **Environment overrides:** `VAVE_DISABLE_SELF_MODIFICATION=1` still wins; `=0` still explicitly unfreezes a process.
- **Settings import:** `self_evolution_enabled` is excluded from transfer bundles so imports cannot silently enable self-modification.
- **Existing tests:** `tests/test_self_evolution.py` runs against an isolated state root whose generated default config would flip to `False`; those 6 unit tests that expect an enabled gate should set `VAVE_DISABLE_SELF_MODIFICATION=0` or patch `self_evolution_enabled=True` in the same commit that applies `DEF-16`.

## 6. Owner-Assisted Live Verification (Deferred to Phase 3H)

Automated tests use mocked audio, isolated state, and dummy SDL output. Still requiring live owner verification:
- Physical microphone mute/unmute preventing OS capture indicator.
- Audible cancellation latency when interrupting live TTS playback.
- Multi-restart persistence on the real desktop GUI.
- Interactive voice recognition of natural toggle phrases in room noise.
