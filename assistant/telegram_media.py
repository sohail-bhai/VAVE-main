"""Looking at and touching the desktop from the phone.

Moved out of telegram_sync as-is: the screenshot the phone may tap on, the
tap/scroll/read commands that act against it, the screenshot push and the
photo/voice helpers. A tap only acts on the screenshot that was actually
sent to that chat, so a coordinate can never fire at an unseen screen. The
senders, the remembered screenshots and the settings are reached through the
telegram_sync namespace at call time, so tests patching
assistant.telegram_sync.<name> keep working; telegram_sync re-exports every
name here.
"""
from __future__ import annotations

import logging
logger = logging.getLogger(__name__)

import json
import os
import urllib.parse
import urllib.request

# telegram_sync re-exports these names at the bottom of its module, so the
# import must be lazy (deferred to first attribute access) to avoid a
# circular dependency at module load time. Calls into it go through this
# namespace at call time, so tests patching assistant.telegram_sync.<name>
# keep working.
class _LazyModule:
    def __init__(self, module_name):
        self._module_name = module_name
        self._mod = None
    def __getattr__(self, name):
        if self._mod is None:
            import importlib
            self._mod = importlib.import_module(self._module_name)
        return getattr(self._mod, name)


telegram_sync = _LazyModule("assistant.telegram_sync")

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
    telegram_sync._last_screenshots[str(chat_id)] = {"path": str(shot_path),
                                       "w": size[0], "h": size[1]}
    if telegram_sync.send_telegram_photo(token, chat_id, str(shot_path),
                           caption="Screen. Tap with: /tap <x> <y> "
                                   "(coordinates as shown in this image)"):
        return None        # photo carries the reply
    return "Failed to send the screenshot."


def _remote_tap(chat_id, x, y):
    """Click the real screen at the point tapped on the sent screenshot."""
    meta = telegram_sync._last_screenshots.get(str(chat_id))
    if not meta:
        return ("I have not sent you a screenshot yet. "
                "Start with /screen, then tap the coordinates it shows.")
    from assistant.system_tasks import _get_pyautogui
    pyautogui = _get_pyautogui()
    screen_w, screen_h = pyautogui.size()
    scaled = telegram_sync._scale_tap(x, y, meta["w"], meta["h"], screen_w, screen_h)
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

    token = resolve_setting(telegram_sync.get_setting("telegram_bot_token", ""))
    chat_id = telegram_sync.get_setting("telegram_chat_id", "")
    if not token or not chat_id:
        return "Telegram is not configured. Please set telegram_bot_token and telegram_chat_id."

    import datetime
    cap = caption or f"🖥️ Desktop Screenshot ({datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')})"
    ok = telegram_sync.send_telegram_photo(token, chat_id, shot_path, caption=cap)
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
