# WP-3D.3 — Conversation Core, Fast Path & RC4 Fallback Integrity Acceptance

- **Base checkpoint:** `origin/feature/alina-automation-stabilization-rc4` (`3e969381643265ca33257a112160b9ce49b6c3aa`)
- **Branch / worktree:** `deepai-code/stabilization-baseline` (uncommitted; **not** committed, merged, or pushed)
- **Full regression gate:** `3,553` tests in `1222.202s`, `OK (skipped=3)`, `GATE_EXIT=0`, `real config unchanged: True`
- **Owner config SHA-256:** `B0BC0F15D39A5C3BEF6979AD7DB074F749B6192BB4C25AAAB1EB07F590EA0942` (unchanged)
- **Cloud routing:** remains disabled by default; synthetic/stubbed providers only
- **Voice quality experimentation:** frozen (owner's configured voice untouched)
- **Open items preserved:** `F-07` open; `DEF-26`, `DEF-27`, `DEF-28` tracked for `WP-3E.1`

---

## 1. Part 1 — RC4 File Integrity Follow-Up (Kept Logically Separate)

Files:
- `assistant/tasks_files.py` (`_publish_create_only`)
- `tests/test_rc4_publish_fallback.py` (5 regression tests)

Fixes implemented:
1. **Staging temp file cleanup (`A`):** After successful `O_CREAT|O_EXCL` fallback (when `os.link` raises `ENOTSUP`, `ENOSYS`, `EOPNOTSUPP`, `EXDEV`, `AttributeError`, or `NotImplementedError`), `_cleanup_tmp()` unlinks `tmp_name` without touching unrelated files.
2. **Ownership-safe rollback on failed fallback publication (`B`):** Captures `(st_ino, st_dev)` from `os.fstat(fd)` immediately after `O_EXCL` open, guards `fd` ownership across `os.fdopen`, and on write/`fsync` failure unlinks `target_path` **only** when `os.stat(target_path)` still matches `(st_ino, st_dev)`. If identity changed, `st_ino == 0` / unverifiable, or unlink fails, raises `RuntimeError("Uncertain publication: ...")` and preserves the destination file. Replaced bare `except FileNotFoundError: pass` with `logger.debug(...)` to satisfy `test_no_new_bare_except_pass_handlers`.

Filesystem limitation documented:
- When `os.link()` is unsupported, `O_CREAT|O_EXCL` prevents overwriting an existing destination, but write + `fsync` occurs directly at `target_path` (non-atomic window). Ownership-safe rollback mitigates partial files when inode identity is available; filesystems without stable inode IDs (`st_ino == 0`) conservatively report `"Uncertain publication"` instead of guessing.

Verification:
- `tests.test_rc4_publish_fallback` + `test_phase3c_rc4_integrity` + `test_wp3c4_files_clipboard_transforms` + `test_no_new_silent_handlers` + `test_no_silent_errors`: **`37/37 OK` (`5.375s`)**.

---

## 2. WP-3D.3 Assigned Capabilities (`V-01`, `V-07`, `V-34`, `C-05`, `B-09`)

| ID | Capability | Automated Evidence | Status Note |
|---|---|---|---|
| `V-01` | Model chat fallback (`ask_ai`) | Direct tests for fast-path zero-model call, Ollama unreachable (`reply=None`), memory context-build failure graceful degrade, `Cancelled` dangling-turn cleanup, empty/malformed tool reply, timeout error | Live Ollama fallback evidence remains open under `3H.2/3H.3` (`3D.3-04`) |
| `V-07` | Continue / cancel (`handle_continue`, `handle_cancel`) | Active walkthrough, live paused task, no paused task, multiple paused tasks (disambiguation), expired task, remote origin refusal | Verified offline |
| `V-34` | Fast path (no-model deterministic routes) | `fast_path.match("open notepad") = 0.014 ms`, `guard.call` invoked once, `_agent_loop` not called | Verified offline |
| `C-05` | `main.py --text "..." [--no-speech]` | End-to-end CLI test routes `"what time is it"` to `tell_time`, zero `ask_ai` calls, zero `ResourceWarning` | Verified offline |
| `B-09` | Controller task runner & cancel phrases | `stop this task`, `stop current task`, `cancel current task`, `emergency stop`, `abort current task` cancel active `CancelToken` without quitting | Verified offline |

---

## 3. Targeted Conversation Core Fixes

1. **`assistant/model_router.py` (`classify_conversation_mode`):**
   - Split unconditional hypotheticals (`imagine`, `suppose`, `how do/can/would I delete`, `what if I delete`) from advisory questions (`should I`, `is it safe/okay/... to`, `what if I` without imperative follow-up) — preserving `test_alina.test_hypothetical_chain_stays_whole`.
   - Added `_DISMISSAL_RE` for standalone conversational dismissals (`never mind`, `leave it`, `forget it`, `skip it`, `drop it`, `scratch that`, `no thanks, drop it`, `rehne do`, `chhod do`, `kuch nahi`, `bas karo`).
   - Allowed conversational lead-ins (`wait, no,`, `no,`, `hold on,`, `actually,`, `sorry,`) before `_NEGATED_ACTION_RE`.
   - Stripped polite question prefixes (`can/could/would/will you`, `do you know`) solely for `_META_EXPLANATION_RE` matching.
   - Added concise informal English (`r`, `u`, `hw`, `gud`, `mrng`, `gm`, `gn`, `thx`, `ty`, `tysm`, `hru`) and Romanized Hinglish **text-only** chat tokens (`kya haal hai`, `kaise ho`, `theek hai`, `shukriya`, `namaste`, etc.), plus Romanized Hinglish action verbs (`kholo`, `band`, `karo`, `likho`, `bhejo`, `lo`, etc.) in `_NON_CHAT_ACTION_RE` so mixed Hinglish+action requests remain `operational`. (No claim of multilingual STT accuracy.)
2. **`assistant/command_chain.py` (`split_chain`):**
   - Extended `_CORRECTION` to catch `scratch that`, `forget that`, `ignore that`, `drop that`, `leave it`, `no,/nope,/nah,/wait,`, and bare `cancel`/`stop` (without blocking legitimate steps such as `Close Chrome then stop overwatch`). Removed erroneous trailing `\b` after non-word endings.
3. **`assistant/commands.py` (`execute_command_detailed`):**
   - On bare `"stop"` / `"cancel"`, checks `netflix_task.paused_tasks()` (live non-expired) after `guidance.stop_active()`, cancelling the paused task via `netflix_task.handle_cancel` instead of shutting down the assistant. `is_quit_command("stop")` remains `True` when nothing is active/paused.
4. **`assistant/controller.py` (`process_command`):**
   - Added `"emergency stop"`, `"abort task"`, `"abort current task"`, `"stop what you're doing"`, `"stop what you are doing"` to active-task cancellation.
5. **`assistant/ai_brain.py` (`ask_ai`, `run_task_step`):**
   - Wrapped `_memory_message()` in `try/except` with `logger.warning(...)` so context-build/ChromaDB failures degrade cleanly instead of crashing the turn.
   - Caught `call_context.Cancelled` around `_agent_loop` to pop the matching unanswered user turn before re-raising.
6. **`assistant/brain_prompts.py` (`skip_memory_for`):**
   - Included `"session_recall"` so session-recall turns rely on `conversation_history` without triggering a RAG lookup.

---

## 4. Reusable Evaluation Suite — Baseline vs Post-Change

Suite: `tests/test_wp3d3_conversation_eval.py` (run with `python -m tests.test_wp3d3_conversation_eval --report`)
- **109 routing cases** + **18 chain/correction cases** + **11 lifecycle/failure/CLI/personality tests** (`138` total checks)

Representative baseline probes before edits vs final post-change suite:
- Polite meta questions (`"Can you explain dynamic programming?"`, `"Could you tell me about recursion?"`, `"Should I delete old logs?"`, `"Is it safe to delete temp files?"`): baseline `operational (12 tools)` -> post-change `meta_explanation (0 tools)`.
- Dismissals & prefixed negations (`"Leave it"`, `"Forget it"`, `"Actually, never mind"`, `"Wait, no, don't do that"`, `"No, don't open chrome"`, `"No thanks, drop it"`): baseline `operational (12 tools)` -> post-change `negated_action (0 tools)`.
- Informal English & Hinglish **text-only** chat (`"hey how r u"`, `"gud mrng alina"`, `"gm"`, `"gn"`, `"kya haal hai"`, `"kaise ho"`, `"shukriya alina"`, `"nahi rehne do"`): baseline `operational (12 tools)` -> post-change `pure_chat` / `negated_action (0 tools)`.
- Mixed Hinglish + action (`"yaar Chrome kholo"`, `"notepad mein hello type karo"`, `"battery check karo"`, `"screenshot lo"`): remained `operational (>0 tools)`.
- Chain self-corrections (`"Open Chrome then no, open Brave"`, `"Search for Python then scratch that, search Java"`, `"Open Notepad then wait, cancel"`, `"Open Chrome then forget that, open Edge"`, `"Open Notepad then stop"`): baseline split into 2 steps -> post-change kept as 1 step (`18/18` chain/correction cases passing, including `CH15–CH18` multi-step splits).

Final `--report` output:
- `ROUTING_TOTAL=109/109` (greeting `14/14`, informal `14/14`, hinglish_chat `12/12`, hinglish_action `6/6`, meta `18/18`, negation `16/16`, session_recall `5/5`, operational `16/16`, held_out `8/8`)
- `CHAIN_CORRECTION=18/18`

---

## 5. Latency & Efficiency Profile (Part 7 — Before vs After)

- **Before optimization:**
  - `first_google_ms` (`select_tools("Search Google for Python dataclasses")`): **`2,707.4 ms`** (`1` PowerShell `Get-StartApps | ConvertTo-Json` subprocess)
  - `warm_p50_ms`: `0.030 ms` (after cache fill)
- **After optimization** (`assistant/tasks_apps.py` + `assistant/tool_registry.py`):
  - Added single-flight locks (`_STARTAPPS_LOCK`, `_SHORTCUTS_LOCK`, `_STORE_APP_LOCK`), explicit `invalidate_app_cache()`, pure-Python Start-menu `.lnk` index (`_get_windows_start_shortcuts()`), and `_WEB_ONLY_NO_DESKTOP` skip for pure web services during `select_tools()`.
  - `import_ms`: `138.8 ms`
  - `first_chat_ms` (`"Hi"`): **`8.59 ms`** (`0` subprocesses)
  - `first_google_ms`: **`2.16 ms`** (`0` subprocesses — **~1,253× faster**)
  - `first_youtube_ms`: **`156.61 ms`** (`0` subprocesses)
  - `warm_p50_ms`: **`0.720 ms`**, `warm_p95_ms`: **`1.104 ms`**, `warm_max_ms`: **`1.455 ms`** (`0` subprocesses)
  - `cache_invalidation_ok=True`
  - `FAST_PATH_MATCH_MS`: `0.014 ms` (`open notepad`, 0 model calls, 0 cloud calls)

## 5b. Multi-Turn, Intent & Database Lifecycle Closure

- **Stateless routing/split & end-to-end intent suite:** [test_wp3d3_multiturn_and_intent.py](file:///C:/Users/shaik%20sohail%20ahmed/.deepai-code/worktrees/JarvisAssistant_V1_2_Config/t3-dc591636/tests/test_wp3d3_multiturn_and_intent.py) — 26 synthetic **stateless per-turn** routing/tool/split sequences (note: previously described loosely as multi-turn conversations; genuine stateful history propagation is now verified separately in `tests/test_wp3d3_stateful_and_corrections.py`!), origin/datadir personality isolation, single-flight cache & invalidation checks, invocation-count checks, and temp-DB lifecycle tests.
- **Genuine stateful multi-turn, execution-level correction, literal formatting & speech-privacy suite:** `tests/test_wp3d3_stateful_and_corrections.py` — proves prior `ai_brain.conversation_history` turns and `call_context.get_chat_context()` actually enter `chat_with_fallback(messages)`, cancelled turns never leak into subsequent turns, **`agent_tools.split_steps()` now collapses self-correction clauses using `command_chain._CORRECTION` (fixing a real bug where `"Open Chrome then actually open Brave."` spawned a 2-step `DesktopExecution` plan that allowed Chrome and blocked Brave!)**, corrected app/search instructions dispatch only the corrected target with mocked model responses, `negated_action` deterministically guarantees zero tool execution even if a misbehaving model emits a tool call JSON (while honestly documenting that single-step operational corrections remain model-dependent), `command_chain.split_chain()` preserves whitespace/newlines/tabs/indentation/escapes/Unicode/paths inside quotes, and `online_stt_allowed` defaults to `False` independently of `online_speech_allowed`.
- **Additional bugs caught & fixed:**
  - `model_router._POLITE_QUESTION_PREFIX_RE`: follow-up prefixes (`"Wait, can you explain..."`) now classify as `meta_explanation`.
  - `command_chain._CONDITIONAL`: added `imagine|suppose` so direct `split_chain()` callers never split hypothetical chains (`"Imagine deleting a file then mute microphone."`).
  - **Real CLI one-shot DB leak fixed:** `main.py` now closes already-imported singletons (`reset_executor`, `reset_control_plane`, `reset_shared_store`) on non-long-lived exits; `reset_control_plane()` now calls `_control_plane.close()` to drain cleanup hooks before closing SQLite. Verified zero `ResourceWarning` with isolated temp `VAVE_DATA_DIR`.
- **Personality review doc:** `docs/phase3/WP3D3_PERSONALITY_REVIEW.md` (30 interactions, incl. 6 verbatim offline `qwen2.5:3b` outputs).

---

## 6. Remaining `BROKEN` Capability — `T-086` (`propose_new_feature`) Recommendation

Facts verified against current source:
- `assistant/system_tasks.py:482` (`propose_new_feature`) appends raw, unredacted markdown directly to repo-tracked `docs/plan.md` (which exists).
- Risk tier is `filesystem.write` (exercised by `tests/test_dry_run.py:56-60`, which asserts dry-run reports `"destructive"`).
- `tests/test_wp3b1_reachability.py:92` pins reachability for `("propose_new_feature", "propose a new feature")`.
- Canonical replacement already exists: `assistant/self_evolution/gaps.py::record_capability_gap` (redaction via `audit._redact_value`, deduplication, `VAVE_DATA_DIR/capability_gaps.json`, atomic temp+`fsync`+replace, status workflow).

Recommendation (do **not** silently enable self-modification; leave `DEF-16` disabled):
- Keep `T-086` scheduled in **`WP-3E.3`** (`3E.3-05`: *"Selection/reachability for `scrape_project_ideas` (`T-110`) and `propose_new_feature` canonical path"*).
- In `WP-3E.3`, convert `propose_new_feature` into a thin compatibility adapter delegating to `record_capability_gap(task_description=description, missing_capability=feature_name, reason="user_requested_feature", proposed_solution=description)` instead of appending unredacted text into `docs/plan.md`, keeping `self_evolution_enabled=False` by default and keeping dry-run/tier protections intact.

---

## 7. Verification Evidence

- Focused Part 1 suite (`test_rc4_publish_fallback`, `test_phase3c_rc4_integrity`, `test_wp3c4_files_clipboard_transforms`, `test_no_new_silent_handlers`, `test_no_silent_errors`): **`37/37 OK` (`5.375s`)**
- Focused WP-3D.3 + affected suites (`test_wp3d3_conversation_eval`, `test_alina`, `test_capability_sheet`): **`41/41 OK` (`12.257s`)**; CLI test re-run after patching `_shortcut_store` mock: **`1/1 OK`, zero `ResourceWarning`**
- `python -m compileall -q assistant tests main.py scripts/phase3_audit.py`: **exit `0`**
- `python scripts/phase3_audit.py --check`: **exit `0`** (`rows=467`, `E0=14, E1=126, E2=264, E3=63`, `BROKEN=1` = `T-086`)
- `assistant.smoke_test.run_smoke_tests()`: **`smoke_ok=True`**
- Full isolated non-input desktop `--strict-warnings` regression gate (`E:\tmp\alina-wp3d3-verify-logs\verified.log`): **`3,553` tests in `1222.202s`, `OK (skipped=3)`, `GATE_EXIT=0`, `real config unchanged: True`**
  - Expected skips (3): `test_netflix_playback.test_real_model_chooses_between_eligible_titles_after_navigation` (live desktop gate) + 2 `test_notepad_workflow` interactive-desktop tests.
  - `git diff --check -- ':!config.json'`: **exit `0`**

---

## 8. Proposed Logical Commit Groups (NOT YET COMMITTED)

1. **`fix(files): clean up staging tmp and roll back failed O_EXCL fallback safely`** (RC4 follow-up, separate from Phase 3D)
   - `assistant/tasks_files.py`
   - `tests/test_rc4_publish_fallback.py`
2. **`fix(conversation): harden intent classification, self-corrections, cancel/continue, and fallback safety`** (WP-3D.3)
   - `assistant/model_router.py`
   - `assistant/command_chain.py`
   - `assistant/commands.py`
   - `assistant/controller.py`
   - `assistant/ai_brain.py`
   - `assistant/brain_prompts.py`
3. **`test(conversation): add reusable 138-check WP-3D.3 evaluation suite and acceptance report`**
   - `tests/test_wp3d3_conversation_eval.py`
   - `docs/phase3/WP3D3_CONVERSATION_ACCEPTANCE.md`
   - `docs/phase3/PHASE_3_TODO.md`

*Never stage or commit `config.json`.*

---

## 9. Recommended Next Step — `WP-3D.1` Plan

After owner reviews and authorizes committing the 3 groups above (and optional live Ollama check for `3D.3-04` / `3H.2`), proceed to **`WP-3D.1`** (Voice Input, Wake Word & STT Pipeline) without changing the owner's voice settings:
1. Audit wake-word gate, listen loop, follow-up window, barge-in cancellation, and `microphone_muted` enforcement across all entry points.
2. Add deterministic fake-audio/fake-recognizer unit & integration tests (zero live mic/speaker access).
3. Verify offline STT failure/timeout/empty-transcript handling and ensure no unauthenticated/remote path can unmute the mic.
4. Profile cold STT/wake-word startup alongside the `select_tools` Start-menu pre-warm candidate identified above.
