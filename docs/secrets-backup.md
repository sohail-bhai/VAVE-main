# Secrets Backup Runbook

## Why this exists

VAVE encrypts every stored credential with a key in `data/secret.key`, kept
outside the database on purpose. The trade: if that file is lost (dead drive,
fresh install, accidental delete), the whole vault is unreadable even though
`control.db` still holds the rows. Back up the key plus the vault now, while
everything works.

The bundle also carries the free cloud brain's per-provider keys
(`cloud_api_keys`), which live in `config.local.json` rather than the vault, so
a restore does not quietly lose every provider key.

## Back up

```powershell
venv\Scripts\python.exe -m assistant.secrets_backup export --out C:\backups\vave-2026-09-15.vault --passphrase "a long phrase you will remember"
```

What you get: one file holding `secret.key` and every encrypted secret row,
itself encrypted with your passphrase. The secret *values* are never
decrypted during export — they travel in their stored form.

Store the bundle somewhere the computer is not: a USB stick, a second
machine, a password manager's file attachment. losing the bundle AND the key
is the same as having no backup.

## Check a bundle

```powershell
venv\Scripts\python.exe -m assistant.secrets_backup verify --in C:\backups\vave-2026-09-15.vault --passphrase "..."
```

This decrypts and lists secret names and their capability scopes. It writes
nothing. A wrong passphrase fails cleanly with "Wrong passphrase".

## Restore after a reinstall (or a lost key)

1. Install VAVE fresh and run it once so `data/` exists (do not pair anything
   yet unless you want to).
2. Restore — this overwrites credentials, so it needs `--yes`, and it needs
   `--force` if a key file already exists:
   ```powershell
   venv\Scripts\python.exe -m assistant.secrets_backup restore --in C:\backups\vave-2026-09-15.vault --passphrase "..." --yes --force
   ```
3. Verify: `verify` the bundle again, then start VAVE and run one command
   that needs a credential (e.g. "read my emails" for Gmail). If it works,
   the restore worked.

## Ordinary data backup is separate (Phase 2G)

`python -m assistant.data_backup` archives ordinary profile state (notes, tasks,
approvals, journal, control database). It deliberately excludes `secret.key`,
the vault's encrypted rows, the browser profile, OAuth token/credential files
and `config.local.json`. An ordinary archive alone cannot reveal or re-enable a
credential; recover credentials by restoring the encrypted bundle from this
tool into the restored profile. Legacy keys still in config are exported into
the encrypted bundle and restored as vault rows plus `secret://` references,
never as plaintext config.

## Rules the tool enforces

- `export` fails loudly when there is no key file (nothing to back up), and
  refuses while `VAVE_SECRET_KEY` supplies an external key (back that key up
  separately; it is never copied into a bundle).
- `restore` refuses without `--yes`, refuses to clobber an existing key without
  `--force`, and refuses when another key is configured externally.
- A bundle only restores into a VAVE whose code understands its version
  (currently v1).
