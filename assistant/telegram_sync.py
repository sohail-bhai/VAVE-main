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


def _send_telegram_file(token, chat_id, file_path, caption=None,
                        method="sendPhoto", field="photo",
                        default_type="application/octet-stream"):
    """Send one local file to Telegram via multipart/form-data."""
    if not token or str(token).startswith("secret://"):
        return False
    if not os.path.exists(file_path):
        logger.info(f"[Telegram] File path does not exist: {file_path}")
        return False

    try:
        import uuid
        boundary = f"----WebKitFormBoundary{uuid.uuid4().hex}"
        filename = os.path.basename(file_path)
        content_type = ("image/png" if filename.lower().endswith(".png") else
                        "image/jpeg" if filename.lower().endswith((".jpg", ".jpeg"))
                        else default_type)

        with open(file_path, "rb") as f:
            file_bytes = f.read()

        body = bytearray()
        # chat_id field
        body.extend(f"--{boundary}\r\n".encode("utf-8"))
        body.extend(f'Content-Disposition: form-data; name="chat_id"\r\n\r\n{chat_id}\r\n'.encode("utf-8"))

        # caption field
        if caption:
            body.extend(f"--{boundary}\r\n".encode("utf-8"))
            body.extend(f'Content-Disposition: form-data; name="caption"\r\n\r\n{caption[:1000]}\r\n'.encode("utf-8"))

        # file field
        body.extend(f"--{boundary}\r\n".encode("utf-8"))
        body.extend(f'Content-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'.encode("utf-8"))
        body.extend(f'Content-Type: {content_type}\r\n\r\n'.encode("utf-8"))
        body.extend(file_bytes)
        body.extend(b"\r\n")

        # closing boundary
        body.extend(f"--{boundary}--\r\n".encode("utf-8"))

        url = f"https://api.telegram.org/bot{token}/{method}"
        req = urllib.request.Request(url, data=bytes(body), headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Content-Length": str(len(body))
        })
        with urllib.request.urlopen(req, timeout=25) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return bool(data.get("ok"))
    except Exception as e:
        logger.info(f"[Telegram Error] Could not send file: {e}")
        return False


def _download_telegram_file(token, file_id, timeout=25):
    """Bytes of one file the person sent, or None."""
    try:
        info_url = f"https://api.telegram.org/bot{token}/getFile?file_id={file_id}"
        with urllib.request.urlopen(info_url, timeout=10) as resp:
            info = json.loads(resp.read().decode("utf-8"))
        if not info.get("ok"):
            return None
        file_path = info["result"]["file_path"]
        dl_url = f"https://api.telegram.org/file/bot{token}/{file_path}"
        with urllib.request.urlopen(dl_url, timeout=timeout) as resp_dl:
            return resp_dl.read()
    except Exception:
        logger.info("[Telegram] Could not download file", exc_info=True)
        return None


# Documents the phone may hand over land here, size-capped.
INBOX_DIR = os.path.join(os.path.dirname(__file__), "..", "data", "inbox")
MAX_INBOX_BYTES = 25 * 1024 * 1024
MAX_SEND_BYTES = 50 * 1024 * 1024


def _handle_incoming_document(token, chat_id, document):
    """Save one document the phone sent into data/inbox. Returns the reply."""
    file_name = os.path.basename(str((document or {}).get("file_name") or "document"))
    safe = re.sub(r"[^A-Za-z0-9 ._-]", "_", file_name)[:120] or "document"
    safe = safe.replace("..", "__")      # no dot-dot survives in the name
    size = int((document or {}).get("file_size") or 0)
    if size > MAX_INBOX_BYTES:
        return (f"That document is {size // (1024 * 1024)} MB - over the "
                "25 MB limit, so I did not save it.")
    data = _download_telegram_file(token, (document or {}).get("file_id", ""))
    if not data:
        return "Could not download that document."
    if len(data) > MAX_INBOX_BYTES:
        return "That document is over the 25 MB limit, so I did not save it."
    try:
        os.makedirs(INBOX_DIR, exist_ok=True)
        target = os.path.join(INBOX_DIR, safe)
        stem, ext = os.path.splitext(safe)
        counter = 1
        while os.path.exists(target):
            target = os.path.join(INBOX_DIR, f"{stem} ({counter}){ext}")
            counter += 1
        with open(target, "wb") as handle:
            handle.write(data)
        return f"Saved to data/inbox/{os.path.basename(target)}"
    except OSError as error:
        return f"Could not save that document: {error}"


def _send_file_to_chat(token, chat_id, path_text):
    """Send one shared file to the chat. Returns the reply."""
    from assistant.files import FileAccessError, resolve as resolve_shared
    try:
        target = resolve_shared(path_text)
    except FileAccessError as error:
        return str(error)
    if not target.is_file():
        return "That is not a file. Only files in your shared folders can be sent."
    try:
        if target.stat().st_size > MAX_SEND_BYTES:
            return "That file is over 50 MB - too large to send here."
    except OSError as error:
        return f"Could not read that file: {error}"
    if send_telegram_document(token, chat_id, str(target)):
        return f"Sent {target.name}."
    return f"Failed to send {target.name}."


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


# --- Interactive screen remote -----------------------------------------
# The phone may look at the screen (/screen) and tap what it saw (/tap x y).
# A tap only works against the screenshot that was actually sent to that
# chat, so a coordinate can never act on an unseen screen state.
_last_screenshots = {}


def _image_size(path):
    """(width, height) of an image file, or None when it cannot be read."""
    try:
        from PIL import Image
        with Image.open(path) as image:
            return image.size
    except Exception:
        return None


def _scale_tap(x, y, img_w, img_h, screen_w, screen_h):
    """Map a tap in screenshot pixels onto the real screen, clamped."""
    if not img_w or not img_h or not screen_w or not screen_h:
        return None
    scaled_x = int(max(0, min(screen_w - 1, x * screen_w / img_w)))
    scaled_y = int(max(0, min(screen_h - 1, y * screen_h / img_h)))
    return scaled_x, scaled_y


def _remote_screen(token, chat_id):
    """Capture the desktop and send it, remembering where it was shown."""
    from assistant.system_tasks import take_screenshot
    shot_path = take_screenshot(analyze=False)
    if not shot_path or not os.path.exists(shot_path):
        return "Could not capture the screen."
    size = _image_size(str(shot_path))
    if size is None:
        return "Could not read the screenshot size."
    _last_screenshots[str(chat_id)] = {"path": str(shot_path),
                                       "w": size[0], "h": size[1]}
    if send_telegram_photo(token, chat_id, str(shot_path),
                           caption="Screen. Tap with: /tap <x> <y> "
                                   "(coordinates as shown in this image)"):
        return None        # photo carries the reply
    return "Failed to send the screenshot."


def _remote_tap(chat_id, x, y):
    """Click the real screen at the point tapped on the sent screenshot."""
    meta = _last_screenshots.get(str(chat_id))
    if not meta:
        return ("I have not sent you a screenshot yet. "
                "Start with /screen, then tap the coordinates it shows.")
    from assistant.system_tasks import _get_pyautogui
    pyautogui = _get_pyautogui()
    screen_w, screen_h = pyautogui.size()
    scaled = _scale_tap(x, y, meta["w"], meta["h"], screen_w, screen_h)
    if scaled is None:
        return "Could not work out where that tap lands."
    pyautogui.click(scaled[0], scaled[1])
    from assistant import audit
    audit.append({"event": "remote_tap", "x": scaled[0], "y": scaled[1],
                  "source": "telegram"})
    return f"Tapped ({scaled[0]}, {scaled[1]})."


def _remote_scroll(direction):
    """Scroll the wheel on the desktop, one notch per request."""
    from assistant.system_tasks import _get_pyautogui
    # pyautogui: positive scroll is up, negative is down.
    down = str(direction).lower().startswith("d")
    _get_pyautogui().scroll(-5 if down else 5)
    from assistant import audit
    audit.append({"event": "remote_scroll", "direction": "down" if down else "up"})
    return f"Scrolled {'down' if down else 'up'}."


def _remote_read_screen():
    """Read the text on screen and send it back as a message."""
    try:
        from assistant.tasks_windows import read_screen
        text = read_screen() or ""
    except Exception as error:
        return f"Could not read the screen: {error}"
    text = str(text).strip()[:3000]
    return text or "No readable text found on screen."


def send_telegram_screenshot(caption=None):
    """Captures a live desktop screenshot and sends it directly to paired Telegram chat."""
    from assistant.system_tasks import take_screenshot
    from assistant.control.secrets import resolve_setting

    shot_path = take_screenshot()
    if not shot_path or not os.path.exists(shot_path):
        return "Could not capture screenshot."

    token = resolve_setting(get_setting("telegram_bot_token", ""))
    chat_id = get_setting("telegram_chat_id", "")
    if not token or not chat_id:
        return "Telegram is not configured. Please set telegram_bot_token and telegram_chat_id."

    import datetime
    cap = caption or f"🖥️ Desktop Screenshot ({datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')})"
    ok = send_telegram_photo(token, chat_id, shot_path, caption=cap)
    if ok:
        return "Captured desktop and sent screenshot to your Telegram."
    return "Failed to send screenshot to Telegram."


def _analyze_telegram_photo(token, file_id, prompt="Describe what you see in this photo in detail."):
    """Download photo from Telegram and analyze it using the local vision model."""
    try:
        import tempfile
        from assistant.vision import analyze_screen

        info_url = f"https://api.telegram.org/bot{token}/getFile?file_id={file_id}"
        with urllib.request.urlopen(info_url, timeout=10) as resp:
            info = json.loads(resp.read().decode("utf-8"))
        if not info.get("ok"):
            return "Could not retrieve photo from Telegram."
        file_path = info["result"]["file_path"]

        dl_url = f"https://api.telegram.org/file/bot{token}/{file_path}"
        with urllib.request.urlopen(dl_url, timeout=25) as resp_dl:
            img_bytes = resp_dl.read()

        with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
            tmp.write(img_bytes)
            tmp_path = tmp.name

        try:
            return analyze_screen(prompt=prompt, image_path=tmp_path)
        finally:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
    except Exception as e:
        logger.warning(f"[Telegram Photo] Analysis failed: {e}")
        return f"Error analyzing photo: {e}"


def _answer_callback_query(token, callback_query_id, text=None):
    """Acknowledge an inline keyboard button click in Telegram."""
    try:
        url = f"https://api.telegram.org/bot{token}/answerCallbackQuery"
        params = {"callback_query_id": callback_query_id}
        if text:
            params["text"] = text
        data = urllib.parse.urlencode(params).encode("utf-8")
        req = urllib.request.Request(url, data=data)
        with urllib.request.urlopen(req, timeout=5):
            pass
    except Exception as e:
        logger.debug(f"[Telegram] Failed to answer callback query: {e}")


def _transcribe_telegram_voice(token, file_id):
    """Download .oga voice note from Telegram, convert with ffmpeg, and transcribe."""
    try:
        import subprocess
        import tempfile
        import speech_recognition as sr

        info_url = f"https://api.telegram.org/bot{token}/getFile?file_id={file_id}"
        req = urllib.request.Request(info_url)
        with urllib.request.urlopen(req, timeout=10) as resp:
            info = json.loads(resp.read().decode("utf-8"))
        if not info.get("ok"):
            return None
        file_path = info["result"]["file_path"]

        download_url = f"https://api.telegram.org/file/bot{token}/{file_path}"
        req_dl = urllib.request.Request(download_url)
        with urllib.request.urlopen(req_dl, timeout=25) as resp_dl:
            audio_bytes = resp_dl.read()

        with tempfile.NamedTemporaryFile(suffix=".oga", delete=False) as oga_file:
            oga_file.write(audio_bytes)
            oga_path = oga_file.name

        wav_path = oga_path.rsplit(".", 1)[0] + ".wav"
        try:
            # A wedged ffmpeg must not hold the Telegram worker (and its
            # singleton lock) forever: the transcode has a deadline.
            from assistant.shell_timeout import run as _run
            cmd = ["ffmpeg", "-y", "-i", oga_path, "-ac", "1", "-ar", "16000", wav_path]
            _run(cmd, timeout=60, stdout=subprocess.DEVNULL,
                 stderr=subprocess.DEVNULL, check=True)

            r = sr.Recognizer()
            with sr.AudioFile(wav_path) as source:
                audio_data = r.record(source)
            return r.recognize_google(audio_data)
        finally:
            for p in (oga_path, wav_path):
                if os.path.exists(p):
                    try:
                        os.remove(p)
                    except OSError:
                        pass
    except Exception as e:
        logger.warning(f"[Telegram Voice] Transcription failed: {e}")
        return None

def _telegram_worker():
    # The pairing code is cleared on success; without this declaration that
    # assignment made it a local and every unpaired message raised
    # UnboundLocalError instead of comparing the code.
    global _telegram_active, _telegram_pairing_code
    call_context.set_origin("telegram")

    from assistant.control.secrets import resolve_setting
    token = resolve_setting(get_setting("telegram_bot_token", ""))
    chat_id = get_setting("telegram_chat_id", "")

    if not token:
        logger.info("[VAVE] Telegram bot token not configured, or its secret "
                    "could not be resolved. Remote execution disabled.")
        _telegram_active = False
        _release_lock()
        return
        
    logger.info(f"[VAVE] Connecting to Telegram Bot from PID {os.getpid()}...")
    
    # Pre-emptively delete any existing webhooks that might cause a 409 Conflict with getUpdates
    try:
        urllib.request.urlopen(f"https://api.telegram.org/bot{token}/deleteWebhook", timeout=5)
    except Exception:
        logger.debug("Best-effort step failed; continuing.", exc_info=True)
        
    offset = 0
    
    while _telegram_active:
        try:
            # Short bounded long-poll keeps shutdown deterministic while
            # still avoiding a busy API loop. The parameters travel in the
            # POST body, not the query string, so proxies and access logs
            # don't record this side of the token.
            url = f"https://api.telegram.org/bot{token}/getUpdates"
            params = urllib.parse.urlencode({"offset": offset, "timeout": 2}).encode('utf-8')
            req = urllib.request.Request(url, data=params)
            
            with urllib.request.urlopen(req, timeout=4) as response:
                result = json.loads(response.read().decode('utf-8'))
                
                if result.get("ok"):
                    for update in result.get("result", []):
                        offset = update["update_id"] + 1
                        
                        # 1. Handle Inline Keyboard button clicks
                        callback_query = update.get("callback_query")
                        if callback_query:
                            cb_id = callback_query.get("id")
                            cb_data = str(callback_query.get("data", "")).strip()
                            cb_chat_id = str(callback_query.get("message", {}).get("chat", {}).get("id", ""))
                            
                            if cb_chat_id == chat_id:
                                cb_lower = cb_data.lower()
                                if cb_lower.startswith("/yes ") or cb_lower.startswith("/no "):
                                    from assistant import confirm
                                    parts = cb_lower.split(" ")
                                    if len(parts) >= 2:
                                        approved = cb_lower.startswith("/yes")
                                        confirm.resolve(parts[1], approved)
                                        _answer_callback_query(token, cb_id, f"{'Approved' if approved else 'Denied'}")
                                        send_telegram_message(
                                            token, chat_id,
                                            f"{'✅ Approved' if approved else '❌ Denied'} task request: {parts[1]}"
                                        )
                            continue

                        # 1b. Edits must never re-run a command: correcting a
                        # typo has to stay a cosmetic change. Silent on purpose -
                        # the phone must not chatter.
                        if update.get("edited_message"):
                            logger.info("[Telegram] Ignoring an edited message (never re-runs).")
                            continue

                        # 2. Handle standard messages
                        message = update.get("message", {})
                        text = message.get("text", "")
                        voice = message.get("voice")
                        sender_chat_id = str(message.get("chat", {}).get("id", ""))

                        # Security Check: Only allow commands from authorized chat ID
                        if not chat_id:
                            clean_t = str(text or "").strip()
                            if clean_t.lower().startswith("/pair ") or clean_t.lower().startswith("pair "):
                                code_entered = clean_t.split(" ", 1)[1].strip()
                                if _telegram_pairing_code and time.time() < _telegram_pairing_expiry and code_entered == _telegram_pairing_code:
                                    logger.info(f"[VAVE] Telegram successfully paired with Chat ID: {sender_chat_id}")
                                    update_setting("telegram_chat_id", sender_chat_id)
                                    chat_id = sender_chat_id
                                    _telegram_pairing_code = None
                                    send_telegram_message(token, chat_id, "✅ VAVE Remote Link Established. Paired successfully!")
                                    continue
                                else:
                                    send_telegram_message(token, sender_chat_id, "❌ Invalid or expired pairing code. Ask your desktop assistant for a new code by saying 'pair telegram'.")
                                    continue
                            else:
                                send_telegram_message(token, sender_chat_id, "🔒 This VAVE assistant is unpaired. To link your phone, say 'pair telegram' on your desktop and reply with: /pair <6-digit-code>")
                                continue

                        role = _role_for(sender_chat_id)
                        if not role:
                            if text or voice:
                                logger.info(f"[VAVE] Unauthorized access attempt from Chat ID: {sender_chat_id}")
                            continue

                        # Process photo if received
                        photo = message.get("photo")
                        if not text and photo:
                            if not _role_allows(role, "photo"):
                                send_telegram_message(token, chat_id,
                                                      "That one isn't available to this chat.")
                                continue
                            file_id = photo[-1]["file_id"]
                            caption = (message.get("caption") or "").strip() or "Describe what you see in this photo in detail."
                            send_telegram_message(token, chat_id, "🔍 Analyzing photo with local vision AI...")
                            analysis = _analyze_telegram_photo(token, file_id, caption)
                            send_telegram_message(token, chat_id, f"🔍 Vision Analysis:\n{analysis}")
                            continue

                        # Documents land in data/inbox (size-capped) instead
                        # of leaving the person waiting for an answer.
                        if not text and message.get("document"):
                            if not _role_allows(role, "files"):
                                send_telegram_message(token, chat_id,
                                                      "That one isn't available to this chat.")
                                continue
                            reply = _handle_incoming_document(token, chat_id,
                                                              message.get("document"))
                            send_telegram_message(token, chat_id, f"📎 {reply}")
                            continue

                        # Transcribe voice note if received
                        if not text and voice:
                            file_id = voice.get("file_id")
                            if file_id:
                                send_telegram_message(token, chat_id, "🎙️ Transcribing voice note...")
                                recognized = _transcribe_telegram_voice(token, file_id)
                                if recognized:
                                    send_telegram_message(token, chat_id, f"🎙️ Recognized: \"{recognized}\"")
                                    text = recognized
                                else:
                                    send_telegram_message(token, chat_id, "⚠️ Could not transcribe voice note.")
                                    continue

                        if text:
                            logger.info(f"\n[Telegram Message Received]: {text}")
                            text_clean = text.strip()
                            text_lower = text_clean.lower()

                            # One gate for every chat line: the role decides
                            # what this chat may do. A guest/family question is
                            # answered in words - no tools, no machine.
                            action = _command_action(text_lower)
                            if not _role_allows(role, action):
                                send_telegram_message(token, chat_id,
                                                      "That one isn't available to this chat.")
                                continue
                            if action == "question" and role != "owner":
                                from assistant import chat_memory
                                chat_memory.remember(sender_chat_id, "user", text_clean)
                                answer = _question_answer(text_clean)
                                chat_memory.remember(sender_chat_id, "assistant", answer)
                                send_telegram_message(token, chat_id, answer)
                                continue

                            # Fast-path: Direct desktop screenshot send to phone
                            if text_lower in ["screenshot", "send screenshot", "take screenshot", "/screenshot"]:
                                send_telegram_message(token, chat_id, "📸 Capturing desktop screenshot...")
                                res = send_telegram_screenshot()
                                if not res.startswith("Captured"):
                                    send_telegram_message(token, chat_id, f"⚠️ {res}")
                                continue
                            
                            if text_lower in ["/start", "start"]:
                                send_telegram_message(
                                    token,
                                    chat_id,
                                    "Greetings! VAVE Remote Link is active and connected to your desktop. How can I assist you, Sir?"
                                )
                                continue

                            if text_lower in ["/help", "help"]:
                                send_telegram_message(
                                    token,
                                    chat_id,
                                    "🚀 VAVE Project Powerhouse Commands:\n"
                                    "- /project <goal> (Synthesizes VisionSpec, delegates to OpenCode/Swarm/OpenClaw & loops critique)\n"
                                    "- /status (System health & project progress)\n"
                                    "- /gaps (Review logged capability gaps for End-of-Day review)\n"
                                    "- /approve_gap <id> (Approve & trigger autonomous self-implementation)\n"
                                    "- /approve_all_gaps (Batch approve & implement all pending gaps)\n"
                                    "- /reject_gap <id> (Dismiss capability gap)\n\n"
                                    "Desktop & AI Controls:\n"
                                    "- Ask any question (uses local Ollama AI brain)\n"
                                    "- Send a photo (analyzed with local vision AI)\n"
                                    "- Send a voice note (transcribed and executed)\n"
                                    "- 'screenshot' or 'send screenshot' (receives desktop snapshot)\n"
                                    "- '/file <path>' (send a file from your shared folders)\n"
                                    "- Send a document (saved to data/inbox on the PC)\n"
                                    "- '/screen' + '/tap <x> <y>' + '/scroll up|down' + '/readscreen' (remote screen)\n"
                                    "- 'time' or 'date' (check system clock)\n"
                                    "- 'battery' (hardware battery status)\n"
                                    "- 'take a note <text>' (save persistent note)\n"
                                    "- 'read notes' (view notes)\n"
                                    "- Tap [Approve] / [Deny] buttons or '/yes <id>' / '/no <id>'\n"
                                    "- '/approvals' (steps waiting for you)\n"
                                    "- '/approve <id>' or '/deny <id>' (answer one; approve re-runs it)\n"
                                    "- '/digest' (see what was held back while the phone stayed quiet)\n"
                                    "- '/policy off|urgent|all' (automatic pushes; off by default)\n"
                                    "- '/quiet HH:MM-HH:MM' (hours when no push may arrive)\n"
                                    "- '/remind <when> <what>' (e.g. 'in 20 minutes tea', 'at 18:30 call mom every day')\n"
                                    "- '/remind list' / '/remind cancel <id>'\n"
                                    "- 'what did I ask earlier' (this chat's memory) / '/forget' (clear it)\n"
                                    "- '/whoami' (your role); '/allow <chat_id> family|guest', '/peers', '/remove <id>' (owner)\n"
                                    "- '/kill' (emergency kill switch)"
                                )
                                continue

                            if text_lower in ["/approvals", "approvals"]:
                                from assistant import approvals
                                waiting = approvals.entries()
                                if not waiting:
                                    send_telegram_message(token, chat_id,
                                                          "No approvals are waiting.")
                                else:
                                    lines = ["Approvals waiting:"]
                                    for entry in waiting[:10]:
                                        lines.append(
                                            f"• {entry.get('id', '?')}  "
                                            f"{str(entry.get('action') or '')[:120]}")
                                    lines.append("Reply /approve <id> or /deny <id>")
                                    send_telegram_message(token, chat_id,
                                                          "\n".join(lines))
                                continue

                            if (text_lower.startswith("/approve ")
                                    or text_lower.startswith("/deny ")):
                                from assistant import approvals
                                approving = text_lower.startswith("/approve")
                                wanted = text_clean.split(" ", 1)[1].strip()
                                entry = (approvals.approve(wanted, via="telegram")
                                         if approving
                                         else approvals.deny(wanted, via="telegram"))
                                if not entry:
                                    send_telegram_message(
                                        token, chat_id,
                                        f"No approval is waiting with id {wanted}.")
                                    continue
                                if not approving:
                                    send_telegram_message(token, chat_id,
                                                          f"Denied {wanted}.")
                                    continue
                                stored = str(entry.get("instruction") or "").strip()
                                send_telegram_message(
                                    token, chat_id,
                                    f"Approved {wanted}. Re-running the original request.")
                                if stored:
                                    _enqueue_command(stored)
                            # Project Powerhouse: Autonomous Multi-Tool Management
                            if text_lower == "/project" or text_lower.startswith("/project "):
                                goal_text = text_clean[8:].strip()
                                if not goal_text:
                                    send_telegram_message(token, chat_id, "Usage: /project <goal description>")
                                    continue

                                def _run_bg_project(g_text=goal_text):
                                    try:
                                        from assistant.project_manager import ProjectManager

                                        pm = ProjectManager()
                                        res = pm.run_managed_project(g_text)
                                        cycles = res.get("cycles_run", 0)
                                        if res.get("ok"):
                                            send_telegram_message(
                                                token,
                                                chat_id,
                                                f"✅ Managed Project Completed in {cycles} cycle(s)!\n\n{res.get('summary')}",
                                            )
                                        else:
                                            send_telegram_message(
                                                token,
                                                chat_id,
                                                f"⚠️ Managed Project stopped without approval ({cycles} cycles).\n\n{res.get('summary')}",
                                            )
                                    except Exception:
                                        logger.exception("Telegram project execution failed")
                                        send_telegram_message(
                                            token,
                                            chat_id,
                                            "❌ Project execution failed. Check desktop logs for details.",
                                        )

                                if _start_autonomy_job(_run_bg_project, "telegram-project"):
                                    send_telegram_message(
                                        token,
                                        chat_id,
                                        f"🚀 Managed Project Dispatched\nGoal: {goal_text}\n\nSynthesizing VisionSpec, orchestrating coding engines, and running critique loops...",
                                    )
                                else:
                                    send_telegram_message(
                                        token,
                                        chat_id,
                                        "⚠️ Another managed project or evolution build is already running.",
                                    )
                                continue

                            # Self-Evolution & EOD Review Commands
                            if text_lower in ["/gaps", "gaps"]:
                                from assistant.self_evolution import generate_eod_summary
                                send_telegram_message(token, chat_id, generate_eod_summary())
                                continue

                            if text_lower.startswith("/approve_gap "):
                                gap_id_target = text_clean.split(" ", 1)[1].strip()
                                if _autonomy_lock.locked():
                                    send_telegram_message(
                                        token,
                                        chat_id,
                                        "⚠️ Another managed project or evolution build is already running.",
                                    )
                                    continue
                                from assistant.self_evolution import (
                                    approve_gap,
                                    get_capability_gap,
                                    implement_capability,
                                )
                                gap = get_capability_gap(gap_id_target)
                                app_res = (
                                    {"ok": True}
                                    if gap and gap.status == "approved"
                                    else approve_gap(gap_id_target)
                                )
                                if not app_res.get("ok"):
                                    send_telegram_message(token, chat_id, f"❌ {app_res.get('error')}")
                                else:
                                    send_telegram_message(
                                        token,
                                        chat_id,
                                        f"⚙️ *Autonomous Evolution Started*\nBuilding & verifying capability for `{gap_id_target}`..."
                                    )
                                    def _run_bg_impl(gid=gap_id_target):
                                        try:
                                            impl_res = implement_capability(gid)
                                            if impl_res.get("ok"):
                                                send_telegram_message(
                                                    token,
                                                    chat_id,
                                                    f"🎉 Self-Evolution Succeeded for {gid}!\n{impl_res.get('message')}"
                                                )
                                            else:
                                                send_telegram_message(
                                                    token,
                                                    chat_id,
                                                    f"❌ Self-Evolution Failed for {gid}:\n{impl_res.get('message')}"
                                                )
                                        except Exception:
                                            logger.exception("Self-evolution execution failed")
                                            send_telegram_message(
                                                token,
                                                chat_id,
                                                "❌ Evolution build failed. Check desktop logs for details.",
                                            )
                                    if not _start_autonomy_job(_run_bg_impl, "telegram-evolution"):
                                        send_telegram_message(
                                            token,
                                            chat_id,
                                            "⚠️ Another managed project or evolution build is already running. Gap remains approved.",
                                        )
                                continue

                            if text_lower in ["/approve_all_gaps", "approve all gaps"]:
                                if _autonomy_lock.locked():
                                    send_telegram_message(
                                        token,
                                        chat_id,
                                        "⚠️ Another managed project or evolution build is already running.",
                                    )
                                    continue
                                from assistant.self_evolution import list_capability_gaps, approve_gap, implement_all_approved_gaps
                                pending_gaps = list_capability_gaps(status="pending")
                                if not pending_gaps:
                                    send_telegram_message(token, chat_id, "No pending capability gaps to approve.")
                                else:
                                    for g in pending_gaps:
                                        approve_gap(g.id)
                                    send_telegram_message(
                                        token,
                                        chat_id,
                                        f"⚙️ Approved {len(pending_gaps)} gap(s). Beginning batch autonomous implementation..."
                                    )
                                    def _run_bg_all_impl():
                                        try:
                                            res = implement_all_approved_gaps()
                                            send_telegram_message(
                                                token,
                                                chat_id,
                                                f"Batch evolution completed: {res.get('successful')}/{res.get('total')} succeeded."
                                            )
                                        except Exception:
                                            logger.exception("Batch evolution execution failed")
                                            send_telegram_message(
                                                token,
                                                chat_id,
                                                "❌ Batch evolution failed. Check desktop logs for details.",
                                            )
                                    if not _start_autonomy_job(
                                        _run_bg_all_impl,
                                        "telegram-evolution-batch",
                                    ):
                                        send_telegram_message(
                                            token,
                                            chat_id,
                                            "⚠️ Another managed project or evolution build is already running. Gaps remain approved.",
                                        )
                                continue

                            if text_lower.startswith("/reject_gap "):
                                gap_id_target = text_clean.split(" ", 1)[1].strip()
                                from assistant.self_evolution import reject_gap
                                res = reject_gap(gap_id_target)
                                send_telegram_message(
                                    token,
                                    chat_id,
                                    res.get("message") or f"❌ {res.get('error', 'Could not reject gap.')}",
                                )
                                continue

                            if text_lower in ("/approve_gap", "/reject_gap"):
                                send_telegram_message(
                                    token,
                                    chat_id,
                                    f"Usage: {text_lower} <gap id>",
                                )
                                continue

                            if text_lower in ["/status", "status"]:
                                send_telegram_message(token, chat_id, _telegram_status_text())
                                continue

                            if text_lower.startswith("/yes ") or text_lower.startswith("/no "):
                                from assistant import confirm
                                parts = text_lower.split(" ")
                                if len(parts) >= 2:
                                    approved = text_lower.startswith("/yes")
                                    confirm.resolve(parts[1], approved)
                                    send_telegram_message(token, chat_id, f"Confirmation received ({parts[1]}).")
                                continue
                            if text_lower == "/kill":
                                from assistant.safety_stop import hard_stop
                                hard_stop(source="telegram")
                                send_telegram_message(token, chat_id, "🚨 Kill switch activated. All tasks halted and overwatch stopped.")
                                continue

                            if text_lower == "/digest":
                                from assistant import notify_policy
                                entries = notify_policy.digest_take()
                                if not entries:
                                    send_telegram_message(token, chat_id,
                                                          "Nothing held back. The phone stays quiet unless you ask.")
                                else:
                                    lines = [f"Held back while the phone stayed quiet ({len(entries)}):"]
                                    for entry in entries:
                                        lines.append(f"• [{entry.get('urgency', 'info')}] "
                                                     f"{entry.get('text', '')} ({entry.get('ts', '')})")
                                    send_telegram_message(token, chat_id, "\n".join(lines))
                                continue

                            if text_lower == "/policy" or text_lower.startswith("/policy "):
                                from assistant import notify_policy
                                parts = text_lower.split(" ", 1)
                                if len(parts) == 1:
                                    send_telegram_message(
                                        token, chat_id,
                                        f"Push policy: {notify_policy.current_policy()}\n"
                                        f"Quiet hours: {get_setting('notify_quiet_hours', '') or 'none'}\n"
                                        "off = no automatic messages (default). "
                                        "urgent = approvals and security only. all = everything.\n"
                                        "Change with '/policy off|urgent|all' or '/quiet HH:MM-HH:MM'.")
                                    continue
                                wanted = parts[1].strip()
                                if wanted not in notify_policy.POLICIES:
                                    send_telegram_message(token, chat_id,
                                                          "Use: /policy off|urgent|all")
                                    continue
                                update_setting("notify_telegram_policy", wanted)
                                if wanted == "off":
                                    send_telegram_message(
                                        token, chat_id,
                                        "Push policy set to off. The phone stays quiet; "
                                        "use /digest to pull anything held back.")
                                else:
                                    # Opting in also flips the master switch, or
                                    # the policy alone would change nothing.
                                    update_setting("notify_telegram", True)
                                    send_telegram_message(
                                        token, chat_id,
                                        f"Push policy set to {wanted}. Automatic messages "
                                        f"are now on. Use /policy off to silence the phone.")
                                continue

                            if text_lower.startswith("/quiet "):
                                from assistant import notify_policy
                                spec = text_clean.split(" ", 1)[1].strip()
                                if spec.lower() in ("none", "off"):
                                    update_setting("notify_quiet_hours", "")
                                    send_telegram_message(token, chat_id, "Quiet hours removed.")
                                    continue
                                if notify_policy.quiet_window(spec) is None:
                                    send_telegram_message(token, chat_id,
                                                          "Use: /quiet HH:MM-HH:MM (e.g. 08:30-17:00), or /quiet none.")
                                    continue
                                update_setting("notify_quiet_hours", spec)
                                send_telegram_message(token, chat_id, f"Quiet hours set to {spec}.")
                                continue

                            if (text_lower == "/remind" or text_lower.startswith("/remind ")
                                    or text_lower.startswith("remind me")):
                                from assistant import reminders
                                body = text_clean.split(" ", 1)[1].strip() \
                                    if text_lower.startswith("/remind ") else \
                                    re.sub(r"^remind me (to |that )?", "", text_clean,
                                           flags=re.IGNORECASE).strip()
                                if text_lower == "/remind":
                                    send_telegram_message(
                                        token, chat_id,
                                        "Use: /remind <when> <what> - e.g. '/remind in 20 minutes tea' "
                                        "or '/remind at 18:30 call mom every day'. "
                                        "'/remind list' shows what is pending, '/remind cancel <id>' removes one.")
                                    continue
                                if body.lower() in ("list", "show"):
                                    body = ""
                                    waiting = reminders.pending(chat_id)
                                    if not waiting:
                                        send_telegram_message(token, chat_id, "No reminders are pending.")
                                    else:
                                        lines = ["Pending reminders:"]
                                        for entry in waiting[:15]:
                                            when = time.strftime(
                                                "%a %H:%M", time.localtime(entry["fire_at"]))
                                            daily = " (every day)" if entry.get("repeat") == "daily" else ""
                                            lines.append(f"• {entry['id']}  {when}{daily}  {entry['text']}")
                                        lines.append("Cancel with: /remind cancel <id>")
                                        send_telegram_message(token, chat_id, "\n".join(lines))
                                    continue
                                if body.lower().startswith("cancel "):
                                    wanted = body.split(" ", 1)[1].strip()
                                    gone = reminders.cancel(wanted, chat_id)
                                    send_telegram_message(
                                        token, chat_id,
                                        f"Cancelled {wanted}." if gone else
                                        f"No reminder with id {wanted}.")
                                    continue
                                when, what = reminders.parse_when(body)
                                if when is None or not what:
                                    send_telegram_message(
                                        token, chat_id,
                                        "Tell me when and what, like: /remind in 20 minutes tea")
                                    continue
                                entry = reminders.add(chat_id, what, when)
                                stamp = time.strftime("%a %H:%M",
                                                      time.localtime(entry["fire_at"]))
                                daily = " every day" if entry.get("repeat") == "daily" else ""
                                send_telegram_message(
                                    token, chat_id,
                                    f"⏰ Reminder set for {stamp}{daily}: {what}")
                                continue
                                
                            if text_lower.startswith("/file "):
                                wanted = text_clean.split(" ", 1)[1].strip()
                                send_telegram_message(token, chat_id, "📎 Looking for that file...")
                                send_telegram_message(token, chat_id,
                                                      _send_file_to_chat(token, chat_id, wanted))
                                continue

                            if text_lower == "/screen":
                                result = _remote_screen(token, sender_chat_id)
                                if result:
                                    send_telegram_message(token, chat_id, result)
                                continue

                            if text_lower == "/readscreen":
                                send_telegram_message(token, chat_id, _remote_read_screen())
                                continue

                            if text_lower in ("/scroll up", "/scroll down"):
                                send_telegram_message(
                                    token, chat_id,
                                    _remote_scroll(text_lower.split(" ")[1]))
                                continue

                            tap_match = re.match(r"^/tap\s+(\d+)\s+(\d+)$", text_lower)
                            if tap_match:
                                send_telegram_message(
                                    token, chat_id,
                                    _remote_tap(sender_chat_id,
                                                int(tap_match.group(1)),
                                                int(tap_match.group(2))))
                                continue

                            if text_lower == "/forget":
                                from assistant import chat_memory
                                dropped = chat_memory.forget(sender_chat_id)
                                send_telegram_message(
                                    token, chat_id,
                                    f"Forgot this chat's history ({dropped} lines)."
                                    if dropped else "This chat has no history yet.")
                                continue

                            if text_lower == "/whoami":
                                send_telegram_message(
                                    token, chat_id,
                                    f"This chat is: {role} (id {sender_chat_id})")
                                continue

                            if text_lower == "/peers":
                                peers = get_setting("telegram_peers", []) or []
                                lines = [f"owner: {chat_id}"] + [
                                    f"{p.get('role', '?')}: {p.get('chat_id', '?')}"
                                    for p in peers]
                                send_telegram_message(token, chat_id, "\n".join(lines))
                                continue

                            if text_lower.startswith("/allow "):
                                parts = text_clean.split()
                                if len(parts) != 3 or parts[2] not in ("family", "guest"):
                                    send_telegram_message(
                                        token, chat_id,
                                        "Use: /allow <chat_id> family|guest")
                                    continue
                                peers = [p for p in (get_setting("telegram_peers", []) or [])
                                         if str(p.get("chat_id")) != parts[1]]
                                peers.append({"chat_id": parts[1], "role": parts[2]})
                                update_setting("telegram_peers", peers)
                                send_telegram_message(
                                    token, chat_id,
                                    f"Allowed {parts[1]} as {parts[2]}.")
                                continue

                            if text_lower.startswith("/remove "):
                                wanted = text_clean.split(" ", 1)[1].strip()
                                peers = [p for p in (get_setting("telegram_peers", []) or [])
                                         if str(p.get("chat_id")) != wanted]
                                update_setting("telegram_peers", peers)
                                send_telegram_message(token, chat_id, f"Removed {wanted}.")
                                continue

                            from assistant import chat_memory
                            chat_memory.remember(sender_chat_id, "user", text_clean)

                            # "What did I ask earlier" is answered from this
                            # chat's own log - no model, no tools.
                            recalled = chat_memory.recall(sender_chat_id, text_clean)
                            if recalled:
                                chat_memory.remember(sender_chat_id, "assistant", recalled)
                                send_telegram_message(token, chat_id, recalled)
                                continue

                            speak(f"Incoming remote command: {text_clean}")
                            queued = _enqueue_command(text_clean, sender_chat_id)
                            if queued is None:
                                send_telegram_message(
                                    token, chat_id,
                                    "I'm still working through earlier commands. "
                                    "Try again in a bit.")
                            elif queued > 1:
                                send_telegram_message(
                                    token, chat_id,
                                    f"Queued. {queued - 1} command(s) "
                                    "ahead of it.")
                                
        except urllib.error.HTTPError as e:
            if e.code == 409:
                logger.info("[Telegram Error 409 Conflict]: Another VAVE "
                            "process is already running and listening to "
                            "this bot. Please close all other terminal "
                            "windows running VAVE!")
                time.sleep(15) # Wait longer so it doesn't spam
            elif e.code in (401, 404):
                # A rejected token never becomes valid by retrying, and the old
                # 5-second retry here is exactly what filled the log with 404s.
                # Stop the bridge and say why, once.
                logger.error("[Telegram] Bot token rejected (HTTP %s). Stopping "
                             "the Telegram bridge - check telegram_bot_token.",
                             e.code)
                break
            else:
                logger.info(f"[Telegram Network Error]: {e}")
                time.sleep(5)
        except urllib.error.URLError as e:
            # Network issue, wait and retry
            logger.info(f"[Telegram Network Error]: {e}")
            time.sleep(5)
        except Exception as e:
            logger.info(f"[Telegram Sync Error]: {e}")
            time.sleep(5)
            
        time.sleep(1)
    
    # Release the lock when the poller stops
    _release_lock()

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
