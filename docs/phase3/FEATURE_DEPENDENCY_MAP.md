# Feature Dependency Map — Phase 3A

**Audit date:** 2026-12-23 · **Branch:** `deepai-code/stabilization-baseline` · **HEAD:** `a2b4ba1` · **Code candidate:** `bba97a1`

This map covers the 16 domains requested for Phase 3A and links every domain to matrix rows, defects and
work packages. It deliberately does not duplicate `docs/foundation/DEPENDENCY_MAP.md`; that file stays the
historical Phase 2 source, this file records the Phase 3A audited view.

## 1. Runtime layers and data flow

```text
Entry points (GUI G-*, API A-*, CLI C-*, mobile M-*, voice/text V-*)
        │
        ▼
Input processing ──► Intent/command routing (commands_system, command_handlers, chains/routines)
        │                      │
        │                      ├─► Fast-path local handlers (V-02..V-04, V-34, T-001/023/091/132..134)
        │                      ├─► Tool selector (T-000; defects DEF-03) ──► tool_registry dispatch
        │                      └─► Model fallback (V-01; I-01, I-03, P-22)
        ▼
Orchestration / authorization (P-01 guard, P-02 confirm/approvals, P-03 audit, P-05 capabilities,
P-27 execution result; control plane P-06..P-09, P-21, P-23)
        │
        ├─► Desktop automation (T-022..T-051, T-074..T-085, T-099..T-139; I-11, I-12)
        ├─► Browser (T-008..T-021, T-097, T-112, T-114, T-115; I-10, B-07)
        ├─► Files/clipboard (T-002, T-029, T-031, T-035, T-047..T-048, T-070, T-073, T-088..T-089,
        │                  T-094, T-121, T-142..T-143; P-11)
        ├─► External services (Google T-032..034/041/045/053/090/093/113/116..117/129..130/137;
        │                     Dev T-056..T-066; Home T-030/052/071; REST T-140..T-141)
        └─► AI/memory/coding (T-003..006, T-028, T-037, T-055, T-067..069, T-072, T-076, T-095..098,
                             T-101..110, T-124; I-01..03, I-13, I-28..31)
        ▼
Result verification (P-27) ──► Response generation (V-01, P-23, V-09/V-10) ──► UI/voice feedback
        │
        └─► Cleanup/recovery: audit ledger (B-02/P-03), crash hooks (P-18), backup/restore (P-14),
            reliability supervisor (B-05), health sweep (B-04), task journal (P-21)
```

Background threads/loops (`B-01`..`B-32`) sit beside this path and are started by `main.py` / `gui/app.py`
(verified in the registry and source headers). Every tool call passes the capability registry (`P-05`, 144
mappings = 142 tools + `T-145` + `T-146`) before dispatch. `T-146` is a capability-only pseudo-tool.

## 2. Domain dependency matrix

| # | Domain | Primary rows (matrix IDs) | Depends on | Defects | Work packages | Failure propagation |
|---|---|---|---|---|---|---|
| 1 | Core runtime & startup | C-01..C-03, P-19, P-20, B-01, B-29, G-01 | Python env, config, data root, instance guard | DEF-18 | WP-3G.1, WP-3B.4 | Startup/config failure stops all entries. Gate verified. |
| 2 | Command routing | V-02..V-04, V-09, V-10, V-12, V-18, V-34, V-35, T-000, B-19 | Model fallback, selector, local handlers, routines config | DEF-03, DEF-11 | WP-3B.1, WP-3B.2 | Mis-selection drops tools before execution; affects desktop, Overwatch, Google, terminal. |
| 3 | AI model providers | I-01..I-03, I-31, P-15, P-22, B-06, B-27, V-08, C-09, C-16, S-05..S-07, S-10, S-13 | Ollama, cloud keys, network, ledger/stats | DEF-06, DEF-09 | WP-3E.1, WP-3H.2 | Fallback chain hides provider outage as degraded answer; live cloud keys not proven. |
| 4 | Agent orchestration | T-028, T-037, T-055, T-069, T-076, T-101..T-110, T-124, P-06..P-09, P-21, P-23, B-24, B-25, A-089..A-099 | Control store, adapters, LLM, coding CLIs | DEF-11, DEF-16 | WP-3E.3, WP-3E.4 | Unwired `coding_supervisor` (F-11) and CDP control paths can report handled without effect; P-27 mitigates. |
| 5 | Tool registry & selection | T-000, P-05, `tool_schemas`, capability sheet, T-145, T-146 | Command routing, capabilities, guard tiers | DEF-03 | WP-3B.1 | 16 tools never offered; 7 unreachable from every entry point. |
| 6 | Memory & context | T-001, T-023, T-091, T-095, T-098, T-005, T-006, T-067, I-13, B-17, B-18, G-11 | ChromaDB, local files, embeddings | DEF-10, DEF-09 | WP-3E.2 | Vector/LLM dependency: retrieval tests pass, generation mocked; folder index refresh gated by env. |
| 7 | Desktop automation | T-022, T-024..T-027, T-040, T-042, T-046, T-049..T-051, T-074..T-075, T-077..T-079, T-081, T-083..T-085, T-099..T-100, T-111, T-120, T-122..T-123, T-131, T-135, T-138..T-139, T-144, B-21, B-30, I-11 | pyautogui, UIAutomation, interactive desktop | DEF-03, DEF-07 | WP-3C.2, WP-3H.3 | Selector gap hides desktop tools for some prompts; real-window proof skipped. |
| 8 | Voice input & speech synthesis | C-04, C-18, B-08, B-10, B-11, S-09, S-16, I-04..I-09, M-06 | Mic, audio devices, Edge/Piper/pyttsx3, faster-whisper, openWakeWord | DEF-06, DEF-07, DEF-10 | WP-3D.1, WP-3D.2 | Hardware/env-blocked; speech output toggles unreachable by tool selection (4 rows). |
| 9 | GUI & dashboard | G-01..G-21, C-01, B-23, B-29, P-24, A-001..A-007 etc | API server, WebSocket, CustomTkinter, redaction | DEF-14, DEF-17 | WP-3G.1 | GUI calling API fails when API auth/trust misconfigured; google page demo labelling exists. |
| 10 | Local API & mobile | A-001..A-117, M-01, M-02, P-10, P-26 | FastAPI, bearer/pairing, PWA, RN, Tailscale | DEF-14, DEF-17 | WP-3G.2, WP-3G.3 | 23 owner-blocked API rows (Google, remote) and 6 env-blocked; mobile parity gaps. |
| 11 | Files & application management | T-002, T-029, T-031, T-035, T-047..T-048, T-070, T-073, T-088..T-089, T-094, T-121, T-142..T-143, A-064..A-072, P-11 | Filesystem sandbox, clipboard API, shared folders | DEF-19, DEF-10 | WP-3C.4 | Sandbox refusal/telemetry defects affect all file paths; low regression risk. |
| 12 | External integrations | I-14..I-30, T-030, T-032..T-034, T-041, T-045, T-052..T-066, T-071, T-090, T-093, T-109, T-113, T-116..T-117, T-129..T-130, T-137, T-140..T-141, A-100..A-117, V-14 | OAuth vault, API keys, CLIs, network | DEF-01, DEF-02, DEF-04, DEF-05, DEF-06, DEF-13 | WP-3F.1, WP-3F.2, WP-3H.2 | Mock fallback (DEF-04) leaks demo data into tools; bare redirect handling (DEF-05); live blocked. |
| 13 | Chat channels, notifications & briefs | I-21..I-26, I-32, B-13..B-15, B-26, T-036, T-080, T-087, T-118..T-119, A-008..A-016, V-11, A-063 | Twilio/WhatsApp/ntfy/Web Push, reminder store | DEF-12, DEF-14 | WP-3F.3 | Telegram decommissioned (ADR-0006); no webhook dedup; reminders only via chat adapters. |
| 14 | Background services & persistence | B-01..B-32, P-03, P-04, P-12..P-14, P-18..P-20, P-28, C-07, C-08, C-12 | Config/data root, SQLite, JSON stores, vault | DEF-01, DEF-02, DEF-12, DEF-13, DEF-19 | WP-3F.4, WP-3H.4 | Doctor WARN hides secret migration gap; plaintext push subscriptions; lease/recovery paths. |
| 15 | Security & authorization | P-01, P-02, P-03, P-04, P-05, P-10, P-11, T-107, V-05, V-37, A-023, A-073..A-077, C-10, C-11, C-13, B-01..B-03, B-12, B-31 | Guard policy, capability tiers, approvals, vault | DEF-01, DEF-02, DEF-05, DEF-13, DEF-16, DEF-17 | WP-3B.4, WP-3F.4, WP-3B.3 | Central gate verified; defects are residue (history, default freeze, redirects, docs exposure). |
| 16 | Configuration & persistence | Config defaults (166 keys), P-26, P-20, P-04, P-06, P-12, P-14, P-18, P-19, P-28, M-05 | `config.json`, data root, vault, SQLite | DEF-02, DEF-16, DEF-19 | WP-3B.3, WP-3F.4 | Self-evolution default enabled; owner config unchanged; JSON store schema residual. |

Note: rows such as `T-022` appear once in the matrix; this map lists representative families, not a second
source of truth. Use `FEATURE_HEALTH_MATRIX.md` for exact per-row ownership.

## 3. Shared dependency hotspots (one repair → many features)

| Hotspot | Single point | Features that break together | Repair | Risk |
|---|---|---|---|---|
| Tool selector + grouped catalog | `assistant/tool_selector.py`, `tool_groups.py`, `tool_registry.py` | 32 rows / 7 unreachable tools; terminal (`T-107`), overwatch (`T-126/128`), speech toggles (`T-038/39/43/44`), Google Drive sync/export, `open_website`, `move_mouse`, `update_setting`, `write_to_screen_line`, `provide_morning_briefing`, `scrape_project_ideas`, `propose_new_feature` | WP-3B.1 | Medium: conservative expansion + selection goldens. |
| Workspace live/demo switch | `assistant/workspace/*`, `google.py` wrappers | 24 rows across Gmail/Calendar/Docs/Slides/Drive tools and GUI/API | WP-3F.1 | Medium: contract change for demo metadata; tests must assert `live`/`demo`. |
| Execution result contract | `assistant/execution_result.py` (`P-27`) | All command handlers and tool results; already tested (3,257 gate) | WP-3B.4 | Low: propagate to remaining handlers, do not redesign. |
| Capability registry | `assistant/control/capabilities.py` (144 mappings) | Every guarded tool, including `T-145`, `T-146` | WP-3B.1 track | Low: keep mapping/tier sync test. |
| Central guard/approval | `guard.py`, approvals queue, audit ledger | All sensitive/destructive tools and API control routes | WP-3B.4 | Low: regression suite exists. |
| Browser session | `assistant/browser/session.py` + `browser/actions.py` | 14 browser tools, web-interact (`V-33`), `B-07`, `I-10` | WP-3C.1 | Medium: page mocks. |
| Desktop input layer | `tasks_windows.py`, `tasks_windows_uia.py` | 42 rows of desktop/app/window control | WP-3C.2 | High if live-tested; gate tests mock UIA. |
| Vault + migration | `vault.py`, `credential_migration.py`, `P-28`, owner config | 6 owner-blocked secret/integration rows, `F-07`/`2H-09`/`2H-10` | WP-3F.4, WP-3H.4 | High impact, owner-gated; backup before migration. |
| Channel adapters | `channels/base.py`, `reminders.py`, webhook routes | WhatsApp/SMS/voice/ntfy reminders, `A-008..A-016` | WP-3F.3 | Medium: keep Telegram decommissioned. |
| Mobile PWA/RN | `mobile/` static app, `mobile-app/` RN, `/m` mount | 2 mobile rows + 11 API rows | WP-3G.3 | Medium: no RN gate today. |

## 4. Dependency-driven order

1. `WP-3B.1` (selector/reachability) precedes every tool domain because unreachable tools cannot be verified
   through real entries.
2. `WP-3B.2` (routing/local handlers/chains) and `WP-3B.3` (settings/defaults) settle the command surface.
3. `WP-3B.4` (safety/result contract) hardens what all later packages call.
4. `WP-3C.*` runs before `WP-3F.1` for Google/Overwatch flows that need working desktop/browser fallbacks.
5. `WP-3D.*` (voice/conversation) follows core routing; hardware proof is deferred to 3H.3.
6. `WP-3E.*` (AI/memory/coding/task plane) can run in parallel with 3C once 3B.1 lands; `P-27` is the
   stable dependency boundary.
7. `WP-3F.*` (integrations/background/security) owns DEF-04, DEF-05, DEF-12, DEF-13.
8. `WP-3G.*` (GUI/API/mobile) closes remote and surface drift after the APIs it consumes are fixed.
9. `WP-3H.*` supplies continuous test/live evidence; it does not replace per-WP acceptance.


## Phase 3A.1 dependency note

Every destructive tool depends on the approval lifecycle (`confirm.py` -> `approvals.py` ->
approval routes -> GUI modal). The broker race was rejected with evidence (the race tests pass);
WP-3B.0A verifies the GUI card reaches the terminal state. DEF-20 adds the self-evolution enable
gate (`auto_implementer.self_modification_disabled`) as a fail-open dependency of `T-004` and
`B-32`, owned by WP-3B.3.
