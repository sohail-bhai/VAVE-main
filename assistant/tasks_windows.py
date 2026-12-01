"""Desktop window and input automation.

Moved out of system_tasks as-is (roadmap R4.4): app launching, window
finding and focus, clicks and typing, and the window organisers. The
clickable-element scans and screen reading moved on to tasks_windows_uia
(roadmap R4.4) and are re-exported here. Every call into a sibling task
or a shared OS primitive goes through the system_tasks namespace, so
tests patching assistant.system_tasks.<name> keep working - and
system_tasks re-exports every name here, so its callers do not change
at all.
"""
from __future__ import annotations

import logging
logger = logging.getLogger(__name__)

import json
import os
import platform
import re
import shlex
import subprocess
import time
import urllib.parse

# assistant.system_tasks re-exports from this module at the bottom, so the
# import must be lazy (deferred to first attribute access) to avoid a
# circular dependency at module load time.
class _LazyModule:
    def __init__(self, module_name):
        self._module_name = module_name
        self._mod = None
    def __getattr__(self, name):
        if self._mod is None:
            import importlib
            self._mod = importlib.import_module(self._module_name)
        return getattr(self._mod, name)


system_tasks = _LazyModule("assistant.system_tasks")

# The UIA scan layer lives in its own module now (roadmap R4.4); these
# re-exports keep system_tasks and every other caller unchanged.
from assistant.tasks_windows_uia import (  # noqa: E402,F401
    _CONSOLE_ALIASES,
    _CONSOLE_WINDOW_CLASSES,
    _append_ocr_page_entries,
    _clickable_control_types,
    _is_chromium_window,
    _is_console_window,
    _is_page_content,
    _label_match_score,
    _nudge_accessibility,
    _prepare_window_for_scan,
    choose_from_list,
    click_element,
    find_and_click_text,
    get_clickable_elements,
    read_screen,
    write_to_screen_line,
)



def activate_window(hwnd):
    """Brings a window by HWND to the foreground and restores it if minimized."""
    if not hwnd or system_tasks.get_os() != "windows":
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
    if system_tasks.get_os() != "windows":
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
            system_tasks._get_windows_start_apps()
        except Exception:
            logger.debug("ignored failure", exc_info=True)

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
        for item in system_tasks._get_windows_start_apps():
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
            start_apps = system_tasks._get_windows_start_apps()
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
                    logger.debug("ignored failure", exc_info=True)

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

    system = system_tasks.get_os()
    raw_query = str(app_name).strip()
    query = raw_query.lower()
    if query.startswith("open "):
        query = query[5:].strip()

    display_name = query.replace("_", " ").title()
    system_tasks._ensure_com()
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
                try:
                    import time
                    existing = system_tasks._find_window(display_name) or system_tasks._find_window(query)
                    if existing and getattr(existing, "NativeWindowHandle", None):
                        system_tasks.speak(f"Opening {display_name}")
                        system_tasks.activate_window(existing.NativeWindowHandle)
                        return f"Opened {display_name} (switched to existing active window)."
                except Exception:
                    logger.debug("ignored failure", exc_info=True)

                system_tasks.speak(f"Opening {display_name}")
                launch_rc = None
                if query in store_apps:
                    # Resolve the real AppID from the Start menu (AUMIDs vary
                    # by version); fall back to the known one.
                    aumid = system_tasks._find_store_app_aumid(display_name) or system_tasks._find_store_app_aumid(query) or store_apps[query]
                    system_tasks._launch_store_app(aumid)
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
                        new_win = system_tasks._find_window(display_name) or system_tasks._find_window(query)
                        if new_win and getattr(new_win, "NativeWindowHandle", None):
                            system_tasks.activate_window(new_win.NativeWindowHandle)
                            time.sleep(0.15)
                            verified_win = new_win
                            break
                    except Exception:
                        logger.debug("ignored failure", exc_info=True)
                if verified_win:
                    win_name = getattr(verified_win, "Name", display_name) or display_name
                    return f"Successfully opened {display_name} (Verified active window: '{win_name}')."

                # The launch command itself failed: say so honestly instead of
                # "effect unconfirmed".
                if launch_rc not in (None, 0):
                    system_tasks.speak(f"Could not open {display_name}.")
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
                    system_tasks.speak(f"{display_name} app not found, opening in browser.")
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
                system_tasks.speak(f"Opening {display_name}")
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
                system_tasks.speak(f"Opening {display_name}")
                subprocess.Popen(shlex.split(linux_apps[query]))
                return f"Successfully opened {display_name}."

        # Tier 2: Search installed applications on local machine
        app_path, found_name = system_tasks._find_installed_app(query, system)
        if app_path:
            system_tasks.speak(f"Opening {found_name}")
            if system == "windows":
                os.startfile(app_path)
            elif system == "darwin":
                subprocess.Popen(["open", app_path])
            else:
                subprocess.Popen([app_path])
                
            import time
            active_title = ""
            for _ in range(15):  # up to 3.0 seconds polling
                time.sleep(0.2)
                try:
                    w = system_tasks._find_window(found_name)
                    if w and getattr(w, "NativeWindowHandle", None):
                        system_tasks.activate_window(w.NativeWindowHandle)
                        active_title = w.Name
                        break
                except Exception:
                    logger.debug("ignored failure", exc_info=True)
            if active_title:
                return f"Successfully opened installed app '{found_name}' (Verified active window: '{active_title}')."
            return f"Action sent for '{found_name}'; effect unconfirmed."

        # Tier 3: Fallback to opening in browser
        websites = get_setting("websites", {})
        if query in websites:
            system_tasks.speak(f"Opening {display_name} in browser.")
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
            system_tasks.speak(f"Opening {display_name} in browser.")
            webbrowser.open(web_services[query])
            return f"Opened {query} in browser. You MUST now use get_clickable_elements() or read_screen() if you need to interact with it."

        if " " not in query and query.isalnum():
            url = f"https://www.{query}.com"
        else:
            url = f"https://www.google.com/search?q={urllib.parse.quote_plus(query)}"

        system_tasks.speak(f"Opening {display_name} in browser.")
        webbrowser.open(url)
        return f"Opened {url} in browser. You MUST now use get_clickable_elements() or read_screen() if you need to interact with it."

    except Exception as error:
        system_tasks.speak(f"Could not open {display_name}.")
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
        system_tasks.speak("Tell me which app to close.")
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
                logger.debug("ignored failure", exc_info=True)
            except psutil.AccessDenied:
                denied = True

    if closed:
        global _LAST_OPENED_APP
        if _LAST_OPENED_APP and clean_name in _LAST_OPENED_APP.lower():
            _LAST_OPENED_APP = None
        system_tasks.speak(f"Closed {display_name}.")
        return f"Closed {display_name} successfully."
    else:
        # Fallback: close window directly if it's a UWP / frame-hosted app (like Netflix, Calculator)
        try:
            res = system_tasks.close_window(clean_name)
            if "Closed the window" in res:
                if _LAST_OPENED_APP and clean_name in _LAST_OPENED_APP.lower():
                    _LAST_OPENED_APP = None
                system_tasks.speak(f"Closed {display_name}.")
                return f"Closed {display_name} successfully."
        except Exception:
            logger.debug("best-effort step failed (line 662)", exc_info=True)
        if denied:
            system_tasks.speak(f"Cannot close {display_name}: access denied.")
            return (f"Cannot close {display_name}: access denied "
                    f"(try running as administrator).")
        system_tasks.speak(f"No running process found for {display_name}.")
        return f"No running process found for {display_name}."

def click_at(x, y):
    """Clicks at the specified X, Y coordinates."""
    pyautogui = system_tasks._get_pyautogui()
    pyautogui.click(x=int(x), y=int(y))
    return f"Clicked at ({int(x)}, {int(y)})."

def double_click_at(x, y):
    """Double-clicks at the specified X, Y coordinates (opens files, selects a word)."""
    pyautogui = system_tasks._get_pyautogui()
    pyautogui.doubleClick(x=int(x), y=int(y))
    return f"Double-clicked at ({int(x)}, {int(y)})."

def right_click_at(x, y):
    """Right-clicks at the specified X, Y coordinates to open a context menu."""
    pyautogui = system_tasks._get_pyautogui()
    pyautogui.rightClick(x=int(x), y=int(y))
    return f"Right-clicked at ({int(x)}, {int(y)})."

def move_mouse(x, y):
    """Moves the mouse pointer without clicking (triggers hover menus and tooltips)."""
    pyautogui = system_tasks._get_pyautogui()
    pyautogui.moveTo(int(x), int(y), duration=0.15)
    return f"Moved mouse to ({int(x)}, {int(y)})."

def type_text(text, window_title=None):
    """Types the given text automatically into the active window (or specified window_title)."""
    system_tasks._ensure_com()
    target_win = window_title or _LAST_OPENED_APP
    if target_win:
        system_tasks.focus_window(target_win)
        time.sleep(0.2)
    pyautogui = system_tasks._get_pyautogui()
    body = str(text)

    # A small model reaches for the tool it knows. Asked to select all and
    # delete, it has been observed calling this with "Ctrl+A\nCtrl+Delete" as
    # the text, which would type those characters into the user's document
    # instead of pressing the shortcuts. When the argument is nothing but key
    # combinations, do the thing that was obviously meant.
    chords = system_tasks._shortcut_sequence(body)
    if chords:
        return " ".join(system_tasks.press_key(chord) for chord in chords)

    # If text contains non-ASCII characters, emojis, or symbols, use clipboard paste for 100% fidelity
    needs_clipboard = any(ord(c) > 127 for c in body) or any(c in body for c in "@#%&~`|<>^")
    if needs_clipboard:
        try:
            import pyperclip
            pyperclip.copy(body)
            pyautogui.hotkey("ctrl", "v")
            return f"Typed {len(body)} characters."
        except Exception:
            logger.debug("best-effort step failed (line 722)", exc_info=True)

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
    if all(system_tasks._looks_like_shortcut(line) for line in lines):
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
    keys = system_tasks._normalise_keys(candidate)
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
    pyautogui = system_tasks._get_pyautogui()
    keys = system_tasks._normalise_keys(key)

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
    return system_tasks.press_key(keys)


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




def _list_windows_macos():
    """Window titles via AppleScript System Events."""
    rc, out = system_tasks._osascript(
        'tell application "System Events" to get name of every window of '
        "(every process whose background only is false)")
    if rc != 0:
        return ("Could not list windows. macOS automation needs permission: "
                "System Settings > Privacy & Security > Accessibility.")
    names = [part.strip() for part in out.split(",") if part.strip()]
    if not names:
        return "No open application windows were found."
    rc_fg, front = system_tasks._osascript(
        'tell application "System Events" to get name of first window of '
        "(first process whose frontmost is true)")
    rows = []
    for name in names:
        mark = "  <- currently in focus" if (rc_fg == 0 and name == front) else ""
        rows.append(f"- '{name}'{mark}")
    return "Open windows:\n" + "\n".join(rows)


def _list_windows_linux():
    """Window titles via wmctrl, falling back to xdotool."""
    if system_tasks._have_tool("wmctrl"):
        rc, out = system_tasks._run_capture(["wmctrl", "-l"])
        if rc == 0:
            rows = []
            for line in out.splitlines():
                parts = line.split(None, 3)
                if len(parts) == 4 and parts[3].strip():
                    rows.append(f"- '{parts[3].strip()}'")
            if rows:
                return "Open windows:\n" + "\n".join(rows)
            return "No open application windows were found."
    if system_tasks._have_tool("xdotool"):
        rc, out = system_tasks._run_capture(
            ["xdotool", "search", "--onlyvisible", "--name", ""])
        if rc == 0:
            rows = []
            for wid in out.split()[:50]:
                _, name = system_tasks._run_capture(["xdotool", "getwindowname", wid])
                if name.strip():
                    rows.append(f"- '{name.strip()}'")
            if rows:
                return "Open windows:\n" + "\n".join(rows)
            return "No open application windows were found."
    return ("Could not list windows. Install a window tool: "
            "`sudo apt install wmctrl` or `sudo apt install xdotool`.")


def list_windows():
    """Lists the open application windows so a task can be pointed at the right one."""
    if system_tasks.get_os() == "darwin":
        return system_tasks._list_windows_macos()
    if system_tasks.get_os() == "linux":
        return system_tasks._list_windows_linux()
    system_tasks._ensure_com()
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


def _find_window(title):
    """Best-effort lookup of a top-level window by (partial) title or app alias."""
    system_tasks._ensure_com()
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
        return wanted in _CONSOLE_ALIASES or not system_tasks._is_console_window(w)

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
    wanted = system_tasks._as_quote(title)
    script = ('tell application "System Events" to set frontmost of '
              f'(first process whose name of its windows contains "{wanted}")'
              " to true")
    rc, _out = system_tasks._osascript(script)
    if rc != 0:
        return (f"No open window matches '{title}'. Use list_windows to see "
                f"what is available. (macOS automation also needs Accessibility "
                f"permission: System Settings > Privacy & Security.)")
    import time
    time.sleep(0.4)
    _rc, front = system_tasks._osascript(
        'tell application "System Events" to get name of first window of '
        "(first process whose frontmost is true)")
    shown = front if front else title
    return f"Focused the window '{shown}'."


def _focus_window_linux(title):
    """Bring a window to the front by (partial) title."""
    if system_tasks._have_tool("wmctrl"):
        rc, _out = system_tasks._run_capture(["wmctrl", "-a", str(title)])
        if rc == 0:
            return f"Focused the window matching '{title}'."
    if system_tasks._have_tool("xdotool"):
        rc, _out = system_tasks._run_capture(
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
        focused = system_tasks._focus_window_macos(title)
        if focused.startswith("No open window matches"):
            return focused
    rc, _out = system_tasks._osascript(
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
        if system_tasks._have_tool("wmctrl"):
            rc, _out = system_tasks._run_capture(["wmctrl", "-c", str(title)])
            if rc == 0:
                return f"Closed the window '{title}'."
        if system_tasks._have_tool("xdotool"):
            rc, _out = system_tasks._run_capture(
                ["xdotool", "search", "--onlyvisible", "--name", str(title),
                 "windowclose"])
            if rc == 0:
                return f"Closed the window '{title}'."
            return (f"No open window matches '{title}'. Use list_windows to "
                    f"see what is available.")
        return ("Could not close windows. Install a window tool: "
                "`sudo apt install wmctrl` or `sudo apt install xdotool`.")
    if system_tasks._have_tool("xdotool"):
        rc, _out = system_tasks._run_capture(["xdotool", "getactivewindow", "windowclose"])
        if rc == 0:
            return "Closed the front window."
    return ("Could not close the front window. Install xdotool: "
            "`sudo apt install xdotool`.")


def focus_window(title):
    """Brings a window to the front by title, so clicks and typing land in the right app."""
    if system_tasks.get_os() == "darwin":
        return system_tasks._focus_window_macos(title)
    if system_tasks.get_os() == "linux":
        return system_tasks._focus_window_linux(title)
    system_tasks._ensure_com()
    try:
        import uiautomation as auto  # noqa: F401
    except ImportError:
        return "ERROR: The 'uiautomation' module is missing. Please tell the user to run 'pip install uiautomation'."

    import time
    try:
        win = system_tasks._find_window(title)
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
            logger.debug("ignored failure", exc_info=True)

        if getattr(win, "NativeWindowHandle", None):
            system_tasks.activate_window(win.NativeWindowHandle)
        win.SetActive()
        try:
            win.SetTopmost(False)
        except Exception:
            logger.debug("ignored failure", exc_info=True)
        time.sleep(0.4)
        return f"Focused the window '{win.Name}'."
    except Exception as e:
        return f"Failed to focus window: {e}"



def close_window(title=None):
    """Closes a window by title, or the window in focus when no title is given."""
    if system_tasks.get_os() == "darwin":
        return system_tasks._close_window_macos(title)
    if system_tasks.get_os() == "linux":
        return system_tasks._close_window_linux(title)
    system_tasks._ensure_com()
    try:
        import uiautomation as auto
    except ImportError:
        return "ERROR: The 'uiautomation' module is missing. Please tell the user to run 'pip install uiautomation'."

    try:
        current_pid = os.getpid()
        if title:
            win = system_tasks._find_window(title)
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
            system_tasks.press_key("alt+f4")
        return f"Closed the window '{name}'."
    except Exception as e:
        return f"Failed to close window: {e}"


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
    system = system_tasks.get_os()

    if system != "windows":
        return f"Window snapping is currently only supported on Windows (detected {system})."

    system_tasks._ensure_com()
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
        window = system_tasks._find_window(clean_target)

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
        system_tasks.activate_window(hwnd)
        return f"Maximized '{window.Name}'."

    if pos in ("minimize", "min"):
        user32.ShowWindow(hwnd, SW_MINIMIZE)
        return f"Minimized '{window.Name}'."

    if pos in ("restore", "normal"):
        user32.ShowWindow(hwnd, SW_RESTORE)
        system_tasks.activate_window(hwnd)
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
        logger.debug("ignored failure", exc_info=True)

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
    system_tasks.activate_window(hwnd)
    return f"Snapped '{window.Name}' to {desc} ({target_w}x{target_h} at {target_x},{target_y})."


def organize_workspace(left_app, right_app):
    """
    Organizes the desktop into a side-by-side split workspace.
    Ensures both applications are running (launches them if necessary),
    snaps left_app to the left half of the display, and snaps right_app to the right half.
    """
    system = system_tasks.get_os()
    if system != "windows":
        return f"Workspace organization is currently only supported on Windows (detected {system})."

    clean_left = str(left_app or "").strip()
    clean_right = str(right_app or "").strip()
    if not clean_left or not clean_right:
        return "Please specify both left and right applications (e.g. organize_workspace('code', 'cmd'))."

    import time

    # 1. Ensure left app is open
    left_win = system_tasks._find_window(clean_left)
    if not left_win:
        system_tasks.open_app(clean_left)
        for _ in range(6):
            time.sleep(0.5)
            left_win = system_tasks._find_window(clean_left)
            if left_win:
                break

    # 2. Ensure right app is open
    right_win = system_tasks._find_window(clean_right)
    if not right_win:
        system_tasks.open_app(clean_right)
        for _ in range(6):
            time.sleep(0.5)
            right_win = system_tasks._find_window(clean_right)
            if right_win:
                break

    # 3. Snap left app to left half
    res_left = system_tasks.snap_window(clean_left, "left")
    time.sleep(0.3)

    # 4. Snap right app to right half
    res_right = system_tasks.snap_window(clean_right, "right")
    time.sleep(0.3)

    left_name = getattr(left_win, "Name", clean_left) if left_win else clean_left
    right_name = getattr(right_win, "Name", clean_right) if right_win else clean_right

    # Honest report: a snap can fail (window closed itself, position
    # unsupported) - claiming both landed would be a lie the desktop shows.
    failed = [f"'{name}' did not snap: {detail}"
              for name, detail in ((left_name, res_left), (right_name, res_right))
              if isinstance(detail, str) and detail.startswith(("Could not", "Please", "Window snapping"))]
    if failed:
        return f"Workspace partly organized: {'; '.join(failed)}"
    return f"Workspace organized: '{left_name}' snapped to left half, '{right_name}' snapped to right half."
