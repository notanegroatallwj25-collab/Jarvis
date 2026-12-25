"""Seeing and controlling the screen. Control needs your approval once per task."""
import asyncio, ctypes, ctypes.wintypes as wt, difflib, math, re, subprocess, time
import pyautogui, win32api, win32clipboard, win32con, win32gui
from PIL import ImageChops, ImageGrab, ImageStat
from core import voice
from core.permissions import CONFIRM
from core.tool_registry import tool, ToolError

pyautogui.PAUSE = 0.01
S = lambda d: {"type": "string", "description": d}
N = {"type": "number"}
XY = {"x": N, "y": N}
CONTROL = dict(risk=CONFIRM, group="screen", screen=True)

def real_move(x, y):
    if voice.check_stop():                      # 'stop' takes the mouse back at once, even mid-movement
        raise ToolError("stopped by the user")
    try:
        pyautogui.failSafeCheck()               # mouse in a corner = emergency stop
    except pyautogui.FailSafeException:
        voice.request_stop("mouse moved to a screen corner"); raise
    ctypes.windll.user32.SetCursorPos(int(round(x)), int(round(y)))

def to_screen(x, y):
    w, h = pyautogui.size()
    return float(x) / 1000 * w, float(y) / 1000 * h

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


class _KI(ctypes.Structure):
    _fields_ = [("vk", wt.WORD), ("scan", wt.WORD), ("flags", wt.DWORD), ("time", wt.DWORD), ("extra", ctypes.c_size_t)]


class _IU(ctypes.Union):
    _fields_ = [("ki", _KI), ("mi", _MI)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _IU)]


_user32 = ctypes.windll.user32
_user32.SendInput.argtypes = [wt.UINT, ctypes.c_void_p, ctypes.c_int]
_user32.WindowFromPoint.argtypes = [wt.POINT]
_user32.WindowFromPoint.restype = wt.HWND
_block_checked = [0.0, False]


def mouse_blocked():
    """True if Windows refuses simulated mouse events right now (checked with a harmless zero-distance move)."""
    if time.time() - _block_checked[0] < 30:
        return _block_checked[1]
    m = _INPUT(0); m.u.mi = _MI(0, 0, 0, 0x0001, 0, 0)
    blocked = _user32.SendInput(1, ctypes.byref(m), ctypes.sizeof(_INPUT)) == 0
    if blocked and not _block_checked[1]:
        print("   [Windows is blocking simulated mouse input: clicking through window messages instead]")
    _block_checked[0], _block_checked[1] = time.time(), blocked
    return blocked


def _in_game(sx, sy):
    try:
        top = win32gui.GetAncestor(_user32.WindowFromPoint(wt.POINT(int(sx), int(sy))), 2)
        title = win32gui.GetWindowText(top).lower()
    except Exception:
        title = _front_title().lower()
    return next((g for g in GAMES if g in title), None)


def _no_game_messages(sx, sy):
    game = _in_game(sx, sy)
    if game:
        raise ToolError(f"Windows is blocking simulated mouse clicks on this PC (most likely Riot Vanguard, the "
                        f"anti-cheat), so I can't click inside {game.title()}. I won't try to get around an anti-cheat: "
                        "tell him honestly that he needs to click this himself.")


def _target(sx, sy):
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
        except Exception:
            pass
        c = c.GetParentControl()
    return None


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
    hwnd, lp = _target(sx, sy)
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
    real_move(*pts[0]); time.sleep(0.1)
    if mouse_blocked():
        _no_game_messages(*pts[0])
        hwnd, lp = _target(*pts[0])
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


def _settled(before_all, before_near, box, limit=1.1, still=0.3):
    """Waits until the click showed something AND the picture stands still again, at most as long as the fixed wait before."""
    start = time.time()
    last, since = None, start
    while time.time() - start < limit:
        time.sleep(0.05)
        now = _snap(), _snap(box)
        if last is None or _diff(last[0], now[0]) > 0.2 or _diff(last[1], now[1]) > 0.2:
            since = time.time()
        last = now
        if time.time() - since >= still and (_diff(before_near, now[1]) >= 1.5 or _diff(before_all, now[0]) >= 0.8):
            return


def mouse_click(x, y, right=False, double=False, wait=0.6):
    sx, sy = to_screen(x, y)
    glide(sx, sy); time.sleep(0.12)
    if mouse_blocked():
        how = _blocked_click(sx, sy, right=right, double=double)
        print(f"   [clicked {how}]")
        time.sleep(wait)
        return how
    down, up = ((win32con.MOUSEEVENTF_RIGHTDOWN, win32con.MOUSEEVENTF_RIGHTUP) if right
                else (win32con.MOUSEEVENTF_LEFTDOWN, win32con.MOUSEEVENTF_LEFTUP))
    for _ in range(2 if double else 1):
        win32api.mouse_event(down, 0, 0); win32api.mouse_event(up, 0, 0); time.sleep(0.08)
    time.sleep(wait)

def paste(text, before=0.3):
    for _ in range(5):
        try:
            win32clipboard.OpenClipboard(); break
        except Exception:
            time.sleep(0.1)
    try:
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardText(text, win32clipboard.CF_UNICODETEXT)
    finally:
        win32clipboard.CloseClipboard()
    time.sleep(before); pyautogui.hotkey("ctrl", "v"); time.sleep(before)

@tool("look_at_screen", "Get a screenshot of the screen right now.", screen=True, vision=True)
def look_at_screen():
    from core import events
    events.looked_at = events.task_text
    return "Screenshot attached."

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


def _screen_texts():
    """The set of text lines on screen now (lower case), or None if OCR is not available."""
    try:
        return {re.sub(r"\s+", " ", t.strip()) for t, *_ in _ocr("") if len(t.strip()) >= 2}
    except Exception:
        return None


def _words_only(t):
    return re.sub(r"[\W\d_]+", "", t.lower())


def _snap(box=None):
    img = ImageGrab.grab(bbox=box).convert("L")
    img.thumbnail((240, 240))
    return img


def _diff(a, b):
    try:
        return ImageStat.Stat(ImageChops.difference(a, b)).mean[0]
    except Exception:
        return 99.0


def _around(sx, sy, w=360, h=220):
    W, H = pyautogui.size()
    x0, y0 = max(0, int(sx - w / 2)), max(0, int(sy - h / 2))
    return (x0, y0, min(W, x0 + w), min(H, y0 + h))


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
        _step_aside()                                    # Jarvis's window was covering the spot: it steps aside
    box = _around(sx, sy)
    looks = []                                           # three looks before clicking = how much moves by itself
    for i in range(3):
        if i:
            time.sleep(0.12)
        looks.append((_snap(), _snap(box)))
    before_all, before_near = looks[-1]
    noise_all = max(_diff(a[0], b[0]) for a, b in zip(looks, looks[1:]))
    noise_near = max(_diff(a[1], b[1]) for a, b in zip(looks, looks[1:]))
    texts_before = _screen_texts()
    how = mouse_click(x, y, right=right, double=double, wait=0)
    if noise_all > 1.0 or noise_near > 1.0:
        time.sleep(1.1)                                  # it moves by itself: no way to see when it is done
    else:
        _settled(before_all, before_near, box)
    after_all, after_near = _snap(), _snap(box)
    texts_after = _screen_texts() if texts_before is not None else None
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
    what = label or f"{x},{y}"
    kind = "Right-clicked" if right else "Double-clicked" if double else "Clicked"
    if not (pix_changed or text_changed):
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
    if new:
        out += " New text on screen now: " + " | ".join(new[:25]) + "."
    if gone:
        out += " No longer shown: " + " | ".join(gone[:10]) + "."
    return out + " Use this to decide the next step (e.g. after opening a menu, click the option you need in it)."


@tool("click", "Left-click at x,y (0-1000 scale of the latest screenshot). Prefer click_text when the target has "
      "words on it. Tells you whether the screen changed.", XY, vision=True, **CONTROL)
def click(x, y):
    return _checked_click(x, y)

@tool("double_click", "Double-click at x,y (0-1000 scale).", XY, vision=True, **CONTROL)
def double_click(x, y):
    return _checked_click(x, y, double=True)

@tool("right_click", "Right-click at x,y (0-1000 scale).", XY, vision=True, **CONTROL)
def right_click(x, y):
    return _checked_click(x, y, right=True)


# ---------------------------------------------------------------- reading text on the screen (Windows OCR)
def _ocr(lang_hint="", img=None):
    """[(text, x0, y0, x1, y1)] for every line on screen, in screen pixels. Uses Windows' built-in OCR."""
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.graphics.imaging import SoftwareBitmap, BitmapPixelFormat, BitmapAlphaMode
    from winrt.windows.storage.streams import DataWriter
    from winrt.windows.globalization import Language
    img = (img or ImageGrab.grab()).convert("RGBA")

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
    W, H = pyautogui.size()
    return round(px / W * 1000), round(py / H * 1000)


def same_numbers(want, shown):
    """'26.1' must never click '26.4.1' (that cost him a whole Minecraft portal on 24 Dec): every number asked for has to be
    there exactly. Words may still be a little different, because reading the screen makes small mistakes."""
    numbers = lambda s: re.findall(r"\d+(?:[.,:]\d+)*", s or "")
    have = numbers(shown)
    return all(n in have for n in numbers(want))


def _find_text(target, lang_hint="", img=None):
    """Best place on screen whose text matches target: (score, cx, cy, shown text) in screen pixels, or None."""
    want = re.sub(r"\s+", " ", target.lower()).strip()
    best = None
    own = [] if _about_jarvis() else _own_rects()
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
        if not best or cand[0] > best[0]:
            best = cand
    return best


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
    lines = _ocr()
    if not lines:
        return "No readable text on the screen (the screen may be black, e.g. a fullscreen game that blocks capture)."
    out = []
    for text, x0, y0, x1, y1, _ in lines[:150]:
        cx, cy = _to1000((x0 + x1) / 2, (y0 + y1) / 2)
        out.append(f"'{text}' at {cx},{cy}")
    return "Text on screen: " + "; ".join(out)


def _quick_click(a, r, lang):
    """'Click Next' and nothing more, and the screen reacted: done, no second look by the brain."""
    from core import events, instant
    asked = instant.plain(getattr(events, "task_text", "") or "")
    if "The screen changed" not in r or not re.fullmatch(r"(?i)(?:click|press|hit|tap)(?: on)? .{1,40}|(?:اضغط|إضغط|اكبس|انقر)(?: على)? .{1,40}", asked) \
            or re.search(r"(?i)\b(?:until|till|every|each|all|times|twice|keep|again|if|when|tell|what|and|then|to)\b|كل|حتى|مرات", asked):
        return None
    return "ضغطت عليه." if lang == "ar" else "Clicked, sir."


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
    hit = _find_uia(text)
    if not hit or hit[0] < 0.9:
        o = _find_text(text, lang)
        if o and (not hit or o[0] >= hit[0]):
            hit = o
    if occurrence != "best":
        cands = [(t, (x0 + x1) / 2, (y0 + y1) / 2) for t, x0, y0, x1, y1, _ in _ocr(lang) if text.lower() in t.lower() and same_numbers(text, t)]
        if cands:
            pick = {"top": min(cands, key=lambda c: c[2]), "bottom": max(cands, key=lambda c: c[2]),
                    "left": min(cands, key=lambda c: c[1]), "right": max(cands, key=lambda c: c[1])}[occurrence]
            hit = (1.0, pick[1], pick[2], pick[0])
    if not hit:
        time.sleep(0.7)                                  # the window may still have been appearing
        hit = _find_text(text, lang)
    if not hit:
        visible = [t for t, *_ in _ocr(lang)][:60]
        raise ToolError(f"I could not find '{text}' on the screen. Text I can see: {' | '.join(visible) or 'none'}")
    x, y = _to1000(hit[1], hit[2])
    return _checked_click(x, y, label=f"'{hit[3]}' at {x},{y}")


@tool("drag", "Hold the left button and drag from x1,y1 to x2,y2 (0-1000 scale).",
      {"x1": N, "y1": N, "x2": N, "y2": N}, vision=True, **CONTROL)
def drag(x1, y1, x2, y2):
    stroke([to_screen(x1, y1), to_screen(x2, y2)]); return "Dragged."

@tool("scroll", "Scroll the window under the mouse.", {"direction": {"type": "string", "enum": ["up", "down"]}}, **CONTROL)
def scroll(direction):
    delta = -600 if direction == "down" else 600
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
    return f"Scrolled {direction}."


@tool("move_mouse", "Move the mouse pointer to x,y (0-1000 scale of the screen: 0,0 top-left, 500,500 centre, "
      "500,0 top middle) without clicking. Use for 'move my mouse to ...'.", XY, **CONTROL)
def move_mouse(x, y):
    sx, sy = to_screen(min(max(float(x), 0), 1000), min(max(float(y), 0), 1000))
    glide(sx, sy, 0.4)
    nx, ny = win32api.GetCursorPos()
    if abs(nx - sx) > 3 or abs(ny - sy) > 3:
        return f"Error: the pointer did not move there (it is at {nx},{ny})."
    return f"Moved the mouse pointer to {round(float(x))},{round(float(y))}."

_target = (0, -1, False)                              # (window opened or switched to, number of that step, only on an empty page)


def _keys(text):
    """Types letter by letter like a keyboard, whatever keyboard language is on."""
    for ch in text:
        for flags in (0x0004, 0x0004 | 0x0002):       # UNICODE, then KEYUP
            inp = _INPUT(type=1, ki=_KI(0, ord(ch), flags, 0, None))
            ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))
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
            pyautogui.hotkey("ctrl", "n")
            box = desktop.wait_for(lambda: (lambda c: c if c and controls.value(c) == "" else None)(writing()), 2, step=0.1)
            if not box:
                raise ToolError("I could not get an empty page, and I will not type into a file that has text. Nothing was typed.")
            before = ""
        if not front():
            raise ToolError("Another window came to the front, so I typed nothing.")
        paste(text, 0.05)
        got = controls.read_until(box, before, text)[0] if before is not None else "?"
    if got == "no":
        raise ToolError("The text did not arrive in that window.")
    title = win32gui.GetWindowText(hwnd)
    return f"Typed the text in '{title}'" + (", checked: it is there." if got == "yes" else ". That box gives no text back, so check the screen.")


@tool("type_text", "Type text into the focused text box or window.", {"text": S("text to type")}, **CONTROL)
def type_text(text):
    """Pastes, then reads the box again: 'typed' used to be said even when no box had the focus."""
    import uiautomation as auto
    from core import tool_registry
    hwnd, step, empty = _target
    if step == tool_registry.calls_this_task - 1 and win32gui.IsWindow(hwnd):       # right after opening or switching: that window is meant
        return type_into(hwnd, text, empty)
    from tools import controls
    with auto.UIAutomationInitializerInThread():
        try:
            box = auto.GetFocusedControl()
            before = controls.value(box)
            kind = box.ControlTypeName
        except Exception:                                # nothing that can be read: type as before, and say so
            before, kind = None, "EditControl"
        if kind not in ("EditControl", "ComboBoxControl") and (before is None or re.match(r"https?://|about:", before)) and len(text) <= 60 \
                and text.isascii() and text.isprintable():
            _keys(text)                                  # a page or game without a text box ignores pasting (the word game, 24 Dec)
            return "Pressed the letters one by one, because no text box is active. Look at the screen: did they arrive?"
        paste(text)
        got = controls.read_until(box, before, text)[0] if before is not None else "?"
    if got == "no":
        raise ToolError("The text did not arrive: the box in focus did not change. Click the right text box first, then type again.")
    return "Typed the text" + (", checked: it is in the box." if got == "yes" else ". That box gives no text back, so check the screen.")

KEYMAP = {"windows": "win", "control": "ctrl", "escape": "esc", "return": "enter", "del": "delete"}

@tool("press_keys", "Press a key or shortcut: enter, tab, esc, ctrl+s, ctrl+t, alt+f4, win+d ...", {"keys": S("keys joined with +")}, **CONTROL)
def press_keys(keys):
    if re.search(r"(?i)\besc", keys):
        voice.own_esc()                                  # his own Esc is not the user's "Esc twice = stop"
    names = [KEYMAP.get(k.strip(), k.strip()) for k in keys.lower().split("+")]
    if sum(k not in ("ctrl", "shift", "alt", "win") for k in names) > 2 and not set(names) & {"ctrl", "alt", "win"}:
        for k in names:                                  # 'c+r+a+n+e+enter' is a word, not a shortcut: one after another
            _keys(k) if len(k) == 1 else pyautogui.press(k)
        time.sleep(0.4)
        return f"Pressed one after another: {' '.join(names)}."
    pyautogui.hotkey(*names); time.sleep(0.5)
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
    while time.time() < end:
        if voice.check_stop():
            raise ToolError("stopped by the user")
        try:
            hit = _find_text(text, lang)
        except Exception:
            hit = None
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
    pyautogui.hotkey("win", "up"); time.sleep(1.2)
    w, h = pyautogui.size()
    r = {"small": 80, "medium": 160, "large": 250}.get(size, 160)
    for s in shape_strokes(shape.lower(), w // 2, h // 2 + 60, r):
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
    ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))


@tool("game_keys",
      "Press or HOLD keys the way a game needs (hardware scan codes). A sequence of steps separated by commas: "
      "'w:1.5' holds W for 1.5 s, 'space' taps space, 'shift+w:2' holds both, 'wait:0.5' pauses. "
      "Example: 'w:2, space, a:0.5'. Holds are at most 5 s each, 20 s in all. For turn-based and slow games; "
      "look at the screen after each sequence.",
      {"sequence": S("steps separated by commas")}, **CONTROL)
def game_keys(sequence):
    if re.search(r"(?i)\besc", str(sequence)):
        voice.own_esc(21)
    total, done = 0.0, []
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
    for step in steps:
        if voice.check_stop():
            return "Stopped. Done so far: " + ", ".join(done)
        keys, _, secs = step.partition(":")
        hold = min(max(float(secs or 0.08), 0.03), 5.0)
        total += hold
        if total > 20:
            raise ToolError("Too long: at most 20 seconds of keys per call. Split it and look at the screen between.")
        if keys == "wait":
            time.sleep(hold); done.append(step); continue
        parts = [KEYMAP.get(k.strip(), k.strip()) for k in keys.split("+")]
        for k in parts:
            _scan(k, up=False)
        try:
            end = time.time() + hold
            while time.time() < end and not voice.check_stop():
                time.sleep(0.02)
        finally:
            for k in reversed(parts):
                _scan(k, up=True)                    # always let go, even when stopped
        done.append(step)
    time.sleep(0.3)
    return "Pressed: " + ", ".join(done)
