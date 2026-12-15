"""Side-effect-free health probes and safe doctor repairs."""

from __future__ import annotations

import importlib.util
import json
import os
import platform
import shutil
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from assistant import config
from assistant.reliability import lifecycle
from assistant.reliability.models import CheckStatus, HealthCheck, HealthReport


def _data_dir():
    """Where user data really lives: notes, memory, backups, the control DB.

    The same three steps the writers resolve through (environment override,
    ``vave_data_dir`` setting, then the state root from ``paths``) without
    importing ``memory``, which boots Chroma at import time - a health probe
    must not create what it inspects. A packaged copy keeps state in the
    per-user profile, so reporting ``PROJECT_ROOT / "data"`` here made the
    installed doctor look inside the uninstaller's own tree (live QA).
    """
    from assistant import paths
    return paths.data_dir()


def _timed(name, critical, probe):
    started = time.perf_counter()
    try:
        check = probe()
        if not isinstance(check, HealthCheck):
            raise TypeError("probe did not return HealthCheck")
    except Exception as error:
        check = HealthCheck(
            name=name,
            status=CheckStatus.FAILED,
            summary=f"probe failed: {type(error).__name__}",
            critical=critical,
            details={"error": str(error)[:500]},
        )
    check.name = name
    check.critical = bool(critical)
    check.latency_ms = round((time.perf_counter() - started) * 1000, 2)
    return check


def check_config():
    info = config.inspect_config()
    issues = info["issues"]
    errors = [item for item in issues if item.get("severity") == "error"]
    if not info["exists"]:
        # First run on a fresh bundle or profile: the defaults are written
        # moments later, and a file that was never there is not an invalid
        # one. The release gate failed on a pristine build because of this.
        return HealthCheck(
            "config",
            CheckStatus.OK,
            "config.json not created yet (the first run writes defaults)",
            critical=True,
            repairable=True,
            details={"path": info["path"], "source": info["source"]},
        )
    if not info["valid_json"]:
        summary = (
            "primary config invalid; backup can recover it"
            if info["backup_valid"]
            else "primary config invalid; defaults required"
        )
        return HealthCheck(
            "config",
            CheckStatus.FAILED,
            summary,
            critical=True,
            repairable=True,
            details={
                "path": info["path"],
                "source": info["source"],
                "issue_count": len(issues),
            },
        )
    if issues:
        return HealthCheck(
            "config",
            CheckStatus.WARNING,
            f"{len(issues)} invalid or unsafe setting(s); defaults used in memory",
            critical=True,
            repairable=True,
            details={
                "path": info["path"],
                "issues": issues[:20],
                "error_count": len(errors),
            },
        )
    return HealthCheck(
        "config",
        CheckStatus.OK,
        "valid and within safety limits",
        critical=True,
        details={"path": info["path"], "source": info["source"]},
    )


def check_data_directory():
    path = _data_dir()
    if not path.exists():
        return HealthCheck(
            "data_directory",
            CheckStatus.WARNING,
            "runtime data directory is missing",
            repairable=True,
            details={"path": str(path)},
        )
    if not path.is_dir():
        return HealthCheck(
            "data_directory",
            CheckStatus.FAILED,
            "runtime data path is not a directory",
            critical=True,
            details={"path": str(path)},
        )
    if not os.access(path, os.R_OK | os.W_OK):
        return HealthCheck(
            "data_directory",
            CheckStatus.FAILED,
            "runtime data directory is not readable and writable",
            critical=True,
            details={"path": str(path)},
        )
    return HealthCheck(
        "data_directory",
        CheckStatus.OK,
        "runtime storage is accessible",
        critical=True,
        details={"path": str(path)},
    )


def _existing_ancestor(path: Path) -> Path:
    candidate = path
    while not candidate.exists() and candidate.parent != candidate:
        candidate = candidate.parent
    return candidate if candidate.exists() else config.PROJECT_ROOT


def check_disk_space():
    target = _existing_ancestor(_data_dir())
    usage = shutil.disk_usage(target)
    free_gb = usage.free / (1024 ** 3)
    warning_gb = float(config.get_setting("disk_warning_gb", 15.0))
    if free_gb < 1.0:
        status = CheckStatus.FAILED
        summary = f"critically low disk space: {free_gb:.1f} GB free"
    elif free_gb < warning_gb:
        status = CheckStatus.WARNING
        summary = f"low disk space: {free_gb:.1f} GB free"
    else:
        status = CheckStatus.OK
        summary = f"{free_gb:.1f} GB free"
    return HealthCheck(
        "disk_space",
        status,
        summary,
        critical=True,
        details={"path": str(target), "free_gb": round(free_gb, 2)},
    )


def check_model_storage():
    """Ollama models must live off the system drive (C:), not on it.

    The point is to keep multi-GB model files off the small system drive; any
    other drive is fine. An unset OLLAMA_MODELS is also a fail: Ollama then
    falls back to its profile folder, which is on the system drive.
    """
    if platform.system().lower() != "windows":
        return HealthCheck(
            "model_storage",
            CheckStatus.SKIPPED,
            "model-storage policy applies on Windows",
        )
    system_drive = os.environ.get("SystemDrive", "C:").rstrip(":\\/").casefold()
    local_override = config.get_setting("ollama_models_dir", "")
    configured = local_override or os.environ.get("OLLAMA_MODELS", "").strip()
    if not configured:
        return HealthCheck(
            "model_storage",
            CheckStatus.FAILED,
            "OLLAMA_MODELS is unset, so models fall under the system drive; "
            "set it to a folder on another drive",
            critical=True,
            details={"system_drive": system_drive},
        )
    # Drive letter these files land on. abspath+expanduser is lexical (no
    # filesystem walk), so a relative OLLAMA_MODELS resolves against the
    # working directory and a ~ path lands on the system drive, both correct.
    actual = Path(os.path.abspath(os.path.expandvars(os.path.expanduser(configured))))
    drive = (actual.drive or "").rstrip(":\\/").casefold()
    if not drive or drive == system_drive:
        return HealthCheck(
            "model_storage",
            CheckStatus.FAILED,
            f"Ollama models are on the system drive ({system_drive}:); move them to another drive",
            critical=True,
            details={"configured": str(actual), "system_drive": system_drive},
        )
    if not actual.is_dir():
        return HealthCheck(
            "model_storage",
            CheckStatus.FAILED if local_override else CheckStatus.WARNING,
            "configured model directory does not exist yet",
            critical=True,
            repairable=True,
            details={"path": str(actual)},
        )
    manifests = actual / "manifests"
    manifest_count = sum(1 for item in manifests.rglob("*") if item.is_file()) if manifests.is_dir() else 0
    return HealthCheck(
        "model_storage",
        CheckStatus.OK,
        f"Ollama models are off the system drive ({drive}:)",
        critical=True,
        details={"path": str(actual), "drive": drive, "manifest_count": manifest_count},
    )


def check_ollama():
    base = str(config.get_setting("ollama_url", "http://localhost:11434")).rstrip("/")
    timeout = float(config.get_setting("doctor_probe_timeout_seconds", 3))
    request = urllib.request.Request(
        f"{base}/api/tags",
        headers={"User-Agent": "VAVE-Doctor/1"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8", "replace"))
    except (OSError, ValueError, urllib.error.URLError) as error:
        # Degraded, not failed. VAVE still answers exact desktop requests from
        # the fast path and can use a cloud brain, so a machine with Ollama
        # stopped is a warning - and the deep checkup calls it the same thing.
        # Two doctors disagreeing about one fact is how a gate loses meaning.
        return HealthCheck(
            "ollama",
            CheckStatus.WARNING,
            "local AI service is unreachable; voice-only commands still work",
            critical=False,
            details={"url": base, "error": str(error)[:300]},
        )
    installed = {
        str(item.get("name", ""))
        for item in payload.get("models", [])
        if isinstance(item, dict)
    }
    required = {
        str(config.get_setting(key, "") or "")
        for key in ("llm_model_fast", "llm_model_smart")
    }
    required.discard("")
    missing = sorted(model for model in required if model not in installed)
    if missing:
        return HealthCheck(
            "ollama",
            CheckStatus.WARNING,
            f"Ollama online; {len(missing)} configured model(s) missing",
            critical=True,
            details={"missing_models": missing, "installed_count": len(installed)},
        )
    return HealthCheck(
        "ollama",
        CheckStatus.OK,
        f"online with {len(installed)} installed model(s)",
        critical=True,
    )


def check_microphone():
    """A missing microphone is only a failure when voice mode is switched on."""
    from assistant import audio_input
    voice_on = audio_input.voice_mode_enabled()

    def _missing(summary, error):
        if not voice_on:
            return HealthCheck(
                "microphone",
                CheckStatus.SKIPPED,
                f"{summary}; voice is off (Text/Remote mode)",
                critical=False,
                details={"error": str(error)[:300]},
            )
        return HealthCheck(
            "microphone",
            CheckStatus.FAILED,
            summary,
            critical=False,
            details={"error": str(error)[:300]},
        )

    try:
        import pyaudio
    except Exception as error:
        return _missing("PyAudio is unavailable", error)
    audio = pyaudio.PyAudio()
    try:
        info = audio.get_default_input_device_info()
        name = str(info.get("name", "default input"))
        channels = int(info.get("maxInputChannels", 0) or 0)
        if channels < 1:
            raise RuntimeError("default input has no channels")
        return HealthCheck(
            "microphone",
            CheckStatus.OK,
            f"default input available: {name}",
            critical=True,
            details={"channels": channels},
        )
    except Exception as error:
        return _missing("no usable default microphone input", error)
    finally:
        audio.terminate()


def check_speech_output():
    modules = {
        "pyttsx3": importlib.util.find_spec("pyttsx3") is not None,
        "edge_tts": importlib.util.find_spec("edge_tts") is not None,
    }
    if not any(modules.values()):
        return HealthCheck(
            "speech_output",
            CheckStatus.FAILED,
            "no supported text-to-speech backend is installed",
            critical=True,
            details=modules,
        )
    return HealthCheck(
        "speech_output",
        CheckStatus.OK,
        "text-to-speech backend installed",
        critical=True,
        details=modules,
    )


def check_browser():
    installed = importlib.util.find_spec("playwright") is not None
    if not installed:
        return HealthCheck(
            "browser",
            CheckStatus.WARNING,
            "Playwright is not installed; browser agent unavailable",
        )
    return HealthCheck(
        "browser",
        CheckStatus.OK,
        "Playwright package installed (browser launch not performed)",
    )


def check_control_database():
    # The store's own resolution: the settings, the profile fallback and the
    # VAVE_DATA_DIR override all meet there.
    from assistant.control.store import get_default_db_path
    path = get_default_db_path()
    if not path.exists():
        return HealthCheck(
            "control_database",
            CheckStatus.SKIPPED,
            "control database has not been created yet",
            details={"path": str(path)},
        )
    uri = f"file:{path.as_posix()}?mode=ro"
    try:
        connection = sqlite3.connect(uri, uri=True, timeout=2)
        try:
            result = connection.execute("PRAGMA quick_check").fetchone()
        finally:
            connection.close()
    except sqlite3.Error as error:
        return HealthCheck(
            "control_database",
            CheckStatus.FAILED,
            "SQLite integrity check failed",
            critical=True,
            details={"path": str(path), "error": str(error)[:300]},
        )
    if not result or result[0] != "ok":
        return HealthCheck(
            "control_database",
            CheckStatus.FAILED,
            "SQLite reported corruption",
            critical=True,
            details={"result": str(result)[:300]},
        )
    return HealthCheck(
        "control_database",
        CheckStatus.OK,
        "SQLite quick_check passed",
        critical=True,
    )


def check_remote_channels():
    telegram_token = str(config.get_setting("telegram_bot_token", "") or "")
    telegram_chat = str(config.get_setting("telegram_chat_id", "") or "")
    if not telegram_token and not telegram_chat:
        return HealthCheck(
            "remote_channels",
            CheckStatus.SKIPPED,
            "Telegram remote control is not configured",
        )
    if not telegram_token or not telegram_chat:
        return HealthCheck(
            "remote_channels",
            CheckStatus.WARNING,
            "Telegram configuration is incomplete",
        )
    return HealthCheck(
        "remote_channels",
        CheckStatus.OK,
        "Telegram credentials and paired chat are configured",
    )


def check_lifecycle():
    resources = lifecycle.snapshot()
    dead = [item["name"] for item in resources if not item["alive"]]
    if dead:
        return HealthCheck(
            "lifecycle",
            CheckStatus.WARNING,
            f"{len(dead)} managed background worker(s) are not alive",
            details={"dead": dead, "registered": len(resources)},
        )
    return HealthCheck(
        "lifecycle",
        CheckStatus.OK,
        f"{len(resources)} managed background worker(s) healthy",
        details={"resources": resources},
    )


def check_ecosystem():
    """The deep checkup, folded into this report as one line.

    `main.py --doctor` used to run ten probes while `python -m assistant.doctor`
    ran thirty, so the same machine got two different verdicts - the release
    gate read FAILED while the checkup a person runs said degraded. The deep
    checks are cheap file and config reads (the Ollama probe is skipped here
    because this report already asks it, with a timeout), so they run as one
    result whose findings are listed in the text output.
    """
    from assistant import doctor

    results = doctor.run_checks(include_packages=False,
                                include_inference=False,
                                include_runtime=False)
    results = [item for item in results if item.get("name") != "Ollama"]
    failed = [item for item in results if item.get("status") == doctor.FAIL]
    warned = [item for item in results if item.get("status") == doctor.WARN]
    findings = [f"{item['name']}: {item['detail']}"
                for item in failed + warned]
    details = {
        "checks": len(results),
        "failed": [item["name"] for item in failed],
        "warnings": [item["name"] for item in warned],
        "findings": findings[:12],
    }
    if failed:
        return HealthCheck(
            "ecosystem", CheckStatus.FAILED,
            f"{len(failed)} deep check(s) failed, {len(warned)} warned",
            critical=True, details=details)
    if warned:
        return HealthCheck(
            "ecosystem", CheckStatus.WARNING,
            f"{len(warned)} deep check(s) warned",
            details=details)
    return HealthCheck("ecosystem", CheckStatus.OK,
                       f"all {len(results)} deep checks agree",
                       details=details)


RUNTIME_PROBES = (
    ("config", True, check_config),
    ("data_directory", True, check_data_directory),
    ("disk_space", True, check_disk_space),
    ("model_storage", True, check_model_storage),
    ("control_database", True, check_control_database),
    ("lifecycle", False, check_lifecycle),
)

DOCTOR_PROBES = RUNTIME_PROBES[:-1] + (
    ("ollama", True, check_ollama),
    ("microphone", True, check_microphone),
    ("speech_output", True, check_speech_output),
    ("browser", False, check_browser),
    ("remote_channels", False, check_remote_channels),
    ("ecosystem", True, check_ecosystem),
    RUNTIME_PROBES[-1],
)


def run_runtime_diagnostics():
    return HealthReport([
        _timed(name, critical, probe)
        for name, critical, probe in RUNTIME_PROBES
    ])


def run_diagnostics():
    return HealthReport([
        _timed(name, critical, probe)
        for name, critical, probe in DOCTOR_PROBES
    ])


def _repair_directories():
    created = []
    from assistant import paths
    for path in (
        _data_dir(),
        paths.log_root(),
        paths.state_root() / "assets" / "screenshots",
    ):
        if not path.exists():
            path.mkdir(parents=True, exist_ok=True)
            created.append(str(path))
    return {
        "ok": True,
        "action": "runtime directories",
        "message": f"created {len(created)} missing directorie(s)",
        "created": created,
    }


def _repair_stale_telegram_lock():
    from assistant.control.store import get_default_db_path
    candidates = [get_default_db_path().with_name(".telegram.pid")]
    data_lock = _data_dir() / ".telegram.pid"
    if data_lock not in candidates:
        candidates.append(data_lock)
    legacy = config.PROJECT_ROOT / "data" / ".telegram.pid"
    if legacy not in candidates:
        candidates.append(legacy)
    existing = [p for p in candidates if p.exists()]
    if not existing:
        return {
            "ok": True,
            "action": "Telegram singleton lock",
            "message": "no stale lock found",
        }
    removed = 0
    active_pids = []
    for lock_path in existing:
        try:
            pid = int(lock_path.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            pid = -1
        alive = False
        if pid > 0:
            try:
                import psutil

                alive = psutil.pid_exists(pid)
            except Exception:
                alive = False
        if alive:
            active_pids.append(pid)
        else:
            lock_path.unlink(missing_ok=True)
            removed += 1
    if active_pids and not removed:
        return {
            "ok": True,
            "action": "Telegram singleton lock",
            "message": f"active owner PID {active_pids[0]}; unchanged",
        }
    return {
        "ok": True,
        "action": "Telegram singleton lock",
        "message": f"removed {removed} stale lock(s)" if removed else "no stale lock found",
    }


def run_safe_repairs():
    repairs = []
    try:
        result = config.repair_config()
        repairs.append({
            "ok": bool(result.get("ok")),
            "action": "configuration",
            "message": (
                f"rewrote validated config from {result.get('source')}; "
                f"{result.get('issues_repaired')} issue(s) repaired"
            ),
            "backup": result.get("backup"),
        })
    except Exception as error:
        repairs.append({
            "ok": False,
            "action": "configuration",
            "message": str(error)[:500],
        })
    for repair in (_repair_directories, _repair_stale_telegram_lock):
        try:
            repairs.append(repair())
        except Exception as error:
            repairs.append({
                "ok": False,
                "action": repair.__name__,
                "message": str(error)[:500],
            })
    return repairs


def run_doctor(repair_safe=False):
    repairs = run_safe_repairs() if repair_safe else []
    report = run_diagnostics()
    report.repairs = repairs
    return report


def doctor_cli(json_output=False, repair_safe=False, stream=None):
    stream = stream or sys.stdout
    report = run_doctor(repair_safe=repair_safe)
    if json_output:
        stream.write(json.dumps(report.to_dict(), indent=2, ensure_ascii=False) + "\n")
    else:
        stream.write(report.render_text() + "\n")
    return report.exit_code
