# VAVE Phase 2G — implementation checkpoint

**Verdict: Partial implementation; final foundation acceptance pending.**

This patch is based on the uploaded `VAVE-Phase2G-Source.zip`, not the older public GitHub main branch. The archive contains some Phase 2G changes already, but no Git metadata or `docs/foundation/PHASE_2G_TODO.md`. Exact HEAD and coverage of Astra's 14-task plan therefore cannot be independently established. The patch does not overwrite the local TODO file. No push, merge, external credential operation, live migration or owner profile change was performed.

## Delivered changes

- Explicit profile credential migration checks source conflicts, validates destination scope and readback, publishes the local reference before scrubbing the primary source, and supports retry following interrupted writes. Retired Telegram values and ambiguous sources remain untouched.
- New managed credential edits stage encrypted scoped rows before publishing references. Existing different credentials are not overwritten; failed publication retains the prior usable reference. Versioned staging rows may remain after a failed write and need operator-safe cleanup later.
- Vault inserts with `only_if_absent` use atomic SQLite conflict handling, and key initialization uses a strict OS lock and atomic publication. Existing encrypted rows cannot silently receive a replacement key when the key is missing.
- Credential resolution is scoped for relevant cloud, mail, channel, notification, Git, Home Assistant, remote and web-push consumers. Old unresolved references do not become outgoing credential values.
- Existing fail-closed webhook signature validation is preserved, now using the owning plane's vault for POST verification. Disabled channels reject requests and duplicate Twilio form fields are refused before routing. This is not a full webhook replay/identity or live-provider audit.
- Google Workspace is the canonical OAuth token writer. Token refresh/authorization no longer falls back to plaintext writes. The independent Calendar token-writing flow is removed; existing valid legacy credentials remain readable. Explicit verified-copy migration detects conflicts and retains old files. An expired legacy token may require explicit migration or reconnection. Google client credential files remain a separate migration concern.
- Diagnostics scrub managed credential settings; doctor reports legacy credential locations without showing values. The complete log/export/backup surface is not certified secret-free.
- Configuration registry reconciled to 161 top-level defaults (including the 10 orchestration controls and WhatsApp app secret); no feature-status upgrades.
- Added 17 focused migration and concurrency tests and 2 webhook regressions; existing tests adjusted only where intended credential contracts changed. Shared test-vault cleanup added.

## Verification performed

| Check | Result |
|---|---|
| Python compileall (assistant, tests, GUI, entrypoints) | Exit 0 |
| Final fixed-source targeted regression gate | 400 tests, OK, exit 0 (25.462 seconds) |
| Earlier exploratory broad run | 187 tests: 170 passed, 17 GUI import errors (missing customtkinter) |
| Additional Google Workspace test module | 10 tests: 6 passed, 3 failed at missing Google auth dependency guard, 1 import error (google_auth_oauthlib absent); exit 1 |
| Real Google/Twilio/WhatsApp or other accounts | Not accessed |
| Windows full gate / production smoke | Not executed in this Linux environment |

The final targeted gate included the new synthetic SQLite/Fernet tests, vault/backup tests, channels, configuration, cloud and push, diagnostics, API authentication and route surface, GitLab and Home Assistant, execution-result and orchestration contracts, and recovery tests. The 400 passing tests do not replace the previous 3,195-test Windows gate. The Google module failures remain unverified until its dependencies are available; the test results were not changed or suppressed to manufacture a pass.

## What remains before Phase 2G acceptance

1. Reconcile the actual Astra TODO (not supplied) against these changes; do not blindly mark all 14 tasks done.
2. Complete and independently test legacy config repair, encrypted backup/restore across profiles and data-migration rollback, OAuth client-secret storage, remaining legacy/external consumers and export/log redaction. Explicitly review old plaintext artifacts with the owner. Do not migrate or remove real credentials just to run tests.
3. Finish the integrated ADR audit, including identity vs origin, cross-subsystem cancellation/recovery, authoritative GUI state under overflow, and remaining registry census (other than config keys). Queue stress passed in the selected synthetic tests; no complete runtime claim is made.
4. Run the full Windows gate against the exact applied revision, then an isolated smoke gate. Resolve failures before using the new code with live accounts. Repeat the full gate for final acceptance.
5. F-07 historical exposure is unresolved and remains a release blocker. F-11 and D-13 remain as previously documented. No Phase 3 work was started.

## Apply and rollback instructions

Extract the update ZIP into a **separate directory**, not directly into the project. Stop VAVE and all coding agents first. The included updater refuses mismatched source files (only CRLF/LF differences are tolerated), wrong Git branches, and unexpected existing new files. It checks payload hashes, saves a backup of changed files outside the project, checks post-write hashes, and preserves `config.json` and `config.local.json`. No credential data files are part of the patch.

From the extracted update directory, using the Python interpreter normally used for VAVE:

```powershell
$project = "$env:USERPROFILE\.deepai-code\worktrees\JarvisAssistant_V1_2_Config\t3-dc591636"
python .\apply_update.py --project "$project"
# Only if dry run passes and you have stopped VAVE/agents:
python .\apply_update.py --project "$project" --apply
```

Save the backup path printed by the updater. If necessary, restore the original code with:

```powershell
python .\apply_update.py --project "$project" --rollback "<printed backup path>"
```

Rollback is file-level only; it is not a credential database migration rollback. It refuses to overwrite subsequently edited files. Keep VAVE stopped until the patch is verified. In the project worktree run:

```powershell
Set-Location $project
python -m compileall -q assistant tests gui main.py vave_gui.py
python -m unittest tests.test_phase2g_credentials tests.test_workspace_auth tests.test_channels -v
python scripts/run_tests.py
```

For the smoke test only, set an isolated `VAVE_STATE_ROOT` and `VAVE_DISABLE_SELF_MODIFICATION=1`, run `python main.py --smoke-test`, and restore previous environment variables afterwards. The full runner must not use the global freeze variable because isolated self-evolution tests require their ordinary expected behaviour. Do not push or merge until final acceptance and owner authorization.
