import logging
logger = logging.getLogger(__name__)
from assistant.tasks_common import (  # noqa: E402,F401
    _ensure_com,
    _get_psutil,
    _get_pyautogui,
    _have_tool,
    _osascript,
    _run_capture,
    _as_quote,
    clamp_number,
    get_os,
    _TOOL_CACHE,
)
from assistant.tasks_windows import (  # noqa: E402,F401
    _append_ocr_page_entries,
    _clickable_control_types,
    _close_window_linux,
    _close_window_macos,
    _find_installed_app,
    _find_store_app_aumid,
    _find_window,
    _focus_window_linux,
    _focus_window_macos,
    _foreground_window_bounds,
    _get_windows_start_apps,
    _is_chromium_window,
    _is_console_window,
    _is_page_content,
    _label_match_score,
    _launch_store_app,
    _list_windows_linux,
    _list_windows_macos,
    _looks_like_shortcut,
    _normalise_keys,
    _nudge_accessibility,
    _prepare_window_for_scan,
    _shortcut_sequence,
    activate_window,
    choose_from_list,
    click_at,
    click_element,
    close_app,
    close_window,
    double_click_at,
    drag_and_drop,
    find_and_click_text,
    focus_window,
    get_active_window_title,
    get_clickable_elements,
    list_windows,
    move_mouse,
    open_app,
    organize_workspace,
    press_hotkey,
    press_key,
    read_screen,
    right_click_at,
    scroll,
    snap_window,
    type_text,
    wait,
    warm_app_index,
    write_to_screen_line,
)

import logging
logger = logging.getLogger(__name__)

import os
import re
import platform
import subprocess
import datetime
import time
from pathlib import Path

from assistant.speech import speak
from assistant import paths as _paths

PROJECT_ROOT = Path(__file__).resolve().parent.parent
# Captures are user state: on an installed copy this resolves under the
# writable profile instead of the read-only install folder.
SCREENSHOT_FOLDER = _paths.state_root() / "assets" / "screenshots"


# Ensure calling/importing thread is attached to user desktop & COM
_ensure_com()


def tell_time():
    current_time = datetime.datetime.now().strftime("%I:%M %p")
    msg = f"The time is {current_time}"
    speak(msg)
    return msg

def tell_date():
    current_date = datetime.datetime.now().strftime("%d %B %Y")
    msg = f"Today's date is {current_date}"
    speak(msg)
    return msg

def search_web(query):
    """Searches the web for factual and real-time information."""
    import urllib.request
    import urllib.parse
    import re
    import html
    import json

    q = str(query).strip()
    if not q:
        return "Please specify a search query."

    # 1. Primary: Live web search via DuckDuckGo HTML POST
    try:
        data = urllib.parse.urlencode({'q': q}).encode('utf-8')
        req = urllib.request.Request(
            'https://html.duckduckgo.com/html/',
            data=data,
            headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'}
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            body = resp.read().decode('utf-8', 'ignore')

        snippets = re.findall(r'class="result__snippet"[^>]*>(.*?)</a>', body, re.DOTALL)
        titles = re.findall(r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', body, re.DOTALL)

        out = []
        for i in range(min(len(snippets), len(titles), 3)):
            t = html.unescape(re.sub(r'<[^>]+>', '', titles[i][1])).strip()
            s = html.unescape(re.sub(r'<[^>]+>', '', snippets[i])).strip()
            out.append(f"Result {i+1}: {t}\n{s}")

        if out:
            return "\n\n".join(out)
    except Exception as e:
        logger.debug(f"[Web Search] DDG HTML search error: {e}")

    # 2. Secondary: DuckDuckGo Instant Answer API
    try:
        url = 'https://api.duckduckgo.com/?' + urllib.parse.urlencode({'q': q, 'format': 'json'})
        req_api = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req_api, timeout=5) as resp:
            api_data = json.loads(resp.read().decode('utf-8'))
            abstract = api_data.get('AbstractText', '').strip()
            if abstract:
                heading = api_data.get('Heading', 'Summary')
                return f"{heading}: {abstract}"
    except Exception:
        pass

    # 3. Fallback: Wikipedia Summary
    try:
        import wikipedia
        return wikipedia.summary(q, sentences=3)
    except Exception:
        pass

    return "No results found on the web."

def get_weather(city):
    """Fetches the current live weather for a given city."""
    try:
        import requests
        # We use wttr.in because it is free and requires no API key.
        response = requests.get(f"https://wttr.in/{city}?format=j1", timeout=5)
        if response.status_code == 200:
            data = response.json()
            current = data['current_condition'][0]
            temp = current['temp_C']
            desc = current['weatherDesc'][0]['value']
            feels = current['FeelsLikeC']
            return f"The current weather in {city} is {desc} at {temp}°C, feels like {feels}°C."
        else:
            return f"Could not fetch weather for {city}. (Status code {response.status_code})"
    except Exception as e:
        return f"Error fetching weather: {e}"

def tell_battery():
    try:
        psutil = _get_psutil()
        battery = psutil.sensors_battery()

        if battery is None:
            msg = "Battery information is not available."
            speak(msg)
            return msg

        percent = battery.percent
        if battery.power_plugged:
            msg = f"Battery is at {percent} percent and charging."
        else:
            msg = f"Battery is at {percent} percent."
        speak(msg)
        return msg

    except Exception as error:
        msg = f"Could not check battery status: {error}"
        speak("Could not check battery status.")
        logger.info("Error: %s", error)
        return msg

def take_screenshot(analyze=True):
    """Captures the primary display to assets/screenshots/.

    With analyze=True (default) the local VLM also describes the shot so the
    model can "see" it; pass analyze=False for a fast path-only capture.
    """
    try:
        # On Windows, attach thread to active desktop to prevent capture failures
        try:
            import ctypes
            user32 = ctypes.windll.user32
            hdesk = user32.OpenInputDesktop(0, False, 0x01FF)
            if hdesk:
                user32.SetThreadDesktop(hdesk)
        except Exception:
            pass

        pyautogui = _get_pyautogui()
        SCREENSHOT_FOLDER.mkdir(parents=True, exist_ok=True)
        
        # Cleanup old screenshots (keep only the last 10)
        existing_shots = sorted(SCREENSHOT_FOLDER.glob("screenshot_*.png"), key=lambda p: p.stat().st_mtime)
        if len(existing_shots) >= 10:
            for old_shot in existing_shots[:-9]:
                try:
                    old_shot.unlink()
                except Exception:
                    pass

        timestamp = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        screenshot_path = SCREENSHOT_FOLDER / f"screenshot_{timestamp}.png"

        screenshot = pyautogui.screenshot()
        screenshot.save(screenshot_path)

        speak("Screenshot saved successfully.")
        logger.info(f"Saved at: {screenshot_path}")

        # Auto-analyze with VLM if available so the model can "see" the screen
        if analyze:
            try:
                from assistant.vision import analyze_screen as _vs_analyze
                analysis = _vs_analyze(
                    "Briefly describe what is on this screenshot. "
                    "List visible windows, key text, and UI elements.",
                    image_path=str(screenshot_path)
                )
                if analysis and not analysis.startswith("Error"):
                    return f"{screenshot_path}\n\nScreen analysis:\n{analysis}"
            except Exception:
                pass

        return str(screenshot_path)

    except Exception as error:
        speak("Could not take screenshot.")
        logger.info("Error:", error)
        return None

def get_windows_volume_controller():
    """
    Returns Windows system volume controller using pycaw.
    Supports both new and old pycaw versions.
    """

    if get_os() != "windows":
        return None

    try:
        from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

        device = AudioUtilities.GetSpeakers()

        # New pycaw method
        if hasattr(device, "EndpointVolume"):
            return device.EndpointVolume

        # Old pycaw method
        from ctypes import POINTER, cast
        from comtypes import CLSCTX_ALL

        interface = device.Activate(
            IAudioEndpointVolume._iid_,
            CLSCTX_ALL,
            None
        )

        try:
            return interface.QueryInterface(IAudioEndpointVolume)
        except Exception:
            return cast(interface, POINTER(IAudioEndpointVolume))

    except Exception as error:
        logger.info("Windows volume controller error:", error)
        return None

def get_current_volume():
    system = get_os()
    if system == "windows":
        volume = get_windows_volume_controller()
        if volume is None:
            return None
        try:
            return round(volume.GetMasterVolumeLevelScalar() * 100)
        except Exception as error:
            logger.info("Could not get current volume:", error)
            return None
    elif system == "darwin":
        try:
            out = subprocess.check_output(
                ["osascript", "-e", "output volume of (get volume settings)"],
                stderr=subprocess.DEVNULL
            ).decode().strip()
            return int(out)
        except Exception as error:
            logger.info("Could not get macOS volume:", error)
            return None
    elif system == "linux":
        try:
            out = subprocess.check_output(["pactl", "get-sink-volume", "@DEFAULT_SINK@"], stderr=subprocess.DEVNULL).decode()
            match = re.search(r"(\d+)%", out)
            if match:
                return int(match.group(1))
        except Exception:
            try:
                out = subprocess.check_output(["amixer", "get", "Master"], stderr=subprocess.DEVNULL).decode()
                match = re.search(r"\[(\d+)%\]", out)
                if match:
                    return int(match.group(1))
            except Exception as error:
                logger.info("Could not get Linux volume:", error)
        return None
    return None

def set_volume(level):
    level = clamp_number(level)
    system = get_os()

    if system == "windows":
        volume = get_windows_volume_controller()
        if volume is not None:
            try:
                volume.SetMasterVolumeLevelScalar(level / 100, None)
                speak(f"Volume set to {level} percent.")
                return
            except Exception as error:
                logger.info("Could not set exact volume:", error)
    elif system == "darwin":
        try:
            subprocess.run(["osascript", "-e", f"set volume output volume {level}"], check=True, stderr=subprocess.DEVNULL)
            speak(f"Volume set to {level} percent.")
            return
        except Exception as error:
            logger.info("Could not set macOS volume:", error)
    elif system == "linux":
        try:
            subprocess.run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{level}%"], check=True, stderr=subprocess.DEVNULL)
            speak(f"Volume set to {level} percent.")
            return
        except Exception:
            try:
                subprocess.run(["amixer", "set", "Master", f"{level}%"], check=True, stderr=subprocess.DEVNULL)
                speak(f"Volume set to {level} percent.")
                return
            except Exception as error:
                logger.info("Could not set Linux volume:", error)

    speak("Exact volume control is not available. Using keyboard volume keys instead.")
    pyautogui = _get_pyautogui()
    pyautogui.press("volumeup")

def change_volume_by(amount):
    current_volume = get_current_volume()

    if current_volume is not None:
        new_volume = clamp_number(current_volume + amount)
        set_volume(new_volume)
        return

    steps = abs(int(amount)) // 5
    steps = max(1, steps)

    if amount > 0:
        pyautogui = _get_pyautogui()
        for _ in range(steps):
            pyautogui.press("volumeup")
        speak(f"Volume increased by about {steps * 5} percent.")
    else:
        pyautogui = _get_pyautogui()
        for _ in range(steps):
            pyautogui.press("volumedown")
        speak(f"Volume decreased by about {steps * 5} percent.")

def mute_volume():
    pyautogui = _get_pyautogui()
    pyautogui.press("volumemute")
    speak("Volume mute toggled.")

def lock_laptop():
    system = get_os()

    try:
        if system == "windows":
            import ctypes
            speak("Locking laptop.")
            ctypes.windll.user32.LockWorkStation()

        elif system == "darwin":
            speak("Locking Mac.")
            res = os.system("/System/Library/CoreServices/Menu\\ Extras/User.menu/Contents/Resources/CGSession -suspend")
            if res != 0:
                os.system("pmset displaysleepnow")

        else:
            speak("Locking system.")
            locked = False
            for cmd in ["loginctl lock-session", "xdg-screensaver lock", "gnome-screensaver-command -l"]:
                try:
                    if subprocess.run(cmd.split(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
                        locked = True
                        break
                except Exception:
                    continue
            if not locked:
                os.system("gnome-screensaver-command -l")

    except Exception as error:
        speak("Could not lock the laptop.")
        logger.info("Error:", error)

def shutdown_laptop():
    system = get_os()
    speak("Shutting down.")

    if system == "windows":
        os.system("shutdown /s /t 5")
    elif system == "darwin":
        os.system("sudo shutdown -h now")
    else:
        os.system("shutdown now")

def restart_laptop():
    system = get_os()
    speak("Restarting.")

    if system == "windows":
        os.system("shutdown /r /t 5")
    elif system == "darwin":
        os.system("sudo shutdown -r now")
    else:
        os.system("reboot")

def analyze_screen(prompt, image_path=None):
    """Takes a screenshot and uses a local Vision AI to answer a question about the screen."""
    from assistant.vision import analyze_screen as vs_analyze
    return vs_analyze(prompt, image_path=image_path)

def propose_new_feature(feature_name, description):
    """
    Appends a requested feature to the project plan (docs/plan.md).
    """
    try:
        from pathlib import Path
        plan_path = Path(__file__).resolve().parent.parent / "docs" / "plan.md"
        
        if not plan_path.exists():
            return "Could not find docs/plan.md"
            
        with open(plan_path, "a", encoding="utf-8") as f:
            f.write(f"\n### Auto-Requested: {feature_name}\n")
            f.write(f"- [ ] {description}\n")
            
        return f"Successfully added '{feature_name}' to the project plan."
    except Exception as e:
        return f"Failed to add feature to plan: {e}"


def provide_morning_briefing():
    """
    On-Demand Morning Briefing.
    Fetches weather, schedule, and unread emails, then uses the local LLM to synthesize a natural greeting.
    """
    from assistant.speech import speak
    from assistant.config import get_setting
    from assistant.system_tasks import get_weather
    from assistant.calendar_sync import get_upcoming_events
    from assistant.email_tasks import read_unread_emails
    from assistant.ai_brain import query_local_llm_chat
    
    speak("Gathering your briefing data, sir.")
    
    # 1. Weather
    city = get_setting("default_location", "Hyderabad")
    weather_data = get_weather(city)
    
    # 2. Schedule
    schedule_data = get_upcoming_events(max_results=3)
    
    # 3. Emails
    try:
        email_data = read_unread_emails()
    except Exception:
        # The brief degrades to the rest of its parts; it never crashes
        # because one source is down.
        email_data = "Failed to fetch emails."
        
    # 4. Synthesize with LLM
    user_name = get_setting("user_name", "Sir")
    time_str = datetime.datetime.now().strftime("%I:%M %p")
    
    prompt = f"""
You are VAVE. It is currently {time_str}.
Your personality is a friendly buddy who has {user_name}'s back. You make funny jokes and use casual, conversational language instead of being a robotic servant.
Provide a concise, conversational morning briefing for {user_name} based on the following raw data.
Keep it strictly under 4 sentences. Speak naturally, throw in a quick joke, and do not list markdown bullets.

[Weather Data]: {weather_data}
[Schedule Data]: {schedule_data}
[Email Data]: {email_data}
"""

    response = query_local_llm_chat([{"role": "user", "content": prompt}], model=get_setting("llm_model", "qwen2.5:3b"))
    briefing = response.get("content", "") if isinstance(response, dict) else str(response)
    
    if briefing:
        speak(briefing)
        return briefing
    else:
        speak("I failed to compile your briefing.")
        return "Briefing compilation failed."

def read_clipboard():
    """Reads text from the system clipboard."""
    import pyperclip
    try:
        content = pyperclip.paste()
        if content:
            try:
                from assistant import clipboard_history
                clipboard_history.record_clipboard_entry(content, source="read")
            except Exception:
                pass
        return content if content else "Clipboard is empty."
    except Exception as e:
        return f"Failed to read clipboard: {e}"

def write_clipboard(text):
    """Writes text to the system clipboard."""
    import pyperclip
    try:
        pyperclip.copy(text)
        if text:
            try:
                from assistant import clipboard_history
                clipboard_history.record_clipboard_entry(str(text), source="write")
            except Exception:
                pass
        return "Successfully copied to clipboard."
    except Exception as e:
        return f"Failed to write to clipboard: {e}"

def _decode_subprocess_output(output):
    """Decode console bytes without ever crashing.

    UTF-8 first (Python subprocesses, git, modern tools), then the system
    code page (classic Windows console output) as a fallback.
    """
    data = output or b""
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        import locale
        return data.decode(locale.getpreferredencoding(False) or "utf-8",
                           errors="replace")


def run_terminal_command(command):
    """Executes a background terminal command and returns the output."""
    import subprocess
    from assistant.shell_guard import check as _check_shell, describe_refusal
    allowed, reason = _check_shell(command)
    if not allowed:
        return describe_refusal(reason)
    try:
        result = subprocess.run(command, shell=True, capture_output=True,
                                stdin=subprocess.DEVNULL, timeout=15)
        output = _decode_subprocess_output(result.stdout).strip()
        error = _decode_subprocess_output(result.stderr).strip()
        if result.returncode == 0:
            return output if output else "Command executed successfully (no output)."
        else:
            return f"Command failed (Code {result.returncode}): {error}"
    except subprocess.TimeoutExpired:
        return "Command timed out after 15 seconds."
    except Exception as e:
        return f"Failed to execute command: {e}"

def list_directory(path="."):
    """Lists files and folders in a given directory."""
    import os
    try:
        items = os.listdir(path)
        return "\n".join(items) if items else "Directory is empty."
    except Exception as e:
        return f"Failed to list directory: {e}"

def read_file(path):
    """Reads the contents of a local file."""
    import os
    try:
        from assistant.guard import is_protected_read_path
        reason = is_protected_read_path(path)
        if reason:
            return f"Refusing to read {reason}."
    except Exception:
        pass
    try:
        if not os.path.exists(path):
            return "File not found."
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    except Exception as e:
        return f"Failed to read file: {e}"

def analyse_file(path, top=5):
    """Measured structure of a text file: size, lines, biggest sections.

    Asked which section of a long Markdown file is the longest, the 3B model
    read the whole file and guessed wrong. Counting is not a reasoning task:
    measure it and hand the model the numbers.
    """
    import re
    from pathlib import Path

    raw = str(path or "").strip()
    if not raw:
        return "FAILED: no file path was given."
    target = Path(raw)
    try:
        if not target.exists():
            return f"File not found: {raw}"
        if target.is_dir():
            return f"FAILED: {raw} is a folder. Use list_directory."
        blob = target.read_bytes()
    except OSError as error:
        return f"Failed to read file: {error}"
    # A workbook is not text. Decoding one produced 137 lines of zip garbage
    # and a confident "longest line" answer about it.
    if b"\x00" in blob[:4096]:
        return (f"FAILED: {raw} looks binary, not text. "
                f"Open it in its own app instead of analysing it as text.")
    text = blob.decode("utf-8", errors="replace")

    try:
        wanted = max(1, min(50, int(top)))
    except (TypeError, ValueError):
        wanted = 5

    suffix = target.suffix.lower()
    if suffix in (".csv", ".tsv"):
        import csv
        import io
        delimiter = "\t" if suffix == ".tsv" else ","
        try:
            rows = [[cell for cell in row]
                    for row in csv.reader(io.StringIO(text), delimiter=delimiter)]
        except csv.Error as error:
            return f"Failed to parse {raw}: {error}"
        rows = [row for row in rows if any(cell.strip() for cell in row)]
        width = max((len(row) for row in rows), default=0)
        header = [cell.strip() for cell in (rows[0] if rows else [])]
        report = [f"{raw}: {len(rows)} rows, {width} columns (measured)"]
        if header:
            report.append("Header: " + ", ".join(header[:20]))
        if len(rows) > 1 and width:
            totals = [0] * width
            for row in rows[1:]:
                for index, cell in enumerate(row[:width]):
                    totals[index] += len(cell)
            best = max(range(width), key=lambda index: totals[index])
            name = header[best] if best < len(header) else f"column {best + 1}"
            report.append(f"Largest column: {name} ({totals[best]} characters)")
        return "\n".join(report)

    if suffix == ".json":
        import json
        try:
            data = json.loads(text)
        except ValueError as error:
            return f"Failed to parse {raw} as JSON: {error}"
        report = [f"{raw}: {len(text)} characters, JSON {type(data).__name__}"]
        if isinstance(data, dict):
            report.append(f"{len(data)} top-level keys: "
                          + ", ".join(list(data)[:20]))
            lists = {key: len(value) for key, value in data.items()
                     if isinstance(value, list)}
            if lists:
                biggest = max(lists, key=lists.get)
                report.append(f"Largest list: {biggest} ({lists[biggest]} items)")
        elif isinstance(data, list):
            report.append(f"{len(data)} items")
            if data and isinstance(data[0], dict):
                report.append("Item keys: " + ", ".join(list(data[0])[:20]))
        return "\n".join(report)

    lines = text.splitlines()
    headings = [(match.start(), len(match.group(1)), match.group(2).strip())
                for match in re.finditer(r"(?m)^(#{1,6})[ \t]+(.+)$", text)]
    report = [f"{raw}: {len(text)} characters, {len(lines)} lines, "
              f"{len(headings)} headings"]
    if not headings:
        longest = max(lines, key=len, default="")
        report.append(f"No Markdown headings. Longest line: {len(longest)} "
                      f"characters: {longest[:100]}")
        return "\n".join(report)

    rows = []
    for index, (start, level, title) in enumerate(headings):
        end = headings[index + 1][0] if index + 1 < len(headings) else len(text)
        body = text[start:end]
        rows.append((len(body), body.count("\n"), level, title))
    ranked = sorted(rows, reverse=True)
    for chars, count, level, title in ranked[:wanted]:
        report.append(f"  {'#' * level} {title}: {chars} characters, {count} lines")
    longest = ranked[0]
    smallest = ranked[-1]
    report.append(f"Longest section: {longest[3]} ({longest[0]} characters, "
                  f"{longest[1]} lines)")
    report.append(f"Shortest section: {smallest[3]} ({smallest[0]} characters)")
    return "\n".join(report)


def write_file(path, content):
    """Writes text content to a local file (overwrites if exists)."""
    try:
        from pathlib import Path
        target_path = Path(path)
        target_path.parent.mkdir(parents=True, exist_ok=True)
        with open(target_path, "w", encoding="utf-8") as f:
            f.write(content)
        return f"Successfully wrote to {target_path}"
    except Exception as e:
        return f"Failed to write file: {e}"

def create_spreadsheet(path, rows, headers=None):
    """Write rows to a real CSV or XLSX file, which Excel opens directly.

    Typing a table into Excel key by key cannot be verified and mangles any
    cell containing a comma or a tab. A file can be checked afterwards, so
    the assistant can say what it actually produced instead of claiming a
    table exists.
    """
    import csv
    from pathlib import Path

    try:
        raw_path = str(path or "").strip()
        if not raw_path:
            return "FAILED: no file name was given."
        if not rows:
            return "FAILED: there are no rows to write."

        # Shape checks before anything is written: a string here would be
        # iterated character by character into a nonsense file that looks
        # saved, and the model would report success.
        if isinstance(rows, (str, bytes)) or not isinstance(rows, (list, tuple)):
            return ("FAILED: rows must be a list of rows, e.g. "
                    "[[1, 'a'], [2, 'b']].")
        if isinstance(headers, (str, bytes)):
            return "FAILED: headers must be a list of column names."

        target = Path(raw_path).expanduser()
        if target.suffix.lower() not in (".csv", ".tsv", ".xlsx"):
            target = target.with_suffix(".csv")

        clean_rows = []
        for row in rows:
            if isinstance(row, (list, tuple)):
                clean_rows.append(["" if cell is None else cell for cell in row])
            else:
                clean_rows.append([row])
        width = max(len(row) for row in clean_rows)
        clean_rows = [row + [""] * (width - len(row)) for row in clean_rows]

        target.parent.mkdir(parents=True, exist_ok=True)

        # A real workbook when the name asks for one. CSV is still the default
        # because it needs nothing installed, but a "budget.xlsx" request was
        # silently answered with a .csv file before this.
        if target.suffix.lower() == ".xlsx":
            try:
                from openpyxl import Workbook
            except ImportError:
                logger.info("openpyxl is missing; writing CSV instead of XLSX.")
                target = target.with_suffix(".csv")
            else:
                workbook = Workbook()
                sheet = workbook.active
                if headers:
                    sheet.append(list(headers))
                for row in clean_rows:
                    sheet.append(row)
                workbook.save(target)
                return (f"Saved {len(clean_rows)} rows x {width} columns to "
                        f"{target.resolve()}.")

        delimiter = "\t" if target.suffix.lower() == ".tsv" else ","
        with open(target, "w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, delimiter=delimiter)
            if headers:
                writer.writerow(list(headers))
            writer.writerows(clean_rows)

        return (f"Saved {len(clean_rows)} rows x {width} columns to "
                f"{target.resolve()}.")
    except Exception as error:
        return f"FAILED: could not create the spreadsheet: {error}"




# Windows has no notify-send equivalent, so toasts go through the WinRT
# notification manager via a throwaway script (arguments carry the text, so
# quotes in titles can never break out of it).
_WINDOWS_TOAST_PS1 = r'''
param([string]$Title, [string]$Body)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
$template = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$text = $template.GetElementsByTagName("text")
$text.Item(0).AppendChild($template.CreateTextNode($Title)) | Out-Null
$text.Item(1).AppendChild($template.CreateTextNode($Body)) | Out-Null
$toast = [Windows.UI.Notifications.ToastNotification]::new($template)
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("VAVE").Show($toast)
'''


def _notify_windows(title, message):
    """Best-effort Windows toast. True when it was shown."""
    import os
    import subprocess
    import tempfile
    fd, path = tempfile.mkstemp(prefix="vave-toast-", suffix=".ps1")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(_WINDOWS_TOAST_PS1)
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-File", path, "-Title", title, "-Body", message],
            capture_output=True, timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return completed.returncode == 0
    except Exception as error:
        logger.debug(f"Windows toast note: {error}")
        return False
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass

# A toast with buttons. The buttons can only launch a URI, so the click comes
# back as a vave:// link (see assistant.uri_actions) rather than into this
# process. Everything is passed as an argument and escaped inside the script,
# so a question containing quotes or angle brackets stays text.
_WINDOWS_TOAST_ACTIONS_PS1 = r'''
param([string]$Title, [string]$Body, [string]$Actions)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
$title = [System.Security.SecurityElement]::Escape($Title)
$body = [System.Security.SecurityElement]::Escape($Body)
$buttons = ""
foreach ($pair in ($Actions -split ";")) {
    if (-not $pair) { continue }
    $parts = $pair -split "\|", 2
    if ($parts.Length -ne 2) { continue }
    $label = [System.Security.SecurityElement]::Escape($parts[0])
    $argument = [System.Security.SecurityElement]::Escape($parts[1])
    $buttons += "<action content=`"$label`" activationType=`"protocol`" arguments=`"$argument`"/>"
}
$xml = "<toast activationType=`"protocol`"><visual><binding template=`"ToastGeneric`"><text>$title</text><text>$body</text></binding></visual><actions>$buttons</actions></toast>"
$doc = New-Object Windows.Data.Xml.Dom.XmlDocument
$doc.LoadXml($xml)
$toast = [Windows.UI.Notifications.ToastNotification]::new($doc)
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("VAVE").Show($toast)
'''

def _action_pairs(actions):
    """`label|uri;label|uri` - the toast script splits this back apart.

    A label or a URI containing `;` or `|` would change the shape of the
    message, so those characters are dropped rather than encoded.
    """
    pairs = []
    for action in actions or []:
        if isinstance(action, dict):
            label = action.get("label", "")
            uri = action.get("uri", "")
        else:
            label, uri = (list(action) + ["", ""])[:2]
        label = str(label or "").strip().replace(";", " ").replace("|", " ")
        uri = str(uri or "").strip().replace(";", " ").replace("|", " ")
        if label and uri:
            pairs.append(f"{label}|{uri}")
    return ";".join(pairs)

def _notify_windows_actions(title, message, actions):
    """Best-effort Windows toast with buttons. True when it was shown."""
    import os
    import subprocess
    import tempfile
    payload = _action_pairs(actions)
    if not payload:
        return False
    fd, path = tempfile.mkstemp(prefix="vave-toast-", suffix=".ps1")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(_WINDOWS_TOAST_ACTIONS_PS1)
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-File", path, "-Title", title, "-Body", message,
             "-Actions", payload],
            capture_output=True, timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return completed.returncode == 0
    except Exception as error:
        logger.debug(f"Windows toast with actions note: {error}")
        return False
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass

def notify_actions(title, message="", actions=None) -> bool:
    """A desktop notification whose buttons answer it. True when shown.

    `actions` is a list of `(label, uri)` pairs - or `label`/`uri` dicts - and
    a button can only open its URI, never call back into this process. Where
    there are no actionable toasts this returns False and the caller falls
    back to a plain notification.
    """
    title = str(title or "VAVE").strip() or "VAVE"
    message = str(message or "").strip()
    if get_os() != "windows":
        return False
    return _notify_windows_actions(title, message, actions)


def notify_user(title, message=""):
    """Shows a desktop notification with a title and message text."""
    title = str(title or "VAVE").strip() or "VAVE"
    message = str(message or "").strip()
    system = get_os()
    if system == "darwin":
        rc, _out = _osascript(
            f'display notification "{_as_quote(message)}" '
            f'with title "{_as_quote(title)}"')
        if rc == 0:
            return f"Showed notification '{title}'."
        return ("Could not show the notification. macOS notifications need "
                "permission: System Settings > Notifications.")
    if system == "linux":
        if _have_tool("notify-send"):
            rc, _out = _run_capture(["notify-send", title, message])
            if rc == 0:
                return f"Showed notification '{title}'."
        return ("Could not show the notification. Install libnotify: "
                "`sudo apt install libnotify-bin`.")
    if _notify_windows(title, message):
        return f"Showed notification '{title}'."
    return ("Could not show a Windows toast here; "
            "the message was logged instead.")


def disable_voice_input():
    """Disables the wake word engine and microphone listening."""
    try:
        from assistant.wakeword import pause_wakeword
        from assistant.config import update_setting
        update_setting("wake_word_enabled", False)
        pause_wakeword()
        return "Microphone and wake word listening have been disabled."
    except ImportError:
        return "Wake word engine not found."

def enable_voice_input():
    """Enables the wake word engine and microphone listening."""
    try:
        from assistant.wakeword import ensure_started, resume_wakeword
        from assistant.config import update_setting
        update_setting("wake_word_enabled", True)
        resume_wakeword()
        # The engine starts lazily, so turning hands-free back on has to start
        # it when nothing was running yet.
        ensure_started()
        return "Microphone and wake word listening have been enabled."
    except ImportError:
        return "Wake word engine not found."


def disable_speech_output():
    """Mutes VAVE so he stops speaking out loud (Text-to-Speech). He will only reply via text."""
    from assistant.speech import set_speech_enabled
    from assistant.config import update_setting
    update_setting("speech_enabled", False)
    set_speech_enabled(False)
    return "My voice output has been disabled. I will only communicate via text."

def enable_speech_output():
    """Unmutes VAVE so he speaks out loud again using Text-to-Speech."""
    from assistant.speech import set_speech_enabled
    from assistant.config import update_setting
    update_setting("speech_enabled", True)
    set_speech_enabled(True)
    return "My voice output has been enabled. I can speak again."


def send_telegram_update(message_text):
    """Sends a Telegram message to the user."""
    from assistant.config import get_setting
    from assistant.telegram_sync import send_telegram_message
    from assistant.control.secrets import resolve_setting

    token = resolve_setting(get_setting("telegram_bot_token", ""))
    chat_id = get_setting("telegram_chat_id", "")

    if not token or not chat_id:
        return "Telegram is not configured. Missing bot token or chat ID."

    send_telegram_message(token, chat_id, message_text)
    return f"Message sent to Telegram successfully: {message_text}"


def media_control(action="play_pause"):
    """
    Controls OS-level multimedia playback globally in the background without needing focus.
    Supported actions:
      - 'play_pause', 'play', 'pause', 'resume': toggle playback
      - 'next', 'next_track', 'skip': skip to next track
      - 'previous', 'prev', 'prev_track': go to previous track / restart track
      - 'stop': stop playback
      - 'mute', 'unmute': toggle master audio mute
    """
    act = str(action or "play_pause").lower().strip().replace(" ", "_")
    system = get_os()

    if system == "windows":
        import ctypes
        VK_VOLUME_MUTE = 0xAD       # 173
        VK_MEDIA_NEXT_TRACK = 0xB0  # 176
        VK_MEDIA_PREV_TRACK = 0xB1  # 177
        VK_MEDIA_STOP = 0xB2        # 178
        VK_MEDIA_PLAY_PAUSE = 0xB3  # 179
        KEYEVENTF_EXTENDEDKEY = 0x0001
        KEYEVENTF_KEYUP = 0x0002

        vk_map = {
            "play_pause": VK_MEDIA_PLAY_PAUSE,
            "play": VK_MEDIA_PLAY_PAUSE,
            "pause": VK_MEDIA_PLAY_PAUSE,
            "resume": VK_MEDIA_PLAY_PAUSE,
            "unpause": VK_MEDIA_PLAY_PAUSE,
            "next": VK_MEDIA_NEXT_TRACK,
            "next_track": VK_MEDIA_NEXT_TRACK,
            "skip": VK_MEDIA_NEXT_TRACK,
            "previous": VK_MEDIA_PREV_TRACK,
            "prev": VK_MEDIA_PREV_TRACK,
            "prev_track": VK_MEDIA_PREV_TRACK,
            "stop": VK_MEDIA_STOP,
            "mute": VK_VOLUME_MUTE,
            "unmute": VK_VOLUME_MUTE,
        }

        vk = vk_map.get(act)
        if not vk:
            return f"Unknown media action: '{action}'. Use play_pause, next, previous, stop, or mute."

        try:
            user32 = ctypes.windll.user32
            user32.keybd_event(vk, 0, KEYEVENTF_EXTENDEDKEY, 0)
            user32.keybd_event(vk, 0, KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP, 0)
            return f"Media command '{act}' executed successfully."
        except Exception as e:
            try:
                pyautogui = _get_pyautogui()
                pg_map = {
                    VK_MEDIA_PLAY_PAUSE: "playpause",
                    VK_MEDIA_NEXT_TRACK: "nexttrack",
                    VK_MEDIA_PREV_TRACK: "prevtrack",
                    VK_MEDIA_STOP: "stop",
                    VK_VOLUME_MUTE: "volumemute",
                }
                pyautogui.press(pg_map[vk])
                return f"Media command '{act}' executed successfully via pyautogui."
            except Exception as e2:
                return f"Failed to execute media command '{act}': {e} / {e2}"

    elif system == "darwin":
        cmd_map = {
            "play_pause": "playpause",
            "play": "play",
            "pause": "pause",
            "resume": "play",
            "unpause": "play",
            "next": "next track",
            "skip": "next track",
            "previous": "previous track",
            "prev": "previous track",
            "stop": "pause",
        }
        if act == "mute" or act == "unmute":
            os.system("osascript -e 'set volume output muted (not (output muted of (get volume settings)))'")
            return f"Media command '{act}' executed successfully on macOS."
        sub = cmd_map.get(act)
        if not sub:
            return f"Unknown media action: '{action}'. Use play_pause, next, previous, stop, or mute."
        try:
            os.system(f"osascript -e 'tell application \"Music\" to {sub}'")
            return f"Media command '{act}' executed successfully on macOS."
        except Exception as e:
            return f"Failed to execute media command on macOS: {e}"

    else:
        cmd_map = {
            "play_pause": "play-pause",
            "play": "play",
            "pause": "pause",
            "resume": "play",
            "unpause": "play",
            "next": "next",
            "skip": "next",
            "previous": "previous",
            "prev": "previous",
            "stop": "stop",
        }
        sub = cmd_map.get(act)
        if not sub:
            return f"Unknown media action: '{action}'. Use play_pause, next, previous, stop, or mute."
        try:
            subprocess.run(["playerctl", sub], check=False)
            return f"Media command '{act}' executed successfully via playerctl."
        except Exception as e:
            return f"Failed to execute media command: {e}"


