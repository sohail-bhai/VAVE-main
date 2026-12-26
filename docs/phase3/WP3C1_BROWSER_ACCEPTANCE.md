# WP-3C.1 — Browser & Web Access Reliability Report

**Date:** 2026-12-26  
**Base checkpoint:** `origin/feature/alina-core-stabilization-rc3` @ `6d483441bc37ceab1e8e5123a8569732e3b9f9ef`  
**Work state:** Implemented & verified locally (uncommitted per instructions; `config.json` untouched)  
**Scope:** 21 feature IDs (`T-008`..`T-021`, `T-097`, `T-112`, `T-114`, `T-115`, `V-33`, `B-07`, `I-10`), `DEF-08`, `DEF-10`, `DEF-07`  
**Owner actions / blockers:** `F-07` remains **open**; public-page live Chromium verification remains in Phase 3H.2/3H.3.

## 1. Confirmed Defects & Fixes

1. **Silent first-match / empty-target resolution (`DEF-08`):** `BrowserSession.find()` now rejects empty targets, checks a bounded page-scoped snapshot (`MAX_SCAN_ELEMENTS=400`, default discovery window `MAX_ELEMENTS=60`), matches exact index / `#N` / exact label / visible text / context / unique partial, and raises `AmbiguousElementError` with structured candidates instead of guessing. Verifies handle connectedness, visibility, and enabled state (`StaleElementError` / `TargetNotActionableError`).
2. **Silent element truncation:** `elements(refresh, query, offset, limit)` tracks `_last_discovery_meta` (`total`, `returned`, `offset`, `limit`, `truncated`, `remaining`, `scan_capped`) and `actions.browser_elements()` exposes optional `query`, `offset`, `limit` with pagination hints. Cache is scoped to `(id(page), url, _page_epoch)`.
3. **Unsafe click fallbacks removed:** Removed automatic `force=True` and JS `el.click()` fallbacks in `click()`. Timeouts raise uncertain `TimeoutError` without retrying; detached/obscured errors raise typed exceptions. Event-based `context.on("page", ...)` handles `<a target="_blank">` / popup tabs reliably.
4. **Rich form interaction (`T-012`):** `_fill_control()` now supports text, textarea, contenteditable, `<select>` (verified selection), checkbox/ARIA switch (verified checked state), radio (verified), date/number/email/url (HTML5 validity check), and restricted local `<input type="file">` (refuses protected credential paths via `guard.is_protected_read_path`). `fill_form()` never auto-submits, reports partial completion (`PartialFormError`), and refuses sensitive fields (`password`, `autocomplete="cc-csc"`, `cvv`, `api key`, etc.).
5. **Tab / closed-page recovery:** `_ensure_active_page()` recovers cleanly to a remaining live tab when a tab is closed externally; `tabs()` and `switch_tab()` filter out closed pages.
6. **Worker cancellation & recovery (`B-07`):** `_BrowserThread.call()` polls `call_context.check_cancelled()` in bounded slices so queued/waiting requests cancel without executing or breaking unrelated calls; polling loops (`wait_for_content`, `wait_until_signed_in`) check cancellation and `_stop`; stateless worker timeouts recover cleanly.
7. **URL & TLS security:** `_validate_browser_url()` enforces `http://`/`https://` only (catching scheme-colon forms like `javascript:alert(1)`, `data:...`, `vbscript:...` **before** prepending `https://`) and blocks metadata hosts/IPs (`169.254.169.254`, `100.100.100.200`, `metadata.google.internal`). `ignore_https_errors=False` is set explicitly on persistent & new contexts.
8. **Login detection false positives:** `looks_like_login()` requires a visible `input[type=password]`, an explicit MFA/verification gate, or a login-scoped URL/title/heading paired with a credential form or short auth-gate page — ignoring normal pages with `"Sign in"` header links or hidden password inputs.
9. **Site memory hardening (`T-097`):** `SiteMemory.domain_of()` rejects non-HTTP schemes and strips credentials; `remember()` rejects credential-like notes; `as_hint()` frames stored notes explicitly as advisory data, never instructions or authority.
10. **Search wrappers (`T-112`, `T-115`):** `tool_registry.search_google()` and `search_youtube()` now report `webbrowser.open()` failures/False honestly.

## 2. Direct Test Coverage (All 14 Browser Tools + Search/Worker)

| Tool / Component | Test Coverage | Status |
|---|---|---|
| `browse` (`T-008`) | `test_browser`, `test_web_probes` (10/10), `test_wp3c1_browser_reliability` | Automated fixture OK; live public page pending 3H |
| `browser_ask_site` (`T-009`) | `test_browser`, `test_wp3c1_browser_reliability` | Automated fixture OK; live site pending 3H |
| `browser_click` (`T-010`) | `test_browser`, `test_web_probes`, `test_wp3c1_browser_reliability` (ambiguity, obscured, deep #72, new tab) | Automated fixture OK |
| `browser_elements` (`T-011`) | `test_browser`, `test_web_probes`, `test_wp3c1_browser_reliability` (>60 truncation, offset, query) | Automated fixture OK |
| `browser_fill_form` (`T-012`) | `test_browser`, `test_web_probes`, `test_wp3c1_browser_reliability` (select, checkbox, radio, date, number, file, protected file, partial failure) | Automated fixture OK |
| `browser_new_tab` (`T-013`) | `test_browser`, `test_wp3c1_browser_reliability` | Automated fixture OK |
| `browser_press` (`T-014`) | `test_wp3c1_browser_reliability::test_browser_press_direct_behaviour` (real DOM `keydown` check) | Automated fixture OK (was `DEF-10` E1!) |
| `browser_read` (`T-015`) | `test_browser`, `test_wp3c1_browser_reliability` | Automated fixture OK |
| `browser_screenshot` (`T-016`) | `test_browser`, `test_wp3c1_browser_reliability` | Automated fixture OK |
| `browser_switch_tab` (`T-017`) | `test_browser`, `test_wp3c1_browser_reliability` | Automated fixture OK |
| `browser_tabs` (`T-018`) | `test_browser`, `test_wp3c1_browser_reliability` | Automated fixture OK |
| `browser_type` (`T-019`) | `test_browser`, `test_web_probes`, `test_wp3c1_browser_reliability` (sensitive CVV/password refusal) | Automated fixture OK |
| `browser_wait_for` (`T-020`) | `test_browser`, `test_web_probes`, `test_wp3c1_browser_reliability` | Automated fixture OK |
| `browser_wait_for_login` (`T-021`) | `test_browser`, `test_wp3c1_browser_reliability` (normal link vs auth gate) | Automated fixture OK |
| `remember_about_site` (`T-097`) | `test_browser`, `test_wp3c1_browser_reliability` (domain scope, secret reject, advisory framing) | Automated fixture OK |
| `search_google` (`T-112`) | `test_wp3c1_browser_reliability::SearchToolWrapperTests` | Automated mock OK |
| `search_web` (`T-114`) | `test_wp3c1_browser_reliability::SearchToolWrapperTests` | Automated mock OK |
| `search_youtube` (`T-115`) | `test_wp3c1_browser_reliability::SearchToolWrapperTests` | Automated mock OK |
| Web interact (`V-33`) | `test_workflow_execution_fixes` | Automated OK |
| `_BrowserThread` (`B-07`) | `test_wp3c1_browser_reliability::WorkerLifecycleAndCancellationTests` | Automated OK |
| Chromium session (`I-10`) | Real isolated headless Chromium (`test_browser`, `test_web_probes` 10/10, `test_wp3c1_browser_reliability`) | Automated local OK; public HTTPS pending 3H |

## 3. Measured Discovery Efficiency (75-Element Chromium Fixture)

| Representation | Size | Est. Tokens | Before (per-handle IPC) | After (batch JS evaluate) |
|---|---:|---:|---:|---:|
| Raw HTML (`/many`) | `7,609 B` | ~`1,902` | — | — |
| Default 60-element window (with truncation notice) | `1,814 B` | ~`453` (`-76.2%`) | `2,245.6 ms` | **`44.5 ms` (`50.5×` faster)** |
| Filtered `browser_elements(query="Item 72")` (cached) | **`62 B`** | ~**`15`** (`-96.6%` vs window, `-99.2%` vs HTML) | `0.1 ms` | **`0.2 ms`** |
| `browse()` navigation (warm profile) | — | — | `3,018.7 ms` | **`697.1 ms` (`4.3×` faster)** |

Additional final-review hardening:
- `agent_tools._result_ok()` now reads `.action_result` / `ActionResult` / dicts directly so `BrowserToolText` failures never become `ok=True` in `agent_loop.py`.
- Incomplete discovery (`_scan_capped` on pages `> 400` interactive elements) runs a full-DOM duplicate count before accepting a single match, preventing false uniqueness.
- `_verify_handle_live()` detects in-place semantic label mutations on buttons/links (`StaleElementError`).

## 4. Cross-System Reliability Addendum (`DEF-21`..`DEF-29`)

Fixed and verified in current working tree (reproduced RED before fix, GREEN after):
- **`DEF-21` (P1, `execution_result.py`):** `_from_dict()` rejects negative `status` (`failed`/`failure`/`error`/`errored`) ahead of `ok` and strictly parses boolean/string `ok` values (malformed → `UNCERTAIN`).
- **`DEF-22` (P1, `browser/actions.py` + `execution_result.py`):** `BrowserToolText(str)` carries canonical `.action_result: ActionResult` directly from `_guarded()` / `browser_type()` / `browser_wait_for_login()` / `browser_ask_site()` with zero error-prefix hacks.
- **`DEF-23` (P1, `guard.py`):** `guard.call()` evaluates `_record_action()` before appending the audit event so returned failures emit `tool_call_error`/`tool_call_denied`/`tool_call_cancelled`/`tool_call_uncertain`/`tool_call_pending_approval` instead of `tool_call_success`.
- **`DEF-24` (P1, `execution_result.py`):** `_redact_text()` fails closed to `"[redacted: redaction failed]"` instead of returning unsanitized input on exception.
- **`DEF-25` (P2, `command_chain.py`):** `split_chain()` respects quotes, escapes, and `;` inside paths so `Type "first then second" into Notes` and `Search for "cats; dogs"` stay single literal commands.
- **`WP-3C.1` 3C/3D:** Added `call_context.check_cancelled()` immediately before `handle.press("Enter")` after `handle.fill()`, and prevented `browser_ask_site()` from reporting `"Asked on..."` when input was refused, unsubmitted, or page content did not change.

Deferred cross-system findings registered in [ROOT_CAUSE_REGISTER.md](ROOT_CAUSE_REGISTER.md):
- **`DEF-26` (P1, `WP-3E.1`):** `assistant/cloud_plan.py` `execute()`/`parse()` failure & prerequisite handling.
- **`DEF-27` (P1, `WP-3E.1`):** `assistant/ai_brain.py:433-447` sensitivity check failing open on exception.
- **`DEF-28` (P2, `WP-3E.1`, source-inspection risk):** `assistant/cloud_usage.py` Cloudflare Neuron budget reservation under concurrency/retries/restarts.
- **`DEF-29` (P2, `WP-3E.4`):** `assistant/control/executor.py:621-640` `fb_effects` ambiguity handling on fallback failures.

## 5. Remaining Live Verification (Phase 3H.2 / 3H.3)

- Real public HTTPS sites (certificate chain, redirects, bot/login flows, SPA hydration) in an owner-authorized isolated profile.
- Real interactive sign-in handoff (`browser_wait_for_login`) on a real provider.
- Live `search_web` network fetch (external DuckDuckGo / Wikipedia responses).
- No owner browser profiles, personal accounts, or credentials were touched.
