---
name: alina-git-checkpoint
description: Create clean, secret-free, independently verified ALINA checkpoints with explicit-path staging and safe non-force pushes. Use only when creating or verifying an authorised Git checkpoint.
---

# ALINA Git Checkpoint

1. Verify branch, HEAD, worktrees, and `config.json` SHA-256. Never use `git add .`, `git add -A`, `reset --hard`, `stash`, or force-push.
2. Always exclude `config.json`, `config.local.json`, `data/`, `.wav`/`.mp3`/`.onnx`/`.bin`/`.db`/`.sqlite`/`.lock`/`.log`/`.env`, and external voice folders.
3. Scan outgoing diff (`git diff 1de1563..HEAD` or target base) for secrets before pushing.
4. Verify the committed candidate in a disposable clean worktree (`git worktree add --detach`) with `ALINA_VOICE_PACK` unset and the full isolated `--strict-warnings` gate.
5. Behind a local TLS-inspecting proxy on Windows with `GIT_SSL_CAINFO` set, pass `-c http.sslBackend=openssl` (never disable TLS verification). Verify remote SHA with `ls-remote`.
