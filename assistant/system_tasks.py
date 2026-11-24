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

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCREENSHOT_FOLDER = PROJECT_ROOT / "assets" / "screenshots"


def _get_pyautogui():
    import pyautogui
    pyautogui.FAILSAFE = False
    return pyautogui


def _get_psutil():
    import psutil
    return psutil

def get_os():
    return platform.system().lower()

def clamp_number(value, minimum=0, maximum=100):
    return max(minimum, min(maximum, int(value)))

# Cache for helper-binary detection so every call does not stat the disk.
_TOOL_CACHE = {}


def _have_tool(name):
    """Whether a helper binary exists on PATH. Results are cached."""
    if name not in _TOOL_CACHE:
        try:
            import shutil
            _TOOL_CACHE[name] = shutil.which(name) is not None
        except Exception:
            _TOOL_CACHE[name] = False
    return _TOOL_CACHE[name]


def _run_capture(cmd, timeout=15):
    """Run a helper and return (returncode, stdout). Never raises.

    127 means the binary is missing. All platform backends below go through
    here so a missing xdotool or osascript becomes a message, not a crash.
    """
    import subprocess
    try:
        completed = subprocess.run(cmd, capture_output=True, text=True,
                                   encoding="utf-8", errors="replace",
                                   timeout=timeout)
        return completed.returncode, (completed.stdout or "")
    except FileNotFoundError:
        return 127, ""
    except Exception as error:
        logger.debug(f"Helper {cmd[0] if cmd else '?'} failed: {error}")
        return 1, ""


def _as_quote(text):
    """Escape a string for AppleScript double quotes."""
    return str(text or "").replace("\\", "\\\\").replace('"', '\\"')


def _osascript(script, timeout=15):
    """Run AppleScript, returning (returncode, stripped stdout)."""
    rc, out = _run_capture(["osascript", "-e", script], timeout=timeout)
    return rc, out.strip()

def activate_window(hwnd):
    """Brings a window by HWND to the foreground and restores it if minimized."""
    if not hwnd or get_os() != "windows":
        return False
    try:
        import ctypes
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        current_fg = user32.GetForegroundWindow()
        if current_fg != hwnd:
            cur_thread = kernel32.GetCurrentThreadId()
            fg_thread = user32.GetWindowThreadProcessId(current_fg, None)
            if cur_thread != fg_thread and fg_thread != 0:
                user32.AttachThreadInput(cur_thread, fg_thread, True)
                user32.SetForegroundWindow(hwnd)
                user32.BringWindowToTop(hwnd)
                user32.AttachThreadInput(cur_thread, fg_thread, False)
            else:
                user32.SetForegroundWindow(hwnd)
                user32.BringWindowToTop(hwnd)
        return True
    except Exception as e:
        logger.debug(f"activate_window failed for hwnd {hwnd}: {e}")
        return False


def get_active_window_title():
    """The focused window's title, or "" when it cannot be read.

    The agent loop compares this before and after a click: the same title means
    nothing opened, which is worth saying before the model clicks the same
    label a third time.
    """
    if get_os() != "windows":
        return ""
    try:
        import ctypes
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return ""
        length = user32.GetWindowTextLengthW(hwnd)
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        return buffer.value.strip()
    except Exception as error:
        logger.debug("get_active_window_title failed: %s", error)
        return ""


def _ensure_com():
    """Join the COM apartment and active desktop for this thread before touching UI Automation.

    Every UIA call needs it, and the assistant's tools run on worker threads
    that have not called it yet. Attaching to the interactive user desktop ("default")
    ensures background threads and subshells can see all application windows.
    """
    if get_os() == "windows":
        try:
            import ctypes
            user32 = ctypes.windll.user32
            hdesk = user32.OpenInputDesktop(0, False, 0x01FF) or user32.OpenDesktopW("default", 0, False, 0x01FF)
            if hdesk:
                user32.SetThreadDesktop(hdesk)
        except Exception:
            pass

    try:
        import pythoncom
        pythoncom.CoInitialize()
    except Exception:
        # Not fatal on its own: uiautomation may already hold the apartment.
        pass


# Ensure calling/importing thread is attached to user desktop & COM
_ensure_com()


_STARTAPPS_CACHE = None
_STARTAPPS_CACHE_TIME = 0

def warm_app_index():
    """List Start-menu apps once, off the main thread.

    The first `Get-StartApps` call costs about 1.7s in a fresh process, and
    that cost used to land on the first request that needed to know whether an
    app was installed. Warming it at startup makes that request instant. Never
    raises and never blocks: a warm-up that fails is just a cold cache.
    """
    import threading

    def _warm():
        try:
            _get_windows_start_apps()
        except Exception:
            pass

    try:
        thread = threading.Thread(target=_warm, name="app-index-warm", daemon=True)
        thread.start()
        return True
    except Exception:
        return False


def _get_windows_start_apps():
    """Cache and return all registered Windows Store & desktop applications."""
    global _STARTAPPS_CACHE, _STARTAPPS_CACHE_TIME
    import time
    import json
    now = time.time()
    if _STARTAPPS_CACHE is not None and (now - _STARTAPPS_CACHE_TIME) < 300:
        return _STARTAPPS_CACHE

    apps = []
    try:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", "Get-StartApps | ConvertTo-Json"],
            timeout=5
        ).decode("utf-8", errors="ignore")
        data = json.loads(out)
        apps = data if isinstance(data, list) else [data]
    except Exception as e:
        logger.debug(f"Get-StartApps lookup note: {e}")

    _STARTAPPS_CACHE = apps
    _STARTAPPS_CACHE_TIME = now
    return apps


def _launch_store_app(aumid):
    """Launch a Store/UWP app via PowerShell, with no flashing console window."""
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.Popen(
            ["powershell", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden",
             "-Command", f"Start-Process 'shell:AppsFolder\\{aumid}'"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=flags,
        )
        return True
    except Exception as e:
        logger.info(f"[Launcher] Store app launch failed for {aumid}: {e}")
        return False


def _find_store_app_aumid(name):
    """Look up the real AppUserModelID for an installed Store app by name."""
    wanted = str(name or "").lower().strip()
    if not wanted:
        return None
    try:
        for item in _get_windows_start_apps():
            app_name = str(item.get("Name") or "")
            low = app_name.lower()
            bare = low.replace(" ", "").replace("-", "").replace(".", "").replace("_", "")
            if (low == wanted or bare == wanted.replace(" ", "").replace("-", "")
                    or wanted in low.split()):
                return item.get("AppID")
    except Exception as e:
        logger.debug(f"[Launcher] Store app lookup note: {e}")
    return None

COMMON_APP_STOPWORDS = frozenset({
    "open", "close", "play", "stop", "start", "search", "browse", "for", "and",
    "the", "with", "from", "into", "onto", "that", "this", "then", "also",
    "please", "some", "any", "all", "what", "how", "why", "when", "where", "a", "an"
})


def _find_installed_app(query, system):
    """
    Search installed desktop applications on Windows, macOS, or Linux.
    Returns (path, display_name) or (None, None).
    """
    clean_raw = str(query or "").lower().strip()
    if not clean_raw or clean_raw in COMMON_APP_STOPWORDS or len(clean_raw) <= 1:
        return None, None
    clean_q = clean_raw.replace(" ", "").replace("_", "").replace("-", "")

    if system == "windows":
        # 1. Search Windows Store / UWP & desktop applications via Get-StartApps
        try:
            start_apps = _get_windows_start_apps()
            bad_startapp_words = {"uninstall", "remove", "setup", "reset", "documentation", "help", "readme"}

            # Exact normalized match
            for item in start_apps:
                raw_name = item.get("Name", "")
                name = raw_name.lower()
                if not any(bw in name for bw in bad_startapp_words):
                    if clean_q == name.replace(" ", "").replace("_", "").replace("-", ""):
                        return f"shell:AppsFolder\\{item['AppID']}", raw_name

            # Word match
            for item in start_apps:
                raw_name = item.get("Name", "")
                name = raw_name.lower()
                if not any(bw in name for bw in bad_startapp_words):
                    words = name.replace("_", " ").replace("-", " ").split()
                    if query.lower() in words or any(w.startswith(query.lower()) for w in words):
                        return f"shell:AppsFolder\\{item['AppID']}", raw_name

            # Substring match
            for item in start_apps:
                raw_name = item.get("Name", "")
                name = raw_name.lower()
                if not any(bw in name for bw in bad_startapp_words):
                    if query.lower() in name:
                        return f"shell:AppsFolder\\{item['AppID']}", raw_name
        except Exception as e:
            logger.debug(f"StartApps matching note: {e}")

        # 2. Search Start Menu .lnk shortcuts
        try:
            import winreg
        except ImportError:
            winreg = None

        dirs = [
            os.path.expandvars(r"%ProgramData%\Microsoft\Windows\Start Menu\Programs"),
            os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs"),
        ]
        candidates = []
        bad_words = {"uninstall", "remove", "setup", "reset", "documentation", "help", "readme", "website", "update"}

        for folder in dirs:
            if os.path.exists(folder):
                for root, _, files in os.walk(folder):
                    for f in files:
                        if f.lower().endswith(".lnk"):
                            name = f[:-4].lower()
                            if not any(bw in name for bw in bad_words):
                                candidates.append((name, os.path.join(root, f), f[:-4]))

        # Exact normalized match
        for name, path, orig in candidates:
            if clean_q == name.replace(" ", "").replace("_", "").replace("-", ""):
                return path, orig

        # Word-in-name match
        for name, path, orig in candidates:
            words = name.replace("_", " ").replace("-", " ").split()
            if query.lower() in words or any(w.startswith(query.lower()) for w in words):
                return path, orig

        # Substring match
        for name, path, orig in candidates:
            if query.lower() in name:
                return path, orig

        # Registry App Paths
        if winreg:
            for hive in [winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER]:
                try:
                    with winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths") as key:
                        num = winreg.QueryInfoKey(key)[0]
                        for i in range(num):
                            sub = winreg.EnumKey(key, i)
                            clean = sub.lower().replace(".exe", "")
                            if clean == clean_q or query.lower() in clean:
                                val = winreg.QueryValue(key, sub)
                                if val and os.path.exists(val):
                                    return val, clean.title()
                except Exception:
                    pass

    elif system == "darwin":
        for app_dir in ["/Applications", os.path.expanduser("~/Applications")]:
            if os.path.exists(app_dir):
                for item in os.listdir(app_dir):
                    if item.lower().endswith(".app"):
                        name = item[:-4].lower()
                        if query.lower() in name or clean_q in name.replace(" ", ""):
                            return os.path.join(app_dir, item), item[:-4]

    else:
        desk_dir = "/usr/share/applications"
        if os.path.exists(desk_dir):
            for item in os.listdir(desk_dir):
                if item.lower().endswith(".desktop") and query.lower() in item.lower():
                    return os.path.join(desk_dir, item), item[:-8]

    return None, None


_LAST_OPENED_APP = None


def open_app(app_name):
    """
    3-tier smart application & website launcher:
    Tier 1: Built-in known app aliases.
    Tier 2: Search installed applications on local disk.
    Tier 3: Fallback to browser (configured websites or web search/URL).
    """
    global _LAST_OPENED_APP
    import webbrowser
    import urllib.parse
    from assistant.config import get_setting

    system = get_os()
    raw_query = str(app_name).strip()
    query = raw_query.lower()
    if query.startswith("open "):
        query = query[5:].strip()

    display_name = query.replace("_", " ").title()
    _ensure_com()
    _LAST_OPENED_APP = display_name

    try:
        # Tier 1: Built-in known app aliases
        if system == "windows":
            # Regular Win32 apps — "start app" works fine
            win32_apps = {
                "chrome": "start chrome",
                "google chrome": "start chrome",
                "notepad": "start notepad",
                "calculator": "start calc",
                "calc": "start calc",
                "vscode": "start code",
                "vs code": "start code",
                "code": "start code",
                "file_explorer": "start explorer",
                "file explorer": "start explorer",
                "explorer": "start explorer",
                "cmd": "start cmd /k",
                "terminal": "start cmd /k",
                "command prompt": "start cmd /k",
                "powershell": "start powershell",
                "paint": "start mspaint",
                "task manager": "start taskmgr",
                "taskmgr": "start taskmgr",
                "settings": "start ms-settings:",
                "edge": "start msedge",
                "microsoft edge": "start msedge",
                "word": "start winword",
                "excel": "start excel",
                "powerpoint": "start powerpnt",
            }
            # Store/UWP apps — need PowerShell Start-Process with AppUserModelID.
            # These are only fallbacks; the real AppID is looked up at launch
            # time because it varies by install source and version.
            store_apps = {
                "netflix": "4DF9E0F8.Netflix_mcm4njqhnhss8!Netflix.App",
                "spotify": "SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify",
                "whatsapp": "5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App",
                "discord": "com.squirrel.Discord.Discord",
            }
            if query in win32_apps or query in store_apps:
                # If window is already open, activate it instead of launching a duplicate blank window
                target_cls = None  # initialize before try so it's always defined below
                try:
                    import time
                    existing = _find_window(display_name) or _find_window(query)
                    if existing and getattr(existing, "NativeWindowHandle", None):
                        speak(f"Opening {display_name}")
                        activate_window(existing.NativeWindowHandle)
                        return f"Opened {display_name} (switched to existing active window)."
                except Exception:
                    pass

                speak(f"Opening {display_name}")
                launch_rc = None
                if query in store_apps:
                    # Resolve the real AppID from the Start menu (AUMIDs vary
                    # by version); fall back to the known one.
                    aumid = _find_store_app_aumid(display_name) or _find_store_app_aumid(query) or store_apps[query]
                    _launch_store_app(aumid)
                    wait_loops = 120  # UWP apps take longer to show a window
                else:
                    cmd = win32_apps[query]
                    if not cmd.startswith("start "):
                        cmd = f"start {cmd}"
                    try:
                        completed = subprocess.run(
                            ["cmd", "/c", cmd],
                            capture_output=True, timeout=30,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                        launch_rc = completed.returncode
                    except Exception as e:
                        logger.debug(f"[Launcher] launch note for {display_name}: {e}")
                        launch_rc = None
                    wait_loops = 50

                # Wait for the launched window to be ready and activated
                verified_win = None
                for _ in range(wait_loops):
                    time.sleep(0.1)
                    try:
                        new_win = _find_window(display_name) or _find_window(query)
                        if new_win and getattr(new_win, "NativeWindowHandle", None):
                            activate_window(new_win.NativeWindowHandle)
                            time.sleep(0.15)
                            verified_win = new_win
                            break
                    except Exception:
                        pass
                if verified_win:
                    win_name = getattr(verified_win, "Name", display_name) or display_name
                    return f"Successfully opened {display_name} (Verified active window: '{win_name}')."

                # The launch command itself failed: say so honestly instead of
                # "effect unconfirmed".
                if launch_rc not in (None, 0):
                    speak(f"Could not open {display_name}.")
                    return (f"Could not open {display_name}. The launch command "
                            f"exited with code {launch_rc}.")

                # Native app didn't open — fall back to browser if a web URL exists
                websites = get_setting("websites", {})
                all_web = {**websites, **{
                    "youtube": "https://www.youtube.com",
                    "netflix": "https://www.netflix.com/browse",
                    "spotify": "https://open.spotify.com",
                    "discord": "https://discord.com/app",
                    "whatsapp": "https://web.whatsapp.com",
                    "telegram": "https://web.telegram.org",
                    "reddit": "https://www.reddit.com",
                    "twitter": "https://twitter.com",
                    "x": "https://x.com",
                    "instagram": "https://www.instagram.com",
                    "facebook": "https://www.facebook.com",
                    "linkedin": "https://www.linkedin.com",
                    "chatgpt": "https://chatgpt.com",
                    "github": "https://github.com",
                    "gmail": "https://mail.google.com",
                    "twitch": "https://www.twitch.tv",
                    "prime video": "https://www.primevideo.com",
                    "amazon": "https://www.amazon.com",
                }}
                if query in all_web:
                    speak(f"{display_name} app not found, opening in browser.")
                    webbrowser.open(all_web[query])
                    return f"Opened {display_name} in browser."

                return f"Action sent for {display_name}; effect unconfirmed."

        elif system == "darwin":
            mac_apps = {
                "chrome": "open -a 'Google Chrome'",
                "google chrome": "open -a 'Google Chrome'",
                "safari": "open -a Safari",
                "notepad": "open -a TextEdit",
                "textedit": "open -a TextEdit",
                "calculator": "open -a Calculator",
                "calc": "open -a Calculator",
                "vscode": "open -a 'Visual Studio Code'",
                "vs code": "open -a 'Visual Studio Code'",
                "code": "open -a 'Visual Studio Code'",
                "file_explorer": "open .",
                "file explorer": "open .",
                "explorer": "open .",
                "finder": "open -a Finder",
                "cmd": "open -a Terminal",
                "terminal": "open -a Terminal",
                "command prompt": "open -a Terminal",
                "powershell": "open -a Terminal",
                "task manager": "open -a 'Activity Monitor'",
                "taskmgr": "open -a 'Activity Monitor'",
                "settings": "open -a 'System Settings'",
                "edge": "open -a 'Microsoft Edge'",
                "microsoft edge": "open -a 'Microsoft Edge'",
                "spotify": "open -a Spotify",
                "discord": "open -a Discord",
                "word": "open -a 'Microsoft Word'",
                "excel": "open -a 'Microsoft Excel'",
                "powerpoint": "open -a 'Microsoft PowerPoint'",
            }
            if query in mac_apps:
                speak(f"Opening {display_name}")
                os.system(mac_apps[query])
                return f"Successfully opened {display_name}."

        else:
            linux_apps = {
                "chrome": "google-chrome",
                "google chrome": "google-chrome",
                "firefox": "firefox",
                "notepad": "gedit",
                "text editor": "gedit",
                "gedit": "gedit",
                "calculator": "gnome-calculator",
                "calc": "gnome-calculator",
                "vscode": "code",
                "vs code": "code",
                "code": "code",
                "file_explorer": "xdg-open .",
                "file explorer": "xdg-open .",
                "explorer": "xdg-open .",
                "files": "xdg-open .",
                "cmd": "gnome-terminal",
                "terminal": "gnome-terminal",
                "command prompt": "gnome-terminal",
                "task manager": "gnome-system-monitor",
                "taskmgr": "gnome-system-monitor",
                "settings": "gnome-control-center",
                "edge": "microsoft-edge",
                "microsoft edge": "microsoft-edge",
                "spotify": "spotify",
                "discord": "discord",
            }
            if query in linux_apps:
                speak(f"Opening {display_name}")
                subprocess.Popen(linux_apps[query], shell=True)
                return f"Successfully opened {display_name}."

        # Tier 2: Search installed applications on local machine
        app_path, found_name = _find_installed_app(query, system)
        if app_path:
            speak(f"Opening {found_name}")
            if system == "windows":
                os.startfile(app_path)
            elif system == "darwin":
                subprocess.Popen(["open", app_path])
            else:
                subprocess.Popen([app_path], shell=True)
                
            import time
            active_title = ""
            for _ in range(15):  # up to 3.0 seconds polling
                time.sleep(0.2)
                try:
                    w = _find_window(found_name)
                    if w and getattr(w, "NativeWindowHandle", None):
                        activate_window(w.NativeWindowHandle)
                        active_title = w.Name
                        break
                except Exception:
                    pass
            if active_title:
                return f"Successfully opened installed app '{found_name}' (Verified active window: '{active_title}')."
            return f"Action sent for '{found_name}'; effect unconfirmed."

        # Tier 3: Fallback to opening in browser
        websites = get_setting("websites", {})
        if query in websites:
            speak(f"Opening {display_name} in browser.")
            webbrowser.open(websites[query])
            return f"Opened {query} in browser. You MUST now use get_clickable_elements() or read_screen() if you need to interact with it."

        web_services = {
            "youtube": "https://www.youtube.com",
            "netflix": "https://www.netflix.com",
            "reddit": "https://www.reddit.com",
            "twitter": "https://twitter.com",
            "x": "https://x.com",
            "instagram": "https://www.instagram.com",
            "facebook": "https://www.facebook.com",
            "linkedin": "https://www.linkedin.com",
            "whatsapp": "https://web.whatsapp.com",
            "telegram": "https://web.telegram.org",
            "chatgpt": "https://chatgpt.com",
            "gemini": "https://gemini.google.com",
            "claude": "https://claude.ai",
            "spotify": "https://open.spotify.com",
            "github": "https://github.com",
            "gmail": "https://mail.google.com",
            "drive": "https://drive.google.com",
            "google drive": "https://drive.google.com",
            "maps": "https://maps.google.com",
            "google maps": "https://maps.google.com",
            "prime video": "https://www.primevideo.com",
            "amazon": "https://www.amazon.com",
            "twitch": "https://www.twitch.tv",
            "wikipedia": "https://www.wikipedia.org",
            "canva": "https://www.canva.com",
            "notion": "https://www.notion.so",
            "figma": "https://www.figma.com",
        }
        if query in web_services:
            speak(f"Opening {display_name} in browser.")
            webbrowser.open(web_services[query])
            return f"Opened {query} in browser. You MUST now use get_clickable_elements() or read_screen() if you need to interact with it."

        if " " not in query and query.isalnum():
            url = f"https://www.{query}.com"
        else:
            url = f"https://www.google.com/search?q={urllib.parse.quote_plus(query)}"

        speak(f"Opening {display_name} in browser.")
        webbrowser.open(url)
        return f"Opened {url} in browser. You MUST now use get_clickable_elements() or read_screen() if you need to interact with it."

    except Exception as error:
        speak(f"Could not open {display_name}.")
        logger.info("Error:", error)
        return False


def close_app(app_name):
    """
    Closes or terminates a running application by name.
    """
    clean_name = re.sub(r"^(close|kill)\b\s*", "",
                        str(app_name).lower().strip())
    display_name = clean_name.replace("_", " ").title() or "That app"
    import psutil

    # An empty or fragmentary name must never reach the matcher: "" is a
    # substring of every process name, so close_app("close") used to
    # terminate the whole machine. Matching below is exact-only for the
    # same reason - "s" must not mean sihost.exe.
    if len(clean_name) < 3:
        speak("Tell me which app to close.")
        return "No app named. Tell me which app to close."

    proc_map = {
        "notepad": ["notepad.exe"],
        "calculator": ["calculatorapp.exe", "calc.exe", "calculator.exe"],
        "calc": ["calculatorapp.exe", "calc.exe"],
        "chrome": ["chrome.exe"],
        "google chrome": ["chrome.exe"],
        "vscode": ["code.exe"],
        "vs code": ["code.exe"],
        "code": ["code.exe"],
        "discord": ["discord.exe"],
        "spotify": ["spotify.exe"],
        "netflix": ["netflix.exe"],
        "cmd": ["cmd.exe"],
        "terminal": ["windowsterminal.exe", "cmd.exe", "powershell.exe"],
        "edge": ["msedge.exe"],
        "brave": ["brave.exe"],
        "word": ["winword.exe"],
        "excel": ["excel.exe"],
        "powerpoint": ["powerpnt.exe"],
    }

    target_exes = [x.lower() for x in proc_map.get(clean_name, [f"{clean_name}.exe", clean_name])]
    closed = False
    denied = False

    for proc in psutil.process_iter(["name", "pid"]):
        try:
            p_name = proc.info["name"].lower()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        if p_name in target_exes:
            try:
                proc.terminate()
                closed = True
            except psutil.NoSuchProcess:
                pass
            except psutil.AccessDenied:
                denied = True

    if closed:
        global _LAST_OPENED_APP
        if _LAST_OPENED_APP and clean_name in _LAST_OPENED_APP.lower():
            _LAST_OPENED_APP = None
        speak(f"Closed {display_name}.")
        return f"Closed {display_name} successfully."
    else:
        # Fallback: close window directly if it's a UWP / frame-hosted app (like Netflix, Calculator)
        try:
            res = close_window(clean_name)
            if "Closed the window" in res:
                if _LAST_OPENED_APP and clean_name in _LAST_OPENED_APP.lower():
                    _LAST_OPENED_APP = None
                speak(f"Closed {display_name}.")
                return f"Closed {display_name} successfully."
        except Exception:
            pass
        if denied:
            speak(f"Cannot close {display_name}: access denied.")
            return (f"Cannot close {display_name}: access denied "
                    f"(try running as administrator).")
        speak(f"No running process found for {display_name}.")
        return f"No running process found for {display_name}."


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

def click_at(x, y):
    """Clicks at the specified X, Y coordinates."""
    pyautogui = _get_pyautogui()
    pyautogui.click(x=int(x), y=int(y))
    return f"Clicked at ({int(x)}, {int(y)})."

def double_click_at(x, y):
    """Double-clicks at the specified X, Y coordinates (opens files, selects a word)."""
    pyautogui = _get_pyautogui()
    pyautogui.doubleClick(x=int(x), y=int(y))
    return f"Double-clicked at ({int(x)}, {int(y)})."

def right_click_at(x, y):
    """Right-clicks at the specified X, Y coordinates to open a context menu."""
    pyautogui = _get_pyautogui()
    pyautogui.rightClick(x=int(x), y=int(y))
    return f"Right-clicked at ({int(x)}, {int(y)})."

def move_mouse(x, y):
    """Moves the mouse pointer without clicking (triggers hover menus and tooltips)."""
    pyautogui = _get_pyautogui()
    pyautogui.moveTo(int(x), int(y), duration=0.15)
    return f"Moved mouse to ({int(x)}, {int(y)})."

def type_text(text, window_title=None):
    """Types the given text automatically into the active window (or specified window_title)."""
    global _LAST_OPENED_APP
    _ensure_com()
    target_win = window_title or _LAST_OPENED_APP
    if target_win:
        focus_window(target_win)
        time.sleep(0.2)
    pyautogui = _get_pyautogui()
    body = str(text)

    # A small model reaches for the tool it knows. Asked to select all and
    # delete, it has been observed calling this with "Ctrl+A\nCtrl+Delete" as
    # the text, which would type those characters into the user's document
    # instead of pressing the shortcuts. When the argument is nothing but key
    # combinations, do the thing that was obviously meant.
    chords = _shortcut_sequence(body)
    if chords:
        return " ".join(press_key(chord) for chord in chords)

    # If text contains non-ASCII characters, emojis, or symbols, use clipboard paste for 100% fidelity
    needs_clipboard = any(ord(c) > 127 for c in body) or any(c in body for c in "@#%&~`|<>^")
    if needs_clipboard:
        try:
            import pyperclip
            pyperclip.copy(body)
            pyautogui.hotkey("ctrl", "v")
            return f"Typed {len(body)} characters."
        except Exception:
            pass

    pyautogui.write(body, interval=0.01)
    return f"Typed {len(body)} characters."


# Modifiers that make a keystroke a shortcut rather than something typeable.
_MODIFIER_KEYS = frozenset({"ctrl", "alt", "shift", "win", "command"})

# The keys a shortcut can end on, spelled out rather than guessed at by length,
# so "ctrl+delete" is a chord while "sales+marketing" stays two words.
_NAMED_KEYS = frozenset({
    "enter", "esc", "tab", "space", "backspace", "delete", "insert",
    "home", "end", "pageup", "pagedown", "up", "down", "left", "right",
    "capslock", "printscreen", "pause",
})


def _shortcut_sequence(text):
    """The chords in `text` if it is only key combinations, otherwise empty.

    One per line, so "Ctrl+A\\nCtrl+Delete" presses both in order. Any line
    that is ordinary text disqualifies the whole argument, which then gets
    typed exactly as given.
    """
    lines = [line for line in str(text).splitlines() if line.strip()]
    if not lines or len(lines) > 4:
        return []
    if all(_looks_like_shortcut(line) for line in lines):
        return [line.strip() for line in lines]
    return []


def _looks_like_shortcut(text):
    """True when the text is only a key combination, e.g. "ctrl+s", "Alt + F4".

    Deliberately narrow. Real prose to type never consists solely of a
    modifier joined to one short key, so this cannot swallow a genuine
    sentence: "Ctrl+A then type this" keeps its words and gets typed.
    """
    candidate = str(text).strip()
    if not candidate or len(candidate) > 24 or "+" not in candidate:
        return False
    # Spaces are allowed only as padding around the joiner. Anything left over
    # means there are separate words here, which makes this text, not a chord.
    if re.search(r"\s", re.sub(r"\s*\+\s*", "+", candidate)):
        return False
    keys = _normalise_keys(candidate)
    if not 2 <= len(keys) <= 4:
        return False
    # At least one modifier, so "2+2" is still typed as written.
    if not any(key in _MODIFIER_KEYS for key in keys):
        return False
    return all(key in _MODIFIER_KEYS
               or key in _NAMED_KEYS
               or len(key) == 1
               or re.fullmatch(r"f\d{1,2}", key)
               for key in keys)

# pyautogui expects the modifier spelling used by the OS, but a language model
# will happily say "control", "win" or "cmd". Normalise before pressing.
_KEY_ALIASES = {
    "control": "ctrl", "ctl": "ctrl",
    "windows": "win", "super": "win", "meta": "win",
    "cmd": "command" if platform.system() == "Darwin" else "win",
    "option": "alt", "return": "enter", "escape": "esc",
    "del": "delete", "pgup": "pageup", "pgdn": "pagedown",
    "spacebar": "space", "capslock": "capslock",
}


def _normalise_keys(raw):
    """Turn 'Ctrl + S', 'control-s' or ['ctrl','s'] into ['ctrl', 's']."""
    if isinstance(raw, (list, tuple)):
        parts = [str(p) for p in raw]
    else:
        parts = re.split(r"[+\-\s]+", str(raw))
    keys = []
    for part in parts:
        clean = part.strip().lower()
        if clean:
            keys.append(_KEY_ALIASES.get(clean, clean))
    return keys


def press_key(key):
    """Presses a key, or a combination like 'ctrl+s' / 'alt+f4' / 'win+r'."""
    pyautogui = _get_pyautogui()
    keys = _normalise_keys(key)

    if not keys:
        return "No key was given."

    if len(keys) == 1:
        pyautogui.press(keys[0])
    else:
        # hotkey holds the modifiers down for the final key, which is what
        # shortcuts such as ctrl+shift+esc actually require.
        pyautogui.hotkey(*keys)

    return f"Pressed {'+'.join(keys)}."


def press_hotkey(keys):
    """Presses a keyboard shortcut such as 'ctrl+s', 'alt+tab' or 'win+r'."""
    return press_key(keys)


def wait(seconds=1.0):
    """Pauses briefly so the interface can catch up before the next step."""
    import time
    try:
        duration = float(seconds)
    except (TypeError, ValueError):
        duration = 1.0
    # A tool call should never be able to stall the assistant for minutes.
    duration = max(0.0, min(30.0, duration))
    time.sleep(duration)
    return f"Waited {duration:g} seconds."

def _foreground_window_bounds():
    """Bounds of the window in focus, or None when they cannot be read.

    Used to keep an OCR fallback click inside the window the user is working
    in. Scanning the whole desktop is how the word "Horror" got clicked in an
    unrelated window while a Netflix task was running.
    """
    try:
        import uiautomation as auto
        control = auto.GetForegroundControl()
        rect = control.BoundingRectangle
        values = (rect.left, rect.top, rect.right, rect.bottom)
        if not all(isinstance(value, (int, float)) for value in values):
            return None
        left, top, right, bottom = (int(value) for value in values)
        if right <= left or bottom <= top:
            return None
        return left, top, right, bottom
    except Exception:
        return None


def find_and_click_text(target_text, window_title=None):
    """
    Finds visible text on screen and clicks it.
    UI Automation first (fast, exact); screenshot OCR second, so text inside
    browsers, canvas apps and images is clickable too. Returns True if found
    and clicked, False otherwise.
    With window_title the search is scoped to that window: it is focused
    first and matches outside its bounds are ignored, so a same-named
    control in another window is never clicked. Without one, the OCR pass is
    scoped to the window in focus for the same reason.
    """
    _ensure_com()
    try:
        import uiautomation as auto
    except ImportError:
        speak("The UI Automation module is missing. Please run pip install uiautomation.")
        return False

    import time

    window = None
    within = None
    scope = "the whole screen"
    if window_title:
        window = _find_window(window_title)
        if not window:
            return (f"No open window matches '{window_title}'. "
                    f"Use list_windows to see what is available.")
        try:
            if getattr(window, "NativeWindowHandle", None):
                activate_window(window.NativeWindowHandle)
                time.sleep(0.3)
            rect = window.BoundingRectangle
            within = (rect.left, rect.top, rect.right, rect.bottom)
            scope = f"'{window_title}'"
        except Exception:
            within = None
    else:
        # Not named: stay inside the window the user is looking at. A click
        # on the same word in some background window is never what was meant.
        within = _foreground_window_bounds()
        if within is not None:
            scope = "the window in focus"

    logger.info(f"[VAVE Vision] Searching {scope} for '{target_text}'...")

    try:
        # Search the entire desktop tree up to depth 7 for the exact name
        btn = auto.Control(Name=target_text, searchDepth=7)
        if btn.Exists(3, 1): # wait up to 3 seconds
            if within is not None:
                try:
                    br = btn.BoundingRectangle
                    cx = br.left + (br.width() // 2)
                    cy = br.top + (br.height() // 2)
                except Exception:
                    cx = cy = None
                if cx is None or not (within[0] <= cx <= within[2] and within[1] <= cy <= within[3]):
                    logger.info(f"[VAVE Vision] UIA match for '{target_text}' is outside '{window_title}'; trying OCR inside it.")
                else:
                    btn.Click(simulateMove=False)
                    time.sleep(1)
                    return True
            else:
                btn.Click(simulateMove=False)
                time.sleep(1)
                return True
    except Exception as e:
        logger.info(f"[VAVE Vision Error] {e}")

    # OCR route: see the screen like a person does.
    try:
        from assistant.vision import find_text_on_screen
        coords = find_text_on_screen(target_text, within=within)
        if not coords and window is not None:
            # A Store app that was just focused is still painting its first
            # frame: the text is there a moment later, so look once more
            # before telling the user it is missing.
            time.sleep(0.8)
            coords = find_text_on_screen(target_text, within=within)
    except Exception as e:
        logger.info(f"[VAVE Vision Error] OCR search failed: {e}")
        coords = None
    if coords:
        cx, cy = coords
        logger.info(f"UIAutomation missed '{target_text}', but OCR found coordinates ({cx}, {cy}) in {scope}. Clicking...")
        return click_at(cx, cy)

    speak(f"I could not find the text {target_text} in {scope}.")
    return False

def read_screen(line_number=None, **kwargs):
    """Reads all visible text or a specific line from an open window or screen."""
    from assistant.vision import read_screen_text
    
    text = read_screen_text()
    if text is None or not text.strip():
        if line_number is not None:
            msg = ("The window in focus has no readable text yet. "
                   "Type something or open a document first.")
            speak(msg)
            return msg
        return "No readable text found on the screen or the active document is blank."
        
    lines = text.splitlines()
    if line_number is not None:
        try:
            idx = int(line_number)
            if 1 <= idx <= len(lines):
                target_line = lines[idx - 1].strip()
                if not target_line:
                    return f"Line {idx} is blank."
                return f"Line {idx}: {target_line}"
            else:
                return f"The document has {len(lines)} lines. Cannot read line {idx}."
        except (ValueError, TypeError):
            pass
            
    return f"Visible text on screen:\n{text}"

def write_to_screen_line(line_number: int, text: str):
    """
    Writes or appends text to a specific line in an open editor window (like Notepad).
    Uses UIAutomation ValuePattern directly on the active document, falling back to keyboard navigation on the target window only.
    """
    import uiautomation as auto
    import time
    
    clean_text = str(text).strip()
    idx = int(line_number)
    current_pid = os.getpid()
    
    # 1. Search candidate windows specifically for document/editor controls (EXCLUDING VAVE GUI)
    candidates = []

    # Priority 1: Check known document/editor windows directly (Notepad, etc.)
    for target_class in ("Notepad", "Notepad_Desktop_Old"):
        np = auto.WindowControl(searchDepth=1, ClassName=target_class)
        if np.Exists(0.2) and np.ProcessId != current_pid and np not in candidates:
            candidates.append(np)

    # Priority 2: Check current foreground window if not VAVE
    fg = auto.GetForegroundControl()
    if fg and fg.ControlType == auto.ControlType.WindowControl:
        if fg.ProcessId != current_pid and "vave" not in fg.Name.lower() and fg not in candidates:
            candidates.append(fg)

    # Priority 3: Desktop windows excluding VAVE
    for w in auto.GetRootControl().GetChildren():
        if w.ControlType == auto.ControlType.WindowControl:
            if w.ProcessId != current_pid and "vave" not in w.Name.lower() and w not in candidates:
                candidates.append(w)

    target_win = None
    target_doc_ctrl = None

    for win in candidates:
        for ctrl, depth in auto.WalkControl(win, maxDepth=6):
            if ctrl.ControlType in (auto.ControlType.DocumentControl, auto.ControlType.EditControl) or ctrl.ClassName in ("RichEditD2DPT", "Edit"):
                target_doc_ctrl = ctrl
                target_win = win
                break
        if target_doc_ctrl:
            break

    if target_doc_ctrl:
        # First attempt: ValuePattern SetValue directly on the document control
        try:
            vp = target_doc_ctrl.GetValuePattern()
            if vp:
                orig = vp.Value.replace("\r\n", "\n").replace("\r", "\n")
                lines = orig.splitlines() if orig else []
                
                while len(lines) < idx:
                    lines.append("")
                    
                if lines[idx - 1].strip():
                    lines[idx - 1] = f"{lines[idx - 1]} {clean_text}"
                else:
                    lines[idx - 1] = clean_text
                    
                new_content = "\r\n".join(lines)
                vp.SetValue(new_content)
                speak(f"Added '{clean_text}' on line {idx}.")
                return f"Added '{clean_text}' on line {idx}."
        except Exception as e:
            logger.debug(f"UIAutomation ValuePattern set failed: {e}")

        # Fallback: Keyboard navigation ON THE TARGET EDITOR WINDOW ONLY
        try:
            if target_win:
                target_win.SetActive()
                if target_win.NativeWindowHandle:
                    activate_window(target_win.NativeWindowHandle)
                time.sleep(0.2)

            # Ensure keyboard focus is inside the target document control
            try:
                target_doc_ctrl.Click(simulateMove=False)
                time.sleep(0.1)
            except Exception:
                pass

            pyautogui = _get_pyautogui()
            pyautogui.hotkey('ctrl', 'home')
            time.sleep(0.1)
            for _ in range(idx - 1):
                pyautogui.press('down')
            pyautogui.press('end')
            pyautogui.write(f" {clean_text}", interval=0.01)
            speak(f"Added '{clean_text}' on line {idx}.")
            return f"Added '{clean_text}' on line {idx}."
        except Exception as e:
            logger.warning(f"Keyboard fallback write failed: {e}")
            speak(f"Could not add text to line {idx}.")
            return f"Could not add text to line {idx}: {e}"

    # If no target editor control was found, DO NOT BLINDLY TYPE INTO WHATEVER IS ACTIVE!
    msg = f"Could not find an open editor window to add text on line {idx}."
    speak(msg)
    return msg

def analyze_screen(prompt, image_path=None):
    """Takes a screenshot and uses a local Vision AI to answer a question about the screen."""
    from assistant.vision import analyze_screen as vs_analyze
    return vs_analyze(prompt, image_path=image_path)

def propose_new_feature(feature_name, description):
    """
    Appends a requested feature to the project plan.md file.
    """
    try:
        from pathlib import Path
        plan_path = Path(__file__).resolve().parent.parent / "plan.md"
        
        if not plan_path.exists():
            return "Could not find plan.md"
            
        with open(plan_path, "a", encoding="utf-8") as f:
            f.write(f"\n### Auto-Requested: {feature_name}\n")
            f.write(f"- [ ] {description}\n")
            
        return f"Successfully added '{feature_name}' to the project plan."
    except Exception as e:
        return f"Failed to add feature to plan: {e}"


import datetime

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
    except:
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


# ==========================================
# ATOMIC AGENTIC TOOLS (Mouse, Clipboard, Shell, File System)
# ==========================================

def scroll(clicks):
    """Scrolls the mouse wheel up (positive) or down (negative)."""
    import pyautogui
    try:
        pyautogui.scroll(clicks)
        return f"Scrolled {clicks} units."
    except Exception as e:
        return f"Scroll failed: {e}"

def drag_and_drop(start_x, start_y, end_x, end_y):
    """Drags the mouse from a start coordinate to an end coordinate."""
    import pyautogui
    try:
        pyautogui.moveTo(start_x, start_y)
        pyautogui.dragTo(end_x, end_y, duration=0.5)
        return f"Dragged from ({start_x},{start_y}) to ({end_x},{end_y})."
    except Exception as e:
        return f"Drag and drop failed: {e}"

def read_clipboard():
    """Reads text from the system clipboard."""
    import pyperclip
    try:
        content = pyperclip.paste()
        return content if content else "Clipboard is empty."
    except Exception as e:
        return f"Failed to read clipboard: {e}"

def write_clipboard(text):
    """Writes text to the system clipboard."""
    import pyperclip
    try:
        pyperclip.copy(text)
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


def _append_ocr_page_entries(active_window, elements, found_names, limit=40):
    """List a Chromium window's page text as clickable entries.

    UI Automation only ever sees browser chrome, so without this the model is
    offered toolbar buttons and tabs while the actual page (Netflix profiles,
    article links, form labels) is missing entirely. Screenshot OCR reads what
    a person sees; each line becomes an entry with real coordinates, which also
    satisfies the never-invent-coordinates rule. UIA-listed names win: lines
    already present are skipped.
    """
    try:
        from assistant.vision import ocr_screen, _box_center
    except Exception as e:
        logger.debug("OCR page scan unavailable: %s", e)
        return
    try:
        rect = active_window.BoundingRectangle
        left, top, right, bottom = rect.left, rect.top, rect.right, rect.bottom
        if right - left <= 0 or bottom - top <= 0:
            return
        title = str(getattr(active_window, "Name", "") or "").replace("'", "")
        added = 0
        for text, box, score in ocr_screen():
            if added >= limit:
                break
            try:
                if float(score or 0) < 0.5:
                    continue
            except Exception:
                continue
            label = " ".join(str(text or "").split())
            if not label or len(label) > 60:
                continue
            center = _box_center(box)
            if center is None:
                continue
            cx, cy = int(center[0]), int(center[1])
            if not (left <= cx <= right and top <= cy <= bottom):
                continue
            if label.strip().lower() in found_names:
                continue
            found_names.add(label.strip().lower())
            safe = label.replace("'", "")
            scope = f", window_title='{title}'" if title else ""
            elements.append(
                f"- '{label}' (page text): "
                f"find_and_click_text(target_text='{safe}'{scope})  "
                f"or click_at(x={cx}, y={cy})")
            added += 1
    except Exception as e:
        logger.debug("OCR page scan note: %s", e)


def get_clickable_elements(window_title=None):
    """
    Scans a window and returns a list of clickable elements with their text and (x, y) coordinates.
    This solves the 'Coordinate Problem' for AI agents, allowing you to know exactly where to click without vision guessing.
    Pass window_title to inspect a specific window instead of the one in focus.
    """
    _ensure_com()
    try:
        import uiautomation as auto
    except ImportError:
        return "ERROR: The 'uiautomation' module is missing. Please tell the user to run 'pip install uiautomation' to enable screen reading capabilities."

    try:
        current_pid = os.getpid()

        if window_title:
            active_window = _find_window(window_title)
            if not active_window:
                return (f"No open window matches '{window_title}'. "
                        f"Use list_windows to see what is available.")
        else:
            active_window = auto.GetForegroundControl()
            if not active_window or active_window.ProcessId == current_pid or "vave" in (active_window.Name or "").lower():
                active_window = None
                for w in auto.GetRootControl().GetChildren():
                    if w.ControlType == auto.ControlType.WindowControl and w.BoundingRectangle.width() > 100:
                        if w.ProcessId != current_pid and "vave" not in (w.Name or "").lower():
                            active_window = w
                            break
            if not active_window:
                active_window = auto.GetRootControl()

        # Chromium keeps its page hidden until asked; flip it on first.
        _prepare_window_for_scan(active_window)

        elements = []
        found_names = set()
        # Walk deep enough to reach real controls. Modern apps (Chrome, Electron,
        # WinUI) bury their buttons well below depth 4, which is why shallow
        # scans only ever came back with window chrome.
        for control, depth in auto.WalkControl(active_window, maxDepth=10):
            # We look for things that might be clickable: Buttons, MenuItems, ListItems, Tabs, Custom controls, Cards, Avatars, etc.
            if control.ControlType in _clickable_control_types(auto):
                name = control.Name
                # Deep XAML label extraction: if container/card/avatar has no direct name, inspect child text
                if not name and control.ControlType in (
                    auto.ControlType.CustomControl,
                    auto.ControlType.ListItemControl,
                    auto.ControlType.GroupControl,
                    auto.ControlType.ImageControl,
                    auto.ControlType.PaneControl,
                ):
                    try:
                        for child in control.GetChildren():
                            if child.ControlType == auto.ControlType.TextControl and child.Name:
                                name = child.Name
                                break
                    except Exception:
                        pass
                if not name:
                    name = control.AutomationId or getattr(control, "HelpText", "") or getattr(control, "ItemStatus", "")
                # Chromium scans hide page controls behind toolbar noise: the
                # model word-matches "profile" to Edge's own toolbar avatar
                # instead of the page. Browser chrome is therefore not offered
                # here at all - the OCR page entries below carry the actionable
                # text, and click_element by exact toolbar name still resolves
                # (matching is unfiltered) for genuine toolbar intent. Only
                # excludes on a definitive non-page verdict; unknown ancestry
                # stays listed.
                if name and _is_chromium_window(active_window) and _is_page_content(control, active_window) is False:
                    continue

                rect = control.BoundingRectangle
                if name and rect.width() > 0 and rect.height() > 0:
                    try:
                        if control.IsOffscreen:
                            continue
                    except Exception:
                        pass
                    # Calculate center point for clicking
                    center_x = rect.left + (rect.width() // 2)
                    center_y = rect.top + (rect.height() // 2)
                    kind = control.ControlTypeName.replace("Control", "")
                    if control.ControlType == auto.ControlType.CustomControl:
                        kind = "Custom"
                    elif control.ControlType == auto.ControlType.ImageControl:
                        kind = "Image/Avatar"
                    elif control.ControlType == auto.ControlType.GroupControl:
                        kind = "Card/Group"

                    # Tell the model when a control cannot be actioned, so it
                    # stops retrying a greyed-out button forever.
                    try:
                        state = "" if control.IsEnabled else " [disabled]"
                    except Exception:
                        state = ""
                    # Both routes offered, name first: naming the control is the
                    # reliable one, and the coordinates are still needed for a
                    # right-click or when two controls share a label.
                    label = (f"- '{name}' ({kind}{state}): "
                             f"click_element(name='{name}')  "
                             f"or click_at(x={center_x}, y={center_y})")
                    if label not in elements:
                        elements.append(label)
                        found_names.add(name.strip().lower())
                if len(elements) >= 120:
                    break

        # A Chromium scan without page text is chrome-only: toolbar, tabs,
        # views. Read the page itself through OCR so there is something true
        # to act on (and so an empty scan still has a chance).
        if _is_chromium_window(active_window):
            _append_ocr_page_entries(active_window, elements, found_names)

        if not elements:
            return (f"Found no named controls in the window '{active_window.Name}'. "
                    f"Browsers and some apps only publish their controls while the window is "
                    f"in focus, so try focus_window first, or read_screen / analyze_screen "
                    f"instead.\n" + list_windows())

        header = f"Active window: '{active_window.Name}'\nFound these clickable elements:"
        body = "\n".join(elements)

        # Chromium suspends its accessibility tree for background windows, so a
        # near-empty result usually means we are looking at the wrong window
        # rather than an empty one. Say so instead of letting the model guess.
        if len(elements) <= 4:
            body += ("\n\nOnly a few controls were visible, which usually means this window is "
                     "not in focus. Consider focus_window then scanning again.\n" + list_windows())

        return header + "\n" + body
    except Exception as e:
        return f"Failed to get clickable elements: {e}"


def _clickable_control_types(auto):
    """The control kinds worth offering as something to click."""
    return (
        auto.ControlType.ButtonControl,
        auto.ControlType.MenuItemControl,
        auto.ControlType.TabItemControl,
        auto.ControlType.ListItemControl,
        auto.ControlType.HyperlinkControl,
        auto.ControlType.EditControl,
        auto.ControlType.CheckBoxControl,
        auto.ControlType.RadioButtonControl,
        auto.ControlType.ComboBoxControl,
        auto.ControlType.TreeItemControl,
        auto.ControlType.SliderControl,
        auto.ControlType.CustomControl,
        auto.ControlType.ImageControl,
        auto.ControlType.GroupControl,
        auto.ControlType.PaneControl,
    )


def click_element(name, window_title=None):
    """Clicks the control with this label - a button, menu item, link or tab.

    The coordinate route works, but only if the coordinates survive the trip:
    handed a list of real buttons with real positions, the small model was
    measured calling `click_at(x=100, y=200)` - a number from nowhere, landing
    in the middle of the document. Naming the button removes the arithmetic, so
    there is nothing left to get wrong.

    An ambiguous name clicks nothing and says what matched, because guessing
    between two buttons is how you press Delete instead of Details.
    """
    _ensure_com()
    try:
        import uiautomation as auto
    except ImportError:
        return ("ERROR: The 'uiautomation' module is missing. Please tell the "
                "user to run 'pip install uiautomation' to enable clicking.")

    wanted = str(name or "").strip()
    if not wanted:
        return "Tell me which element to click, by its label."

    try:
        if window_title:
            window = _find_window(window_title)
            if not window:
                return (f"No open window matches '{window_title}'. "
                        f"Use list_windows to see what is available.")
        else:
            window = auto.GetForegroundControl()
            if not window:
                return ("Could not tell which window is in focus. "
                        "Use focus_window first.")

        if window and getattr(window, "NativeWindowHandle", None):
            activate_window(window.NativeWindowHandle)
            import time
            time.sleep(0.15)

        # Same Chromium caveat as the scan: the page's controls only exist
        # once the window has agreed to publish them.
        _prepare_window_for_scan(window)

        lowered = wanted.lower()
        alt_words = {
            "0": "zero", "1": "one", "2": "two", "3": "three", "4": "four",
            "5": "five", "6": "six", "7": "seven", "8": "eight", "9": "nine",
            "+": "plus", "-": "minus", "*": "multiply", "/": "divide", "=": "equals"
        }
        alt_lowered = alt_words.get(lowered)

        exact, starts, contains = [], [], []
        walk_count = 0
        for control, _depth in auto.WalkControl(window, maxDepth=10):
            walk_count += 1
            if walk_count > 800:
                break
            if control.ControlType not in _clickable_control_types(auto):
                continue
            label = control.Name
            if not label and control.ControlType in (
                auto.ControlType.CustomControl,
                auto.ControlType.ListItemControl,
                auto.ControlType.GroupControl,
                auto.ControlType.ImageControl,
                auto.ControlType.PaneControl,
            ):
                try:
                    for child in control.GetChildren():
                        if child.ControlType == auto.ControlType.TextControl and child.Name:
                            label = child.Name
                            break
                except Exception:
                    pass
            if not label:
                label = control.AutomationId or getattr(control, "HelpText", "") or getattr(control, "ItemStatus", "")
            if not label:
                continue
            rect = control.BoundingRectangle
            if rect.width() <= 0 or rect.height() <= 0:
                continue
            try:
                if control.IsOffscreen:
                    continue
            except Exception:
                pass
            found = label.lower()
            if found == lowered or (alt_lowered and found == alt_lowered):
                exact.append(control)
            elif found.startswith(lowered) or (alt_lowered and found.startswith(alt_lowered)):
                starts.append(control)
            elif lowered in found or (alt_lowered and alt_lowered in found):
                contains.append(control)

        matches = exact or starts or contains
        if not matches:
            # Fallback to OCR search before giving up
            try:
                from assistant.vision import find_text_on_screen
                coords = find_text_on_screen(wanted)
                if coords:
                    cx, cy = coords
                    logger.info("UIAutomation missed '%s', but OCR found coordinates (%d, %d). Clicking...", wanted, cx, cy)
                    return click_at(cx, cy)
            except Exception as e:
                logger.debug("OCR fallback search failed: %s", e)

            return (f"Nothing labelled '{wanted}' in the window "
                    f"'{window.Name}'.\n" + get_clickable_elements(window_title))

        if len(matches) > 1:
            names = ", ".join(f"'{c.Name or c.AutomationId}'" for c in matches[:6])
            return (f"'{wanted}' matches {len(matches)} elements: {names}. "
                    f"Say which one exactly, or use click_at with its "
                    f"coordinates from get_clickable_elements.")

        target = matches[0]

        # Browser-chrome guard: in a Chromium window the page is usually
        # invisible to UI Automation, so a match outside the page (toolbar
        # button, tab, window chrome) is almost never what "click X on the
        # page" means - live case: Edge's own toolbar button "Profile 1
        # Profile" was clicked eight times instead of the Netflix profile.
        # Look at the page through OCR first; only fall through to the chrome
        # control when the page has no such text (genuine toolbar intent).
        if _is_chromium_window(window) and _is_page_content(target, window) is False:
            try:
                from assistant.vision import find_text_on_screen
                rect = window.BoundingRectangle
                within = (rect.left, rect.top, rect.right, rect.bottom)
                coords = find_text_on_screen(wanted, within=within)
            except Exception as e:
                logger.debug("Chrome-guard OCR note: %s", e)
                coords = None
            if coords:
                cx, cy = coords
                logger.info("UIAutomation matched browser chrome for '%s', but OCR "
                            "found it on the page at (%d, %d). Clicking there...",
                            wanted, cx, cy)
                return click_at(cx, cy) + " (page text via screenshot OCR)"

        try:
            if not target.IsEnabled:
                return (f"'{target.Name or wanted}' is greyed out and cannot be clicked "
                        f"right now.")
        except Exception:
            pass

        rect = target.BoundingRectangle
        if rect.left < -1000 or rect.top < -1000:
            focus_window(window_title)
            rect = target.BoundingRectangle
            if rect.left < -1000 or rect.top < -1000:
                return f"Cannot click '{wanted}': window '{window.Name}' is minimized or off-screen."

        orig_fg = None
        try:
            orig_fg = auto.GetForegroundControl()
        except Exception:
            pass

        x = rect.left + (rect.width() // 2)
        y = rect.top + (rect.height() // 2)

        # Chromium, Edge PWAs, Electron and friends expose an accessibility
        # tree but ignore InvokePattern: it reports success while the page
        # never moves. That is how clicking a Netflix profile "worked" eight
        # times in a row without the screen changing. Those surfaces do act on
        # a real mouse click at the element's centre, so web-backed controls
        # get one; native controls keep the cheaper InvokePattern.
        try:
            framework = str(target.GetFrameworkId() or "").lower()
        except Exception:
            framework = ""
        try:
            window_class = str(getattr(window, "ClassName", "") or "").lower()
        except Exception:
            window_class = ""
        web_backed = ("chrome" in framework or "electron" in framework
                      or "chrome" in window_class)

        invoked = False
        if web_backed:
            pyautogui = _get_pyautogui()
            pyautogui.click(x, y)
        else:
            try:
                pattern = target.GetInvokePattern()
                if pattern:
                    pattern.Invoke()
                    invoked = True
            except Exception:
                invoked = False
            if not invoked:
                pyautogui = _get_pyautogui()
                pyautogui.click(x, y)
        kind = target.ControlTypeName.replace("Control", "")

        # Closed-loop verification: check if focus switched or state transitioned
        import time
        time.sleep(0.25)
        verification = ""
        try:
            new_fg = auto.GetForegroundControl()
            if new_fg and orig_fg and getattr(new_fg, "NativeWindowHandle", None) != getattr(orig_fg, "NativeWindowHandle", None):
                verification = f" (Verified: Active window switched to '{new_fg.Name}')"
            else:
                state_changed = False
                try:
                    if target.BoundingRectangle.width() <= 0 or target.IsOffscreen:
                        state_changed = True
                except Exception:
                    state_changed = True

                if state_changed:
                    verification = " (Verified: Element state changed)"
                else:
                    verification = " (Action sent; effect unconfirmed)"
        except Exception:
            verification = " (Action sent; effect unconfirmed)"

        invoke_detail = " via InvokePattern" if invoked else f" at ({x}, {y})"
        target_name = target.Name or wanted
        return f"Clicked '{target_name}' ({kind}){invoke_detail}.{verification}"
    except Exception as e:
        return f"Failed to click '{wanted}': {e}"


def _label_match_score(label, wanted):
    """How well a control label matches what was asked for; 0 means not at all."""
    def plain(value):
        return "".join(ch for ch in str(value or "").lower() if ch.isalnum())

    found, target = plain(label), plain(wanted)
    if not found or not target:
        return 0
    if found == target:
        return 100
    # Short targets are not evidence of anything: "id" sits inside "Video"
    # and a one-letter request would match half the screen. Only an exact
    # match counts below these lengths.
    if len(target) < 2:
        return 0
    if found.startswith(target):
        return 80 - min(19, len(found) - len(target))
    if len(target) < 3:
        return 0
    if target in found:
        return 60 - min(19, len(found) - len(target))
    if found in target:
        return 50 - min(19, len(target) - len(found))
    return 0


def choose_from_list(name, window_title=None):
    """Clicks the closest single match from a screen full of similar rows.

    click_element refuses an ambiguous label and asks which one was meant,
    which is right for two real buttons and wrong for a chooser: a profile
    row, a menu, a poster wall. The model cannot answer that question from
    near-identical labels, and the measured result was the same tile clicked
    three times. Here the closest label wins, and the reply names it.
    """
    _ensure_com()
    try:
        import uiautomation as auto
    except ImportError:
        return ("ERROR: The 'uiautomation' module is missing. Please tell the "
                "user to run 'pip install uiautomation' to enable clicking.")

    wanted = str(name or "").strip()
    if not wanted:
        return "Tell me which item to choose, by its label."

    try:
        if window_title:
            window = _find_window(window_title)
            if not window:
                return (f"No open window matches '{window_title}'. "
                        f"Use list_windows to see what is available.")
        else:
            window = auto.GetForegroundControl()
            if not window:
                return ("Could not tell which window is in focus. "
                        "Use focus_window first.")
        _prepare_window_for_scan(window)
    except Exception as error:
        return f"Could not read the screen: {error}"

    scored = []
    try:
        for control, _depth in auto.WalkControl(window, maxDepth=10):
            if control.ControlType not in _clickable_control_types(auto):
                continue
            label = control.Name
            if not label:
                try:
                    for child in control.GetChildren():
                        if (child.ControlType == auto.ControlType.TextControl
                                and child.Name):
                            label = child.Name
                            break
                except Exception:
                    pass
            if not label:
                label = getattr(control, "AutomationId", "") or ""
            if not label:
                continue
            rect = control.BoundingRectangle
            if rect.width() <= 0 or rect.height() <= 0:
                continue
            try:
                if control.IsOffscreen:
                    continue
            except Exception:
                pass
            # The same browser-chrome caveat get_clickable_elements applies:
            # in a Chromium window the page is usually invisible to UI
            # Automation, so a toolbar "avatar" must not beat the page row.
            if (_is_chromium_window(window)
                    and _is_page_content(control, window) is False):
                continue
            score = _label_match_score(label, wanted)
            if score:
                scored.append((score, len(str(label)), str(label)))
    except Exception as error:
        return f"Could not read the window's controls: {error}"

    if not scored:
        # The same two-tier fallback the plain click uses: UIA first, OCR next.
        return find_and_click_text(wanted, window_title=window_title)

    scored.sort(key=lambda item: (-item[0], item[1]))
    best_score = scored[0][0]
    best = list(dict.fromkeys(label for score, _length, label in scored
                              if score == best_score))
    occurrences = sum(1 for score, _length, _label in scored
                      if score == best_score)
    # Two controls with the same label are indistinguishable from here; a
    # click on "the first one" can be the wrong button.
    # These start with FAILED on purpose: the loop only treats an explicit
    # failure as one, and a chooser that clicked nothing must not count as a
    # completed step (that is how "pick a profile" reported itself done).
    if len(best) == 1 and occurrences > 1:
        return (f"FAILED: did not click - {occurrences} controls are labelled "
                f"'{best[0]}'. Use click_at with coordinates from "
                f"get_clickable_elements, or ask the user which one.")
    if len(best) > 1 and best_score < 100:
        listed = ", ".join(f"'{label}'" for label in best[:6])
        return (f"FAILED: did not click - '{wanted}' could be any of {listed}. "
                f"Say which one, or use click_at with coordinates from "
                f"get_clickable_elements.")
    return click_element(best[0], window_title=window_title)


def _list_windows_macos():
    """Window titles via AppleScript System Events."""
    rc, out = _osascript(
        'tell application "System Events" to get name of every window of '
        "(every process whose background only is false)")
    if rc != 0:
        return ("Could not list windows. macOS automation needs permission: "
                "System Settings > Privacy & Security > Accessibility.")
    names = [part.strip() for part in out.split(",") if part.strip()]
    if not names:
        return "No open application windows were found."
    marker = ""
    rc_fg, front = _osascript(
        'tell application "System Events" to get name of first window of '
        "(first process whose frontmost is true)")
    rows = []
    for name in names:
        mark = "  <- currently in focus" if (rc_fg == 0 and name == front) else ""
        rows.append(f"- '{name}'{mark}")
    return "Open windows:\n" + "\n".join(rows)


def _list_windows_linux():
    """Window titles via wmctrl, falling back to xdotool."""
    if _have_tool("wmctrl"):
        rc, out = _run_capture(["wmctrl", "-l"])
        if rc == 0:
            rows = []
            for line in out.splitlines():
                parts = line.split(None, 3)
                if len(parts) == 4 and parts[3].strip():
                    rows.append(f"- '{parts[3].strip()}'")
            if rows:
                return "Open windows:\n" + "\n".join(rows)
            return "No open application windows were found."
    if _have_tool("xdotool"):
        rc, out = _run_capture(
            ["xdotool", "search", "--onlyvisible", "--name", ""])
        if rc == 0:
            rows = []
            for wid in out.split()[:50]:
                _, name = _run_capture(["xdotool", "getwindowname", wid])
                if name.strip():
                    rows.append(f"- '{name.strip()}'")
            if rows:
                return "Open windows:\n" + "\n".join(rows)
            return "No open application windows were found."
    return ("Could not list windows. Install a window tool: "
            "`sudo apt install wmctrl` or `sudo apt install xdotool`.")


def list_windows():
    """Lists the open application windows so a task can be pointed at the right one."""
    if get_os() == "darwin":
        return _list_windows_macos()
    if get_os() == "linux":
        return _list_windows_linux()
    _ensure_com()
    try:
        import uiautomation as auto
    except ImportError:
        return "ERROR: The 'uiautomation' module is missing. Please tell the user to run 'pip install uiautomation'."

    try:
        current_pid = os.getpid()
        rows = []
        try:
            foreground = auto.GetForegroundControl()
            foreground_name = foreground.Name if foreground else ""
        except Exception:
            foreground_name = ""

        for w in auto.GetRootControl().GetChildren():
            if w.ControlType != auto.ControlType.WindowControl:
                continue
            name = (w.Name or "").strip()
            if not name or w.ProcessId == current_pid:
                continue
            rect = w.BoundingRectangle
            if rect.width() <= 0 or rect.height() <= 0:
                continue
            marker = "  <- currently in focus" if name == foreground_name else ""
            rows.append(f"- '{name}'{marker}")

        if not rows:
            return "No open application windows were found."
        return "Open windows:\n" + "\n".join(rows)
    except Exception as e:
        return f"Failed to list windows: {e}"


_CONSOLE_WINDOW_CLASSES = (
    "cascadia_hosting_window_class", "consolewindowclass", "mintty",
)

# Words that legitimately mean "the terminal", so the console exclusion below
# does not block them.
_CONSOLE_ALIASES = ("cmd", "terminal", "command prompt", "powershell", "console")


def _is_console_window(window):
    cls = str(getattr(window, "ClassName", "") or "").lower()
    return any(c in cls for c in _CONSOLE_WINDOW_CLASSES)


def _is_chromium_window(window):
    """True for Edge/Chrome/Electron and PWAs built on them."""
    cls = str(getattr(window, "ClassName", "") or "").lower()
    return "chrome_widgetwin" in cls or "chromium" in cls


def _is_page_content(control, top_window):
    """True when a control lives inside the web page, not the browser chrome.

    Walks up at most 8 parents looking for the render host ("Chrome Legacy
    Window" or a *RenderWidgetHost* frame). Toolbar buttons, tabs and window
    chrome are direct children of the top window, so they never pass through
    it. Returns None when ancestry cannot be determined (treat as page).
    """
    try:
        top_handle = getattr(top_window, "NativeWindowHandle", None)
        node = control
        for _ in range(8):
            try:
                node = node.GetParentControl()
            except Exception:
                return None
            if node is None:
                return None
            try:
                if top_handle and getattr(node, "NativeWindowHandle", None) == top_handle:
                    return False
                name = str(getattr(node, "Name", "") or "")
                cls = str(getattr(node, "ClassName", "") or "").lower()
            except Exception:
                return None
            if name == "Chrome Legacy Window" or "renderwidgethost" in cls:
                return True
        return False
    except Exception:
        return None


_NUDGED_AT = {}


def _nudge_accessibility(window):
    """Ask a Chromium window to switch its accessibility tree on.

    Chromium keeps the renderer's accessibility engine off until a client
    asks for it, so UI automation only ever saw the browser chrome - a
    Netflix window exposed Edge's own toolbar "Profile 1" button and nothing
    from the page. A WM_GETOBJECT with OBJID_CLIENT flips the engine on,
    after which the page and every control on it are visible.

    Proven shape: nudge the top window plus every same-process Chromium
    window and render-widget child, because nudging only the top handle was
    measured leaving the tree off.
    """
    try:
        hwnd = int(getattr(window, "NativeWindowHandle", 0) or 0)
        pid = int(getattr(window, "ProcessId", 0) or 0)
    except Exception:
        return
    if not hwnd:
        return
    try:
        import ctypes
        user32 = ctypes.windll.user32
        targets = [hwnd]
        try:
            ENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

            def _collect_top(h, _lp):
                try:
                    h = int(h or 0)
                    if not h:
                        return True
                    want = ctypes.c_ulong()
                    user32.GetWindowThreadProcessId(ctypes.c_void_p(h), ctypes.byref(want))
                    if pid and want.value == pid:
                        buf = ctypes.create_unicode_buffer(256)
                        user32.GetClassNameW(ctypes.c_void_p(h), buf, 256)
                        if "chrome" in (buf.value or "").lower():
                            targets.append(h)
                except Exception:
                    pass
                return True

            def _collect_child(h, _lp):
                try:
                    h = int(h or 0)
                    if not h:
                        return True
                    buf = ctypes.create_unicode_buffer(256)
                    user32.GetClassNameW(ctypes.c_void_p(h), buf, 256)
                    cls = (buf.value or "").lower()
                    if "chrome" in cls and "widget" in cls:
                        targets.append(h)
                except Exception:
                    pass
                return True

            top_cb = ENUMPROC(_collect_top)
            child_cb = ENUMPROC(_collect_child)
            user32.EnumWindows(top_cb, 0)
            try:
                user32.EnumChildWindows(ctypes.c_void_p(hwnd), child_cb, 0)
            except Exception:
                pass
        except Exception as e:
            logger.debug(f"[Vision] Accessibility enum note: {e}")

        for h in dict.fromkeys(targets):
            try:
                result = ctypes.c_ssize_t(0)
                user32.SendMessageTimeoutW(
                    ctypes.c_void_p(h),
                    0x003D,                 # WM_GETOBJECT
                    0,
                    ctypes.c_ssize_t(-4),   # OBJID_CLIENT
                    0x0002,                 # SMTO_ABORTIFHUNG
                    1200,
                    ctypes.byref(result),
                )
            except Exception:
                continue
    except Exception as e:
        logger.debug(f"[Vision] Accessibility nudge note: {e}")


def _prepare_window_for_scan(window):
    """Make a window's contents visible to UI automation before walking it."""
    import time
    try:
        if window is None or not _is_chromium_window(window):
            return
    except Exception:
        return
    try:
        hwnd = int(getattr(window, "NativeWindowHandle", 0) or 0)
    except Exception:
        hwnd = 0
    # Chromium suspends the tree for background windows, so look at it first.
    if hwnd:
        activate_window(hwnd)
    _nudge_accessibility(window)
    # The renderer needs a moment to build the tree. Repeat scans inside one
    # task skip the wait - the message itself is cheap and idempotent.
    now = time.monotonic()
    wait = 0.9 if (now - _NUDGED_AT.get(hwnd, 0)) > 30 else 0.15
    if hwnd:
        _NUDGED_AT[hwnd] = now
    time.sleep(wait)


def _find_window(title):
    """Best-effort lookup of a top-level window by (partial) title or app alias."""
    _ensure_com()
    import uiautomation as auto

    wanted = str(title).strip().lower()
    current_pid = os.getpid()
    windows = []
    for w in auto.GetRootControl().GetChildren():
        if w.ControlType == auto.ControlType.WindowControl and w.ProcessId != current_pid:
            windows.append(w)

    # A terminal's title is its command line, which can contain any word - a
    # probe run as `python probe.py Netflix` made `_find_window("Netflix")`
    # match the console itself. Terminals only answer to terminal names.
    def eligible(w):
        return wanted in _CONSOLE_ALIASES or not _is_console_window(w)

    # 1. Exact title match
    for w in windows:
        if (w.Name or "").strip().lower() == wanted and eligible(w):
            return w

    # 2. Substring title match
    for w in windows:
        name_lower = (w.Name or "").strip().lower()
        if name_lower and wanted in name_lower and eligible(w):
            return w

    # 3. Known app aliases (terminal/cmd, notepad, calc, etc.)
    if wanted in ("cmd", "terminal", "command prompt"):
        for w in windows:
            name_lower = (w.Name or "").lower()
            if "cmd" in name_lower or "command prompt" in name_lower or "terminal" in name_lower or w.ClassName == "CASCADIA_HOSTING_WINDOW_CLASS":
                return w

    if wanted in ("calc", "calculator"):
        for w in windows:
            if "calc" in (w.Name or "").lower():
                return w

    if wanted in ("notepad",):
        for w in windows:
            if "notepad" in (w.Name or "").lower() or w.ClassName == "Notepad":
                return w

    return None


def _focus_window_macos(title):
    """Bring the first window whose title contains the text to the front."""
    wanted = _as_quote(title)
    script = ('tell application "System Events" to set frontmost of '
              f'(first process whose name of its windows contains "{wanted}")'
              " to true")
    rc, _out = _osascript(script)
    if rc != 0:
        return (f"No open window matches '{title}'. Use list_windows to see "
                f"what is available. (macOS automation also needs Accessibility "
                f"permission: System Settings > Privacy & Security.)")
    import time
    time.sleep(0.4)
    _rc, front = _osascript(
        'tell application "System Events" to get name of first window of '
        "(first process whose frontmost is true)")
    shown = front if front else title
    return f"Focused the window '{shown}'."


def _focus_window_linux(title):
    """Bring a window to the front by (partial) title."""
    if _have_tool("wmctrl"):
        rc, _out = _run_capture(["wmctrl", "-a", str(title)])
        if rc == 0:
            return f"Focused the window matching '{title}'."
    if _have_tool("xdotool"):
        rc, _out = _run_capture(
            ["xdotool", "search", "--onlyvisible", "--name", str(title),
             "windowactivate"])
        if rc == 0:
            return f"Focused the window matching '{title}'."
        return (f"No open window matches '{title}'. Use list_windows to see "
                f"what is available.")
    return ("Could not focus windows. Install a window tool: "
            "`sudo apt install wmctrl` or `sudo apt install xdotool`.")


def _close_window_macos(title=None):
    """Close a window via Cmd+W after focusing it (no title = frontmost)."""
    if title:
        focused = _focus_window_macos(title)
        if focused.startswith("No open window matches"):
            return focused
    rc, _out = _osascript(
        'tell application "System Events" to keystroke "w" using command down')
    if rc != 0:
        return ("Could not close the window. macOS automation needs "
                "Accessibility permission: System Settings > Privacy & Security.")
    if title:
        return f"Closed the window '{title}'."
    return "Closed the front window."


def _close_window_linux(title=None):
    """Close a window by (partial) title, or the active one."""
    if title:
        if _have_tool("wmctrl"):
            rc, _out = _run_capture(["wmctrl", "-c", str(title)])
            if rc == 0:
                return f"Closed the window '{title}'."
        if _have_tool("xdotool"):
            rc, _out = _run_capture(
                ["xdotool", "search", "--onlyvisible", "--name", str(title),
                 "windowclose"])
            if rc == 0:
                return f"Closed the window '{title}'."
            return (f"No open window matches '{title}'. Use list_windows to "
                    f"see what is available.")
        return ("Could not close windows. Install a window tool: "
                "`sudo apt install wmctrl` or `sudo apt install xdotool`.")
    if _have_tool("xdotool"):
        rc, _out = _run_capture(["xdotool", "getactivewindow", "windowclose"])
        if rc == 0:
            return "Closed the front window."
    return ("Could not close the front window. Install xdotool: "
            "`sudo apt install xdotool`.")


def focus_window(title):
    """Brings a window to the front by title, so clicks and typing land in the right app."""
    if get_os() == "darwin":
        return _focus_window_macos(title)
    if get_os() == "linux":
        return _focus_window_linux(title)
    _ensure_com()
    try:
        import uiautomation as auto  # noqa: F401
    except ImportError:
        return "ERROR: The 'uiautomation' module is missing. Please tell the user to run 'pip install uiautomation'."

    import time
    try:
        win = _find_window(title)
        if not win:
            return f"No open window matches '{title}'. Use list_windows to see what is available."

        # If window is minimized, restore it first so coordinates and clicks become valid
        try:
            pattern = win.GetWindowPattern()
            if pattern and hasattr(pattern, "WindowVisualState"):
                if pattern.WindowVisualState == auto.WindowVisualState.Minimized:
                    pattern.SetWindowVisualState(auto.WindowVisualState.Normal)
            elif hasattr(win, "ShowWindow"):
                win.ShowWindow(auto.SW.Restore)
        except Exception:
            pass

        if getattr(win, "NativeWindowHandle", None):
            activate_window(win.NativeWindowHandle)
        win.SetActive()
        try:
            win.SetTopmost(False)
        except Exception:
            pass
        time.sleep(0.4)
        return f"Focused the window '{win.Name}'."
    except Exception as e:
        return f"Failed to focus window: {e}"



def close_window(title=None):
    """Closes a window by title, or the window in focus when no title is given."""
    if get_os() == "darwin":
        return _close_window_macos(title)
    if get_os() == "linux":
        return _close_window_linux(title)
    _ensure_com()
    try:
        import uiautomation as auto
    except ImportError:
        return "ERROR: The 'uiautomation' module is missing. Please tell the user to run 'pip install uiautomation'."

    try:
        current_pid = os.getpid()
        if title:
            win = _find_window(title)
            if not win:
                return f"No open window matches '{title}'. Use list_windows to see what is available."
        else:
            win = auto.GetForegroundControl()
            # Never let a "close the window" instruction close the assistant.
            if not win or win.ProcessId == current_pid:
                return "The window in focus belongs to VAVE, so it was left alone. Name the window to close instead."

        name = win.Name
        try:
            win.GetWindowPattern().Close()
        except Exception:
            win.SetActive()
            press_key("alt+f4")
        return f"Closed the window '{name}'."
    except Exception as e:
        return f"Failed to close window: {e}"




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


def snap_window(app_name, position="left"):
    """
    Snaps or repositions an application window to an organized desktop layout.
    Supported positions:
      - 'left': snap to left half of screen
      - 'right': snap to right half of screen
      - 'top': snap to top half of screen
      - 'bottom': snap to bottom half of screen
      - 'maximize', 'full', 'max': maximize window
      - 'minimize', 'min': minimize window
      - 'restore': restore window to normal size
      - 'center': position window centered taking ~75% screen
    """
    pos = str(position or "left").lower().strip()
    system = get_os()

    if system != "windows":
        return f"Window snapping is currently only supported on Windows (detected {system})."

    _ensure_com()
    import uiautomation as auto
    import ctypes
    from ctypes import wintypes

    clean_target = str(app_name or "").strip()
    if not clean_target:
        return "Please specify an application name or window title to snap."

    # Find the target window
    window = None
    if clean_target.lower() in ("current", "active", "this", "foreground"):
        try:
            window = auto.GetForegroundControl()
        except Exception:
            window = None
    else:
        window = _find_window(clean_target)

    if not window:
        return f"Could not find open window matching '{clean_target}'. Use list_windows to see active windows."

    hwnd = getattr(window, "NativeWindowHandle", None)
    if not hwnd or hwnd == 0:
        return f"Window '{window.Name}' does not have a valid native window handle."

    user32 = ctypes.windll.user32

    # Window ShowWindow constants
    SW_RESTORE = 9
    SW_MAXIMIZE = 3
    SW_MINIMIZE = 6
    HWND_TOP = 0
    SWP_SHOWWINDOW = 0x0040

    if pos in ("maximize", "max", "full"):
        user32.ShowWindow(hwnd, SW_MAXIMIZE)
        activate_window(hwnd)
        return f"Maximized '{window.Name}'."

    if pos in ("minimize", "min"):
        user32.ShowWindow(hwnd, SW_MINIMIZE)
        return f"Minimized '{window.Name}'."

    if pos in ("restore", "normal"):
        user32.ShowWindow(hwnd, SW_RESTORE)
        activate_window(hwnd)
        return f"Restored '{window.Name}' to normal size."

    # Query work area for the monitor where the window currently resides
    screen_x, screen_y, screen_w, screen_h = 0, 0, 0, 0
    try:
        class _MONITORINFO(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD),
            ]
        mi = _MONITORINFO()
        mi.cbSize = ctypes.sizeof(_MONITORINFO)
        MONITOR_DEFAULTTONEAREST = 2
        hmon = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
        if hmon and user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            screen_x = mi.rcWork.left
            screen_y = mi.rcWork.top
            screen_w = mi.rcWork.right - mi.rcWork.left
            screen_h = mi.rcWork.bottom - mi.rcWork.top
    except Exception:
        pass

    if screen_w <= 0 or screen_h <= 0:
        # Fallback to primary work area
        SPI_GETWORKAREA = 0x0030
        rect = wintypes.RECT()
        if not user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0):
            rect.left = 0
            rect.top = 0
            rect.right = user32.GetSystemMetrics(0)  # SM_CXSCREEN
            rect.bottom = user32.GetSystemMetrics(1)  # SM_CYSCREEN
        screen_x = rect.left
        screen_y = rect.top
        screen_w = rect.right - rect.left
        screen_h = rect.bottom - rect.top

    # Ensure window is restored before moving (maximized windows cannot be repositioned with SetWindowPos)
    user32.ShowWindow(hwnd, SW_RESTORE)

    if pos in ("left", "half_left"):
        target_x = screen_x
        target_y = screen_y
        target_w = screen_w // 2
        target_h = screen_h
        desc = "left half"
    elif pos in ("right", "half_right"):
        target_x = screen_x + (screen_w // 2)
        target_y = screen_y
        target_w = screen_w - (screen_w // 2)
        target_h = screen_h
        desc = "right half"
    elif pos in ("top", "half_top"):
        target_x = screen_x
        target_y = screen_y
        target_w = screen_w
        target_h = screen_h // 2
        desc = "top half"
    elif pos in ("bottom", "half_bottom"):
        target_x = screen_x
        target_y = screen_y + (screen_h // 2)
        target_w = screen_w
        target_h = screen_h - (screen_h // 2)
        desc = "bottom half"
    elif pos in ("center", "middle"):
        target_w = int(screen_w * 0.75)
        target_h = int(screen_h * 0.75)
        target_x = screen_x + (screen_w - target_w) // 2
        target_y = screen_y + (screen_h - target_h) // 2
        desc = "center"
    else:
        return f"Unknown position '{position}'. Use 'left', 'right', 'top', 'bottom', 'maximize', 'minimize', or 'center'."

    # Apply placement
    user32.SetWindowPos(hwnd, HWND_TOP, target_x, target_y, target_w, target_h, SWP_SHOWWINDOW)
    activate_window(hwnd)
    return f"Snapped '{window.Name}' to {desc} ({target_w}x{target_h} at {target_x},{target_y})."


def organize_workspace(left_app, right_app):
    """
    Organizes the desktop into a side-by-side split workspace.
    Ensures both applications are running (launches them if necessary),
    snaps left_app to the left half of the display, and snaps right_app to the right half.
    """
    system = get_os()
    if system != "windows":
        return f"Workspace organization is currently only supported on Windows (detected {system})."

    clean_left = str(left_app or "").strip()
    clean_right = str(right_app or "").strip()
    if not clean_left or not clean_right:
        return "Please specify both left and right applications (e.g. organize_workspace('code', 'cmd'))."

    import time

    # 1. Ensure left app is open
    left_win = _find_window(clean_left)
    if not left_win:
        open_app(clean_left)
        for _ in range(6):
            time.sleep(0.5)
            left_win = _find_window(clean_left)
            if left_win:
                break

    # 2. Ensure right app is open
    right_win = _find_window(clean_right)
    if not right_win:
        open_app(clean_right)
        for _ in range(6):
            time.sleep(0.5)
            right_win = _find_window(clean_right)
            if right_win:
                break

    # 3. Snap left app to left half
    res_left = snap_window(clean_left, "left")
    time.sleep(0.3)

    # 4. Snap right app to right half
    res_right = snap_window(clean_right, "right")
    time.sleep(0.3)

    left_name = getattr(left_win, "Name", clean_left) if left_win else clean_left
    right_name = getattr(right_win, "Name", clean_right) if right_win else clean_right

    return f"Workspace organized: '{left_name}' snapped to left half, '{right_name}' snapped to right half."


