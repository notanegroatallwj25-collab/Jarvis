"""Several monitors: which ones there are, and moving a window from one to another."""
import ctypes, time
from core import displays
from core.tool_registry import tool, ToolError

S = lambda d: {"type": "string", "description": d}


@tool("list_monitors", "The connected monitors (screens): number, size, scaling, position, and which windows are on each.")
def list_monitors():
    from core import desktop
    on = {}
    for w in desktop.windows():
        m = displays.of_window(w.hwnd)
        if m:
            on.setdefault(m.id, []).append(w.title[:50])
    lines = [line + (": " + "; ".join(on[m.id][:8]) if on.get(m.id) else ": no windows") for line, m in zip(displays.describe(), displays.screens())]
    return f"{len(lines)} monitor{'s' if len(lines) != 1 else ''}. " + ". ".join(lines) + "."


def place(rect, a, b):
    """The same place on screen b as rect had on screen a, never bigger than b and never outside it."""
    l, t, r, bot = rect
    al, at, ar, ab = a.work
    bl, bt, br, bb = b.work
    w, h = min(r - l, br - bl), min(bot - t, bb - bt)
    fx = (l - al) / max(1, (ar - al) - (r - l)) if ar - al > r - l else 0
    fy = (t - at) / max(1, (ab - at) - (bot - t)) if ab - at > bot - t else 0
    fx, fy = min(max(fx, 0), 1), min(max(fy, 0), 1)
    return round(bl + fx * (br - bl - w)), round(bt + fy * (bb - bt - h)), w, h


@tool("move_window_to_monitor", "Move an open window to another monitor (screen). It keeps its size, and stays full screen when it was.",
      {"title": S("part of the window title; empty = the window in front"), "monitor": S("1 (main), 2, left, right, other")}, required=["monitor"], screen=True,
      quick=lambda a, r, lang: ("تم." if lang == "ar" else "Done, sir.") if r.startswith("Moved") else None)
def move_window_to_monitor(monitor, title=""):
    import win32con, win32gui
    from core import desktop
    wins = desktop.windows()
    if title.strip():
        hits = [w for w in wins if title.lower() in w.title.lower()]
        if not hits:
            raise ToolError("no such window. Open windows: " + ", ".join(w.title for w in wins)[:500])
        hwnd, name = hits[0].hwnd, hits[0].title
    else:
        hwnd = displays._front()
        if not hwnd:
            raise ToolError("No window is in front. Say which one.")
        name = win32gui.GetWindowText(hwnd)
    here = displays.of_window(hwnd)
    try:
        there = displays.find(monitor)
        if str(monitor).strip().lower() == "other" and here and len(displays.screens()) == 2:
            there = next(m for m in displays.screens() if m.id != here.id)
    except LookupError as e:
        raise ToolError(f"{e}. Connected: {'; '.join(displays.describe())}.")
    if here and here.id == there.id:
        return f"'{name}' is already on that screen."
    full = win32gui.GetWindowPlacement(hwnd)[1] == win32con.SW_SHOWMAXIMIZED
    if full or win32gui.IsIconic(hwnd):
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE); time.sleep(0.15)
    for _ in range(2):                                   # another scaling: the program changes its own size on the way, so once more
        x, y, w, h = place(win32gui.GetWindowRect(hwnd), displays.of_window(hwnd) or here or there, there)
        win32gui.SetWindowPos(hwnd, 0, x, y, w, h, win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE)
        time.sleep(0.25)
    if full:
        win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE); time.sleep(0.2)
    now = displays.of_window(hwnd)
    if not now or now.id != there.id:
        raise ToolError(f"'{name}' did not go to that screen.")
    return f"Moved '{name}' to screen {displays.number(there)}."
