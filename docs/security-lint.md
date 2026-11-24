# Security lint triage

`bandit -r assistant gui` is part of the review habit. These findings
recur every run and are accepted **by design**; this file records why so
the next person does not re-triage or "fix" them into breakage.

## Accepted findings

- **B602/B605 (shell=True, `os.system`)** in `system_tasks.py`,
  `tasks_windows.py`, `dev_tools.py`: this is the
  `run_terminal_command` tool and developer automation. Running shell
  commands is the product's job; the protections are architectural, not
  syntactic: `shell_guard.py` blocklists disasters before execution,
  `guard.call` tier-checks the call, destructive tier needs approval,
  and the kill switch freezes everything.
- **B310 (urllib scheme audit)** across the API clients (telegram,
  github/gitlab, home, cloud): the URLs are configured endpoints
  (`https://api.telegram.org/...` etc.), not user-typed. The one URL a
  user does configure freely - `update_check_url` - is scheme-checked
  in `assistant/update_check.py` (http/https only).
- **B104 (bind 0.0.0.0)** in `api/server.py`: the paired phone reaches
  the desktop over the LAN; binding localhost would break it. Every
  data call carries a device token, tokens expire and rotate, and rate
  limits are persisted. `api_host` is configurable if a user wants
  localhost only.
- **B105 (hardcoded password '')**: the empty default for a password
  setting, meaning "not configured" - the real value lives in the
  encrypted secret store, never in code.

## Not accepted, fixed in code

- B324 (SHA1) in `folder_knowledge.py`: the digest only names a folder
  across restarts; marked `usedforsecurity=False` so lint stays quiet
  for the right reason.
- Any undefined name: never acceptable (see `tests/test_latent_name_errors.py`).
