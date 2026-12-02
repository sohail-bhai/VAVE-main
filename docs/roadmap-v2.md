# VAVE Level-Up Plan — v1.4 → v2.0

Written 2026-11-24 after a full audit and a working session that shipped the
first installer, crash reports, diagnostics export, the setup wizard, the
usefulness eval and the model-selection split. This plan is evidence-based:
every item below was either observed running the product or found by the
audit. Suite at this writing: **1,489 tests green**; tags at this
writing: `v1.3.0`, `v1.4.0` (the repo has since passed `v1.7.0`; this
plan is kept as written).

---

## 0. Product thesis (what "level up" means here)

VAVE is a **local-first personal AI control plane**. Its differentiators are:
everything sensitive stays on the machine, it acts instead of chats, and it
tells the truth about itself. Every roadmap decision is judged against
those three. The failure mode to avoid is the one the audit found: adding
the 18th integration surface while the first ten minutes and the shipping
story are broken.

**Stop doing:** new framework adapters, new chat surfaces, new integrations
until R1–R3 are done. The Expo mobile tree stays frozen (the PWA is the
mobile client).

---

## R1 — Ship it (the product cannot improve while it cannot be installed)

| # | Item | Evidence | Effort | Acceptance |
|---|------|----------|--------|------------|
| 1.1 | **Trim the bundle.** DONE 2026-11-24: `dist/VAVE` is 715 MB → 572 MB, installer 203 → 170 MB (pocketsphinx-data and 597 of 598 Google discovery docs pruned in `build.bat`; torch/pandas were never in the bundle). The remaining bulk is serving features: playwright 102 MB, cv2 112 MB (OCR), chromadb rust binding 61 MB, onnxruntime 36 MB — ≤350 MB would mean cutting a feature, not dieting. Installer < 200 MB ✓, doctor still 25 ok ✓. | Build log; 2026-12-02 re-cut: bundle 734 MB, installer 199.1 MiB — local speech (faster-whisper/CTranslate2/PyAV) cost ~160 MB after the trim | small | installer < 200 MB, doctor still 25 ok |
| 1.2 | **Real smoke on a clean machine.** This build was verified on the dev box (doctor + one live command + install/uninstall). Run the setup on a VM or a friend's PC with no Python installed. | audit finding | medium | checklist doc in `docs/release.md`; one recorded pass |
| 1.3 | **`docs/release.md` runbook.** The exact commands: build.bat → ISCC → silent install test → doctor → tag. Today this knowledge lives only in this session. | — | small | a stranger can cut a release from the doc |
| 1.4 | **Update check (read-only).** Version now exists at runtime (`crash_report.app_version`, doctor, Settings). Point it at a published `latest.json` (GitHub releases) and show "update available" in Settings. No auto-update yet. | Tier-4 suggestion | small | doctor reports "current"/"outdated" |
| 1.5 | **GitHub releases + CI build.** A workflow that runs the suite and builds the installer on tag push. Blocks nothing, makes 1.4 a one-click process next time. | repo has CI dir in plan history | medium | green workflow run producing VAVE-Setup.exe |

**Exit criterion:** a non-developer can install VAVE and reach a working
voice assistant without touching a terminal.

---

## R2 — First run and trust (finish what the wizard started)

| # | Item | Evidence | Effort | Acceptance |
|---|------|----------|--------|------------|
| 2.1 | **Wizard: microphone step.** DONE 2026-11-24: "Say something" step records through the active engine and shows what was heard; silence and mic errors reported honestly. The wizard covers brain, speech install and live model test, but never proves the microphone works. Add a "say something" record-and-transcribe check using the active engine. | wizard gap | medium | wizard ends with all three ticks or an honest failure |
| 2.2 | **Wizard: model pull button** DONE 2026-11-24: reachable-but-unpulled Ollama gets a Pull button with live progress. for the case where Ollama runs but the model is missing (the pull logic exists in `wizard.pull_model`; it needs a visible button + progress line on step 1). | built, unwired | small | one-click pull from the wizard |
| 2.3 | **"Why did that fail?" on every toast.** DONE 2026-11-24: every red journal card names the reason, the tool it stopped at, or that no tool ran; drawer shows a Why row. `explain.py` exists; failures in the System Log still show generic text. Attach the doctor slice + journal entry link to each failed task card. | audit #6 remainder | medium | every red card names what broke |
| 2.4 | **Diagnostics on failure.** DONE 2026-11-24: failed cards offer Export diagnostics inline. When a task fails twice in a row, offer the diagnostics export inline (it exists; surface it). | built this session | small | failure card offers "Export diagnostics" |
| 2.5 | **Accessibility pass.** DONE 2026-11-24: gui/a11y.py names icon-only controls, tab focus, Enter/Space activation; high-contrast text setting in Settings. Focus order on the dashboard, labels on icon buttons, high-contrast theme. No reduced-motion yet (Tk). | audit #17 | medium | tab-only navigation completes the dashboard |

---

## R3 — Quality loop (the eval found real bugs; fix them and keep measuring)

**What the first live run proved:** 19/20 decision pass, 20/20 reply shape,
and three real findings a unit test never would have caught:

1. **Identical tool-call loops.** `get_weather({'city': ''})` ran 15 times
   until the step budget died; `take_screenshot` 12 times in one request.
   The agent loop counts actions (`action_counts`) but identical calls with
   identical empty args keep going.
2. **Routing inconsistency.** Voice routes "note that…" to `add_note`; the
   brain chose `remember_fact`. Two paths, two behaviours, one user.
3. **Confident failure.** After loops burn out, the model replies "Sure, I
   can help… could you specify which function?" — a stall that sounds like
   cooperation.

| # | Item | Effort | Acceptance |
|---|------|--------|------------|
| 3.1 | **Identical-args circuit breaker in `_agent_loop`.** Same tool + same normalised args twice → inject a system nudge ("this already ran; use its result"); three times → refuse and force a text answer. | medium | weather case: ≤2 identical calls, still answers |
| 3.2 | **Unify note/memory routing.** `commands.py` router and the brain must map "note/remember/jot" to the same tool. Prefer: router keeps its shortcuts, but the brain's system prompt lists the same mapping. | small | eval note case passes both paths |
| 3.3 | **Grow the eval to 40 cases with classes.** Add: multi-step chains, web-agent tasks (browser stubbed), phone handoff, Google flows (demo mode), refusal cases. Score per class so regressions have an address. | medium | `python main.py --eval` prints a per-class table |
| 3.4 | **Eval gate in the doctor + release checklist.** `check_usefulness` exists; make the release runbook require ≥80% before tagging. | small | release doc references it |
| 3.5 | **Model upgrade A/B.** Route the `complex` tier to the cloud brain (Groq is keyed and ready) for a week; run the eval on both; keep the winner. The eval finally makes this decision data instead of vibes. | small | doctor shows which tier used which model + pass rates |

---

## R4 — Architecture paydown (mechanical, test-pinned)

`ai_brain.py` is 3,999 lines after the first extraction. Continue the same
pattern — move, re-export, run the suite:

| # | Split | Target size | Effort |
|---|-------|-------------|--------|
| 4.1 | Tool registry + schema (`AVAILABLE_FUNCTIONS`, `LLM_TOOLS`, `_tool`) → `assistant/tool_registry.py` | −1,800 lines | medium |
| 4.2 | Agent loop (`_agent_loop`, `run_task_step`) → `assistant/agent_loop.py` | −900 lines | medium |
| 4.3 | System prompt + history management → `assistant/brain_prompts.py` | −500 lines | small |
| 4.4 | `system_tasks.py` (3,377) split per domain: windows, volume/media, files, time | reads alone | medium |
| 4.5 | Delete stale `build/lib/` duplicate tree; retire `scripts/deep_verify_automation.py` if unused | disk hygiene | small |

**Rule:** no behaviour changes in a split commit. Each lands with the suite
green and a tag-worthy message.

---

## R5 — Depth over breadth (after R1–R3)

Three jobs get to best-in-class; everything else is maintenance:

1. **Voice control loop** — the default interaction. Target: p95
   listen→act→speak under 8s for the 20 common commands (the latency
   module now measures exactly this; the doctor flags over-budget classes).
2. **Web agent** — the one thing a phone can't do. Target: 5 real sites
   (mail, calendar, GitHub, Drive, one shopping site) completing their
   task 9 times out of 10, verified by recorded probe scripts.
3. **Phone handoff** — PWA is the mobile client; make pairing and file
   handoff one-breath simple, and push-style notifications via the
   PWA's installed service worker.

Feature candidates evaluated and **deferred** until R5: more walkthroughs,
more cloud providers, Telegram commands beyond approvals, any new
integration.

---

## R6 — Later (parked, revisited at v2.0)

- Code signing for the installer (needs a certificate; costs money —
  decide when there is a user beyond the owner).
- Auto-update channel (blocked on a published release + signing).
- Multi-machine device fabric polish (currently works via the control
  plane; document before extending).
- Local wake-word quality (openwakeword models bundled now; measure false
  wake rate before investing further).

---

## Sequencing

```
v1.4.1  R1.1 + R1.3              (bundle diet + release runbook)      ~1 day
v1.4.2  R3.1 + R3.2              (loop breaker + routing unification) ~1 day
v1.5.0  R2.*                     (wizard mic step, fail explanations) ~2 days
v1.6.0  R3.3 + R3.4 + R3.5       (eval to 40, gates, A/B)             ~2 days
v1.7.0  R4.1–R4.3                (registry + loop splits)             ~2 days
v1.8.0  R1.4 + R1.5              (update check + CI builds)           ~2 days
v1.9.0  R4.4 + R4.5              (system_tasks split, hygiene)        ~2 days
v2.0.0  R5                       (depth sprint, per-job targets)      ~2 weeks
```

Commit after every green-suite change. Tag every release. The uncommitted
two-month gap that started this audit must never happen again.

Status 2026-11-28: the sequence below has drifted - v1.8.0 shipped the
readiness-audit fixes, and the R4.4 split work continued
(`tasks_windows_uia`, `tool_schemas`). Kept as written; re-sequence at
the next planning pass.
