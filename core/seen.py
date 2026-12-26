"""What the brain last saw of the screen. Two things come from it:
- zoom: a part of that same picture in full sharpness (the brain gets the whole screen at 1280 pixels, too small for tiny text);
  positions it then gives belong to the enlarged part and are put back in place here, never by the brain;
- freshness: a click at a position is refused once when the spot looks different now than in the picture the position came from.
(After NVIDIA NOCA's visual_tools.py and visual_preflight.py; Jarvis's own code.) The picture stays in memory only."""
import threading, time
from PIL import ImageChops, ImageStat
from core import displays

_lock = threading.Lock()
_shot = {}                 # img, at, window (hwnd), rect, screen, layout (all screens as they were)
_view = None               # the enlarged part the brain sees now (fractions of the screen), None = all of it
_pending = False           # an enlarged part was asked for and not shown yet
_refused = False           # the last position click was refused: the next one goes through (something moves by itself)
OLD = 180


def _front():
    try:
        import win32gui
        h = win32gui.GetForegroundWindow()
        return h, win32gui.GetWindowRect(h)
    except Exception:
        return 0, None


def capture(img, screen=None):
    """The brain gets this picture of one whole screen now."""
    global _view, _pending
    h, rect = _front()
    with _lock:
        _shot.clear()
        _shot.update(img=img.convert("RGB"), at=time.time(), window=h, rect=rect, program=_program(h), screen=screen, layout=displays.layout() if screen else None, looked=True)
        _view, _pending = None, False


BLACK = "The picture of the screen is completely black: the PC is locked, the screen is asleep, or Windows shows a question only he may answer (administrator permission). Nothing can be seen or clicked now; he has to look at it."


def black():
    """Is there nothing at all in the last picture? (locked, asleep, or a protected full-screen video)"""
    img = _shot.get("img")
    return img is not None and img.resize((64, 36)).convert("L").getextrema()[1] < 6


def forget():
    global _view, _pending, _refused
    displays.forget()
    with _lock:
        _shot.clear()
        _view, _pending, _refused = None, False, False


def _program(h):
    try:
        import win32process
        return win32process.GetWindowThreadProcessId(h)[1]
    except Exception:
        return 0


def _dialog(h):
    try:
        import win32gui
        owner = win32gui.GetWindow(h, 4)                   # a question blocks the window it belongs to, whatever it is built with
        return win32gui.GetClassName(h) == "#32770" or bool(owner) and not win32gui.IsWindowEnabled(owner)
    except Exception:
        return False


def mine():
    """Jarvis just did something on the screen: the program in front now is there because of him."""
    h = _front()[0]
    with _lock:
        if _shot:
            _shot["program"], _shot["looked"] = _program(h), False


def elsewhere():
    """Why keys must not be sent now, or ''. Another PROGRAM came to the front by itself since the last picture or his last action (a call, an update,
    he clicked somewhere). Said once; a second try goes through. (After NVIDIA NOCA's visual_preflight.py; our own code.)"""
    h = _front()[0]
    with _lock:
        if not _shot or time.time() - _shot["at"] > OLD:
            return ""
        want, now = _shot.get("program"), _program(h)
        if not want or not now:
            return ""
        if want == now:                                    # the same program: only a question that popped up after the picture he chose from
            if not (_shot.get("looked") and h != _shot.get("window") and _dialog(h)):
                return ""
            _shot["window"] = h
        _shot["program"] = now
    try:
        import win32gui
        title = win32gui.GetWindowText(h)[:60]
    except Exception:
        title = ""
    return f"another window came to the front by itself ('{title}'), so nothing was pressed. Look at the screen: bring the right window back, or repeat this if it is meant for the new one."


def screen():
    """The screen the positions of the latest picture belong to, or None."""
    return _shot.get("screen") if _shot else None


def to_full(x, y):
    """A position in the latest picture (0-1000) as a position on the whole screen (0-1000)."""
    x, y = float(x), float(y)
    if _view:
        x0, y0, x1, y1 = _view
        return (x0 + x / 1000 * (x1 - x0)) * 1000, (y0 + y / 1000 * (y1 - y0)) * 1000
    return x, y


def zoom(x, y, width=250):
    """Choose the part around x,y (positions in the latest picture); width in thousandths of the whole screen. Returns the part."""
    global _view, _pending
    if not _shot or time.time() - _shot["at"] > OLD:
        raise LookupError("there is no recent picture of the screen: call look_at_screen first")
    x, y = to_full(x, y)
    w = min(max(float(width or 250), 60), 700) / 1000
    x0 = min(max(x / 1000 - w / 2, 0), 1 - w)
    y0 = min(max(y / 1000 - w / 2, 0), 1 - w)
    with _lock:
        _view, _pending = (x0, y0, x0 + w, y0 + w), True
    return _view


def enlarged():
    """The enlarged part, once, when one was asked for. Otherwise None."""
    global _pending
    with _lock:
        if not _pending or not _shot or not _view:
            return None
        _pending = False
        img = _shot["img"]
        W, H = img.size
        part = img.crop((round(_view[0] * W), round(_view[1] * H), round(_view[2] * W), round(_view[3] * H)))
    k = min(1280 / part.width, 4)
    return part.resize((max(1, round(part.width * k)), max(1, round(part.height * k))), 1) if k > 1 else part


def stale(x, y, now):
    """Why the picture is out of date at x,y (whole screen, 0-1000), or ''. now(box in pixels) -> the picture there now."""
    global _refused
    if not _shot:
        return ""
    if time.time() - _shot["at"] > OLD:
        return "the picture you chose this position from is more than three minutes old"
    if black():
        return BLACK[0].lower() + BLACK[1:-1]
    if _shot.get("layout") and _shot["layout"] != displays.layout():
        return "the screens changed (plugged in or out, moved, or another resolution or scaling) since the picture you chose this position from"
    if _refused:                                        # only for the spot it was refused for: he looked again and still wants exactly that
        same, _refused = abs(_refused[0] - x) <= 25 and abs(_refused[1] - y) <= 25, False
        if same:
            return ""
    img = _shot["img"]
    W, H = img.size
    cx, cy = x / 1000 * W, y / 1000 * H
    box = (int(max(0, cx - 60)), int(max(0, cy - 36)), int(min(W, cx + 60)), int(min(H, cy + 36)))
    if box[2] - box[0] < 8 or box[3] - box[1] < 8:
        return ""
    try:
        a, b = img.crop(box).convert("L"), now(box).convert("L")
        if a.size != b.size:
            b = b.resize(a.size)
        changed = ImageStat.Stat(ImageChops.difference(a, b)).mean[0]
    except Exception:
        return ""
    h, rect = _front()
    other = h != _shot["window"]
    moved = not other and rect != _shot["rect"]
    if changed > 22 or changed > 6 and (other or moved):
        _refused = (x, y)
        why = "another window is in front now" if other else "the window has moved" if moved else "that spot looks different now"
        return f"{why} since the picture you chose this position from"
    return ""
