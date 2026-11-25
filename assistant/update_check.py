"""Read-only update check against a published latest.json.

The product never auto-updates and never calls home on its own: this
check runs only when the doctor asks, and only against a URL the user
configures. With no URL set it says exactly that - unconfigured, not
up to date. The published file is one field: {"version": "1.7.0"}.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request


def check_for_update(url: str = "", timeout: float = 5.0) -> dict:
    """Compare the running version with a published latest.json.

    Returns {"status": "ok"|"outdated"|"unconfigured"|"error",
             "detail": str}. Read-only: one GET, no install, no phone-home
    beyond the fetch itself, and only when explicitly configured.
    """
    from assistant.config import get_setting
    from assistant.crash_report import app_version

    url = str(url or get_setting("update_check_url", "")).strip()
    if not url:
        return {"status": "unconfigured",
                "detail": "no update feed configured "
                          "(set update_check_url in config.json)"}
    if not url.lower().startswith(("http://", "https://")):
        return {"status": "error",
                "detail": "update_check_url must start with http:// or "
                          "https:// - refusing other schemes"}
    current = app_version()
    try:
        request = urllib.request.Request(
            url, headers={"User-Agent": "TEJAS-update-check"})
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
        latest = str(payload.get("version", "")).strip()
    except (urllib.error.URLError, OSError, ValueError) as error:
        return {"status": "error",
                "detail": f"update feed unreachable: {error}"}
    if not latest:
        return {"status": "error",
                "detail": "update feed answered but has no version field"}
    if latest == current:
        return {"status": "ok",
                "detail": f"up to date ({current})"}
    return {"status": "outdated",
            "detail": f"installed {current}, published {latest} "
                      "(download from the release page; TEJAS never "
                      "self-installs)"}
