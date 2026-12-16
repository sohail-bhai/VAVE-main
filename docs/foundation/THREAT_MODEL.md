# Threat Model (Phase 2A)

Scope: local-first desktop assistant that can act on the host (files,
shell, GUI, browser, accounts) on behalf of voice, GUI, phone (app/PWA/SMS/WhatsApp),
MCP clients, and LLM-driven sub-agents. Baseline commit `0697630`.
Controls below are code-verified; residual risks become TECHNICAL_DEBT
findings (F-##) — nothing here is aspirational.

## 1. Assets

| Asset | Where | Why it matters |
|---|---|---|
| Host integrity (files, processes, desktop) | tools via guard | wrong action = data loss/damage |
| Vault key + secrets | `data/secret.key`, `control.db` | decrypts every stored credential |
| Plaintext API keys | `config.json` (Twilio/WhatsApp/cloud/email/VAPID; legacy telegram_* keys scrub-only since 2C.1) | until migrated (F-07) |
| Google OAuth tokens | **project root** `token_workspace.json`/`token.json` | plaintext, repo-adjacent (gitignored) |
| Device tokens | `control.db` **hashes only** (`api/auth.py:hash_token`) | theft ≠ usable credential |
| Pairing codes | 6-digit, 10 min TTL (`PAIRING_CODE_*`) | bootstrap of trust |
| Browser profile | `browser_profile/` persistent context | logged-in sessions |
| Audit ledger | `logs/audit.jsonl` | accountability; redacted (`audit.py:80`) |
| Clipboard history | memory only | volatile = reduced exposure window |
| Pending approvals | `data/pending_approvals.json` | one-use grants; nonce protected (`confirm._toast_stored_approval`) |

## 2. Actors & entry points (trust = how much identity is proven)

| Actor | Entry | Identity proof | Default policy origin |
|---|---|---|---|
| Person at microphone | voice loop | physical presence | `voice`: allow safe+sensitive, confirm destructive |
| Person at keyboard | GUI typed commands | unlocked local session | `desktop`: same as voice, confirm via GUI card |
| Paired phone/PWA/RN device | HTTP/WS API | bearer token (hash-stored), rate-limited 120/min | `mobile`: confirm sensitive+destructive |
| Telegram chat | long-poll | **DECOMMISSIONED (2C.1)** — row retained as history; the paired app/PWA device gate replaces it | — |
| MCP client (local stdio) | `mcp_server` | local process launch; `--allow-risky` is the operator decision | `mcp` (2D): mobile mirror; plane/stored grant or immediate deny at confirm tiers |
| LLM (brain/sub-agents) | model output incl. web/screen content | none — output is *data*, tools are gated per call | inherits caller's origin; taint forcing applies |
| Scheduled routine | config `scheduled_routines` | config authorship (local) | dispatch origin (voice via controller / desktop via GUI) |
| Remote host | `vave_server` plane | server-side pairing | remote plane's policies |

## 3. Boundaries & enforced controls (verified)

1. **Single tool door.** Model-initiated calls pass `guard.call`
   (voice/desktop/MCP/swarm/executor paths). Executor additionally
   requires a *granted capability* before guard runs
   (`executor._authorizer` deny-by-default for unmapped tools).
   MCP adds budget+allowlist+RISKY refusal before guard.
2. **Hard-deny invariants** (`guard._is_hard_denied` :173) beat allow,
   confirm, *and* plane grants: editing `safety*`/`overwatch*` settings;
   mutating `assistant/ gui/ logs/ config.json secret.key` or credential
   files; destructive shell patterns; reading credential paths
   (`~/.ssh`, `secret.key`, `control.db`, `.env`…) directly or via shell.
   Path checks normalise before matching; `files.resolve()` resolves
   symlinks *before* share checks (`files.py:84`).
3. **Prompt-injection taint.** Reading web/screen content marks the
   context tainted (`agent_tools.py:448`); subsequent destructive or
   outward-reaching tools (23-name `REACHES_OUTWARD` set, `guard.py:70`)
   force confirmation even where policy would allow.
4. **Confirmation integrity.** Word-boundary affirmative list shared by
   broker + command router (`confirm.AFFIRMATIVE_RE` — "yesterday" does
   not confirm); grants are single-use, matched on
   (message,tool,tier); async asks time out to *stored*, never to
   auto-yes; GUI toasts carry per-approval nonces.
5. **API hardening.** CORS default-off (opt-in origins), credentials
   never allowed cross-origin; HMAC agent signatures cover
   timestamp+body with replay window; SSE via one-time tickets scoped
   per app instance; token bucket caps identities at 1000.
6. **Secret broker.** Tools receive `secret://name` references;
   resolution is capability-scoped (`secrets.py:219,145`); values are
   redacted in audit/prompts after use (`:255`). Plane grants, not
   prompts, carry credentials.
7. **Kill switch & freeze.** `guard.is_killed()` stops PM loops and
   overwatch clicks; `VAVE_DISABLE_SELF_MODIFICATION` freezes
   self-modification at one choke point (Phase 0).
8. **Single instance.** OS-held per-channel lock files
   (`instance_guard`), `VAVE_ALLOW_MULTI` opt-out — prevents two
   processes racing the same desktop/state.

## 4. Residual risks (→ findings)

| # | Risk | Evidence | Sev |
|---|---|---|---|
| R1 | New origins silently inherit **voice** policy (`allow_sensitive=True`). `mcp` already does; MCP's own RISKY gate covers HIGH/CRITICAL but sensitive-tier tools auto-allow for a local MCP client. The guard comment calls voice "the safe answer" — true for a person at the machine, false for a stdio client. **Resolved Phase 2D:** voice fallback + ambient voice default deleted; unknown origins deny-safe (`guard._evaluate_policy`, `call_context.KNOWN_ORIGINS`); contract-tested. | `guard.py:236-242`; no `mcp` block in `config_defaults.py:426+` | **F-02 (P1)** |
| R2 | Unclassified pseudo-tool `overwatch_auto_click` acts on screen content with ambient origin + sensitive-by-fallback tier; no capability, no explicit policy row. A future "deny unclassified" tightening silently kills it; conversely today it rides voice allowances. **Resolved Phase 2D:** capability `system.input.control` registered (not model-offered), engine sets origin `overwatch` with a scoped block (destructive denied); stray `name=` kwarg that TypeError'd every click removed. Live UIA proof remains D-13. | `engine.py:134`; `guard.py:41,93-101` | F-03 (P2) |
| R3 | Orchestration recursion: sub-agents (unrestricted toolset) can spawn workflows/swarms/PM; only per-loop caps + PM lock bound depth. Prompt injection into a sub-agent task (planner-generated) could multiply host actions before taint forcing engages (taint is per-call-context; spawned threads propagate context — B-31 — but a *fresh* task from the plane starts untainted by design). | `swarm.py:71-77,353`; no depth counter | **F-04 (P1)** |
| R4 | Swarm fan-out unbounded: model-supplied list length = thread count × LLM calls; resource exhaustion is one tool call away. | `swarm.py:353-383` | F-05 (P2, with F-04) |
| R5 | Plaintext credentials at rest outside the vault (config keys + repo-root OAuth tokens). Repo-root tokens sit in the directory most likely to be zipped/shared; `.gitignore` prevents commits, not copies. `diagnostics` redaction mitigates sharing dumps only. | key list §2 STATE; `workspace/auth.py:74-88` | F-07 (P2) |
| R6 | `auto_confirm=True` on the chat-channel path (channels/base worker, ex-Telegram): confirmations still broker through origin policy and stored approvals answered in the app/PWA, but the flag name invites future misuse; correctness depends on every handler honouring origin policy rather than the flag. **Clarified Phase 2D:** verified the flag reaches only the model prompt (never guard/confirm); injected text rewritten to state guard authority; semantics documented at every definition site. Name kept for compatibility. | `telegram_sync.py:345` | F-08 (P3, watch) |
| R7 | MCP confirm-tier tools stall 60 s (async broker, no listener) then store+deny — availability wart, fail-safe direction. **Resolved Phase 2D:** broker denies `mcp` immediately after grant checks (tested with a bus attached, <15 s bound). | `confirm.py` `_ask_async_channel` | F-08 (P3) |
| R8 | Two partial shutdown mechanisms (lifecycle registry 6/32; controller.stop subset) — a wedged service at exit can hang tests/tools; unbounded queues grow memory under a stuck consumer. | RUNTIME_LIFECYCLE §gaps | F-06 (P2) |
| R9 | Handled≠succeeded in command chains poisons learned routines: a chain whose handlers "handled" but failed effect still teaches replay. Integrity risk to *behaviour*, not host. | `commands.py` ok=all(results); `learned_routines.py:58` | F-01 (P1) |
| R10 | Config cross-process write race (mtime-coherent reads, unlocked writes): simultaneous GUI+API saves can lose a setting — including, theoretically, a safety-adjacent one (writes to `safety*` keys are hard-denied for tools, but GUI settings UI writes directly). | `config.py:323,391,631` | F-09 (P3) |

## 5. Out of scope / accepted

- Local attacker with unlocked session = game over by design (voice/GUI
  are trusted-operator channels); the model is *not* trusted, which is
  why guards exist below the brain.
- Google demo-vs-real gateway tagging (`workspace/gateway.py`) is a
  correctness control, not a security boundary.
- Live-channel risks (Twilio/WhatsApp number
  trust, HA exposure) are Unstable/deferred per registry D-13 — listed,
  not solved, in these phases.
