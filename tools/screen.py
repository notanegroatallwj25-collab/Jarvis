"""Seeing and controlling the screen. Control needs your approval once per task."""
import asyncio, ctypes, ctypes.wintypes as wt, difflib, math, re, subprocess, threading, time
from core import displays                       # (before pyautogui: the first one that asks decides how Windows counts pixels)
import pyautogui, win32api, win32clipboard, win32con, win32gui
from PIL import ImageChops, ImageGrab, ImageStat
from core import anticheat, seen, voice
from core import permissions
from core.permissions import CONFIRM
from core.tool_registry import running, tool, ToolError

pyautogui.PAUSE = 0.01
S = lambda d: {"type": "string", "description": d}
N = {"type": "number"}
XY = {"x": N, "y": N}
CONTROL = dict(risk=CONFIRM, group="screen", screen=True)

def _go():
    """Right before every click and key. A tool that was stopped goes on in its thread: it must see the stop of ITS task (a new task has a new, clean one)."""
    mine = getattr(running, "cancel", None)
    if voice.check_stop() or mine is not None and mine.is_set():
        raise ToolError("stopped by the user")


def real_move(x, y):
    _go()                                       # 'stop' takes the mouse back at once, even mid-movement
    try:
        pyautogui.failSafeCheck()               # mouse in a corner = emergency stop
    except pyautogui.FailSafeException:
        voice.request_stop("mouse moved to a screen corner"); raise
    ctypes.windll.user32.SetCursorPos(int(round(x)), int(round(y)))

def to_screen(x, y):
    return displays.to_pixel(x, y)

def densify(points, step=4):
    out = [points[0]]
    for (x1, y1), (x2, y2) in zip(points, points[1:]):
        n = max(1, int(math.hypot(x2 - x1, y2 - y1) / step))
        out += [(x1 + (x2 - x1) * i / n, y1 + (y2 - y1) * i / n) for i in range(1, n + 1)]
    return out

# ---- mouse input. On his PC Windows refuses simulated mouse events (most likely Riot Vanguard, Valorant's anti-cheat,
# which runs all the time). Keys still work and the pointer can still be placed. So when simulated mouse input is
# blocked, a click is sent straight to the window under the pointer as a window message instead. Never in games.
class _MI(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("data", wt.DWORD), ("flags", wt.DWORD), ("time", wt.DWORD),
                ("extra", ctypes.c_size_t)]


class _MouseInput(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("mi", _MI)]


_user32 = ctypes.windll.user32
_user32.SendInput.argtypes = [wt.UINT, ctypes.c_void_p, ctypes.c_int]
_user32.WindowFromPoint.argtypes = [wt.POINT]
_user32.WindowFromPoint.restype = wt.HWND
_block_checked = [0.0, False]


def mouse_blocked():
    """True if Windows refuses simulated mouse events right now (checked with a harmless zero-distance move)."""
    if time.time() - _block_checked[0] < 30:
        return _block_checked[1]
    m = _MouseInput(0, _MI(0, 0, 0, 0x0001, 0, 0))
    blocked = _user32.SendInput(1, ctypes.byref(m), ctypes.sizeof(m)) == 0
    if blocked and not _block_checked[1]:
        print("   [Windows is blocking simulated mouse input: clicking through window messages instead]")
    _block_checked[0], _block_checked[1] = time.time(), blocked
    return blocked


def _in_game(sx, sy):
    try:
        return anticheat.game_of(_user32.WindowFromPoint(wt.POINT(int(sx), int(sy)))).lower() or None
    except Exception:
        return next((g for g in GAMES if g in _front_title().lower()), None)


def _no_game_messages(sx, sy):
    game = _in_game(sx, sy)
    if game:
        raise ToolError(f"Windows is blocking simulated mouse clicks on this PC (most likely Riot Vanguard, the "
                        f"anti-cheat), so I can't click inside {game.title()}. I won't try to get around an anti-cheat: "
                        "tell him honestly that he needs to click this himself.")


def _window_at(sx, sy):
    """The window under the point and the point in that window's own coordinates."""
    hwnd = _user32.WindowFromPoint(wt.POINT(int(sx), int(sy)))
    if not hwnd:
        raise ToolError("There is no window at that spot.")
    cx, cy = win32gui.ScreenToClient(hwnd, (int(sx), int(sy)))
    return hwnd, win32api.MAKELONG(cx & 0xFFFF, cy & 0xFFFF)


def _uia_click(sx, sy, right=False, double=False):
    """Press the control under the point through Windows accessibility (what screen readers use): no mouse
    needed. Returns how it was done, or None if there is nothing there that can be pressed this way."""
    if right:
        return None
    try:
        import uiautomation as auto
        c = auto.ControlFromPoint(int(sx), int(sy))
    except Exception:
        return None
    for _ in range(4):
        if not c or c.ControlTypeName in ("PaneControl", "WindowControl") and not c.Name:
            break
        try:
            if c.GetPattern(auto.PatternId.InvokePattern):
                c.GetInvokePattern().Invoke(); return f"pressed '{c.Name}'"
            if c.GetPattern(auto.PatternId.SelectionItemPattern):
                c.GetSelectionItemPattern().Select(); return f"selected '{c.Name}'"
            if c.GetPattern(auto.PatternId.TogglePattern):
                c.GetTogglePattern().Toggle(); return f"toggled '{c.Name}'"
            if c.GetPattern(auto.PatternId.ExpandCollapsePattern):
                p = c.GetExpandCollapsePattern()
                (p.Collapse() if p.ExpandCollapseState == 1 else p.Expand()); return f"opened/closed '{c.Name}'"
            if c.GetPattern(auto.PatternId.LegacyIAccessiblePattern):
                lp = c.GetLegacyIAccessiblePattern()
                if lp.DefaultAction and c.ControlTypeName not in ("ListControl", "PaneControl", "WindowControl"):
                    lp.DoDefaultAction(); return f"{lp.DefaultAction.lower()} '{c.Name}'"
        except Exception as e:
            if not refused(e):                           # perhaps it was pressed: never press something else as well
                return f"tried '{c.Name}' (Windows gave no clear answer)"
        c = c.GetParentControl()
    return None


def refused(e):
    """Windows says for sure that nothing was done (not there, greyed out, not supported). Every other error, such as a timeout, may come after it was pressed."""
    code = getattr(e, "hresult", None)
    if code is None and getattr(e, "args", None) and isinstance(e.args[0], int):
        code = e.args[0]
    return not isinstance(code, int) or code & 0xFFFFFFFF in (0x80040200, 0x80040201, 0x80040204, 0x80004002, 0x80004001, 0x80131509)


def _own_window(sx, sy):
    try:
        import os, win32process
        top = win32gui.GetAncestor(_user32.WindowFromPoint(wt.POINT(int(sx), int(sy))), 2)
        return win32process.GetWindowThreadProcessId(top)[1] == os.getpid()
    except Exception:
        return False


def _blocked_click(sx, sy, right=False, double=False):
    """Simulated mouse input is blocked: click another way. Returns a short note on how it was done."""
    from core import events
    if _own_window(sx, sy) and events.gui_clicker and events.gui_clicker(sx, sy, right, double):
        return "inside Jarvis's own window"
    _no_game_messages(sx, sy)
    how = _uia_click(sx, sy, right, double)
    if how:
        return "through Windows accessibility: " + how
    _message_click(sx, sy, right, double)
    return "as a window message"


def _message_click(sx, sy, right=False, double=False):
    _no_game_messages(sx, sy)
    hwnd, lp = _window_at(sx, sy)
    top = win32gui.GetAncestor(hwnd, 2)
    try:
        win32gui.SetForegroundWindow(top)
    except Exception:
        pass
    if right:
        down, up, flag, dbl = win32con.WM_RBUTTONDOWN, win32con.WM_RBUTTONUP, win32con.MK_RBUTTON, win32con.WM_RBUTTONDBLCLK
    else:
        down, up, flag, dbl = win32con.WM_LBUTTONDOWN, win32con.WM_LBUTTONUP, win32con.MK_LBUTTON, win32con.WM_LBUTTONDBLCLK
    win32gui.PostMessage(hwnd, win32con.WM_MOUSEMOVE, 0, lp); time.sleep(0.03)
    win32gui.PostMessage(hwnd, down, flag, lp); time.sleep(0.05)
    win32gui.PostMessage(hwnd, up, 0, lp)
    if double:
        time.sleep(0.05)
        win32gui.PostMessage(hwnd, dbl, flag, lp); time.sleep(0.05)
        win32gui.PostMessage(hwnd, up, 0, lp)


def stroke(points):
    pts = densify(points)
    _game_rules(*pts[0])
    real_move(*pts[0]); time.sleep(0.1)
    if mouse_blocked():
        _no_game_messages(*pts[0])
        hwnd, lp = _window_at(*pts[0])
        win32gui.PostMessage(hwnd, win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, lp)
        try:
            for x, y in pts[1:]:
                real_move(x, y)
                cx, cy = win32gui.ScreenToClient(hwnd, (int(x), int(y)))
                win32gui.PostMessage(hwnd, win32con.WM_MOUSEMOVE, win32con.MK_LBUTTON, win32api.MAKELONG(cx & 0xFFFF, cy & 0xFFFF))
                time.sleep(0.004)
        finally:
            cx, cy = win32gui.ScreenToClient(hwnd, tuple(int(v) for v in win32api.GetCursorPos()))
            win32gui.PostMessage(hwnd, win32con.WM_LBUTTONUP, 0, win32api.MAKELONG(cx & 0xFFFF, cy & 0xFFFF))
        time.sleep(0.1)
        return
    win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0); time.sleep(0.05)
    try:
        for x, y in pts[1:]:
            real_move(x, y); time.sleep(0.004)
    finally:
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0)
    time.sleep(0.1)


def glide(sx, sy, seconds=0.25):
    """Move the pointer there in small visible steps (not one jump), so you can see it move."""
    try:
        cx, cy = win32api.GetCursorPos()
    except Exception:
        cx, cy = sx, sy
    steps = max(8, min(30, int(math.hypot(sx - cx, sy - cy) / 35)))
    for i in range(1, steps + 1):
        f = i / steps
        f = f * f * (3 - 2 * f)                     # ease in and out
        real_move(cx + (sx - cx) * f, cy + (sy - cy) * f)
        time.sleep(seconds / steps)


def _settled(before_all, before_near, box, limit=1.1, still=0.3, area=None):
    """Waits until the click showed something AND the picture stands still again, at most as long as the fixed wait before."""
    start = time.time()
    last, since = None, start
    while time.time() - start < limit:
        time.sleep(0.05)
        now = _snap(area), _snap(box)
        if last is None or _diff(last[0], now[0]) > 0.2 or _diff(last[1], now[1]) > 0.2:
            since = time.time()
        last = now
        if time.time() - since >= still and (_diff(before_near, now[1]) >= 1.5 or _diff(before_all, now[0]) >= 0.8):
            return


def _root(sx, sy):
    try:
        return win32gui.GetAncestor(_user32.WindowFromPoint(wt.POINT(int(round(sx)), int(round(sy)))), 2)
    except Exception:
        return 0


def _still_there(sx, sy, root):
    """The last look, with the mouse already there: a window that popped up on the way, or a hand on the mouse, means no click."""
    x, y = win32api.GetCursorPos()
    if abs(x - sx) > 3 or abs(y - sy) > 3:
        raise ToolError("nothing was clicked: the mouse was moved away from there, most likely by him. Look at the screen before you try again.")
    now = _root(sx, sy)
    if not root or not now or now == root:
        return
    import win32process
    owner = lambda h: win32process.GetWindowThreadProcessId(h)[1]
    if owner(now) == owner(root) and win32gui.GetClassName(now) != "#32770":
        return                                           # its own small window (a hint, a list), no question
    raise ToolError(f"nothing was clicked: the window '{win32gui.GetWindowText(now)[:60]}' came over that spot at the last moment. Look at the screen: deal with it first, or give the position again.")


_menu_words = threading.local()                       # .text: the words click_text found, for the rules of games with an anti-cheat


def _game_rules(sx, sy):
    """Games with an anti-cheat: only words in menus, never a match. Checked at the last place before the mouse, so no tool gets past it."""
    game = anticheat.game_of(_root(sx, sy)) if _root(sx, sy) else ""
    if game:
        no = anticheat.click(game, getattr(_menu_words, "text", ""), _screen_texts() or ())
        if no:
            raise ToolError(no)


def mouse_click(x, y, right=False, double=False, wait=0.6):
    sx, sy = to_screen(x, y)
    _game_rules(sx, sy)
    root = _root(sx, sy)
    glide(sx, sy); time.sleep(0.12)
    _still_there(sx, sy, root)
    if mouse_blocked():
        how = _blocked_click(sx, sy, right=right, double=double)
        print(f"   [clicked {how}]")
        time.sleep(wait)
        return how
    down, up = ((win32con.MOUSEEVENTF_RIGHTDOWN, win32con.MOUSEEVENTF_RIGHTUP) if right
                else (win32con.MOUSEEVENTF_LEFTDOWN, win32con.MOUSEEVENTF_LEFTUP))
    for _ in range(2 if double else 1):
        _go()
        win32api.mouse_event(down, 0, 0)
        try:
            time.sleep(0.02)
        finally:
            win32api.mouse_event(up, 0, 0)               # let go, whatever happens
        time.sleep(0.08)
    time.sleep(wait)

_clip = {"his": None, "number": 0}                      # the text he had copied, and the clipboard's number after mine was put in


def _open_clipboard():
    for _ in range(10):
        try:
            win32clipboard.OpenClipboard(); return
        except Exception:                                # another program has it for a moment
            time.sleep(0.05)
    raise ToolError("Windows did not let me use the clipboard (another program holds it), so nothing was typed. Try again.")


def _give_back(number):
    """What he had copied is there again, unless something new was copied since."""
    time.sleep(1.5)                                      # slow programs read the clipboard only now
    try:
        if _clip["number"] != number or win32clipboard.GetClipboardSequenceNumber() != number or _clip["his"] is None:
            return
        _open_clipboard()
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardText(_clip["his"], win32clipboard.CF_UNICODETEXT)
        finally:
            win32clipboard.CloseClipboard()
        _clip["his"] = None
    except Exception:
        pass


def paste(text, before=0.3):
    _go()
    _open_clipboard()
    try:
        if win32clipboard.GetClipboardSequenceNumber() != _clip["number"] or _clip["his"] is None:       # (else my own text of a moment ago is in it)
            try:
                _clip["his"] = win32clipboard.GetClipboardData(win32clipboard.CF_UNICODETEXT)
            except Exception:
                _clip["his"] = None                      # empty, a picture or files: only text can be put back
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardText(text, win32clipboard.CF_UNICODETEXT)
    finally:
        win32clipboard.CloseClipboard()
    number = _clip["number"] = win32clipboard.GetClipboardSequenceNumber()
    time.sleep(before); _go()
    if anticheat.front():                                # the last moment: whoever called this, and whatever came to the front
        raise ToolError(anticheat.other(anticheat.front(), "Typing"))
    hotkey(["ctrl", "v"]); time.sleep(before)            # (not pyautogui: with Windows set to Arabic it does not know "v" and silently pressed nothing, 26 Dec)
    if _clip["his"] is not None:
        threading.Thread(target=_give_back, args=(number,), daemon=True, name="clipboard").start()

@tool("look_at_screen", "Get a screenshot of the screen right now. With several monitors it shows the one with the window in front; screen picks another one.",
      {"screen": S("optional, only with several monitors: 1 (main), 2, left, right, other")}, required=[], screen=True, vision=True)
def look_at_screen(screen=""):
    from core import events
    if str(screen or "").strip():
        try:
            displays.want(displays.find(screen))
        except LookupError as e:
            raise ToolError(f"{e}. Connected: {'; '.join(displays.describe())}.")
    events.looked_at = events.task_text
    return f"Screenshot attached{displays.called(displays.choose())}."


@tool("zoom_screen", "Enlarge a part of the LATEST screenshot to read small text or hit a small button exactly. x,y = the middle of the part (0-1000 scale of the latest "
      "screenshot). You get the enlarged part as the next picture; positions you then give to click, double_click, right_click or drag are positions IN that enlarged picture.",
      {**XY, "width": {"type": "number", "description": "how wide the part is, in thousandths of the screen (60 to 700, default 250)"}},
      required=["x", "y"], screen=True, vision=True)
def zoom_screen(x, y, width=250):
    try:
        x0, y0, x1, y1 = seen.zoom(x, y, width)
    except LookupError as e:
        raise ToolError(str(e))
    return f"Enlarged part attached: {x0 * 1000:.0f},{y0 * 1000:.0f} to {x1 * 1000:.0f},{y1 * 1000:.0f} of the whole screen."


def _position(x, y):
    """The brain's position on the whole screen. Refused once when that spot changed since the picture it looked at."""
    try:
        x, y = float(x), float(y)
    except (TypeError, ValueError):
        raise ToolError("x and y must be numbers from 0 to 1000.")
    if not (0 <= x <= 1000 and 0 <= y <= 1000):
        raise ToolError(f"{x:g},{y:g} is outside the screen: x and y go from 0 to 1000.")
    x, y = seen.to_full(x, y)
    m = seen.screen()
    if not _inside(_own_rects(), *(displays.to_pixel(x, y, m) if m else to_screen(x, y))):      # (his own window over that spot steps aside first: that is a change he makes himself)
        old = seen.stale(x, y, lambda box: displays.grab(displays.box_on(box, m) if m else box))
        if old:
            raise ToolError(f"nothing was clicked: {old}. Look at the new screenshot and give the position again.")
    if m:
        displays.use(m)                                  # the position belongs to the screen in that picture, wherever the window in front is now
    return x, y

# ---------------------------------------------------------------- did the click do anything?
_task_ref, _dead_spots, _dead_windows = None, {}, {}
GAMES = ("valorant", "league of legends", "fortnite", "apex legends", "call of duty", "counter-strike",
         "rainbow six", "overwatch", "pubg", "rocket league")     # games whose anti-cheat may ignore program clicks


def _own_rects():
    """Screen rectangles of Jarvis's own visible windows."""
    import os, win32process
    out = []
    def each(h, _):
        try:
            if win32gui.IsWindowVisible(h) and not win32gui.IsIconic(h) and \
                    win32process.GetWindowThreadProcessId(h)[1] == os.getpid():
                l, t, r, b = win32gui.GetWindowRect(h)
                if r - l > 200 and b - t > 150:          # the main window, not the small orb
                    out.append((l, t, r, b))
        except Exception:
            pass
        return True
    try:
        win32gui.EnumWindows(each, None)
    except Exception:
        pass
    return out


def _about_jarvis():
    from core import events
    return bool(re.search(r"(?i)\bjarvis\b.*\b(tab|window|button|settings|chat|activity|memory|plan)|"
                          r"\b(tab|window|button|settings|chat|activity|memory|plan)\b.*\bjarvis\b|"
                          r"\b(activity|chat|memory|settings|tools|plan) tab\b", events.task_text or ""))


def _inside(rects, x, y):
    return any(l <= x < r and t <= y < b for l, t, r, b in rects)


def _step_aside():
    """Working in another app: hide Jarvis's big window so it can't catch the clicks or the text search."""
    from core import events
    if _about_jarvis() or not _own_rects() or not events.gui_hide:
        return False
    events.gui_hide()
    for _ in range(20):
        time.sleep(0.05)
        if not _own_rects():
            break
    time.sleep(0.25)
    return True


def _front_title():
    try:
        return win32gui.GetWindowText(win32gui.GetForegroundWindow()) or ""
    except Exception:
        return ""


_places = {}                                         # text line -> where it was last read, in desktop pixels


def _screen_texts():
    """The set of text lines on screen now (lower case), or None if OCR is not available."""
    try:
        m, lines = displays.active(), _ocr("")
        _places.clear()
        for t, x0, y0, x1, y1, *_ in lines:
            _places.setdefault(re.sub(r"\s+", " ", t.strip()), []).append((m.x + (x0 + x1) / 2, m.y + (y0 + y1) / 2))
        return {re.sub(r"\s+", " ", t.strip()) for t, *_ in lines if len(t.strip()) >= 2}
    except Exception:
        return None


def _texts_in(texts, area, places):
    """Only the lines inside this window (a line whose place is not known counts)."""
    return texts if texts is None or not area else {t for t in texts if t not in places or any(_inside([area], *p) for p in places[t])}


def _click_area(sx, sy):
    """The window under this spot, as far as it is on this screen; None = look at the whole screen (desktop, taskbar, unknown).
    A film or a terminal beside it moves all the time, and that made a dead button look as if it had worked (26 Dec)."""
    try:
        root = _root(sx, sy)
        if not root or win32gui.GetClassName(root) in ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
            return None
        m = displays.active()
        l, t, r, b = win32gui.GetWindowRect(root)
        area = max(m.x, l), max(m.y, t), min(m.x + m.w, r), min(m.y + m.h, b)
        return area if area[2] - area[0] >= 40 and area[3] - area[1] >= 40 else None
    except Exception:
        return None


def _windows_now():
    out = set()

    def one(h, _):
        try:
            if win32gui.IsWindowVisible(h):
                l, t, r, b = win32gui.GetWindowRect(h)
                if r - l > 8 and b - t > 8:
                    out.add(h)
        except Exception:
            pass
        return True
    try:
        win32gui.EnumWindows(one, None)
    except Exception:
        pass
    return out


def _words_only(t):
    return re.sub(r"[\W\d_]+", "", t.lower())


def _snap(box=None):
    img = displays.grab(box).convert("L")
    img.thumbnail((240, 240))
    return img


def _diff(a, b):
    try:
        return ImageStat.Stat(ImageChops.difference(a, b)).mean[0]
    except Exception:
        return 99.0


def _around(sx, sy, w=360, h=220):
    m = displays.active()
    x0, y0 = max(m.x, int(sx - w / 2)), max(m.y, int(sy - h / 2))
    return (x0, y0, min(m.x + m.w, x0 + w), min(m.y + m.h, y0 + h))


def _spot_key(x, y):
    global _task_ref, _dead_spots, _dead_windows
    if _task_ref is not voice.interrupted:          # a new task starts with a clean list
        _task_ref, _dead_spots, _dead_windows = voice.interrupted, {}, {}
    return (round(float(x) / 25), round(float(y) / 25))


def _checked_click(x, y, right=False, double=False, label=None):
    """Click, then check whether it really did something: the screen is compared before and after (allowing for
    animations that move on their own, like a game lobby), and the text on screen is read again so the brain knows
    what appeared. Clicks on a spot or in a game that does not react are refused instead of repeated."""
    key = _spot_key(x, y)
    title = _front_title()
    game = next((g for g in GAMES if g in title.lower()), None)
    if _dead_windows.get(title, 0) >= (2 if game else 3):
        raise ToolError(f"Stop: {title or 'this window'} has not reacted to any of my last clicks. "
                        + ("Its anti-cheat most likely ignores clicks from programs. " if game else "")
                        + "Do not click again: tell him honestly that you can't control it and that he needs to "
                          "click it himself.")
    if _dead_spots.get(key, 0) >= 2:
        raise ToolError(f"I already clicked near {x},{y} twice and nothing happened. Do not click there again: use "
                        "click_text with the button's words, read_screen_text, or tell him it does not respond.")
    sx, sy = to_screen(x, y)
    if _inside(_own_rects(), sx, sy):
        if permissions._question:
            raise ToolError("A permission question is open in Jarvis's own window: only he answers that. Nothing was clicked.")
        _step_aside()                                    # Jarvis's window was covering the spot: it steps aside
    box = _around(sx, sy)
    area, open_before, screen_before = _click_area(sx, sy), _windows_now(), _snap()
    looks = []                                           # three looks before clicking = how much moves by itself
    for i in range(3):
        if i:
            time.sleep(0.12)
        looks.append((_snap(area), _snap(box)))
    before_all, before_near = looks[-1]
    noise_all = max(_diff(a[0], b[0]) for a, b in zip(looks, looks[1:]))
    noise_near = max(_diff(a[1], b[1]) for a, b in zip(looks, looks[1:]))
    texts_before = _screen_texts()
    places_before = dict(_places)
    front = seen._front()[0]
    how = mouse_click(x, y, right=right, double=double, wait=0)
    if noise_all > 1.0 or noise_near > 1.0:
        time.sleep(1.1)                                  # it moves by itself: no way to see when it is done
    else:
        _settled(before_all, before_near, box, area=area)
    if area and _windows_now() - open_before:            # a menu or a dialog opened, perhaps beside the window: the whole screen counts
        area, before_all = None, screen_before
    after_all, after_near = _snap(area), _snap(box)
    came = seen._front()[0]
    came = came if came and came != front else 0         # a window opened or came to the front, perhaps on another screen
    texts_after = _screen_texts() if texts_before is not None else None
    texts_before, texts_after = _texts_in(texts_before, area, places_before), _texts_in(texts_after, area, _places)
    near, whole = _diff(before_near, after_near), _diff(before_all, after_all)
    new, gone = [], []
    have_text = texts_before is not None and texts_after is not None
    if have_text:
        wb = {_words_only(t) for t in texts_before}
        wa = {_words_only(t) for t in texts_after}
        new = [t for t in texts_after if len(_words_only(t)) >= 3 and _words_only(t) not in wb]
        gone = [t for t in texts_before if len(_words_only(t)) >= 3 and _words_only(t) not in wa]
    text_changed = len(new) + len(gone) >= 2
    animated = noise_all > 1.0 or noise_near > 1.0
    if not animated:
        pix_changed = near >= 1.5 or whole >= 0.8
    elif have_text:                                      # moving background: trust the words on screen
        pix_changed = near > max(8.0, noise_near * 4 + 3)
    else:
        pix_changed = near > max(3.0, noise_near * 3 + 2) or whole > max(2.5, noise_all * 3 + 1.5)
    what = label or f"{x:g},{y:g}"
    kind = "Right-clicked" if right else "Double-clicked" if double else "Clicked"
    if not (pix_changed or text_changed or came):
        _dead_spots[key] = _dead_spots.get(key, 0) + 1
        _dead_windows[title] = _dead_windows.get(title, 0) + 1
        if game and _dead_windows[title] >= 2:
            return (f"Error: nothing changed after clicking {what}, and {game.title()} has now ignored my clicks "
                    "twice. Its anti-cheat most likely blocks clicks from programs. Stop clicking: tell him honestly "
                    "that you can't press buttons in this game, and what he should click himself.")
        return (f"Error: nothing changed on screen after clicking {what}. Wrong spot, or this app/game ignores "
                "simulated clicks (games with anti-cheat often do). Look again before trying anything else.")
    _dead_spots.pop(key, None)
    _dead_windows.pop(title, None)
    out = f"{kind} {what}" + (f" ({how})" if how else "") + ". The screen changed."
    if came:
        there = displays.of_window(came)
        out += f" In front now: '{win32gui.GetWindowText(came)[:60]}'{displays.called(there) if there and there.id != displays.active().id else ''}."
    if new:
        out += " New text on screen now: " + " | ".join(new[:25]) + "."
    if gone:
        out += " No longer shown: " + " | ".join(gone[:10]) + "."
    return out + " Use this to decide the next step (e.g. after opening a menu, click the option you need in it)."


@tool("click", "Left-click at x,y (0-1000 scale of the latest screenshot). Prefer click_text when the target has "
      "words on it. Tells you whether the screen changed.", XY, vision=True, **CONTROL)
def click(x, y):
    return _checked_click(*_position(x, y))

@tool("double_click", "Double-click at x,y (0-1000 scale).", XY, vision=True, **CONTROL)
def double_click(x, y):
    return _checked_click(*_position(x, y), double=True)

@tool("right_click", "Right-click at x,y (0-1000 scale).", XY, vision=True, **CONTROL)
def right_click(x, y):
    return _checked_click(*_position(x, y), right=True)


# ---------------------------------------------------------------- reading text on the screen (Windows OCR)
def _ocr(lang_hint="", img=None):
    """[(text, x0, y0, x1, y1)] for every line on screen, in screen pixels. Uses Windows' built-in OCR."""
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.graphics.imaging import SoftwareBitmap, BitmapPixelFormat, BitmapAlphaMode
    from winrt.windows.storage.streams import DataWriter
    from winrt.windows.globalization import Language
    img = (img or displays.grab()).convert("RGBA")

    async def run():
        w = DataWriter()
        w.write_bytes(img.tobytes("raw", "BGRA"))
        bmp = SoftwareBitmap.create_copy_from_buffer(w.detach_buffer(), BitmapPixelFormat.BGRA8, img.width, img.height,
                                                     BitmapAlphaMode.PREMULTIPLIED)
        eng = (OcrEngine.try_create_from_language(Language("ar-SA")) if lang_hint == "ar" else None) or \
            OcrEngine.try_create_from_language(Language("en-US")) or OcrEngine.try_create_from_user_profile_languages()
        return await eng.recognize_async(bmp)
    res = asyncio.run(run())
    out = []
    for line in res.lines:
        ws = list(line.words)
        if not ws:
            continue
        xs = [w.bounding_rect.x for w in ws] + [w.bounding_rect.x + w.bounding_rect.width for w in ws]
        ys = [w.bounding_rect.y for w in ws] + [w.bounding_rect.y + w.bounding_rect.height for w in ws]
        out.append((line.text, min(xs), min(ys), max(xs), max(ys), ws))
    return out


def _to1000(px, py):
    return displays.to_1000(px, py)


def same_numbers(want, shown):
    """'26.1' must never click '26.4.1' (that cost him a whole Minecraft portal on 24 Dec): every number asked for has to be
    there exactly. Words may still be a little different, because reading the screen makes small mistakes."""
    numbers = lambda s: re.findall(r"\d+(?:[.,:]\d+)*", s or "")
    have = numbers(shown)
    return all(n in have for n in numbers(want))


_twins = [0]                                          # how many places had exactly the words of the last search
_SERIOUS = re.compile(r"(?i)\b(?:delete|remove|erase|discard|send|submit|post|publish|buy|pay|order|purchase|block|leave|uninstall|reset|format|confirm|log ?out|sign ?out)\b|حذف|احذف|إرسال|ارسال|شراء|دفع|نشر|تأكيد")


def _find_text(target, lang_hint="", img=None):
    """Best place on screen whose text matches target: (score, cx, cy, shown text) in pixels of the whole desktop (of the picture, when one is given), or None."""
    want = re.sub(r"\s+", " ", target.lower()).strip()
    best, exact = None, []
    m = displays.active() if img is None else None
    ox, oy = (m.x, m.y) if m else (0, 0)
    own = [] if _about_jarvis() else [(l - ox, t - oy, r - ox, b - oy) for l, t, r, b in _own_rects()]
    for text, x0, y0, x1, y1, ws in _ocr(lang_hint, img):
        if own and _inside(own, (x0 + x1) / 2, (y0 + y1) / 2):
            continue                                   # words in Jarvis's own chat log are not the target
        low = text.lower()
        if not same_numbers(want, low):
            continue
        if want in low:                               # the words inside a longer line: box only those words
            words = want.split()
            for i in range(len(ws)):
                chunk = " ".join(w.text.lower() for w in ws[i:i + len(words)])
                if difflib.SequenceMatcher(None, chunk, want).ratio() > 0.8:
                    sel = ws[i:i + len(words)]
                    bx0 = min(w.bounding_rect.x for w in sel); bx1 = max(w.bounding_rect.x + w.bounding_rect.width for w in sel)
                    by0 = min(w.bounding_rect.y for w in sel); by1 = max(w.bounding_rect.y + w.bounding_rect.height for w in sel)
                    cand = (1.0 + (1 if low.strip() == want else 0), (bx0 + bx1) / 2, (by0 + by1) / 2, text)
                    break
            else:
                cand = (0.95, (x0 + x1) / 2, (y0 + y1) / 2, text)
        else:
            r = difflib.SequenceMatcher(None, low, want).ratio()
            if r < 0.75:
                continue
            cand = (r, (x0 + x1) / 2, (y0 + y1) / 2, text)
        if low.strip() == want:
            exact.append(cand[1:3])
        if not best or cand[0] > best[0]:
            best = cand
    _twins[0] = len(exact)
    return best and (best[0], best[1] + ox, best[2] + oy, best[3])


def _find_uia(target):
    """Look for a button/link/tab named like target in the window in front (normal Windows apps, not games)."""
    try:
        import uiautomation as auto
    except Exception:
        return None
    want = target.lower().strip()
    found = []
    deadline = time.time() + 2.5

    def walk(ctrl, depth):
        if depth > 14 or time.time() > deadline or len(found) > 40:
            return
        for child in ctrl.GetChildren():
            try:
                name = (child.Name or "").strip()
                if name and child.IsEnabled and not child.IsOffscreen:
                    r = difflib.SequenceMatcher(None, name.lower(), want).ratio() if same_numbers(want, name) else 0
                    if r > 0.75 or (r and want in name.lower() and len(name) < len(want) + 25):
                        rc = child.BoundingRectangle
                        if rc.width() > 0 and rc.height() > 0:
                            found.append((r + (0.2 if child.ControlTypeName in ("ButtonControl", "HyperlinkControl",
                                         "TabItemControl", "ListItemControl", "MenuItemControl") else 0),
                                          (rc.left + rc.right) / 2, (rc.top + rc.bottom) / 2, name))
            except Exception:
                continue
            walk(child, depth + 1)
    try:
        with auto.UIAutomationInitializerInThread():
            walk(auto.ControlFromHandle(win32gui.GetForegroundWindow()), 0)
    except Exception:
        return None
    return max(found) if found else None


@tool("read_screen_text", "Read all text visible on the screen with its position (0-1000 scale), using Windows OCR. "
      "Use it to find exactly where a button or label is before clicking.", screen=True, untrusted=True)
def read_screen_text():
    here = displays.called(displays.choose())
    lines = _ocr()
    if not lines:
        return "No readable text on the screen (the screen may be black, e.g. a fullscreen game that blocks capture)."
    out = []
    for text, x0, y0, x1, y1, _ in lines[:150]:
        m = displays.active()
        out.append(f"'{text}' at {(x0 + x1) / 2 / m.w * 1000:.0f},{(y0 + y1) / 2 / m.h * 1000:.0f}")
    return f"Text on screen{here}: " + "; ".join(out)


def _quick_click(a, r, lang):
    """'Click Next' and nothing more, and the screen reacted: done, no second look by the brain."""
    from core import events, instant
    asked = instant.plain(getattr(events, "task_text", "") or "")
    if "The screen changed" not in r or not re.fullmatch(r"(?i)(?:click|press|hit|tap)(?: on)? .{1,40}|(?:اضغط|إضغط|اكبس|انقر)(?: على)? .{1,40}", asked) \
            or re.search(r"(?i)\b(?:until|till|every|each|all|times|twice|keep|again|if|when|tell|what|and|then|to)\b|كل|حتى|مرات", asked):
        return None
    return "ضغطت عليه." if lang == "ar" else "Clicked, sir."


def _sentence(text, line):
    """Is the word only a part of a longer line, not the button itself?"""
    plain = lambda t: re.sub(r"[^\w\u0600-\u06FF]+", " ", t).strip().lower()
    return len(plain(line)) > len(plain(text)) + 14


def _likely(text, found):
    """The places that are most likely the button: in the window in front rather than elsewhere, the word itself rather than a sentence with it.
    (26 Dec: 'Delete' on the right was clicked in a notification that said '... from the map, and delete'.) found: [(line, x, y)]"""
    buttons = [c for c in found if not _sentence(text, c[0])]
    if not buttons and _SERIOUS.search(text):
        return []
    found = buttons or found
    try:
        rect = win32gui.GetWindowRect(win32gui.GetForegroundWindow())
    except Exception:
        return found
    return [c for c in found if _inside([rect], c[1], c[2])] or found


@tool("click_text", "Click the button, link, tab or menu item whose words are shown on screen, e.g. 'PLAY', "
      "'Swiftplay', 'Videos', 'Sign in'. Finds it with Windows OCR and the app's own button list, so it is much more "
      "accurate than guessing coordinates. Tells you whether the screen changed.",
      {"text": S("the words on the button, as they appear"),
       "occurrence": {"type": "string", "enum": ["best", "top", "bottom", "left", "right"],
                      "description": "which one if the words appear several times (default best match)"}},
      required=["text"], quick=_quick_click, **CONTROL)   # works by reading the screen's words: no seeing brain needed
def click_text(text, occurrence="best"):
    _step_aside()
    lang = "ar" if re.search(r"[\u0600-\u06FF]", text) else ""
    m = displays.choose()
    hit = _find_uia(text)
    if not hit or hit[0] < 0.9:
        o = _find_text(text, lang)
        if o and (not hit or o[0] >= hit[0]):
            hit = o
    if occurrence != "best":
        cands = [(t, (x0 + x1) / 2 + m.x, (y0 + y1) / 2 + m.y) for t, x0, y0, x1, y1, _ in _ocr(lang) if text.lower() in t.lower() and same_numbers(text, t)]
        cands = _likely(text, cands)
        if cands:
            pick = {"top": min(cands, key=lambda c: c[2]), "bottom": max(cands, key=lambda c: c[2]),
                    "left": min(cands, key=lambda c: c[1]), "right": max(cands, key=lambda c: c[1])}[occurrence]
            hit = (1.0, pick[1], pick[2], pick[0]); _twins[0] = 1
    if not hit:
        time.sleep(0.7)                                  # the window may still have been appearing
        hit = _find_text(text, lang)
    if not hit:                                          # another screen
        for other in displays.screens():
            if other.id != m.id and not hit:
                displays.use(other)
                hit = _find_text(text, lang)
        if not hit:
            displays.use(m)
    if not hit:
        visible = [t for t, *_ in _ocr(lang)][:60]
        raise ToolError(f"I could not find '{text}' on the screen. Text I can see: {' | '.join(visible) or 'none'}")
    if _SERIOUS.search(text) and _sentence(text, hit[3]):
        raise ToolError(f"The only place with '{text}' that I found is inside a sentence ('{hit[3][:80]}'), not a button. Nothing was clicked. Look at the screen or use list_controls.")
    if occurrence == "best" and _SERIOUS.search(text):   # two 'Delete' buttons: which one is not a guess
        if _twins[0] < 2:
            _find_text(text, lang)
        if _twins[0] > 1:
            raise ToolError(f"There are {_twins[0]} '{text}' on the screen, so I clicked none. Say which one with occurrence (top, bottom, left, right), or use list_controls or click at its exact place.")
    displays.use(displays.at(hit[1], hit[2]) or displays.active())
    _menu_words.text = f"{hit[3]} {text}" if text.lower().strip() not in hit[3].lower() else hit[3]
    x, y = _to1000(hit[1], hit[2])                       # (not rounded: a thousandth is 4 pixels on a 4K screen)
    try:
        return _checked_click(x, y, label=f"'{hit[3]}' at {x:.0f},{y:.0f}{displays.called()}")
    finally:
        _menu_words.text = ""


@tool("drag", "Hold the left button and drag from x1,y1 to x2,y2 (0-1000 scale).",
      {"x1": N, "y1": N, "x2": N, "y2": N}, vision=True, **CONTROL)
def drag(x1, y1, x2, y2):
    a, b = _position(x1, y1), _position(x2, y2)         # (where it is let go counts as much: a file dropped on the wrong folder)
    before = _snap()
    stroke([to_screen(*a), to_screen(*b)])
    time.sleep(0.3)
    return "Dragged." + ("" if _diff(before, _snap()) > 0.3 else " But nothing on the screen looks different: check before you say it worked.")

@tool("scroll", "Scroll the window under the mouse.", {"direction": {"type": "string", "enum": ["up", "down"]}}, **CONTROL)
def scroll(direction):
    delta = -600 if direction == "down" else 600
    m = displays.choose()
    front = seen._front()[0]
    x, y = win32api.GetCursorPos()
    if front and _root(x, y) != front and not _own_window(x, y):        # the mouse is over something else: that would have been scrolled
        l, t, r, b = win32gui.GetWindowRect(front)
        cx, cy = min(max((l + r) / 2, m.x + 5), m.x + m.w - 5), min(max((t + b) / 2, m.y + 5), m.y + m.h - 5)
        if _root(cx, cy) == front:
            glide(cx, cy, 0.15)
    _go()
    game = anticheat.front()
    if game and not anticheat.pointer_shown():
        raise ToolError(anticheat.other(game, "Turning the mouse wheel in a match"))
    x, y = win32api.GetCursorPos()
    near = _around(x, y, 260, 200)                       # (a small list is only a speck on the whole screen)
    area = _click_area(x, y)
    before = _snap(area), _snap(near)
    if mouse_blocked():
        x, y = win32api.GetCursorPos()
        _no_game_messages(x, y)
        hwnd = _user32.WindowFromPoint(wt.POINT(x, y))
        for _ in range(5):
            win32gui.PostMessage(hwnd, win32con.WM_MOUSEWHEEL, win32api.MAKELONG(0, (delta // 5) & 0xFFFF),
                                 win32api.MAKELONG(x & 0xFFFF, y & 0xFFFF))
            time.sleep(0.03)
    else:
        pyautogui.scroll(delta)
    time.sleep(0.6)
    if _diff(before[0], _snap(area)) < 0.15 and _diff(before[1], _snap(near)) < 0.6:
        return f"Error: nothing moved when scrolling {direction}: it is already at the end, or the part that scrolls is another one (click in it first)."
    return f"Scrolled {direction}."


@tool("move_mouse", "Move the mouse pointer to x,y (0-1000 scale of the screen: 0,0 top-left, 500,500 centre, "
      "500,0 top middle) without clicking. Use for 'move my mouse to ...'.", XY, **CONTROL)
def move_mouse(x, y):
    game = anticheat.front()
    if game:
        raise ToolError(anticheat.other(game, "Moving the mouse"))
    displays.use(seen.screen() or displays.choose())
    sx, sy = to_screen(min(max(float(x), 0), 1000), min(max(float(y), 0), 1000))
    glide(sx, sy, 0.4)
    nx, ny = win32api.GetCursorPos()
    if abs(nx - sx) > 3 or abs(ny - sy) > 3:
        return f"Error: the pointer did not move there (it is at {nx},{ny})."
    return f"Moved the mouse pointer to {round(float(x))},{round(float(y))}."

_target = (0, -1, False)                              # (window opened or switched to, number of that step, only on an empty page)


def _keys(text):
    """Types letter by letter like a keyboard, whatever keyboard language is on."""
    try:
        text.encode("utf-16-le")
    except UnicodeEncodeError:
        raise ToolError("That text has a broken character in it. Nothing was typed.")
    for ch in text:
        _go()
        raw = ch.encode("utf-16-le")                  # an emoji is two halves for Windows
        units = [int.from_bytes(raw[i:i + 2], "little") for i in range(0, len(raw), 2)]
        for flags in (0x0004, 0x0004 | 0x0002):       # UNICODE, then KEYUP
            for u in units:
                inp = _INPUT(type=1, ki=_KI(0, u, flags, 0, None))
                if not ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp)) and flags == 0x0004:
                    for half in units:                   # let go of what did go down
                        up = _INPUT(type=1, ki=_KI(0, half, 0x0006, 0, None))
                        ctypes.windll.user32.SendInput(1, ctypes.byref(up), ctypes.sizeof(up))
                    raise ToolError("Windows did not accept the keys (a program with administrator rights may be in front). Nothing more was typed.")
        time.sleep(0.03)


def remember_target(hwnd, empty=False):
    global _target
    from core import tool_registry
    _target = hwnd, tool_registry.calls_this_task, empty


def _boxes(auto, hwnd):
    """The big writing area or first text box of a window."""
    stack, end = [auto.ControlFromHandle(hwnd)], time.time() + 1
    while stack and time.time() < end:
        c = stack.pop(0)
        try:
            if c.ControlTypeName in ("DocumentControl", "EditControl") and c.IsEnabled and not c.IsOffscreen:
                return c
            stack += c.GetChildren()
        except Exception:
            continue
    return None


def type_into(hwnd, text, empty=False):
    """Types into exactly this window or not at all. empty: only on an empty page (Notepad opens his last file again: that
    one gets a new page, never extra words)."""
    import uiautomation as auto
    from core import desktop
    from tools import controls
    front = lambda: win32gui.GetForegroundWindow() == hwnd
    game = anticheat.game_of(hwnd)
    if game:
        raise ToolError(anticheat.other(game, "Typing"))
    with auto.UIAutomationInitializerInThread():
        if not front() and not desktop.focus(hwnd):
            raise ToolError("Windows did not let me bring that window to the front, so I typed nothing.")

        def writing():
            """The text box that has the keyboard in this window."""
            try:
                c = auto.GetFocusedControl()
                if front() and c.ControlTypeName in ("DocumentControl", "EditControl", "ComboBoxControl"):
                    return c
            except Exception:
                pass
            return None
        box = desktop.wait_for(writing, 0.6, step=0.05)
        if not box:
            box = _boxes(auto, hwnd)
            if box:
                box.SetFocus()
                box = desktop.wait_for(writing, 0.6, step=0.05)
        if box and controls.is_password(box):
            raise ToolError("That is a password box: he fills it in himself.")
        before = controls.value(box) if box else None
        if empty and before != "":
            hotkey(["ctrl", "n"])
            box = desktop.wait_for(lambda: (lambda c: c if c and controls.value(c) == "" else None)(writing()), 2, step=0.1)
            if not box:
                raise ToolError("I could not get an empty page, and I will not type into a file that has text. Nothing was typed.")
            before = ""
        if not front():
            raise ToolError("Another window came to the front, so I typed nothing.")
        paste(text, 0.05)
        got, after = controls.read_until(box, before, text) if before is not None else ("?", None)
    if got == "different":
        return controls.differs(after)
    if got == "no":
        raise ToolError("The text did not arrive in that window.")
    title = win32gui.GetWindowText(hwnd)
    return f"Typed the text in '{title}'" + (", checked: it is there." if got == "yes" else ". That box gives no text back, so check the screen.")


def _password_box():
    try:
        import uiautomation as auto
        from tools import controls
        with auto.UIAutomationInitializerInThread():
            return controls.is_password(auto.GetFocusedControl(), unsure=False)
    except Exception:
        return False


def _no_password(names):
    """Letters, digits and pasting never go into a password box."""
    held = set(names) & {"ctrl", "alt", "win"}
    if (any(len(k) == 1 or k in ("space", "plus") for k in names) and not held or {"ctrl", "v"} <= set(names)) and _password_box():
        raise ToolError("That is a password box: he fills it in himself. Nothing was typed.")
    if permissions._question and _inside(_own_rects(), *_middle()):
        raise ToolError("A permission question is open in Jarvis's own window: only he answers that. Nothing was pressed.")


def _middle():
    try:
        l, t, r_, b = win32gui.GetWindowRect(win32gui.GetForegroundWindow())
        return (l + r_) // 2, (t + b) // 2
    except Exception:
        return -99999, -99999


def _same_program():
    """Keys go to whatever is in front: not into a window that came up by itself. A window he just opened or switched to is fine."""
    from core import seen, tool_registry
    if _target[0] and _target[1] == tool_registry.calls_this_task - 1:
        return
    why = seen.elsewhere()
    if why:
        raise ToolError(why[0].upper() + why[1:])


@tool("type_text", "Type text into the focused text box or window.", {"text": S("text to type")}, **CONTROL)
def type_text(text):
    """Pastes, then reads the box again: 'typed' used to be said even when no box had the focus."""
    import uiautomation as auto
    from core import tool_registry
    game = anticheat.front()
    if game:
        raise ToolError(anticheat.other(game, "Typing"))
    hwnd, step, empty = _target
    if step == tool_registry.calls_this_task - 1 and win32gui.IsWindow(hwnd):       # right after opening or switching: that window is meant
        return type_into(hwnd, text, empty)
    _same_program()
    from tools import controls
    with auto.UIAutomationInitializerInThread():
        try:
            box = auto.GetFocusedControl()
            if controls.is_password(box, unsure=False):
                raise ToolError("That is a password box: he fills it in himself. Nothing was typed.")
            before = controls.value(box)
            kind = box.ControlTypeName
        except ToolError:
            raise
        except Exception:                                # nothing that can be read: type as before, and say so
            before, kind = None, "EditControl"
        if kind not in ("EditControl", "ComboBoxControl") and (before is None or re.match(r"https?://|about:", before)) and len(text) <= 60 \
                and text.isascii() and text.isprintable():
            _keys(text)                                  # a page or game without a text box ignores pasting (the word game, 24 Dec)
            return "Pressed the letters one by one, because no text box is active. Look at the screen: did they arrive?"
        paste(text)
        got, after = controls.read_until(box, before, text) if before is not None else ("?", None)
    if got == "different":
        return controls.differs(after)
    if got == "no":
        raise ToolError("The text did not arrive: the box in focus did not change. Click the right text box first, then type again.")
    return "Typed the text" + (", checked: it is in the box." if got == "yes" else ". That box gives no text back, so check the screen.")

_FAR = {"up", "down", "left", "right", "home", "end", "pageup", "pagedown", "pgup", "pgdn", "insert", "delete", "win", "winleft", "winright", "apps",
        "altright", "ctrlright", "printscreen", "prtsc", "prntscrn", "divide", "numlock"}      # keys Windows only knows from the number pad by an extra sign


def _code(name):
    """Windows' number for a key, or None. Letters and digits have a fixed one: with an Arabic keyboard 'c' was unknown and ctrl+c did nothing."""
    if len(name) == 1 and name.isascii() and name.isalnum():
        return ord(name.upper())
    c = pyautogui.platformModule.keyboardMapping.get(name)
    return _SIGNS.get(name, c) if c is None or c < 0 else c


_SIGNS = {"-": 0xBD, "=": 0xBB, "+": 0xBB, ",": 0xBC, ".": 0xBE, "/": 0xBF, "`": 0xC0, ";": 0xBA, "[": 0xDB, "\\": 0xDC, "]": 0xDD, "'": 0xDE}      # where they are on the keyboard, for another language


def _event(code, up, far=False):
    ctypes.windll.user32.keybd_event(code & 0xFF, _user32.MapVirtualKeyW(code & 0xFF, 0) & 0xFF, (2 if up else 0) | (1 if far else 0), 0)


def hotkey(names):
    """Keys together. Shift+arrows really select, also with NumLock on. What went down always comes up again."""
    codes = []
    for n in names:
        c = _code(n)
        if c is None or c < 0:
            raise ToolError(f"There is no key called '{n}'. Nothing was pressed.")
        codes += [(v, False) for bit, v in ((0x100, 0x10), (0x200, 0x11), (0x400, 0x12)) if c & bit and (v, False) not in codes] + [(c & 0xFF, n in _FAR)]
    if len({c for c, _ in codes}) != len(codes):
        raise ToolError("The same key is in there twice. Nothing was pressed.")
    down = []
    try:
        for c, far in codes:
            _go()
            _event(c, False, far); down.append((c, far)); time.sleep(0.01)
    finally:
        for c, far in reversed(down):
            _event(c, True, far)


KEYMAP = {"windows": "win", "control": "ctrl", "escape": "esc", "return": "enter", "del": "delete", "page up": "pageup", "page down": "pagedown", "cmd": "win", "plus": "+", "minus": "-"}

@tool("press_keys", "Press a key or shortcut: enter, tab, esc, ctrl+s, ctrl+t, alt+f4, win+d ...", {"keys": S("keys joined with +")}, **CONTROL)
def press_keys(keys):
    _same_program()
    game = anticheat.front()
    no = anticheat.keys(game, keys.lower().split("+")) if game else ""
    if no:
        raise ToolError(no)
    if re.search(r"(?i)\besc", keys):
        voice.own_esc()                                  # his own Esc is not the user's "Esc twice = stop"
    parts = re.sub(r"\+\+$", "+plus", keys.lower().strip()).split("+") if keys.strip() != "+" else ["plus"]
    names = [KEYMAP.get(k.strip(), k.strip()) for k in parts]
    _no_password(names)
    if sum(k not in ("ctrl", "shift", "alt", "win") for k in names) > 2 and not set(names) & {"ctrl", "alt", "win"}:
        for k in names:                                  # 'c+r+a+n+e+enter' is a word, not a shortcut: one after another
            _go()
            _keys(k) if len(k) == 1 else pyautogui.press(k)
        time.sleep(0.4)
        return f"Pressed one after another: {' '.join(names)}."
    hotkey(names); time.sleep(0.5)
    return f"Pressed {keys}."

@tool("wait", "Wait a few seconds (at most 10). To wait for an app, game or page to finish loading, use "
      "wait_for_text instead: it continues the moment the screen is ready.", {"seconds": N}, screen=True)
def wait(seconds):
    secs = min(max(float(seconds), 0), 10)
    end = time.time() + secs
    while time.time() < end and not voice.check_stop():
        time.sleep(0.2)
    return f"Waited {secs:g} seconds." + (" (Longer waits: use wait_for_text.)" if float(seconds) > 10 else "")


@tool("wait_for_text", "Wait until some words appear on screen (e.g. 'Multiplayer' after starting a game, 'Sign in' "
      "after opening an app), checking every second. Continues the moment they appear. Use this instead of long waits.",
      {"text": S("the words to wait for, as they will appear"),
       "seconds": {"type": "number", "description": "give up after this many seconds (default 25, max 45)"}},
      required=["text"], screen=True)
def wait_for_text(text, seconds=25):
    end = time.time() + min(max(float(seconds or 25), 5), 45)         # (he sat waiting 51 s for a word that never came, 24 Dec)
    start = time.time()
    lang = "ar" if re.search(r"[\u0600-\u06FF]", text) else ""
    first = True
    while time.time() < end:
        if voice.check_stop():
            raise ToolError("stopped by the user")
        try:
            displays.choose()                            # (what he waits for may open on another screen)
            hit = _find_text(text, lang)
        except Exception:
            hit = None
        if hit and hit[0] >= 0.9 and first:
            return f"'{hit[3]}' was already on the screen at the first look{displays.called()}. If it had to appear because of your last step, check that it is not old text."
        first = False
        if hit and hit[0] >= 0.9:
            return f"'{hit[3]}' is on screen now (after {time.time() - start:.0f} s). Go on with the next step."
        t = time.time()
        while time.time() - t < 1.0 and not voice.check_stop():
            time.sleep(0.1)
    try:
        seen = [t for t, *_ in _ocr(lang)][:30]
    except Exception:
        seen = []
    return (f"Error: '{text}' did not appear within {time.time() - start:.0f} s. Text on screen now: "
            + (" | ".join(seen) or "none"))


def arc(cx, cy, r, a0=0, a1=2 * math.pi, n=72):
    return [(cx + r * math.cos(a0 + (a1 - a0) * i / n), cy + r * math.sin(a0 + (a1 - a0) * i / n)) for i in range(n + 1)]

def shape_strokes(shape, cx, cy, r):
    if shape == "square": return [[(cx-r, cy-r), (cx+r, cy-r), (cx+r, cy+r), (cx-r, cy+r), (cx-r, cy-r)]]
    if shape == "triangle": return [[(cx, cy-r), (cx+r, cy+r*0.8), (cx-r, cy+r*0.8), (cx, cy-r)]]
    if shape == "line": return [[(cx-r, cy), (cx+r, cy)]]
    if shape == "pyramid":                       # front face, side face, base, plus sand line
        apex, fl, fr, br = (cx, cy-r), (cx-r, cy+r*0.7), (cx+r*0.35, cy+r*0.85), (cx+r*1.1, cy+r*0.55)
        return [[apex, fl, fr, apex], [apex, br, fr], [(cx-r*1.5, cy+r*0.95), (cx+r*1.6, cy+r*0.95)]]
    if shape == "house":
        return [[(cx-r, cy-r*0.1), (cx+r, cy-r*0.1), (cx+r, cy+r), (cx-r, cy+r), (cx-r, cy-r*0.1)],
                [(cx-r*1.15, cy-r*0.05), (cx, cy-r), (cx+r*1.15, cy-r*0.05)],
                [(cx-r*0.2, cy+r), (cx-r*0.2, cy+r*0.4), (cx+r*0.2, cy+r*0.4), (cx+r*0.2, cy+r)]]
    if shape == "sun":
        rays = [[(cx + r*0.55*math.cos(a), cy + r*0.55*math.sin(a)), (cx + r*math.cos(a), cy + r*math.sin(a))]
                for a in [i * math.pi / 4 for i in range(8)]]
        return [arc(cx, cy, r*0.4)] + rays
    if shape == "tree":
        return [[(cx-r*0.12, cy+r), (cx-r*0.12, cy+r*0.3), (cx+r*0.12, cy+r*0.3), (cx+r*0.12, cy+r)],
                arc(cx, cy-r*0.2, r*0.55)]
    if shape == "arrow":
        return [[(cx-r, cy), (cx+r, cy)], [(cx+r*0.6, cy-r*0.35), (cx+r, cy), (cx+r*0.6, cy+r*0.35)]]
    if shape == "star":
        return [[(cx + (r if i % 2 == 0 else r*0.4) * math.cos(-math.pi/2 + i*math.pi/5),
                  cy + (r if i % 2 == 0 else r*0.4) * math.sin(-math.pi/2 + i*math.pi/5)) for i in range(11)]]
    if shape == "heart":
        s = r / 16
        return [[(cx + s*16*math.sin(t)**3, cy - s*(13*math.cos(t) - 5*math.cos(2*t) - 2*math.cos(3*t) - math.cos(4*t)))
                 for t in [i * 2 * math.pi / 100 for i in range(101)]]]
    if shape == "smiley":
        return [arc(cx, cy, r), arc(cx - r*0.35, cy - r*0.3, r*0.1, n=24), arc(cx + r*0.35, cy - r*0.3, r*0.1, n=24),
                arc(cx, cy + r*0.05, r*0.55, 0.15*math.pi, 0.85*math.pi, 30)]
    return [arc(cx, cy, r)]

@tool("draw_in_paint", "Draw a simple shape in Paint. It opens Paint itself, so do NOT call open_app first, and no clicking is needed. ALWAYS use this for these "
      "shapes instead of clicking around in Paint yourself. Pyramids = 'pyramid'.",
      {"shape": {"type": "string", "enum": ["circle", "square", "triangle", "pyramid", "star", "heart", "smiley", "line",
                                            "house", "sun", "tree", "arrow"]},
       "size": {"type": "string", "enum": ["small", "medium", "large"]}}, **CONTROL)
def draw_in_paint(shape, size="medium"):
    subprocess.Popen('start "" mspaint', shell=True); time.sleep(3.5)
    hotkey(["win", "up"]); time.sleep(1.2)
    m = displays.choose()
    w, h = m.w, m.h
    r = {"small": 80, "medium": 160, "large": 250}.get(size, 160)
    for s in shape_strokes(shape.lower(), m.x + w // 2, m.y + h // 2 + 60, r):
        if voice.check_stop():
            return "Stopped by the user while drawing."
        stroke(s)
    return f"Drew a {size} {shape} in Paint."

# ---- game keys: hardware scan codes (many games ignore normal key events), with holds
_SC = {**{c: v for c, v in zip("1234567890", range(0x02, 0x0C))},
       **dict(zip("qwertyuiop", range(0x10, 0x1A))), **dict(zip("asdfghjkl", range(0x1E, 0x27))),
       **dict(zip("zxcvbnm", range(0x2C, 0x33))),
       "esc": 0x01, "tab": 0x0F, "enter": 0x1C, "ctrl": 0x1D, "shift": 0x2A, "alt": 0x38, "space": 0x39,
       "f1": 0x3B, "f2": 0x3C, "f3": 0x3D, "f4": 0x3E, "f5": 0x3F, "backspace": 0x0E, "-": 0x0C, "=": 0x0D,
       "up": (0x48, True), "down": (0x50, True), "left": (0x4B, True), "right": (0x4D, True)}


class _KI(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD),
                ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]


class _INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("ki", _KI), ("pad", ctypes.c_byte * 32)]
    _anonymous_ = ("u",)
    _fields_ = [("type", wt.DWORD), ("u", _U)]


def _scan(key, up):
    code = _SC.get(key)
    if code is None:
        raise ToolError(f"Unknown game key '{key}'. Use letters, digits, space, shift, ctrl, alt, esc, tab, enter, arrows, f1-f5.")
    ext = isinstance(code, tuple)
    sc = code[0] if ext else code
    flags = 0x0008 | (0x0002 if up else 0) | (0x0001 if ext else 0)       # SCANCODE | KEYUP | EXTENDED
    inp = _INPUT(type=1, ki=_KI(0, sc, flags, 0, None))
    if not ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp)) and not up:      # (letting go is always tried for every key)
        raise ToolError(f"Windows did not accept the key '{key}' (the game may run with administrator rights, or it blocks other programs).")


@tool("game_keys",
      "Press or HOLD keys the way a game needs (hardware scan codes). A sequence of steps separated by commas: "
      "'w:1.5' holds W for 1.5 s, 'space' taps space, 'shift+w:2' holds both, 'wait:0.5' pauses. "
      "Example: 'w:2, space, a:0.5'. Holds are at most 5 s each, 20 s in all. For turn-based and slow games; "
      "look at the screen after each sequence.",
      {"sequence": S("steps separated by commas")}, **CONTROL)
def game_keys(sequence):
    game = anticheat.front()
    if game:
        raise ToolError(anticheat.other(game, "Holding or pressing game keys"))
    if re.search(r"(?i)\besc", str(sequence)):
        voice.own_esc(21)
    done = []
    steps = [s.strip().lower() for s in sequence.split(",") if s.strip()]
    for step in steps:                                   # check everything first: never leave a key held down
        keys, _, secs = step.partition(":")
        try:
            float(secs or 0)
        except ValueError:
            raise ToolError(f"'{step}': the time after ':' must be seconds, like 'w:1.5'.")
        for k in keys.split("+"):
            if keys != "wait" and KEYMAP.get(k.strip(), k.strip()) not in _SC:
                raise ToolError(f"Unknown game key '{k.strip()}'. Use letters, digits, space, shift, ctrl, alt, esc, "
                                "tab, enter, arrows, f1-f5.")
    if sum(min(max(float(s.partition(":")[2] or 0.08), 0.03), 5.0) for s in steps) > 20:       # before the first key: half a sequence, then again from the start, is worse
        raise ToolError("Too long: at most 20 seconds of keys per call. Nothing was pressed. Split it and look at the screen between.")
    _same_program()
    _no_password([KEYMAP.get(k.strip(), k.strip()) for s in steps if not s.startswith("wait") for k in s.partition(":")[0].split("+")])
    for step in steps:
        if voice.check_stop():
            return "Stopped. Done so far: " + ", ".join(done)
        keys, _, secs = step.partition(":")
        hold = min(max(float(secs or 0.08), 0.03), 5.0)
        if keys == "wait":
            time.sleep(hold); done.append(step); continue
        parts = [KEYMAP.get(k.strip(), k.strip()) for k in keys.split("+")]
        try:
            for k in parts:
                _go()
                _scan(k, up=False)
            end = time.time() + hold
            while time.time() < end and not voice.check_stop():
                time.sleep(0.02)
        finally:
            for k in reversed(parts):
                _scan(k, up=True)                    # always let go, even when stopped
        done.append(step)
    time.sleep(0.3)
    return "Pressed: " + ", ".join(done)
