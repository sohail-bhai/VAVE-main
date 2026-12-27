# ALINA — WP-3F.2 Developer, Smart-Home & Generic REST Acceptance Report

- **Date:** 2026-12-27
- **Branch:** `feature/alina-wp3f2-integrations` (branched from preserved RC6 closure checkpoint `8582d8c6cb4520456b5b04d0a742750cb57f94be`)
- **Owner `config.json` SHA-256:** `B0BC0F15D39A5C3BEF6979AD7DB074F749B6192BB4C25AAAB1EB07F590EA0942` (verified unchanged)
- **Constraints Honoured:** Local text LLM `<=3B` (`qwen2.5:3b` only), zero-cost cloud policy (disabled until manually enabled), self-evolution disabled by default, `F-07` open, zero live GitHub/GitLab/Home Assistant/REST/CLI/weather network calls, no merge to `main`, no release tag.

## 1. Completed Items (`3F.2-01` .. `3F.2-08`)

| Item | Status | Implementation Summary |
|---|---|---|
| `3F.2-01` | **DONE** | `assistant/web_api.py`: added `MAX_RESPONSE_BYTES=262_144`, `read_bounded()`, verified `ssl.create_default_context()` (`check_hostname=True`, `CERT_REQUIRED`), `check_cancelled()` before open & on redirects, `bounded_timeout()`, `sanitize_http_error()` in `call()`, and switched `call()` from `_open()` to `open_checked()`. |
| `3F.2-02` | **DONE** | Adopted `read_bounded()`, `Cancelled` re-raise, `uncertain` on mutating-method timeouts (no auto-retry), and sanitized error details across `github_agent.py`, `gitlab_agent.py`, `home.py`, and `remote.py` (`DEF-05`). Preserved owner-configured LAN Home Assistant and self-hosted GitLab workflows via `allow_private=True` + `allowed_hosts` (metadata addresses remain refused). |
| `3F.2-03` | **DONE** | Loopback `ThreadingHTTPServer` redirect policy tests in `tests/test_redirect_credentials.py` and `tests/test_wp3f2_integrations.py` (same-origin auth preservation, cross-origin refusal, port mismatch refusal, HTTPS→HTTP downgrade refusal, redirect-loop bound, cancellation, oversized response rejection, verified TLS context). |
| `3F.2-04` | **DONE** | Fake-server workflow tests for Home Assistant, RemoteControlPlane, GitHub, and GitLab covering reads, 401/403 sanitized errors, 429 rate limiting, mutating timeout (`uncertain`, call count = `1`), cancellation, and bounded reads. |
| `3F.2-05` | **DONE** | `assistant/system_tasks.py::get_weather()` (`T-054`): validates and URL-encodes city input, respects cancellation and `bounded_timeout(5)`, handles 404/non-200/timeout/malformed JSON/incomplete fields, flags stale `observed_at` (>6h), sanitizes error text, and never invents weather data. |
| `3F.2-06` | **DONE** | `assistant/integrations/{openclaw,opencode,antigravity}.py`: explicit `status` values (`not_installed`, `needs_auth`, `unsupported`, `empty_output`, `cancelled`, `timeout`+`uncertain=True`, `failed`, `success`, `dry_run`), `bounded_timeout()` consistently applied (including `openclaw.py`), and `secret_redaction.sanitize_text()` on stderr/stdout. |
| `3F.2-07` | **DEFERRED (WP-3H.2)** | Owner-gated supervised live read-only verification for GitHub, GitLab, Home Assistant, REST, weather, and external coding CLIs remains deferred to `WP-3H.2`. Mocked evidence is NOT elevated to live verification. |
| `3F.2-08` | **DONE** | Updated `PHASE_3_TODO.md`, `WP3F2_INTEGRATIONS_ACCEPTANCE.md`, and `OVERNIGHT_PROGRESS.md`. Clean detached-worktree gate recorded below after completion. |

## 2. Verification Evidence
- **RC6 Closure checkpoint (`8582d8c6cb4520456b5b04d0a742750cb57f94be`):** Clean detached-worktree gate `3,747` tests `OK (skipped=3)` in `1255.471s`, `GATE_EXIT=0`, `compileall=0`, `smoke=11/11`, `capability_sheet=current`, `phase3_audit=CHECK OK`, `CFG_UNCHANGED=True`, `SENTINEL_HASH_MATCH=True`, `0` secret hits.
- **WP-3F.2 clean detached-worktree gate (`163d302bd172dca420c0a6e9fb519c243bab2bca`, `E:\tmp` isolation, proxy cleared):**
  - `python -m compileall -q main.py assistant gui vave_gui.py`: exit `0`
  - `python main.py --smoke-test`: `11/11 passed.` (exit `0`)
  - `python -m assistant.capability_sheet --check`: `current` (exit `0`)
  - `python scripts/phase3_audit.py --check`: `CHECK OK` (`rows=467`, `E0=14, E1=124, E2=266, E3=63`, `VERIFIED WORKING=256`, `PARTIALLY WORKING=31`, `UNVERIFIED=86`, `BLOCKED BY OWNER ACTION=49`, `BLOCKED BY ENVIRONMENT=39`, `DECOMMISSIONED=5`, `BROKEN=1`; exit `0`)
  - `python scripts/run_tests.py --strict-warnings`: `276` modules, **`Ran 3755 tests in 1173.983s`**, **`OK (skipped=3)`** (exit `0`)
  - Isolation & config: `real config unchanged: True`, `SENTINEL_HASH_MATCH=True`, zero unexpected `added`/`modified`/`deleted` files in `data/` (only allow-listed `startup.json`).
  - Secret scan (`8582d8c..163d302`): `3` commits, `13` unique files, `0` forbidden paths, `0` secret hits.

## 3. Required Future Owner-Gated Live Tests (`WP-3H.2`)
1. GitHub/GitLab read-only issue list with vault-stored `github_token`/`gitlab_token` (no merge/push).
2. Home Assistant read-only `list_home_devices()` against owner LAN URL (no device actuation without approval).
3. Live `get_weather("London")` check against `wttr.in` (verify network reachability and formatting).
4. Optional OpenClaw/OpenCode/Antigravity `--help`/status check if installed locally.

## 4. Official Next Work Package (`WP-3F.3`, Not Started)
From `docs/phase3/PHASE_3_TODO.md`:
- `WP-3F.3 — Channels, Notifications, Briefs & Reminders` (`DEF-12`): webhook signature validation, `MessageSid`/event-id idempotency store, async WhatsApp inbound ack + queue (`2H-14`), reminder parse/add/due/fire tests + local command/GUI exposure, brief push loop + ntfy/Web Push fake-transport tests (`T-087`).
