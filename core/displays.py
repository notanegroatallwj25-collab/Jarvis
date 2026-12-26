"""Every screen of this PC: where it is, how big, how it is scaled, and which one is meant now.

One rule keeps clicks in the right place: positions are real pixels of the whole desktop (a screen left of or above the main one has negative ones), and a
position from 0 to 1000 always belongs to ONE screen, the one the picture came from. The screens are read again every time, so plugging one in or out,
another resolution or another scaling is noticed before the next click. (Rules after NVIDIA NOCA's Windows adapters; our own code.)"""
import collections, ctypes, ctypes.wintypes as wt, os

Monitor = collections.namedtuple("Monitor", "id x y w h scale main work")      # work = the part without the taskbar (left, top, right, bottom)
_SHELL = ("Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Progman", "WorkerW")
_now = None                       # the screen everything is about now
_wanted = None                    # (screen id, window that was in front): he asked for this screen
_user = ctypes.WinDLL("user32")   # (own copy: other modules set other argument types on the shared one)


class _Info(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT), ("dwFlags", wt.DWORD), ("szDevice", wt.WCHAR * 32)]


def aware():
    """Real pixels on every screen. Must come before anything that opens a window or asks for a position; the first one to ask decides."""
    try:
        _user.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        return bool(_user.SetProcessDpiAwarenessContext(-4))
    except Exception:
        return False


aware()
_each = ctypes.WINFUNCTYPE(wt.BOOL, wt.HMONITOR, wt.HDC, ctypes.POINTER(wt.RECT), wt.LPARAM)
_user.EnumDisplayMonitors.argtypes = [wt.HDC, ctypes.c_void_p, _each, wt.LPARAM]
_user.GetMonitorInfoW.argtypes = [wt.HMONITOR, ctypes.POINTER(_Info)]


def _read():
    out = []

    def one(h, *_):
        i = _Info(cbSize=ctypes.sizeof(_Info))
        if _user.GetMonitorInfoW(h, ctypes.byref(i)):
            dx, dy = wt.UINT(96), wt.UINT(96)
            try:
                ctypes.windll.shcore.GetDpiForMonitor(wt.HMONITOR(h), 0, ctypes.byref(dx), ctypes.byref(dy))
            except Exception:
                pass
            r, k = i.rcMonitor, i.rcWork
            out.append(Monitor(i.szDevice, r.left, r.top, r.right - r.left, r.bottom - r.top, dx.value / 96, bool(i.dwFlags & 1), (k.left, k.top, k.right, k.bottom)))
        return True
    _user.EnumDisplayMonitors(None, None, _each(one), 0)
    return out


def screens():
    """All screens now: the main one first, then from left to right."""
    found = _read()
    if not found:                                            # locked, or all of them asleep
        w, h = _user.GetSystemMetrics(0) or 1920, _user.GetSystemMetrics(1) or 1080
        found = [Monitor("main", 0, 0, w, h, 1.0, True, (0, 0, w, h))]
    return sorted(found, key=lambda m: (not m.main, m.x, m.y))


def layout():
    """Changes as soon as a screen is added, removed, moved, turned, or gets another resolution or scaling."""
    return tuple(m[:7] for m in screens())


def number(m):
    return next((i for i, one in enumerate(screens(), 1) if one.id == m.id), 0)


def called(m=None):
    """' (screen 2 of 3)', or nothing when there is only one."""
    n = len(screens())
    return f" (screen {number(m or active())} of {n})" if n > 1 else ""


def at(x, y):
    """The screen at this pixel, or None between and beside them."""
    return next((m for m in screens() if m.x <= x < m.x + m.w and m.y <= y < m.y + m.h), None)


def of_rect(l, t, r, b):
    """The screen that shows most of it; the nearest one when none does."""
    def shows(m):
        return max(0, min(r, m.x + m.w) - max(l, m.x)) * max(0, min(b, m.y + m.h) - max(t, m.y))

    def far(m):
        cx, cy = (l + r) / 2, (t + b) / 2
        return max(m.x - cx, 0, cx - m.x - m.w) ** 2 + max(m.y - cy, 0, cy - m.y - m.h) ** 2
    all_ = screens()
    best = max(all_, key=shows)
    return best if shows(best) else min(all_, key=far)


def of_window(hwnd):
    import win32gui
    try:
        rect = win32gui.GetWindowPlacement(hwnd)[4] if win32gui.IsIconic(hwnd) else win32gui.GetWindowRect(hwnd)
        return of_rect(*rect)
    except Exception:
        return None


def _front():
    """The window in front, or 0 when it is the desktop, the taskbar or Jarvis himself."""
    import win32gui, win32process
    try:
        h = win32gui.GetForegroundWindow()
        if not h or win32gui.GetClassName(h) in _SHELL or win32process.GetWindowThreadProcessId(h)[1] == os.getpid():
            return 0
        return h
    except Exception:
        return 0


def choose():
    """The screen that is meant now: the one he asked for, else where the window in front is, else the one of before, else the main one."""
    global _wanted
    h, all_ = _front(), screens()
    if _wanted:
        m = next((m for m in all_ if m.id == _wanted[0]), None)
        if m and (not h or h == _wanted[1]):
            return use(m)
        _wanted = None                                       # that screen is gone, or another window came to the front
    m = of_window(h) if h else None
    if not m and _now:
        m = next((m for m in all_ if m.id == _now.id), None)
    return use(m or all_[0])


def use(m):
    global _now
    _now = m
    return m


def active():
    """The screen a position from 0 to 1000 belongs to, with its size as it is now."""
    if _now:
        m = next((m for m in screens() if m.id == _now.id), None)
        if m:
            return use(m)
    return choose()


def want(m):
    """Look at this screen until another window comes to the front."""
    global _wanted
    _wanted = m.id, _front()
    return use(m)


def forget():
    global _wanted
    _wanted = None


def find(what):
    """2, 'main', 'second', 'left', 'right', 'other' -> that screen. LookupError with the reason."""
    all_ = screens()
    word = str(what).strip().lower()
    if len(all_) == 1 and word not in ("1", "main", "first", "primary"):
        raise LookupError("there is only one screen connected")
    words = {"main": 1, "first": 1, "primary": 1, "second": 2, "secondary": 2, "third": 3}
    if word == "other":
        now = choose()
        rest = [m for m in all_ if m.id != now.id]
        if len(rest) == 1:
            return rest[0]
        raise LookupError(f"there are {len(all_)} screens: which one?")
    if word in ("left", "right", "top", "bottom", "upper", "lower"):
        k = (lambda m: m.x + m.w / 2) if word in ("left", "right") else (lambda m: m.y + m.h / 2)
        best = (min if word in ("left", "top", "upper") else max)(all_, key=k)
        if len({k(m) for m in all_}) > 1:
            return best
        raise LookupError(f"none of the screens is more to the {word} than the others")
    n = words.get(word) or (int(word) if word.isdigit() else 0)
    if not 1 <= n <= len(all_):
        raise LookupError(f"there is no screen '{what}': there are {len(all_)}")
    return all_[n - 1]


# ---------------------------------------------------------------- positions and pictures
def to_pixel(x, y, m=None):
    """0-1000 on this screen -> a pixel of the whole desktop. The far edge stays on this screen."""
    m = m or active()
    return m.x + min(float(x) / 1000 * m.w, m.w - 1), m.y + min(float(y) / 1000 * m.h, m.h - 1)


def to_1000(px, py, m=None):
    m = m or active()
    return (px - m.x) / m.w * 1000, (py - m.y) / m.h * 1000


def box_on(box, m=None):
    """A part of this screen's picture -> the same part of the whole desktop."""
    m = m or active()
    return box[0] + m.x, box[1] + m.y, box[2] + m.x, box[3] + m.y


def grab(box=None, m=None):
    """A picture of this screen (or of a box in desktop pixels), always in real pixels."""
    from PIL import Image, ImageGrab
    m = m or active()
    try:
        if len(screens()) == 1:
            return ImageGrab.grab(bbox=box) if box else ImageGrab.grab()
        return ImageGrab.grab(bbox=box or (m.x, m.y, m.x + m.w, m.y + m.h), all_screens=True)
    except OSError:                                      # Windows gives no picture (administrator question, lock screen): black, and the rest says that nothing can be seen
        return Image.new("RGB", (max(1, int(box[2] - box[0])), max(1, int(box[3] - box[1]))) if box else (m.w, m.h))


def describe():
    out = []
    for i, m in enumerate(screens(), 1):
        out.append(f"screen {i}{' (main)' if m.main else ''}: {m.w} x {m.h}, {m.scale * 100:.0f}% scaling" + (f", at {m.x},{m.y}" if not m.main else ""))
    return out
