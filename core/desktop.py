"""Real things on this PC for the moods: windows, Brave tabs, Spotify, VS Code, the screen's brightness.

Every function checks what really happened and says so: a Done object with ok True / False and a plain sentence.
Nothing here kills a process, reads page contents or needs a login: Brave's tabs and address bar are read the way a
screen reader does (Windows UI Automation), and what is playing comes from Windows' own media controls."""
import asyncio, contextlib, ctypes, ctypes.wintypes as wt, os, re, subprocess, time
from core.logger import log_action


class Done:
    """What one step really did. text / ar: a short sentence without 'sir' ("Claude is open")."""
    def __init__(self, ok, text, ar="", **info):
        self.ok, self.text, self.ar, self.info = bool(ok), text, ar or text, info

    def __repr__(self):
        return f"Done({self.ok}, {self.text!r})"


def _never():
    return False


def wait_for(fn, seconds, stop=_never, step=0.25):
    """The first true value of fn() within that time, else None. stop() ends the waiting at once."""
    end = time.time() + seconds
    while True:
        r = fn()
        if r:
            return r
        if time.time() >= end or stop():
            return None
        time.sleep(step)


# ---------------------------------------------------------------- windows
class Win:
    def __init__(self, hwnd, title, pid, exe, cls):
        self.hwnd, self.title, self.pid, self.exe, self.cls = hwnd, title, pid, exe, cls

    def __repr__(self):
        return f"Win({self.exe}, {self.title!r})"


def _cloaked(hwnd):
    v = wt.DWORD()
    ctypes.windll.dwmapi.DwmGetWindowAttribute(wt.HWND(hwnd), 14, ctypes.byref(v), 4)
    return bool(v.value)


def windows(exe=None):
    """The app windows he can see or has minimized (no hidden, background or tool windows)."""
    import psutil, win32con, win32gui, win32process
    out, names = [], {}

    def each(h, _):
        try:
            title = win32gui.GetWindowText(h)
            if not title or not win32gui.IsWindowVisible(h) or _cloaked(h) \
                    or win32gui.GetWindowLong(h, win32con.GWL_EXSTYLE) & win32con.WS_EX_TOOLWINDOW:
                return True
            pid = win32process.GetWindowThreadProcessId(h)[1]
            if pid not in names:
                names[pid] = psutil.Process(pid).name().lower()
            if exe is None or names[pid] == exe:
                out.append(Win(h, title, pid, names[pid], win32gui.GetClassName(h)))
        except Exception:
            pass                                       # it closed while we were looking
        return True
    win32gui.EnumWindows(each, None)
    return out


def focus(hwnd):
    """Bring a window to the front (restores it when minimized). True only when it really is in front."""
    import win32api, win32con, win32gui
    for attempt in range(3):
        try:
            if win32gui.IsIconic(hwnd):
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            if attempt:                                # Windows refuses it to a program without recent input: an unused
                win32api.keybd_event(0xE8, 0, 0, 0)    # key (it does nothing anywhere) counts as input
                win32api.keybd_event(0xE8, 0, win32con.KEYEVENTF_KEYUP, 0)
            win32gui.BringWindowToTop(hwnd)
            win32gui.SetForegroundWindow(hwnd)
        except Exception:
            pass
        time.sleep(0.1)
        if win32gui.GetForegroundWindow() == hwnd:
            return True
    return False


def arrange(left, right):
    """Two windows side by side on the main screen. True when both really have their place."""
    import win32api, win32con, win32gui
    l, t, r, b = win32api.GetMonitorInfo(win32api.MonitorFromPoint((0, 0), win32con.MONITOR_DEFAULTTOPRIMARY))["Work"]
    half, ok = (r - l) // 2, True
    for hwnd, x in ((left, l), (right, l + half)):
        try:
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            a, frame = win32gui.GetWindowRect(hwnd), wt.RECT()     # Windows' invisible borders: without them no gaps
            ctypes.windll.dwmapi.DwmGetWindowAttribute(wt.HWND(hwnd), 9, ctypes.byref(frame), ctypes.sizeof(frame))
            dl, dr, db = frame.left - a[0], a[2] - frame.right, a[3] - frame.bottom
            win32gui.SetWindowPos(hwnd, win32con.HWND_TOP, x - dl, t, half + dl + dr, b - t + db, win32con.SWP_SHOWWINDOW)
            time.sleep(0.15)
            now = win32gui.GetWindowRect(hwnd)
            ok = ok and abs(now[0] - (x - dl)) < 40
        except Exception:
            ok = False
    return ok


@contextlib.contextmanager
def _uia():
    """UI Automation, ready for whatever thread we are in."""
    import uiautomation as auto
    with auto.UIAutomationInitializerInThread():
        auto.SetGlobalSearchTimeout(1)
        yield auto


def _walk(root, most=3000, seconds=5, skip=()):
    end, stack, n = time.time() + seconds, [root], 0
    while stack and n < most and time.time() < end:
        c = stack.pop()
        n += 1
        yield c
        try:
            if c.ControlTypeName not in skip:
                stack += reversed(c.GetChildren())
        except Exception:
            pass


# ---------------------------------------------------------------- Brave
class Site:
    def __init__(self, name, url, title, probe=False):
        """title: what this site's tab titles look like. probe: they can be anything (ChatGPT: the chat's name), so
        other tabs are looked at one by one before a new one is opened."""
        self.name, self.url, self.title, self.probe = name, url, re.compile(title, re.I), probe
        self.host = re.sub(r"^https?://(www\.)?", "", url).split("/")[0]


SITES = {
    "claude": Site("Claude", "https://claude.ai/", r"(^|\s[-–|]\s)claude$"),
    "chatgpt": Site("ChatGPT", "https://chatgpt.com/", r"(^|\s[-–|]\s)chatgpt$", probe=True),
    "chess": Site("Chess.com", "https://www.chess.com/", r"chess\.com"),
    "youtube": Site("YouTube", "https://www.youtube.com/", r"(^|\s-\s|\)\s)youtube$"),
}
_TAB_EXTRA = re.compile(r"\s+-\s+(memory usage\s+-.*|high memory usage\s+-.*|audio (playing|muted)|inactive tab.*|pinned|"
                        r"unread.*|part of group.*|camera.*|microphone.*)$", re.I)
_NOT_LOADED = re.compile(r"^(untitled|new tab|loading.*|just a moment.*|about:blank|)$", re.I)


def tab_title(name):
    """'Chess - YouTube - Memory usage - 345 MB' -> 'Chess - YouTube'"""
    while True:
        short = _TAB_EXTRA.sub("", name or "").strip()
        if short == name:
            return short
        name = short


def host_of(address):
    a = re.sub(r"^\w+://", "", (address or "").strip().lower())
    return re.sub(r"^www\.", "", re.split(r"[/?#:]", a)[0])


def on_site(address, site):
    h = host_of(address)
    return h == site.host or h.endswith("." + site.host)


def brave_path():
    import winreg
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            p = winreg.QueryValue(root, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\brave.exe").strip('"')
            if os.path.isfile(p):
                return p
        except OSError:
            pass
    tail = r"BraveSoftware\Brave-Browser\Application\brave.exe"
    for base in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        p = os.path.join(os.environ.get(base, ""), tail)
        if os.path.isfile(p):
            return p
    return ""


class Tab:
    def __init__(self, title, selected, select):
        self.title, self.selected, self.select = title, selected, select


class Browser:
    """One Brave window: its tabs, the address and whether the page is still loading."""
    def __init__(self, win):
        self.win = win

    def look(self):
        """(tabs, address, loading) right now. While a page opens, Windows' accessibility sometimes answers with a passing
        error (seen for real on 24 Dec): asked again a moment later it works."""
        for attempt in range(4):
            try:
                return self._look()
            except Exception:
                if attempt == 3:
                    raise
                time.sleep(0.3)

    def _look(self):
        tabs, address, loading = [], "", False
        with _uia() as auto:
            for c in _walk(auto.ControlFromHandle(self.win.hwnd), skip=("DocumentControl", "TabItemControl")):
                kind = c.ControlTypeName
                if kind == "TabItemControl":
                    tabs.append(Tab(tab_title(c.Name), self._selected(c), None))
                elif kind == "EditControl" and "omnibox" in c.ClassName.lower():
                    address = c.GetValuePattern().Value
                elif kind == "ButtonControl" and c.ClassName == "ReloadButton":
                    loading = "stop" in c.Name.lower()
        for n, t in enumerate(tabs):
            t.select = lambda n=n: self.select(n)
        return tabs, address, loading

    @staticmethod
    def _selected(c):
        try:
            return bool(c.GetSelectionItemPattern().IsSelected)
        except Exception:
            return False

    def select(self, n):
        with _uia() as auto:
            found = [c for c in _walk(auto.ControlFromHandle(self.win.hwnd), skip=("DocumentControl", "TabItemControl"))
                     if c.ControlTypeName == "TabItemControl"]
            if n >= len(found):
                return False
            try:
                found[n].GetSelectionItemPattern().Select()
            except Exception:
                found[n].GetLegacyIAccessiblePattern().DoDefaultAction()
        time.sleep(0.25)
        return True


def browsers():
    return [Browser(w) for w in windows("brave.exe") if w.cls.startswith("Chrome_WidgetWin") and w.title.endswith("Brave")]


def _loaded(b, site):
    """The page's title once the active tab really shows this site, else ''."""
    tabs, address, loading = b.look()
    title = next((t.title for t in tabs if t.selected), "")
    if loading or not on_site(address, site) or _NOT_LOADED.match(title) or host_of(title) == site.host:
        return ""                              # (a page that failed to load has only the bare address as its title)
    return title


def find_tab(site):
    """The Brave window that already has this site open (its tab is now selected), or None."""
    for b in browsers():
        tabs, address, _ = b.look()
        if on_site(address, site):
            return b
        before = next((n for n, t in enumerate(tabs) if t.selected), None)
        likely = [n for n, t in enumerate(tabs) if site.title.search(t.title)]
        others = [n for n, t in enumerate(tabs) if n not in likely and n != before] if site.probe and len(tabs) <= 15 else []
        others = [n for n in others if not any(s.title.search(tabs[n].title) for s in SITES.values())]
        for n in likely + others:
            if tabs[n].select() and on_site(b.look()[1], site):
                return b
        if before is not None and (likely or others):
            tabs[before].select()                      # nothing found: his own tab is in front again
    return None


def open_site(key, stop=_never, timeout=25):
    """Show a site in Brave: the tab that is already open, or else one new tab. Checked in the address bar."""
    site = SITES[key]
    path = brave_path()
    if not path:
        return Done(False, f"{site.name} did not open: Brave is not installed", f"لم يفتح {site.name}: متصفح Brave غير مثبت")
    try:
        if not browsers():                             # first the browser alone: it may bring his old tabs back by itself
            subprocess.Popen([path])
            if not wait_for(browsers, timeout, stop, 0.5):
                return Done(False, f"{site.name} did not open: Brave's window did not appear", f"لم يفتح {site.name}: لم تظهر نافذة Brave")
            time.sleep(1.5)
        b, reused = find_tab(site), True
        if stop():
            return Done(False, f"{site.name} was not opened: you stopped me", f"لم أفتح {site.name}: أوقفتني")
        if b is None:
            reused = False
            subprocess.Popen([path, site.url])
        title = wait_for(lambda: next(((x, t) for x in ([b] if b else browsers()) for t in [_loaded(x, site)] if t), None),
                         timeout, stop, 0.4)
        if not title:
            here = b or next((x for x in browsers() if on_site(x.look()[1], site)), None)
            why = "the page did not finish loading" if here else "its tab did not appear"
            tail = ", the internet or the site may be down" if here else ""
            return Done(False, f"{site.name} did not open properly: {why} in {timeout} seconds{tail}",
                        f"لم يفتح {site.name} كما يجب: الصفحة لم تكتمل", hwnd=here.win.hwnd if here else None)
        b, name = title
        focus(b.win.hwnd)
        login = bool(re.search(r"/(login|signin|sign-in|auth)\b", b.look()[1]))
        return Done(True, f"{site.name} is {'already open' if reused else 'open'}" + (", but it asks you to log in" if login else ""),
                    f"{site.name} مفتوح" + ("، لكنه يطلب تسجيل الدخول" if login else ""),
                    reused=reused, title=name, hwnd=b.win.hwnd)
    except Exception as e:
        log_action("DESKTOP_ERROR", f"open_site {key}: {type(e).__name__}: {e}")
        return Done(False, f"{site.name} could not be checked: Brave's window did not answer (details are in the log)",
                    f"لم أستطع التأكد من {site.name}")


# ---------------------------------------------------------------- what is playing (Windows' media controls)
def media():
    """[(app, playing, 'artist - title', session)] of everything that can play."""
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Manager

    async def read():
        out = []
        for s in (await Manager.request_async()).get_sessions():
            try:
                p = await s.try_get_media_properties_async()
                what = " - ".join(x for x in (p.artist, p.title) if x)
            except Exception:
                what = ""
            out.append((s.source_app_user_model_id, int(s.get_playback_info().playback_status) == 4, what, s))
        return out
    return asyncio.run(read())


def _session_do(session, action):
    async def go():
        return await getattr(session, f"try_{action}_async")()
    return bool(asyncio.run(go()))


def spotify_now():
    """(is it playing, 'artist - title') for Spotify."""
    for app, playing, what, _ in media():
        if "spotify" in app.lower():
            return playing, what
    return False, ""


def pause_others(keep="spotify"):
    """Pause videos and music of other apps (a study room is quiet). Returns the names of what was paused."""
    out = []
    for app, playing, what, s in media():
        if playing and keep not in app.lower() and _session_do(s, "pause"):
            out.append(what or app)
    return out


def _spotify_button(pattern):
    """A button in Spotify's window whose name matches, or None."""
    for w in windows("spotify.exe"):
        with _uia() as auto:
            for c in _walk(auto.ControlFromHandle(w.hwnd)):
                if c.ControlTypeName == "ButtonControl" and re.search(pattern, c.Name or "", re.I):
                    return c
    return None


def play_liked_songs(stop=_never):
    """Spotify on his Liked Songs, playing. Music that already plays is never interrupted."""
    with _uia():
        return _play_liked_songs(stop)


def _play_liked_songs(stop):
    try:
        was_playing, what = spotify_now()
    except Exception as e:
        log_action("DESKTOP_ERROR", f"media controls: {e}")
        was_playing, what = False, ""
    try:
        os.startfile("spotify:collection:tracks")
    except OSError:
        return Done(False, "Spotify did not open: it is not installed", "لم يفتح سبوتيفاي: غير مثبت")
    if not wait_for(lambda: windows("spotify.exe"), 25, stop):
        return Done(False, "Spotify did not open: its window did not appear in 25 seconds", "لم يفتح سبوتيفاي: لم تظهر نافذته")
    if was_playing:
        return Done(True, f"Spotify was already playing{' ' + what if what else ''}, so I did not interrupt it",
                    "سبوتيفاي كان يعمل فلم أقاطعه", already=True)
    try:
        for attempt in range(2):
            found = wait_for(lambda: _spotify_button(r"^(play|pause) liked songs$|^(log in|sign up( free)?)$"), 20, stop, 0.5)
            if stop():
                return Done(False, "the music was not started: you stopped me", "لم أشغل الموسيقى: أوقفتني")
            if not found:
                return Done(False, "Spotify is open, but I could not find the play button of your Liked Songs, so nothing is playing",
                            "سبوتيفاي مفتوح لكن لم أجد زر تشغيل الأغاني المفضلة")
            if re.match(r"(?i)log in|sign up", found.Name):
                return Done(False, "Spotify is open, but you are not logged in there: log in once and ask me again",
                            "سبوتيفاي مفتوح لكنك لم تسجل الدخول فيه")
            if found.Name.lower().startswith("play"):
                found.GetInvokePattern().Invoke()
            now = wait_for(lambda: next((w for p, w in [spotify_now()] if p), None), 8, stop, 0.4)
            if now:
                return Done(True, f"Spotify is playing your Liked Songs, now {now}", "سبوتيفاي يشغل أغانيك المفضلة", now=now)
        return Done(False, "Spotify is open on your Liked Songs, but the music did not start", "سبوتيفاي مفتوح لكن الموسيقى لم تبدأ")
    except Exception as e:
        log_action("DESKTOP_ERROR", f"spotify: {type(e).__name__}: {e}")
        return Done(False, "Spotify is open, but I could not start the music", "سبوتيفاي مفتوح لكن لم أستطع تشغيل الموسيقى")


# ---------------------------------------------------------------- Visual Studio Code
def vscode_path():
    for base, tail in (("LOCALAPPDATA", r"Programs\Microsoft VS Code\Code.exe"), ("ProgramFiles", r"Microsoft VS Code\Code.exe")):
        p = os.path.join(os.environ.get(base, ""), tail)
        if os.path.isfile(p):
            return p
    return ""


def start_vscode():
    """Start VS Code unless a window of it is open. Returns True when it was already open."""
    if windows("code.exe"):
        return True
    path = vscode_path()
    if path:
        env = {k: v for k, v in os.environ.items() if not k.startswith(("VSCODE_", "ELECTRON_"))}
        subprocess.Popen([path], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return False


def wait_vscode(already, stop=_never, timeout=30):
    if not already and not vscode_path():
        return Done(False, "VS Code did not open: it is not installed", "لم يفتح VS Code: غير مثبت")
    w = wait_for(lambda: windows("code.exe"), timeout, stop, 0.4)
    if not w:
        return Done(False, f"VS Code did not open: its window did not appear in {timeout} seconds", "لم يفتح VS Code: لم تظهر نافذته")
    return Done(True, f"VS Code is {'already open' if already else 'open'}", "VS Code مفتوح", reused=already, hwnd=w[0].hwnd)


# ---------------------------------------------------------------- brightness (DDC/CI: the monitor's own setting)
class _Monitor(ctypes.Structure):
    _fields_ = [("handle", wt.HANDLE), ("name", ctypes.c_wchar * 128)]


def _monitors(fn):
    """fn(index, handle) for every real monitor; the handles are always given back."""
    user, dx, found, out = ctypes.windll.user32, ctypes.windll.dxva2, [], []
    proc = ctypes.WINFUNCTYPE(ctypes.c_int, wt.HMONITOR, wt.HDC, ctypes.POINTER(wt.RECT), wt.LPARAM)
    user.EnumDisplayMonitors(None, None, proc(lambda m, *_: found.append(m) or 1), 0)
    index = 0
    for m in found:
        n = wt.DWORD()
        if not dx.GetNumberOfPhysicalMonitorsFromHMONITOR(wt.HMONITOR(m), ctypes.byref(n)) or not n.value:
            continue
        arr = (_Monitor * n.value)()
        if not dx.GetPhysicalMonitorsFromHMONITOR(wt.HMONITOR(m), n, arr):
            continue
        try:
            for p in arr:
                out.append(fn(index, wt.HANDLE(p.handle)))
                index += 1
        finally:
            dx.DestroyPhysicalMonitors(n, arr)
    return out


def brightness():
    """{monitor number: (lowest, now, highest)} of the monitors that can be read."""
    def read(i, h):
        lo, now, hi = wt.DWORD(), wt.DWORD(), wt.DWORD()
        ok = ctypes.windll.dxva2.GetMonitorBrightness(h, ctypes.byref(lo), ctypes.byref(now), ctypes.byref(hi))
        return (i, (lo.value, now.value, hi.value)) if ok and hi.value > lo.value else None
    return dict(x for x in _monitors(read) if x)


def set_brightness(values):
    """values: {monitor number: brightness}. Returns the values really reached (read back from the monitor)."""
    _monitors(lambda i, h: ctypes.windll.dxva2.SetMonitorBrightness(h, wt.DWORD(int(values[i]))) if i in values else None)
    time.sleep(0.25)
    now = brightness()
    return {i: now[i][1] for i in values if i in now}


# ---------------------------------------------------------------- a clean desk for studying
# Asked to close (like clicking their X, so an app can still ask to save). Everything else is only minimized.
DISTRACTIONS = {"discord.exe", "steam.exe", "steamwebhelper.exe", "epicgameslauncher.exe", "riotclientux.exe", "riot client.exe",
                "medal.exe", "xboxpcapp.exe", "tiktok.exe", "telegram.exe", "whatsapp.exe", "whatsapp.root.exe", "battle.net.exe",
                "eadesktop.exe", "vlc.exe", "microsoft.media.player.exe"}
SMALL_APPS = re.compile(r"^(settings|calculator|xbox|solitaire.*|microsoft store|game bar)$", re.I)     # Store apps
KEEP = {"spotify.exe"}
UNSAVED = re.compile(r"^\s*[*●•]|\*\s*$|[*●]\s+-\s|\bunsaved\b", re.I)


def desk_plan(wins, own_pid, games=()):
    """What to do with each window: [(window, 'close' / 'minimize' / 'keep', why)]. Pure, so it can be tested."""
    out = []
    for w in wins:
        if w.pid == own_pid or w.exe in KEEP or re.search(r"(?i)j\.a\.r\.v\.i\.s|^jarvis\b", w.title):
            out.append((w, "keep", "needed"))
        elif w.cls in ("Progman", "WorkerW", "Shell_TrayWnd") or w.exe == "textinputhost.exe":
            out.append((w, "keep", "Windows itself"))
        elif w.exe in games:
            out.append((w, "keep", "a running game"))
        elif UNSAVED.search(w.title):
            out.append((w, "minimize", "unsaved work"))
        elif w.exe in DISTRACTIONS or w.cls == "CabinetWClass" or \
                (w.exe == "applicationframehost.exe" and SMALL_APPS.match(w.title)):
            out.append((w, "close", "not needed for studying"))
        else:
            out.append((w, "minimize", "may hold your work"))
    return out


def clear_desk(stop=_never, games=()):
    """Close distractions politely, minimize the rest. Never ends a process."""
    import win32con, win32gui
    closing, small, left = [], 0, []
    for w, what, why in desk_plan(windows(), os.getpid(), games):
        if stop():
            break
        try:
            if what == "close":
                win32gui.PostMessage(w.hwnd, win32con.WM_CLOSE, 0, 0)
                closing.append(w)
            elif what == "minimize" and not win32gui.IsIconic(w.hwnd) \
                    and win32gui.GetWindowLong(w.hwnd, win32con.GWL_STYLE) & win32con.WS_MINIMIZEBOX:
                win32gui.ShowWindow(w.hwnd, win32con.SW_SHOWMINNOACTIVE)
                small += 1
            elif why == "a running game":
                left.append(w.title)
        except Exception as e:
            log_action("DESKTOP_ERROR", f"clear_desk {w.title}: {e}")
    wait_for(lambda: not any(win32gui.IsWindow(w.hwnd) and win32gui.IsWindowVisible(w.hwnd) for w in closing), 5, stop)
    still = [w.title for w in closing if win32gui.IsWindow(w.hwnd) and win32gui.IsWindowVisible(w.hwnd)]
    n = len(closing) - len(still)
    s = lambda k: f"{k} window" + ("" if k == 1 else "s")
    text = "your desk was already clear" if not n and not small else \
        "I " + " and ".join(([f"closed {s(n)}"] if n else []) + ([f"minimized {small}" if n else f"minimized {s(small)}"] if small else []))
    if still:
        text += f"; {', '.join(still)[:80]} stayed open, it may be asking to save"
    if left:
        text += f"; {left[0][:40]} is still running, I left it alone"
    return Done(True, text, f"أغلقت {n} نافذة وصغّرت {small}", closed=n, minimized=small, still=still)
