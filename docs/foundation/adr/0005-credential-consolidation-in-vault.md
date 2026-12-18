# ADR-0005: Vault-only credential storage; migrate legacy plaintext — Proposed

## Context
The vault exists and works (`control/secrets.py`: capability-scoped
`secret://` resolution, redaction). Yet 7 sensitive keys sit plaintext in
`config.json`, and Google OAuth tokens live plaintext in the project
root (`token_workspace.json`, legacy `token.json`, `credentials.json`)
via two competing stacks (`workspace/auth.py`, `calendar_sync.py`) (F-07).

## Decision (proposed)
Vault is the only at-rest secret store. Config holds `secret://` refs.
Legacy token files migrate read-once → vault → deletion advised;
`calendar_sync` legacy reads become a timed migration shim, then delete.
Doctor gains a failing check while plaintext secrets remain.

## Alternatives considered
- **Status quo (gitignore + redact-on-share)**: rejected — protects the
  repo, not the disk; root tokens are one zip-slip from disclosure.
- **OS keychain storage**: deferred — platform variance (dpapi/libsecret)
  vs existing portable vault; revisit only if vault threat model changes.

## Consequences
User-data-touching: its own approval gate in 2G, migration tested on
fixtures first. `data_backup` already warns archives contain `secret.key`.

## Phase 2G local implementation status — implemented on synthetic profiles; ADR stays Proposed

Implemented and tested on synthetic profiles only: scoped vault entries staged
before publishing config references; explicit migration that keeps conflicts,
retired residue and backups and recovers interrupted writes; serialized key
bootstrap with compare-and-insert rows; scoped resolution for cloud, mail, Git,
Home Assistant, remote, channel, ntfy and push VAPID consumers; fail-closed
Twilio/WhatsApp webhook verification; one Google token owner with verified-copy
migration and no plaintext refresh/consent writes; sanitized config backups and
an ordinary data-backup boundary that excludes the vault key, vault rows and
credential-bearing raw files (credentials recover only from the encrypted
`secrets_backup` bundle).

Not established: vault-only storage for every legacy/external credential.
Google `credentials.json`, legacy token files, web-push subscription payloads,
legacy archives/logs and real owner residue still need owner review. Rollback
per D1–D3: keep the verified key/database pair; forward-repair references from
the encrypted recovery record or restore a verified bundle into a fresh
profile; never emit a plaintext downgrade. Historical exposure remains F-07, an
owner-controlled release blocker. See `../FOUNDATION_ACCEPTANCE_REPORT.md`.
ADR acceptance is not claimed.
