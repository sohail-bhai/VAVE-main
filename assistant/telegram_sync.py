import logging
logger = logging.getLogger(__name__)

import json
import os
import queue
import re
import secrets
import threading
import time
import urllib.request
import urllib.parse
from assistant import call_context

from assistant.config import get_setting, update_setting
from assistant.commands import execute_command
from assistant.speech import speak

_telegram_thread = None
_telegram_active = False

# Commands from the phone run one at a time. A thread per message meant two
# agent loops driving the same mouse and keyboard the moment two texts arrived
# together, and the polling loop itself used to block for the whole LLM answer,
# which backed the inbox up behind every long task.
_command_queue: "queue.Queue" = queue.Queue()
# A stuck loop plus an impatient chat user must not grow the queue forever.
MAX_QUEUED_COMMANDS = 20
_reminder_thread = None
_worker_thread = None

# Coding engines mutate shared files. Only one managed project or self-
# evolution build may run at a time, even when commands arrive back-to-back.
_autonomy_lock = threading.Lock()

# One-time Telegram Pairing PIN state
_telegram_pairing_code = None
_telegram_pairing_expiry = 0


def _start_autonomy_job(target, name):
    """Start one exclusive background coding job; return False when busy."""
    if not _autonomy_lock.acquire(blocking=False):
        return False

    def _wrapped():
        try:
            target()
        finally:
            _autonomy_lock.release()

    try:
        call_context.spawn_thread(
            target=_wrapped,
            daemon=True,
            name=name,
        )
    except Exception:
        _autonomy_lock.release()
        raise
    return True


def _telegram_status_text():
    """Build honest status text without speaking on the desktop."""
    import datetime

    current_time = datetime.datetime.now().strftime("%I:%M %p")
    battery_text = "not available"
    try:
        import psutil

        battery = psutil.sensors_battery()
        if battery is not None:
            battery_text = f"{battery.percent}%"
            if battery.power_plugged:
                battery_text += " (charging)"
    except Exception:
        logger.debug("Best-effort step failed; continuing.", exc_info=True)
    model = str(
        get_setting("llm_model_smart", "")
        or get_setting("llm_model", "")
        or "not configured"
    )
    from assistant.self_evolution import list_capability_gaps
    from assistant.project_manager import is_manager_busy

    pending_count = len(list_capability_gaps(status="pending"))
    busy = "Busy" if _autonomy_lock.locked() or is_manager_busy() else "Ready"
    return (
        "📊 VAVE System Status\n"
        f"• Time: {current_time}\n"
        f"• Battery: {battery_text}\n"
        f"• Pending Gaps: {pending_count}\n"
        f"• Manager Model: {model}\n"
        f"• Project Manager: {busy}"
    )

def issue_telegram_pairing_code() -> str:
    """Issue a 6-digit one-time pairing code valid for 10 minutes."""
    global _telegram_pairing_code, _telegram_pairing_expiry
    _telegram_pairing_code = f"{secrets.randbelow(900000) + 100000}"
    _telegram_pairing_expiry = time.time() + 600
    return _telegram_pairing_code

def get_active_telegram_pairing_code() -> str:
    """Return active pairing code or generate a fresh one if expired/unset."""
    if _telegram_pairing_code and time.time() < _telegram_pairing_expiry:
        return _telegram_pairing_code
    return issue_telegram_pairing_code()

# --- Cross-process singleton lock ---
# Prevents MKL/numpy-spawned child processes from starting a second Telegram
# poller and causing a 409 Conflict.
def _telegram_lock_path():
    """The lock lives with the control database, never beside the app.

    Resolved each time: tests move the profile, and an installed copy must
    not try to create this inside the program folder.
    """
    from assistant.control.store import get_default_db_path
    return get_default_db_path().with_name(".telegram.pid")



def _acquire_lock():
    """Return True only if THIS process owns the singleton lock."""
    lock_path = str(_telegram_lock_path())
    os.makedirs(os.path.dirname(lock_path), exist_ok=True)
    my_pid = os.getpid()

    # Read existing lock
    try:
        with open(lock_path, "r") as f:
            existing_pid = int(f.read().strip())
        # Check if that PID is still alive
        try:
            import psutil
            if psutil.pid_exists(existing_pid) and existing_pid != my_pid:
                logger.debug(f"[Telegram] Singleton lock held by PID {existing_pid}. This child ({my_pid}) will not start a second poller.")
                return False
        except ImportError:
            # psutil not available: fall back to os.kill signal 0 trick
            try:
                os.kill(existing_pid, 0)
                if existing_pid != my_pid:
                    logger.debug(f"[Telegram] Singleton lock held by PID {existing_pid}. Skipping.")
                    return False
            except (ProcessLookupError, PermissionError):
                pass  # Dead process — stale lock, we can claim it
    except (FileNotFoundError, ValueError):
        pass  # No lock file or corrupt — we can claim it

    # Write our PID
    try:
        with open(lock_path, "w") as f:
            f.write(str(my_pid))
        return True
    except OSError:
        return False

def _release_lock():
    """Release the lock if we own it."""
    lock_path = str(_telegram_lock_path())
    try:
        with open(lock_path, "r") as f:
            existing_pid = int(f.read().strip())
        if existing_pid == os.getpid():
            os.remove(lock_path)
    except Exception:
        logger.debug("Best-effort step failed; continuing.", exc_info=True)

def _post_with_retry(url, params, timeout=10, attempts=3):
    """POST form data to the Telegram API, honoring 429 back-off."""
    data = urllib.parse.urlencode(params).encode('utf-8')
    for attempt in range(attempts):
        req = urllib.request.Request(url, data=data)
        try:
            with urllib.request.urlopen(req, timeout=timeout):
                return True
        except urllib.error.HTTPError as error:
            if error.code == 429 and attempt < attempts - 1:
                retry_after = 5
                try:
                    body = json.loads(error.read().decode('utf-8'))
                    retry_after = max(1, min(int(body.get("parameters", {}).get("retry_after", 5)), 60))
                except Exception:
                    logger.debug("Best-effort step failed; continuing.", exc_info=True)
                logger.info(f"[Telegram] Rate limited (429); retrying in {retry_after}s.")
                time.sleep(retry_after)
                continue
            raise
    return False


def send_telegram_message(token, chat_id, text, reply_markup=None):
    if not text:
        return
    if not token or str(token).startswith("secret://"):
        # Belt and braces: every caller resolves the token first, so a
        # secret:// here means one slipped through. Never build a 404 URL.
        logger.info("[Telegram] Outbound message skipped: bot token is unset or unresolved.")
        return
    try:
        url = f"https://api.telegram.org/bot{token}/sendMessage"
        text_str = str(text)
        chunks = [text_str[i:i+4000] for i in range(0, len(text_str), 4000)]
        for idx, chunk in enumerate(chunks):
            params = {'chat_id': chat_id, 'text': chunk}
            if reply_markup and idx == len(chunks) - 1:
                params['reply_markup'] = (json.dumps(reply_markup)
                                          if isinstance(reply_markup, dict)
                                          else str(reply_markup))
            _post_with_retry(url, params, timeout=10)
    except Exception as e:
        logger.info(f"[Telegram Error] Could not send message: {e}")


def send_telegram_photo(token, chat_id, photo_path, caption=None):
    """Send a photo file to Telegram via multipart/form-data."""
    return _send_telegram_file(token, chat_id, photo_path, caption,
                               method="sendPhoto", field="photo",
                               default_type="image/jpeg")


def send_telegram_document(token, chat_id, file_path, caption=None):
    """Send any file to Telegram as a document."""
    return _send_telegram_file(token, chat_id, file_path, caption,
                               method="sendDocument", field="document",
                               default_type="application/octet-stream")




# --- Chat roles ----------------------------------------------------------
# One owner (the paired chat) runs the machine. A family chat may look and
# fetch (screen view, files, reminders, digest); a guest may only talk. Any
# chat without a role is not heard at all.
_ROLE_DEFAULTS = {
    "owner": {"kill", "approvals", "settings", "peers", "screen.view",
              "screen.act", "files", "remind", "digest", "forget", "whoami",
              "question", "photo", "command"},
    "family": {"screen.view", "files", "remind", "digest", "forget",
               "whoami", "question", "photo"},
    "guest": {"forget", "whoami", "question"},
}


def _role_for(chat_id):
    """'owner' / 'family' / 'guest' for a chat, or None when unknown."""
    chat_id = str(chat_id or "").strip()
    if not chat_id:
        return None
    if chat_id == str(get_setting("telegram_chat_id", "")):
        return "owner"
    for peer in get_setting("telegram_peers", []) or []:
        if str(peer.get("chat_id", "")) == chat_id:
            role = str(peer.get("role", ""))
            return role if role in _ROLE_DEFAULTS else "guest"
    return None


def _command_action(text_lower):
    """Name the capability one chat line needs, for the role gate."""
    text_lower = str(text_lower or "").strip().lower()
    if text_lower == "/kill":
        return "kill"
    if text_lower.startswith(("/approve ", "/deny ", "/yes ", "/no ")) \
            or text_lower in ("/approvals", "approvals"):
        return "approvals"
    if text_lower.startswith("/policy") or text_lower.startswith("/quiet"):
        return "settings"
    if text_lower.startswith(("/allow ", "/remove ")) or text_lower == "/peers":
        return "peers"
    if text_lower == "/whoami":
        return "whoami"
    if text_lower in ("/screen", "/readscreen") or "screenshot" in text_lower:
        return "screen.view"
    if text_lower.startswith(("/tap ", "/scroll ")):
        return "screen.act"
    if text_lower.startswith("/file"):
        return "files"
    if text_lower.startswith("/remind") or text_lower.startswith("remind me"):
        return "remind"
    if text_lower == "/digest":
        return "digest"
    if text_lower == "/forget":
        return "forget"
    return "question"


def _role_allows(role, action):
    return action in _ROLE_DEFAULTS.get(role, set())


def _question_answer(text):
    """Answer for a family/guest chat: words only, no tools, no machine."""
    try:
        from assistant.ai_brain import query_local_llm_chat
        reply = query_local_llm_chat(
            [{"role": "user", "content": str(text)}],
            model=get_setting("llm_model", "qwen2.5:3b"))
        return str(reply.get("content") if isinstance(reply, dict)
                   else reply or "").strip() or "I have no answer for that."
    except Exception:
        return "I could not reach my local brain just now."




def _enqueue_command(text, chat_id=""):
    """Hand a command to the single worker.

    Returns how many are waiting, or None when the queue is at its cap -
    the caller must tell the person instead of silently dropping work.
    With a chat id the item is (chat_id, text) so the worker can carry the
    chat's own memory into the answer.
    """
    if _command_queue.qsize() >= MAX_QUEUED_COMMANDS:
        return None
    _command_queue.put((str(chat_id), text) if chat_id else text)
    return _command_queue.qsize()


def _command_worker():
    """Run queued phone commands one after another, forever."""
    from assistant import chat_memory
    call_context.set_origin("telegram")
    while _telegram_active:
        try:
            item = _command_queue.get(timeout=1)
        except queue.Empty:
            continue

        # Older callers queue bare strings; the phone queues (chat, text).
        chat_id, command = item if isinstance(item, tuple) else ("", item)
        # speak() forwards replies to the Telegram owner chat when the origin
        # is "telegram"; other channels get their reply delivered below
        # instead, so nothing is sent twice and nothing leaks sideways.
        origin = chat_id.split(":", 1)[0] if ":" in chat_id else "telegram"
        call_context.set_origin(origin)
        try:
            if chat_id:
                call_context.set_chat_context(chat_memory.context(chat_id))
            result = execute_command(command, auto_confirm=True)
            if chat_id and isinstance(result, str) and result.strip():
                chat_memory.remember(chat_id, "assistant", result)
                if ":" in chat_id:
                    from assistant import channels
                    channels.deliver_reply(chat_id, result)
        except Exception as error:
            logger.error(f"Telegram command error: {error}")
            speak(f"Error executing command: {error}")
        finally:
            call_context.clear_chat_context()
            _command_queue.task_done()


def _reminder_worker():
    """Fire reminders the person asked for, back to the chat that asked.

    Only /remind ever creates these, so every message here is something
    the person scheduled themselves - the quiet policy does not apply to
    promises VAVE was asked to keep.
    """
    from assistant import reminders
    while _telegram_active:
        try:
            for entry in reminders.due():
                from assistant import channels
                channels.deliver_reply(
                    entry.get("chat_id", ""),
                    f"⏰ Reminder: {entry.get('text', '')}")
                reminders.fire(entry)
        except Exception:
            logger.debug("Reminder firing failed this round", exc_info=True)
        time.sleep(15)


def start_telegram_sync():
    global _telegram_thread, _telegram_active
    
    if not get_setting("telegram_bot_token", ""):
        return
    
    # Only one process may poll. Child processes spawned by numpy/MKL are blocked here.
    if not _acquire_lock():
        return
        
    _telegram_active = True
    
    global _worker_thread
    if _worker_thread is None or not _worker_thread.is_alive():
        _worker_thread = call_context.spawn_thread(
            target=_command_worker, daemon=True, name="telegram-commands")
        try:
            from assistant.reliability import lifecycle

            lifecycle.register_thread(
                "telegram_commands",
                _worker_thread,
                stop_telegram_sync,
            )
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)

    global _reminder_thread
    if _reminder_thread is None or not _reminder_thread.is_alive():
        _reminder_thread = threading.Thread(
            target=_reminder_worker, daemon=True, name="telegram-reminders")
        _reminder_thread.start()

    if _telegram_thread is None or not _telegram_thread.is_alive():
        _telegram_thread = threading.Thread(
            target=_telegram_worker,
            daemon=True,
            name="telegram-poller",
        )
        _telegram_thread.start()
        try:
            from assistant.reliability import lifecycle

            lifecycle.register_thread(
                "telegram_poller",
                _telegram_thread,
                stop_telegram_sync,
            )
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)

def stop_telegram_sync():
    global _telegram_active, _telegram_thread, _worker_thread
    _telegram_active = False
    _release_lock()
    current = threading.current_thread()
    worker, poller = _worker_thread, _telegram_thread
    _worker_thread = None
    _telegram_thread = None
    for thread in (worker, poller):
        if thread is not None and thread is not current and thread.is_alive():
            thread.join(timeout=5)
    try:
        from assistant.reliability import lifecycle

        lifecycle.unregister("telegram_commands")
        lifecycle.unregister("telegram_poller")
    except Exception:
        logger.debug("Best-effort step failed; continuing.", exc_info=True)


# --- Re-exports ----------------------------------------------------------
# The file, media and worker layers live in their own modules now (moved out
# as-is); every name below still resolves from here, and the calls those
# layers make back into this one go through this namespace at call time, so
# tests patching assistant.telegram_sync.<name> keep working.
from assistant.telegram_files import (  # noqa: E402,F401
    INBOX_DIR, MAX_INBOX_BYTES, MAX_SEND_BYTES, _download_telegram_file,
    _handle_incoming_document, _send_file_to_chat, _send_telegram_file,
)
from assistant.telegram_media import (  # noqa: E402,F401
    _answer_callback_query, _analyze_telegram_photo, _image_size,
    _last_screenshots, _remote_read_screen, _remote_screen, _remote_scroll,
    _remote_tap, _scale_tap, send_telegram_screenshot, _transcribe_telegram_voice,
)
from assistant.telegram_worker import _telegram_worker  # noqa: E402,F401
