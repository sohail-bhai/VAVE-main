---
name: alina-security-review
description: Audit ALINA diffs for credential isolation, origin/guard boundaries, fail-closed gates, HTTP redirect hardening, and secret redaction. Use when modifying auth, config, cloud, networking, guard, or self-evolution code.
---

# ALINA Security Review

Check every changed file against these invariants:
- **Credentials & config:** secrets live only in vault / `config.local.json` (`secret://` refs); never commit `config.json`, `config.local.json`, or `data/cloud_usage.json`; redact secrets in logs/errors/exceptions.
- **Fail-closed:** uncertainty/errors in auth, self-evolution (`DEF-20`), or protected-key checks must deny/disable. Preserve `VAVE_DISABLE_SELF_MODIFICATION=1`.
- **Authorization & origin:** never bypass `guard.call`, `confirm.ask`, `DESTRUCTIVE_TOOLS`, or origin isolation. Cloud models propose; never grant execution authority.
- **HTTP redirects:** credential-bearing requests must use `assistant.web_api.open_checked()` (`block_downgrade=True`, `reject_cross_origin_credentials=True`, `allowed_hosts`).
- **Release blocker:** keep `F-07` (`DEF-01`/`DEF-02`) explicitly open until owner credential rotation.
