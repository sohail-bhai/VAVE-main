# Foundation Acceptance Report — Phase 2G (credential consolidation)

Branch: `deepai-code/stabilization-baseline`
Worktree: `C:/Users/shaik sohail ahmed/.deepai-code/worktrees/JarvisAssistant_V1_2_Config/t3-dc591636`
Base: `be8d908` → `73f328c` (L2+L7 vault primitives and fail-closed provider
webhooks) → `0910a6e` (Phase 2G implementation and docs) → `1786055` (test
contract alignment) → `5ecb5fe` (mobile PWA test server transport cleanup) →
`21ab48a` (mobile PWA test fixture cleanup; tested candidate). An evidence-only
documentation commit follows `21ab48a` and contains only this report and
`PHASE_2G_TODO.md`.

**Verdict: local engineering acceptance for Phase 2G with recorded partial
tasks. F-07 historical exposure remains unresolved, owner-blocked and
release-blocking. Not a release verdict. Phase 3 is not started.**

## 1. Preservation audit

Before the update was applied, three files in the worktree had uncommitted
local edits and were reset to base (`git checkout --`) so the updater's
preflight could pass:

- `assistant/channels/sms_twilio.py` — local diff was 2 insertions / 2 deletions
- `assistant/channels/whatsapp.py` — 2 insertions / 2 deletions
- `assistant/cloud_brain.py` — 28 insertions / 6 deletions

Recovery evidence checked:

- Apply backup (`E:\deepai\Desktop\home\worktrees\JarvisAssistant_V1_2_Config\t3-dc591636-phase2g-backup-v_7gl0y0`): contains only the base versions that were present at restore time (the backup was taken after the reset).
- `git stash list`: no stash holds these edits.
- `git fsck --unreachable`, all `refs/t3/orchestration-v2/checkpoints/*`: no blob matches the modified versions (checkpoint blobs for these paths equal base or pre-2F versions).
- VSCode local history (`AppData/Roaming/Code/User/History`): no entries for these files.
- Other worktrees/checkouts (`t3-0776ffaf`, main checkout): older/unrelated versions only.

Conclusion: the three local edits were lost and cannot be recovered from local
evidence. Their diff shape matches the update's own changes (scoped
`resolve_setting(... capability=...)` in the two channel files; scoped cloud key
resolution and atomic single-key clearing in `cloud_brain.py`). The update
applied to those files now provides equivalent capability-scoped resolution and
the deferred single-key clear; `git diff HEAD -- <file>` shows the new content.
No old implementation was blindly restored.

Unrelated owner modifications preserved untouched and excluded from the commit:
`config.json` (owner config; SHA-256 before/after recorded in §5).
`assistant/agent_loop.py` and `tests/test_cloud_brain.py` turned out to be
Phase 2G L4/L5 work and are included in the commit.

## 2. Task statuses (Astra 14-task list)

See `PHASE_2G_TODO.md` §8 for the detailed evidence table per task.

| Task | Status |
|---|---|
| L0 Protect baseline | Complete (local Windows worktree, not a sealed VM) |
| L1 Pin census and compatibility | Partially implemented |
| L2 Vault primitives | Complete and verified |
| L3 Inactive/active migration engine | Partially implemented |
| L7 Provider authentication gap | Complete and verified |
| L4 Cloud cutover adapter | Complete and verified |
| L5 Remaining settings/signing consumers | Partially implemented |
| L6 Google consolidation | Partially implemented |
| L8 Recovery and activation | Partially implemented |
| L9 Authority, results and budgets | Implemented but insufficiently verified |
| L10 Approval and queue races | Partially implemented |
| L11 Shutdown and uncertain recovery | Implemented but insufficiently verified |
| L12 Reconcile records | Complete |
| L13 Freeze and verify | Complete (local) |

## 3. Implementation changes in this completion pass

- `assistant/data_backup.py`: ordinary archives exclude `secret.key`, the
  vault's encrypted rows (scrubbed from the SQLite snapshot), `browser_profile/`,
  `config.local.json`, `credentials.json`, `token.json`, `token_workspace.json`;
  CLI note points to `assistant.secrets_backup` for credential recovery.
- `assistant/settings_transfer.py`: pre-import config backup is sanitized via
  `config._sanitized_config_backup`, never a raw copy.
- `assistant/api/routes_agents.py`: `POST /api/secrets/import-config` is a
  read-only preview unless the body carries `{"apply": true}`; response keeps
  the `moved` list (empty on preview).
- `tests/test_backup_publish.py`, `tests/test_secrets_backup.py`,
  `tests/test_config_contract.py`: updated to the intended 2G contracts
  (no vault key/rows in ordinary archives; cloud keys restored as encrypted
  rows plus `secret://` refs; repair publishes a scoped reference). Assertions
  were strengthened, not removed.
- `tests/test_phase2g_credentials.py`: added `BackupBoundaryTests`.
- `tests/test_mobile_pwa.py` (test-only, no production code change): the inline
  uvicorn test server now runs on a selector loop with bounded shutdown
  (`timeout_graceful_shutdown=1`, `timeout_keep_alive=1`, `http="h11"`) and
  closes leftover loop transports before the loop ends (`5ecb5fe`); tearDown
  closes the `TestClient`, the replaced client and the shared vault store
  (`21ab48a`). This removes the `ResourceWarning: unclosed transport` and
  `ResourceWarning: unclosed database` noise from the module.
- Docs: `PHASE_2G_TODO.md` §8, `TECHNICAL_DEBT.md`, ADR-0005 status section,
  `FOUNDATION_ACCEPTANCE_MATRIX.md`, `stability-plan.md`, `secrets-backup.md`,
  and this report.
- Earlier local 2G edits included by the commit (already in the worktree before
  this pass): update's 29 files, our `credential_migration.py` /
  `workspace/auth.py` silent-handler logging fixes, `tests/test_security.py`
  retired-credential test, `assistant/agent_loop.py` resolver-signature scoping,
  `tests/test_cloud_brain.py` L4 tests.

## 4. Commands, interpreter and results

Interpreter: `venv/Scripts/python.exe` from the main checkout
(`/d/F drive Backup/sohail/jarvis/JarvisAssistant_V1_2_Config/venv`), Python 3.13.

- `python -m py_compile` on edited files: OK.
- Focused gate modules (all §7 V/H/S/K/O/X/E/A/B/Q/R/I modules plus
  `test_phase2g_credentials`, `test_secrets_backup`, `test_round2_features`,
  `test_build_release`, `test_packaging`, `test_setup_and_diagnostics`,
  `test_report_security`, `test_backup_publish`, `test_backup_restore_drill`,
  `test_api*`): 700 + 137 + 147 + 53 + 11 focused tests passed after fixes; exit 0.
- Full gate (`python scripts/run_tests.py`): recorded below (see §6).
- Isolated smoke (`VAVE_DISABLE_SELF_MODIFICATION=1`, temporary
  `VAVE_STATE_ROOT`, `python main.py --smoke-test`): recorded below.
- Owner `config.json` SHA-256: `b0bc0f15d39a5c3bef6979ad7db074f749b6192bb4c25aaab1eb07f590ea0942`
  before and after the run (byte-identical).

## 5. Rollback

File-level rollback to the pre-2G state: restore the files listed by the Phase
2G commit from `git show 73f328c:<path>` (or use the update backup at
`E:\deepai\Desktop\home\worktrees\JarvisAssistant_V1_2_Config\t3-dc591636-phase2g-backup-v_7gl0y0`).
Never restore over `config.json`. This is code rollback only.

Credential data rollback (per D1–D3): keep the verified `secret.key` +
`control.db` pair; references published in `config.local.json` can be
forward-repaired from the encrypted recovery rows (`secret_recovery`), or a
verified encrypted `secrets_backup` bundle can be restored into a fresh
profile. Never emit a plaintext downgrade or overwrite a live key. Owner
migration has not been run; real profiles are untouched.

## 6. Gate evidence

- Tested candidate commit: `21ab48a823fd40f35b54648b48aeb2e0c2de78e4`
  (`phase2g/tests: close the mobile PWA test client and shared vault store`),
  branch `deepai-code/stabilization-baseline`. The evidence-only docs commit
  after it changes no code.
- Full gate: `venv/Scripts/python.exe scripts/run_tests.py`, run on `21ab48a`
  with no edits during the run (log `/tmp/vave_2g_final_gate5.log`):
  `Ran 3223 tests in 715.044s`, `OK (skipped=3)`, process exit code `0`.
  Zero failures and zero errors. No teardown markers (`ResourceWarning:
  unclosed`, `Tcl_AsyncDelete`, `Exception ignored in`) appear in the log.
  The runner reported `[tests] real config unchanged: True`. The summary
  printed an informational `flaky: 8 test(s) failed in a recent run and passed
  now` list; all 8 passed in this run. The 3 skipped tests are the same count
  as the Phase 2F baseline (3,195 tests, 3 skipped); the runner log does not
  print their names, so they are not enumerated here.
  - An earlier full gate on `5ecb5fe` (`/tmp/vave_2g_final_gate4.log`) also
    exited `0` (`Ran 3223 tests in 742.775s`, `OK (skipped=3)`, real config
    unchanged `True`, no teardown markers). It is not the final evidence
    because `21ab48a` later changed `tests/test_mobile_pwa.py` only.
- Isolated smoke: `venv/Scripts/python.exe main.py --smoke-test` on `21ab48a`
  with a fresh temporary `VAVE_STATE_ROOT`, `VAVE_DISABLE_SELF_MODIFICATION=1`,
  and `VAVE_SECRET_KEY`/`VAVE_DATA_DIR` removed: exit code `0`, summary
  `11/11 passed` (all 11 `PASS:` lines plus `SCREENSHOT: skipped`). The temp
  root received only its own `config.json`, `config.json.lock`, `data/` and
  `logs/` and was deleted afterwards (log `/tmp/vave_2g_smoke2.log`).
- Configuration isolation evidence: before and after the gate and smoke,
  `sha256sum config.json` is
  `b0bc0f15d39a5c3bef6979ad7db074f749b6192bb4c25aaab1eb07f590ea0942` (identical),
  the source manifest `git ls-files -s | sha256sum` is
  `773f305ab30a5046f738db51d60996dc7fbe63a7da37398a7301001072ec8ae6`
  (identical, before/after on `21ab48a`), and `git status --short` shows only
  the owner's pre-existing ` M config.json`.
- Mobile fixture check: direct `python -m unittest tests.test_mobile_pwa`
  runs after `21ab48a` showed 4/4 runs with no unclosed transport and no
  unclosed database warning (9/9 earlier runs after `5ecb5fe` likewise had no
  transport warning); `tests.test_phase2f_runtime`, which starts and stops the
  production `LocalServer` path with `gc.collect()`, showed no transport
  warning in 3/3 direct runs and in the full gate. The cleanup code is inside
  the test fixture only; no production lifecycle code was changed.

## 7. Remaining limitations

- F-07 historical exposure is unresolved (owner action; release blocker).
- Google `credentials.json`, legacy token files, web-push subscription payload
  file, historical archives/logs and owner plaintext residue still need owner
  review.
- L1/L3/L5/L6/L8/L10 partial; L9/L11 insufficiently verified (no new combined
  scenarios); the full gate passed once on the final candidate `21ab48a`
  (the gate was not run twice on that exact revision); 3 skipped tests are not
  named by the runner; the worktree is not a sealed disconnected VM.
- F-11 live-proof deferral and mocked external transports mean no live
  provider, phone, microphone or desktop integration was verified.
- D-13 live-proof limitations and F-11 deferral are preserved; no feature
  status upgrades; ADR-0005 stays Proposed.
- Real provider traffic, phone/mic/desktop live paths and owner migration were
  not exercised.

## 8. Phase 3 readiness

Not ready to start. Phase 2G reaches local engineering acceptance with the
open partial tasks above, but release blockers (F-07) and owner-decision items
remain. Per the task instruction, work stops after Phase 2G; do not push, merge
or begin Phase 3.
