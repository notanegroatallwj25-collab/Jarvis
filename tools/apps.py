"""Opening apps, websites and switching windows. All SAFE. Each one checks that something really opened."""
import difflib, glob, os, re, subprocess, threading, time, webbrowser
import requests
from core.tool_registry import tool, ToolError

S = lambda d: {"type": "string", "description": d}
BUILTIN = {"calculator": "calc", "notepad": "notepad", "paint": "mspaint", "file explorer": "explorer",
           "explorer": "explorer", "task manager": "taskmgr", "settings": "ms-settings:", "spotify": "spotify:",
           "discord": "discord:", "command prompt": "cmd", "powershell": "powershell", "control panel": "control",
           "snipping tool": "snippingtool", "camera": "microsoft.windows.camera:", "edge": "msedge",
           "microsoft edge": "msedge", "word": "winword", "excel": "excel", "powerpoint": "powerpnt",
           "outlook": "outlook", "vs code": "code", "visual studio code": "code"}
_start_menu = {}            # app name (lower) -> shortcut path or AppID
_scanned = threading.Event()


def _scan_start_menu():
    """Find every installed app: Start Menu shortcuts plus Store apps."""
    found = {}
    roots = [os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), r"Microsoft\Windows\Start Menu\Programs"),
             os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs")]
    for root in roots:
        for path in glob.glob(os.path.join(root, "**", "*.lnk"), recursive=True):
            name = os.path.splitext(os.path.basename(path))[0].lower()
            if not re.search(r"uninstall|readme|help|documentation|website", name):
                found.setdefault(name, path)
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command",
                              "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ForEach-Object { $_.Name + '|' + $_.AppID }"],
                             capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20, creationflags=subprocess.CREATE_NO_WINDOW).stdout
        for line in out.splitlines():
            if "|" in line:
                name, appid = line.rsplit("|", 1)
                found.setdefault(name.strip().lower(), "shell:AppsFolder\\" + appid.strip())
    except Exception:
        pass
    _start_menu.update(found)
    _scanned.set()
    try:                                                 # the first look for games takes 3 s: do it now, not when he asks
        from core import games
        games.installed()
    except Exception:
        pass


threading.Thread(target=_scan_start_menu, daemon=True).start()


def _window_titles():
    try:
        import pyautogui
        return {w.title for w in pyautogui.getAllWindows() if w.title}
    except Exception:
        return set()


BROWSERS = {"brave.exe", "chrome.exe", "msedge.exe", "firefox.exe", "opera.exe"}


def _windows():
    from core import desktop
    try:
        return desktop.windows()
    except Exception:
        return []


def _wait_for_new_window(before, hint, timeout=8, fresh=0):
    """The window that proves the app opened, or None. before: the windows that were there (hwnds).
    fresh: so many seconds only a NEW window counts (an old Notepad may hold his own file).
    A web page that only mentions the app is no proof ('Spotify' in a browser tab counted as Spotify before)."""
    start, words = time.time(), re.findall(r"\w{3,}", hint.lower())
    browser = any(w in e for w in words for e in BROWSERS)
    while True:
        now = [w for w in _windows() if browser or w.exe not in BROWSERS]
        for w in sorted(now, key=lambda w: w.hwnd in before):
            if any(x in w.title.lower() or x in w.exe for x in words) and (w.hwnd not in before or time.time() - start >= fresh):
                return w
        new = [w for w in now if w.hwnd not in before]
        if new and time.time() - start > 2:                 # its title may be anything ('Untitled - ...')
            return new[0]
        if time.time() - start > timeout:
            return None
        time.sleep(0.15)


def _wait_for_site(url, timeout=8):
    """The page title once a browser window really shows this address (or, not in Brave, a title with its name)."""
    from core import desktop
    host, old = desktop.host_of(url), {w.title for w in _windows()}
    end = time.time() + timeout
    while time.time() < end:
        try:
            for b in desktop.browsers():
                tabs, address, loading = b.look()
                if not loading and desktop.host_of(address).endswith(host):
                    return next((t.title for t in tabs if t.selected), b.win.title)
        except Exception:
            pass
        for w in _windows():
            if w.exe in BROWSERS - {"brave.exe"} and w.title not in old and host.split(".")[0] in w.title.lower():
                return w.title
        time.sleep(0.4)
    return ""


def find_app(name):
    key = name.lower().strip()
    key = re.sub(r"^(the |my )|( app| application| program)$", "", key)
    if key in BUILTIN:
        return key, BUILTIN[key]
    _scanned.wait(15)
    if key in _start_menu:
        return key, _start_menu[key]
    contains = [n for n in _start_menu if key in n]
    if contains:
        best = min(contains, key=len)
        return best, _start_menu[best]
    names = list(BUILTIN) + list(_start_menu)
    close = difflib.get_close_matches(key, names, n=1, cutoff=0.6)
    if close:
        return close[0], BUILTIN.get(close[0]) or _start_menu[close[0]]
    return None, None


def _quick_app(a, r, lang):
    if "Confirmed" not in r:
        return None
    app = r.split("Opened ", 1)[1].split(".", 1)[0]
    return f"تم فتح {app}." if lang == "ar" else f"{app[:1].upper() + app[1:]} is open, sir."


def _quick_site(a, r, lang):
    if "Browser window now shows" not in r:
        return None
    host = re.sub(r"^https?://(www[.])?", "", r.split("Opened ", 1)[1].split(" ", 1)[0]).rstrip("./")
    return "تم فتح الموقع." if lang == "ar" else f"{host} is open, sir."


@tool("open_app", "Open any installed program (for games use launch_game) by name (Start Menu apps, Store apps, and common ones like "
      "calculator, notepad, paint, settings, spotify, discord, word, excel, vs code). Checks a window appeared.",
      {"name": S("app name")}, screen=True, quick=_quick_app)
def open_app(name):
    from tools import files
    folder = files.known_folder(name) if re.search(r"(?i)folder|directory|[\\/:]", name) or not find_app(name)[0] else None
    if folder:                                       # "open the Videos folder" (24 Dec: no app is called that)
        return open_folder(folder)
    match, seen = _open(name, fresh=1)               # an old window of it may be there already: the new one is meant
    if seen:
        front = _to_front(seen)
        return f"Opened {match}. Confirmed: window '{seen.title}' is open" + (" and in front." if front else
               ", but Windows keeps another window in front of it. Use switch_window before typing or clicking.")
    return (f"Started {match}. Its window has not appeared yet: big programs, launchers and games can take 10 to 30 "
            "seconds to open, or open in the tray. Tell him it is starting, not that it failed.")


@tool("open_folder", "Show a folder in the Windows Explorer: videos, downloads, documents, desktop, pictures, music, 'program files x86', 'drive c' or a full path.",
      {"path": S("folder name or full path")}, screen=True,
      quick=lambda a, r, lang: "تم فتح المجلد." if lang == "ar" else f"Your {os.path.basename(r[7:].rstrip('.')) or r[7:].rstrip('.')} folder is open, sir.")
def open_folder(path):
    from tools import files
    p = files.known_folder(path)
    if not p:
        raise ToolError(f"I found no folder called {path}. find_files looks for one by name.")
    os.startfile(p)
    return f"Opened {p}."


def _to_front(win):
    """Really in front? Windows often opens a program BEHIND the window he used last: typing then went to the wrong place."""
    from core import desktop
    from tools import screen
    ok = desktop.focus(win.hwnd)
    if ok:
        screen.remember_target(win.hwnd, empty=win.exe == "notepad.exe")
    return ok


def _open(name, fresh=0):
    """(name of the app, its window or None)."""
    match, target = find_app(name)
    if not match:
        sample = ", ".join(sorted(_start_menu)[:40])
        raise ToolError(f"I could not find an app called {name}. Some installed apps: {sample}")
    before = {w.hwnd for w in _windows()}
    if target.lower().endswith(".lnk") or target.startswith("shell:"):
        try:
            os.startfile(target) if target.endswith(".lnk") else subprocess.Popen(["explorer.exe", target])
        except OSError as e:
            if getattr(e, "winerror", 0) == 1223:
                raise ToolError(f"{match} needs administrator permission. Windows showed its permission prompt (UAC) "
                                "and it was cancelled or not answered. Ask him to click Yes on that prompt, then try "
                                "again. You cannot click that prompt yourself.")
            raise
    else:
        subprocess.Popen(f'start "" "{target}"', shell=True)
    return match, _wait_for_new_window(before, match, fresh=fresh)


def _quick_typed(a, r, lang):
    if not r.startswith("Typed"):
        return None
    return "كتبتها." if lang == "ar" else "Done, sir. It's typed."


@tool("open_and_type", "Open a program and type a text in it, in ONE step ('open notepad and type hello'). Also for a text into a program "
      "that is open already (new=false). Checks that the text arrived. The text must be complete.",
      {"name": S("app name"), "text": S("exactly the text to type"),
       "new": {"type": "boolean", "description": "true (default) = a new empty page; false = into the window that is open already"}},
      required=["name", "text"], risk="CONFIRM", group="screen", screen=True, quick=_quick_typed,
      describe=lambda a: f"open {a.get('name')} and type: {str(a.get('text'))[:100]}")
def open_and_type(name, text, new=True):
    from tools import screen
    win = None
    if not new:
        win = next((w for w in _windows() if name.lower() in w.exe or name.lower() in w.title.lower()), None)
    opened = win is None
    if opened:
        match, win = _open(name, fresh=1.5)
        if not win:
            raise ToolError(f"{match} was started, but its window has not appeared yet. Nothing was typed.")
    return screen.type_into(win.hwnd, text, empty=opened and "notepad" in win.exe)


@tool("open_website", "Open a website in the default browser.", {"url": S("address, e.g. youtube.com")}, screen=True,
      quick=_quick_site)
def open_website(url):
    url = url.strip()
    if not re.match(r"^https?://", url):
        url = "https://" + url
    webbrowser.open(url)
    seen = _wait_for_site(url)
    return f"Opened {url}." + (f" Browser window now shows '{seen}'." if seen else " (could not confirm the page title yet)")


@tool("web_search", "Open a Google search in the browser for the user to look at. It gives YOU no information; "
      "use search_web to learn things.", {"query": S("search terms")}, screen=True)
def web_search(query):
    webbrowser.open("https://www.google.com/search?q=" + requests.utils.quote(query)); time.sleep(2)
    return f"Opened a Google search for {query} in the browser."


@tool("switch_window", "Bring an open window to the front by part of its title.", {"title": S("part of the window title")}, screen=True,
      quick=lambda a, r, lang: ("تم." if lang == "ar" else "Done, sir.") if r.startswith("Switched") else None)
def switch_window(title):
    import pyautogui
    wins = [w for w in pyautogui.getAllWindows() if w.title]
    hits = [w for w in wins if title.lower() in w.title.lower()]
    if not hits:
        close = difflib.get_close_matches(title.lower(), [w.title.lower() for w in wins], n=1, cutoff=0.4)
        hits = [w for w in wins if close and w.title.lower() == close[0]]
    if not hits:
        raise ToolError("no such window. Open windows: " + ", ".join(w.title for w in wins)[:600])
    from core import desktop
    from tools import screen
    w = hits[0]
    if not desktop.focus(w._hWnd):
        raise ToolError(f"Windows did not let me bring '{w.title}' to the front. Another window is still in front: do not type or click yet.")
    screen.remember_target(w._hWnd)
    time.sleep(0.2)
    return f"Switched to {w.title}."


@tool("list_windows", "List the titles of the open windows.")
def list_windows():
    return "Open windows: " + " | ".join(sorted(_window_titles()))[:1500]


@tool("close_window", "Close a window by part of its title (like clicking its X). The app may ask to save.",
      {"title": S("part of the window title")}, risk="CONFIRM", describe=lambda a: f"close the window '{a.get('title')}'")
def close_window(title):
    import pyautogui
    hits = [w for w in pyautogui.getAllWindows() if w.title and title.lower() in w.title.lower()]
    if not hits:
        raise ToolError(f"no window with '{title}' in its title")
    import win32process
    mine = lambda w: "j.a.r.v.i.s" in w.title.lower() or win32process.GetWindowThreadProcessId(w._hWnd)[1] == os.getpid()
    hits.sort(key=mine)                                # 'Hello Jarvis - Notepad' is his note, not my window
    if mine(hits[0]):
        raise ToolError("That is my own window: I never close it. If it is in the way, switch to the app you "
                        "need instead (it steps aside by itself when I click in another app).")
    import win32gui
    handle, name = hits[0]._hWnd, hits[0].title
    hits[0].close()
    for _ in range(10):
        time.sleep(0.1)
        still = bool(win32gui.IsWindow(handle) and win32gui.IsWindowVisible(handle))
        if not still:
            break
    return f"Closed {name}." if not still else f"Asked {name} to close, but it is still open (it may be asking to save)."
