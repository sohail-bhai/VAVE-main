"""App launching, finding and closing.

Moved out of tasks_windows as-is: bringing an app up and forward, the
installed-app search behind it (the Start-menu index, the store lookup, the
stopword match) and closing an app again. Every call into a sibling task or a
shared OS primitive goes through the system_tasks namespace, so tests
patching assistant.system_tasks.<name> keep working - and tasks_windows
re-exports every name here (system_tasks re-exports from there), so its
callers do not change at all.
"""
from __future__ import annotations

import logging
logger = logging.getLogger(__name__)

import json
import os
import re
import shlex
import subprocess
import threading
import time
import urllib.parse

# tasks_windows re-exports these names at the bottom of its module and
# system_tasks re-exports from there, so the import must be lazy (deferred to
# first attribute access) to avoid a circular dependency at module load time.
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

def activate_window(hwnd):
    """Brings a window by HWND to the foreground and restores it if minimized."""
    if not hwnd or system_tasks.get_os() != "windows":
        return False
    from assistant.desktop_execution import active_execution, record_activation, selecting_window

    execution = active_execution()
    if execution and not selecting_window():
        return execution.require_foreground().handle == hwnd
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
        active = user32.GetForegroundWindow() == hwnd
        if active:
            record_activation(hwnd)
        return active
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
_STARTAPPS_LOCK = threading.Lock()
_SHORTCUTS_CACHE = None
_SHORTCUTS_CACHE_TIME = 0
_SHORTCUTS_LOCK = threading.Lock()
_APP_CACHE_TTL = 300


def invalidate_app_cache():
    """Drop cached Start-menu app and shortcut indices."""
    global _STARTAPPS_CACHE, _STARTAPPS_CACHE_TIME, _SHORTCUTS_CACHE, _SHORTCUTS_CACHE_TIME
    with _STARTAPPS_LOCK:
        _STARTAPPS_CACHE = None
        _STARTAPPS_CACHE_TIME = 0
    with _SHORTCUTS_LOCK:
        _SHORTCUTS_CACHE = None
        _SHORTCUTS_CACHE_TIME = 0


def _get_windows_start_shortcuts():
    """Pure-Python Start-menu .lnk name index (no subprocess, single-flight cached)."""
    global _SHORTCUTS_CACHE, _SHORTCUTS_CACHE_TIME
    now = time.time()
    cached = _SHORTCUTS_CACHE
    if cached is not None and (now - _SHORTCUTS_CACHE_TIME) < _APP_CACHE_TTL:
        return cached
    with _SHORTCUTS_LOCK:
        now = time.time()
        if _SHORTCUTS_CACHE is not None and (now - _SHORTCUTS_CACHE_TIME) < _APP_CACHE_TTL:
            return _SHORTCUTS_CACHE
        found = set()
        for base in (
            os.path.expandvars(r"%ProgramData%\Microsoft\Windows\Start Menu\Programs"),
            os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs"),
        ):
            if not base or not os.path.isdir(base):
                continue
            try:
                for _root, _dirs, files in os.walk(base):
                    for fname in files:
                        if fname.lower().endswith(".lnk"):
                            norm = "".join(ch for ch in fname[:-4].lower() if ch.isalnum())
                            if norm:
                                found.add(norm)
            except OSError:
                logger.debug("Start-menu shortcut scan skipped for %s", base, exc_info=True)
        _SHORTCUTS_CACHE = frozenset(found)
        _SHORTCUTS_CACHE_TIME = now
        return _SHORTCUTS_CACHE


def warm_app_index():
    """List Start-menu apps once, off the main thread.

    The first `Get-StartApps` call costs about 1.7-2.7s in a fresh process, and
    that cost used to land on the first request that needed to know whether an
    app was installed. Warming it at startup makes that request instant. Never
    raises and never blocks: a warm-up that fails is just a cold cache.
    """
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
    """Cache and return all registered Windows Store & desktop applications (single-flight)."""
    global _STARTAPPS_CACHE, _STARTAPPS_CACHE_TIME
    now = time.time()
    cached = _STARTAPPS_CACHE
    if cached is not None and (now - _STARTAPPS_CACHE_TIME) < _APP_CACHE_TTL:
        return cached

    with _STARTAPPS_LOCK:
        now = time.time()
        if _STARTAPPS_CACHE is not None and (now - _STARTAPPS_CACHE_TIME) < _APP_CACHE_TTL:
            return _STARTAPPS_CACHE
        apps = []
        try:
            out = subprocess.check_output(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", "Get-StartApps | ConvertTo-Json"],
                timeout=5,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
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
    from assistant.config import get_setting

    system = system_tasks.get_os()
    raw_query = str(app_name).strip()
    query = raw_query.lower()
    if query.startswith("open "):
        query = query[5:].strip()

    display_name = query.replace("_", " ").title()
    system_tasks._ensure_com()

    from assistant import call_context
    from assistant.desktop_execution import DesktopBlocked, active_execution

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
                "brave": "start brave",
                "brave browser": "start brave",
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
                    existing = system_tasks._find_window(display_name) or system_tasks._find_window(query)
                    if existing and getattr(existing, "NativeWindowHandle", None):
                        _LAST_OPENED_APP = display_name
                        system_tasks.speak(f"Opening {display_name}")
                        system_tasks.activate_window(existing.NativeWindowHandle)
                        return f"Opened {display_name} (switched to existing active window)."
                except DesktopBlocked:
                    raise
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
                        # Detach standard handles so launched GUI children (e.g.
                        # Notepad) cannot inherit pipes and hold subprocess.run()
                        # blocked until timeout.
                        completed = subprocess.run(
                            ["cmd", "/c", cmd],
                            stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            close_fds=True,
                            timeout=30,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                        )
                        launch_rc = completed.returncode
                    except Exception as e:
                        logger.debug(f"[Launcher] launch note for {display_name}: {e}")
                        launch_rc = None
                    wait_loops = 50

                # Wait for the launched window to be ready and activated
                verified_win = None
                for _ in range(wait_loops):
                    call_context.check_cancelled()
                    time.sleep(0.1)
                    try:
                        new_win = system_tasks._find_window(display_name) or system_tasks._find_window(query)
                        if new_win and getattr(new_win, "NativeWindowHandle", None):
                            if system_tasks.activate_window(new_win.NativeWindowHandle):
                                time.sleep(0.15)
                                verified_win = new_win
                                break
                    except DesktopBlocked:
                        raise
                    except Exception:
                        logger.debug("ignored failure", exc_info=True)
                if verified_win:
                    _LAST_OPENED_APP = display_name
                    win_name = getattr(verified_win, "Name", display_name) or display_name
                    return f"Successfully opened {display_name} (Verified active window: '{win_name}')."

                # The launch command itself failed: say so honestly instead of
                # "effect unconfirmed".
                if launch_rc not in (None, 0):
                    system_tasks.speak(f"Could not open {display_name}.")
                    return (f"Could not open {display_name}. The launch command "
                            f"exited with code {launch_rc}.")

                if query == "netflix" and active_execution():
                    return "Failed: I could not verify an active Netflix app window."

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

    except DesktopBlocked:
        raise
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
