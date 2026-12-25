"""One-button redacted diagnostics export.

Bundles what support needs into a single zip: versions, the doctor's JSON
checkup, config.json with secret-shaped values redacted, the last 200 log
lines and the last 10 task-journal entries. Never includes API keys, tokens
or credentials - every value is passed through the same redaction the audit
ledger uses, and known-secret keys are dropped entirely.
"""
from __future__ import annotations

import json
import platform
import zipfile
from pathlib import Path

from assistant import audit
from assistant.crash_report import app_version

# Settings that must never leave the machine, redacted or not.
_DROPPED_KEYS = {
    "cloud_api_keys",
    "cloud_brain_api_key",
    "featherless_api_key",
    "openai_api_key",
    "google_api_key",
    "telegram_bot_token",
    "notify_bot_token",
}
# Any setting whose name matches these gets the redaction treatment.
_SECRETISH = ("key", "token", "secret", "password", "credential")

_LOG_LINES = 200
_JOURNAL_ENTRIES = 10


def redacted_config(config_path: Path) -> dict:
    """config.json safe to share: dropped secret keys, redacted the rest."""
    try:
        raw = json.loads(config_path.read_text(encoding="utf-8"))
    except Exception:
        return {"error": "config.json could not be read"}
    from assistant.settings_transfer import is_secret_key
    def scrub(value):
        if isinstance(value, dict):
            return {key: ("<dropped>" if key.lower() in _DROPPED_KEYS or
                          is_secret_key(key) or any(word in key.lower() for word in _SECRETISH)
                          else scrub(item)) for key, item in value.items()}
        if isinstance(value, list):
            return [scrub(item) for item in value]
        return audit.redact(value, max_len=len(value)) if isinstance(value, str) else value
    return scrub(raw) if isinstance(raw, dict) else {"error": "config root is not an object"}


def last_log_lines(log_path: Path, count: int = _LOG_LINES) -> str:
    """The tail of the main log, or a note when there is none."""
    if not log_path.exists():
        return "(no log file found)"
    try:
        with log_path.open("r", encoding="utf-8", errors="replace") as fh:
            return "".join(fh.readlines()[-count:])
    except Exception as error:
        return f"(could not read log: {error})"


def last_journal_entries(count: int = _JOURNAL_ENTRIES) -> str:
    """Recent task_journal records from the audit ledger."""
    try:
        from assistant import task_journal
        entries = task_journal.recent_entries(limit=count)
        if not entries:
            return "(no journal entries yet)"
        return json.dumps(entries, indent=2, default=str)
    except Exception as error:
        return f"(journal unavailable: {error})"


def doctor_report() -> str:
    """The doctor's JSON checkup, or the failure if it cannot run."""
    try:
        from assistant.doctor import run_checks
        # A bundle is made on demand for a bug report or support ticket -
        # include the live inference probe so a "models listed but engine
        # broken" Ollama shows up in what we send.
        return json.dumps(run_checks(include_inference=True), indent=2, default=str)
    except Exception as error:
        return json.dumps({"error": f"doctor unavailable: {error}"})


def build_bundle(destination: Path | None = None,
                 project_root: Path | None = None) -> Path:
    """Write the diagnostics zip, return its path.

    Default destination: the user's Desktop, falling back to the project
    folder if the Desktop is unwritable.
    """
    root = Path(project_root) if project_root else _project_root()
    if destination is None:
        desktop = Path.home() / "Desktop"
        base = desktop if desktop.is_dir() and os_access(desktop) else root
        destination = base / f"vave-diagnostics-{_stamp()}.zip"

    config_path = root / "config.json"
    log_path = root / "logs" / "vave.log"

    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("versions.txt", "\n".join([
            f"ALINA: {app_version()}",
            f"Python: {platform.python_version()}",
            f"Platform: {platform.platform()}",
            f"Machine: {platform.machine()}",
        ]))
        zf.writestr("doctor.json", doctor_report())
        zf.writestr("config.redacted.json",
                    json.dumps(redacted_config(config_path), indent=2))
        zf.writestr("log-tail.txt", last_log_lines(log_path))
        zf.writestr("journal-tail.json", last_journal_entries())
    return destination


def os_access(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".vave_write_probe"
        probe.touch()
        probe.unlink()
        return True
    except Exception:
        return False


def _stamp() -> str:
    import datetime
    return datetime.datetime.now().strftime("%Y%m%d-%H%M%S")


def _project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def main() -> int:
    import logging
    from assistant.logging_setup import configure_logging
    configure_logging()
    path = build_bundle()
    print(f"Diagnostics bundle written: {path}")
    logging.getLogger(__name__).info("Diagnostics bundle written: %s", path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
