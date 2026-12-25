---
name: alina-regression
description: Run ALINA targeted tests, failure log extraction, and isolated non-input desktop strict-warnings gates safely without audio, mic, or desktop side effects. Use when verifying edits or triaging test failures.
---

# ALINA Regression & Verification

- **During edits:** `python scripts/dev.py tests --changed` then run the targeted `unittest` modules (ALINA uses `unittest`, not `pytest`).
- **Triage logs without context bloat:** `python scripts/dev.py failures <path-to-log>`.
- **Mandatory isolation env:** clear `HTTP_PROXY`/`HTTPS_PROXY`/`ALL_PROXY`, set `NO_PROXY=*`, `SDL_AUDIODRIVER=dummy`, `ALINA_ISOLATED_TEST_DESKTOP=1`, `HF_HUB_OFFLINE=1`, `PYTHONUTF8=1`.
- **Final gate:** run `scripts/run_tests.py --strict-warnings` on an isolated non-input Windows desktop after the final code change; verify `real config unchanged: True`, record skips and historical flaky entries honestly.
- Never run bare `python main.py` (starts voice loop); use `python main.py --smoke-test --no-speech`.
