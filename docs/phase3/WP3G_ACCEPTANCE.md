# WP-3G Acceptance — Desktop GUI, Local API, Mobile/PWA, MCP & Hygiene

## Status
Offline/automated scope complete on branch `feature/alina-wp3g-api-mcp-hygiene`.
Owner-dependent live checks (`3G.1-05`, `3G.2-05`, `3G.3-05`, `3G.4-05`) remain deferred to `WP-3H.2` / `WP-3H.3`.

## Completed items

### WP-3G.1 — Desktop GUI (headless)
- Existing headless suites green: `test_gui_contracts`, `test_gui_headless_approvals`, `test_gui_tasks`, `test_gui_wizard`, `test_gui_journal` (part of `227/227 OK`), `test_gui_cloud_layout` (`6/6 OK` inside `14/14 OK`).
- **`G-21` System Log redaction hardened:** `gui/redaction.py::redact()` now delegates first to `assistant.secret_redaction.sanitize_text(..., placeholder=REDACTED)` (redacting numeric JSON PINs, quoted credentials with spaces, and multiline PEM private keys), applies existing defense-in-depth patterns, and fails closed to `REDACTED` if sanitization raises.
- Regression coverage: `tests/test_wp3g_wp3h1.py::GuiRedactionHardeningTests`.
- Deferred to `WP-3H.3`: `3G.1-05` owner visual walkthrough on live profile.

### WP-3G.2 — Local API & Auth (`DEF-17`)
- Existing suites green: `test_api`, `test_api_auth`, `test_api_hardening`, `test_api_route_surface` (all 117 live endpoints + WS pinned and checked).
- **`DEF-17` resolved:** `/docs`, `/redoc`, `/openapi.json`, and `/docs/*` remain in pinned `OPEN_PATHS` for compatibility, while `authenticate_and_limit()` in `assistant/api/app.py` now:
  - allows unauthenticated docs only from trusted loopback callers when `api_docs_enabled` is `True` (default added to `assistant/config_defaults.py`),
  - returns `401` to unauthenticated non-loopback callers (and `200` with a valid paired device token),
  - returns `404` when `api_docs_enabled` is `False` (even on loopback).
- Regression coverage: `tests/test_wp3g_wp3h1.py::ApiDocsExposureTests`.
- Deferred to `WP-3H.2`: `3G.2-05` owner second-device / Tailscale live auth check.

### WP-3G.3 — Mobile PWA & React Native Companion (`DEF-14`)
- Existing PWA suite green: `tests/test_mobile_pwa.py` (`8/8 OK`, covering shell files, manifest, service worker no-API-cache, pairing, goal lifecycle, preview/approval/artifact).
- **`3G.3-01` (`TELEGRAM_PARITY` §3 gaps 1–8 checklist — tracked, NOT implemented in this hygiene pass):**
  1. [ ] Remote screen control (`/tap`/`/scroll`) client flow (owner UX/safety decision).
  2. [ ] Photo -> vision analysis from phone.
  3. [ ] Voice-note transcription -> command from phone.
  4. [ ] Family/guest (non-owner) remote roles (by-design difference; owner decision required).
  5. [ ] In-app reminder list/cancel/management UI.
  6. [ ] Mobile gap-approval (`approve_gap`) UI wiring.
  7. [ ] RN emergency-stop surface verification (PWA already verified).
  8. [ ] Digest/policy/quiet-hours first-class phone controls.
- Deferred to `WP-3H.2`: `3G.3-05` owner phone/TLS/push check; RN native build/kill test requires Node/Android toolchain on owner device.

### WP-3G.4 — MCP, Remote Host, Distribution & Utilities (`DEF-18`)
- Existing suites green: `test_mcp_server`, `test_mcp_limits`, `test_remote_host_startup`, `test_release_notes` (part of `227/227 OK`).
- **`DEF-18` documentation drift corrected:**
  - `AGENTS.md`: `57` -> `142` registered LLM tools (`144` capability mappings), `33` -> `40` `usefulness_eval` cases, decommissioned `assistant/telegram_sync.py` note updated per ADR-0006.
  - `scripts/tool_usage_report.py`: docstring `138 entries / 49 capabilities` -> `142 entries / 144 capability mappings`.
  - `README.md`: qualified aspirational "Helper Mesh" / "Cross-Device Fabric" / "LangGraph/CrewAI" claims to match actual native/HTTP/MCP/CLI adapter implementation.
- Deferred to `WP-3H.2`: `3G.4-05` external MCP host + Tailscale live check.

## Limitations
- Offline tests only; no live desktop UI walkthrough, real phone TLS/push, or external MCP host execution performed.
- Telegram remains decommissioned (ADR-0006); `F-07` remains open.
