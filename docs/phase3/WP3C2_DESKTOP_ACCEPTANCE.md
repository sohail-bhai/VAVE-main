# WP-3C.2 — Desktop App, Window & Input Automation Report

**Date:** 2026-12-26  
**Base checkpoint:** `feature/alina-browser-stabilization-wp3c1` @ `ee71deb`
**Work state:** Committed & pushed as `feature/alina-desktop-stabilization-wp3c2` @ `6298c93` (`config.json` untouched). Follow-up desktop defects `DEF-30`..`DEF-34` are recorded in `ROOT_CAUSE_REGISTER.md`.
**Scope:** 42 assigned rows (`T-022`, `T-024..027`, `T-040`, `T-042`, `T-046`, `T-049..051`, `T-074`, `T-075`, `T-077..079`, `T-081`, `T-083..085`, `T-099`, `T-100`, `T-111`, `T-120`, `T-122`, `T-123`, `T-131`, `T-135`, `T-138`, `T-139`, `T-144`, `V-15`, `V-25..27`, `V-29`, `V-31`, `V-32`, `G-20`, `B-21`, `B-30`, `I-11`).  
**Owner blockers / deferred:** `F-07` remains open; `DEF-26`/`DEF-27`/`DEF-28` stay tracked for `WP-3E.1`. `DEF-29` was fixed in `3264352` and hardened via typed `_AmbiguousStepError` (`DEF-34`).

## 1. Fixes Applied

1. **Modifier-key cleanup (`assistant/tasks_windows.py`):** `_safe_hotkey()` wraps `pyautogui.hotkey(*keys)` and releases modifier keys (`ctrl`, `alt`, `shift`, `win`, `command`) in reverse order on exception or cancellation.
2. **Unicode clipboard preservation & cancellation (`type_text`):** Checks `call_context.check_cancelled()` before typing/pasting, restores prior clipboard contents in `finally:` on the Unicode/symbol paste path, and uses `_safe_hotkey(pyautogui, ("ctrl", "v"))`.
3. **Cancellable wait (`wait`):** Replaced monolithic `time.sleep(duration)` (up to 30s) with `0.1s` polling slices checking `call_context.check_cancelled()`.
4. **Drag/scroll error propagation & mouse release (`drag_and_drop`, `scroll`):** Re-raises `DesktopBlocked`/`Cancelled` instead of swallowing them; calls `pyautogui.mouseUp()` on drag interruption; prefixes failure returns with `"Failed: ..."` so `execution_result.from_legacy()` classifies them honestly as `FAILED` instead of `SUCCEEDED`.
5. **Focus verification (`focus_window`):** Checks `call_context.check_cancelled()` and reports `"Failed to verify focus moved to '...'"` if `activate_window()` returns `False`.
6. **Line-write safety & verification (`assistant/tasks_windows_uia.py::write_to_screen_line`):** Validates `line_number >= 1` (previously `0` mutated the last line!), checks `call_context.check_cancelled()`, verifies `vp.Value` after `SetValue()`, and enforces `check_input()` + `ctrl` cleanup on the keyboard fallback.
7. **Launch safety (`assistant/tasks_apps.py::open_app`):** Checks `call_context.check_cancelled()` inside the window-wait loop and sets `_LAST_OPENED_APP` only after an existing or launched window is confirmed.
8. **Clipboard overwrite safety (`type_text`):** Checks `pyperclip.paste() == body` before restoring previous clipboard contents so newer user copies made mid-paste are never clobbered.
9. **`DEF-29` fallback ambiguity (`assistant/control/executor.py`):** `_try_fallback_branch()` now calls `_ambiguous_failure(task_id, step, fb_effects)` on exception or `not res.ok`, and caller returns without overwriting the ambiguous-failure detail.

## 2. Direct Test Coverage (All 13 Previously Unverified WP-3C.2 Tools)

All 13 previously `E1 / UNVERIFIED` tools now have direct behavioural tests in [test_wp3c2_desktop_reliability.py](../../tests/test_wp3c2_desktop_reliability.py) (`14/14 OK` incl. clipboard-overwrite guard and `DEF-29`):
- `double_click_at` (`T-040`), `drag_and_drop` (`T-042`), `move_mouse` (`T-078`), `mute_volume` (`T-079`), `press_hotkey` (`T-084`), `press_key` (`T-085`), `restart_laptop` (`T-099`, verified in `DESTRUCTIVE_TOOLS`), `right_click_at` (`T-100`), `scroll` (`T-111`), `shutdown_laptop` (`T-122`, verified in `DESTRUCTIVE_TOOLS`), `take_screenshot` (`T-131`), `type_text` (`T-135`), `write_to_screen_line` (`T-144` & `G-20`).

Combined with existing suites (`test_desktop_execution`, `test_media_and_window`, `test_window_lookup`, `test_tasks_windows_logic`, `test_app_watcher`, `test_desktop_native`, `test_ocr_click`, `test_notepad_workflow::DialogOwnershipTests`):
- **`python scripts/run_desktop_gate.py --skip-live` → PASS (5/5 fixture targets, 37/37 tests, exit 0).**
- Remaining 29 WP-3C.2 rows keep their existing verified E2/E3 coverage; live interactive desktop tier (`NotepadWorkflowTests`, `NetflixPlaybackTests` real-model test, `I-11`) remains explicitly opt-in and unexecuted without owner desktop authorization.

## 3. Remaining Limitations & Live Verification Needs (Phase 3H.3)

- Real interactive Windows desktop tests (`python scripts/run_desktop_gate.py` without `--skip-live`) require an idle authorized desktop session.
- Real DPI/multi-monitor coordinate calibration and hardware audio/media keys require live owner-session verification.
- `DEF-29` (`control/executor.py` `fb_effects` ambiguity handling) was resolved in `3264352` and further hardened with typed `_AmbiguousStepError` (`DEF-34`); no longer deferred.
