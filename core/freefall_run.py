"""Runs ONE Freefall task. Started by tools/freefall_tool.py with Freefall's own Python (never imported by Jarvis).

stdin   first line {"task": ...}; later "yes" / "no" (answer to a safety question) or "stop"
stdout  Freefall's own lines, and "@@ASK {json}" when Freefall wants a yes before a risky step"""
import json, os, queue, sys, threading, time

sys.path.insert(0, sys.argv[1])                     # Freefall's source folder
live = "--dry" not in sys.argv
for s in (sys.stdin, sys.stdout, sys.stderr):
    s.reconfigure(encoding="utf-8", errors="replace")
raw = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
task = json.loads(sys.stdin.readline())["task"]

import freefall.safety as safety
from freefall import cli

answers, aims, switches = queue.Queue(), queue.Queue(), []


class Switch(safety.KillSwitch):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        switches.append(self)


def listen():
    for line in sys.stdin:
        word = line.strip()
        if word == "stop":
            for s in switches:
                s.trigger("Jarvis was told to stop")
            answers.put("no")
        elif word.startswith("aim"):
            aims.put(word)
        elif word:
            answers.put(word)
    for s in switches:                              # Jarvis is gone: let go of the mouse
        s.trigger("Jarvis closed")
    answers.put("no")


asked = [0]


async def confirm(cmd, verdict):
    import asyncio
    import time
    from freefall.safety.gate import describe_command
    while not answers.empty():                      # an old answer never counts for a new question
        answers.get()
    asked[0] += 1
    number = asked[0]                               # a late yes for the step before must not approve this one
    raw.write("@@ASK " + json.dumps({"n": number, "what": describe_command(cmd), "why": str(verdict.reason)}) + "\n")
    try:
        end = time.time() + WAIT
        while True:
            got = await asyncio.to_thread(answers.get, True, max(0.01, end - time.time()))
            if got == f"yes {number}":
                return True
            if got in ("no", f"no {number}"):       # plain "no": he pressed stop, or Jarvis is gone
                return False
    except queue.Empty:
        return False


WAIT = 75
AGAIN = "already clicked there"


class NoRepeat:
    """Freefall clicks again when it sees no big change; on a Send button that would send twice. The same spot is clicked a second
    time only when the screen really changed in between ('Next', 'Next')."""
    def __init__(self, task=""):
        import re
        self.now = self.before = self.spot = None
        self.refused = 0
        self.often = bool(re.search(r"(?i)\b(?:twice|times|double|\d+ ?x|x ?\d+|again and again|until)\b|مرات|مرتين|لحد ما|حتى", task))   # "press + three times"

    def near(self):
        """Did something change right where it clicked (a switch moved, a box got its cursor)?"""
        from PIL import ImageChops
        if self.now is None or self.before is None or not self.spot:
            return False
        x, y = int(self.spot[0] * 320 / self.size[0]), int(self.spot[1] * 180 / self.size[1])
        box = max(0, x - 14), max(0, y - 9), min(320, x + 14), min(180, y + 9)
        return sum(ImageChops.difference(self.now.crop(box), self.before.crop(box)).histogram()[18:]) > 6

    def why(self):
        return AGAIN + (": it worked, that place looks different now. Look at the new screenshot and go on with the next part of the task" if self.near() else
                        ": the first click was enough, or this is the wrong place. Do not click it again. Look at the new screenshot and go on with the next part, "
                        "or choose another target")

    def see(self, picture):
        self.picture = picture
        self.size = picture.size
        self.now = picture.convert("L").resize((320, 180))

    def changed(self):
        from PIL import ImageChops
        if self.now is None or self.before is None:
            return False
        return sum(ImageChops.difference(self.now, self.before).histogram()[25:]) / (320 * 180) > 0.015

    def may(self, verb, args):
        if verb in ("click", "double") and not self.often:
            spot = args.get("x"), args.get("y")
            if None in spot:
                return True
            same = self.spot and abs(spot[0] - self.spot[0]) <= 28 and abs(spot[1] - self.spot[1]) <= 16
            if same and not self.changed():
                self.refused += 1
                return False
            self.spot, self.before = spot, self.now
        elif verb in ("type", "press", "drag", "scroll"):
            self.spot = None
        return True


class Film:
    """A picture of the row around every click, taken a moment before it: Jarvis reads from it what was really pressed."""
    def __init__(self):
        self.folder, self.n = os.environ.get("JARVIS_FILM", ""), 0

    def keep(self, picture, verb, args):
        if not self.folder or picture is None or self.n >= 80 or args.get("x") is None:
            return
        x, y = int(args["x"]), int(args["y"])
        top = max(0, y - 60)
        self.n += 1
        picture.convert("RGB").crop((0, top, picture.width, min(picture.height, y + 60))).save(
            os.path.join(self.folder, f"{time.time():.3f}_{verb}_{x}_{y - top}.png"))


class Aim:
    """Freefall names the button it wants ('box ... "Save"') and then often clicks some pixels beside it. Jarvis reads the text on the
    picture and says where that button really is."""
    def __init__(self):
        self.box, self.typed = None, False

    async def better(self, picture, args):
        import asyncio
        x, y = args.get("x"), args.get("y")
        folder = os.environ.get("JARVIS_FILM", "")
        if picture is None or x is None or not folder:
            return True
        bx, by, label = self.box or (x, y, "")
        self.box = None
        if abs(bx - x) > 90 or abs(by - y) > 45 or not 1 < len(label) < 60:
            label = ""
        top, path = max(0, int(y) - 60), os.path.join(folder, "aim")
        picture.convert("RGB").crop((0, top, picture.width, min(picture.height, int(y) + 60))).save(path, "PNG")
        while not aims.empty():
            aims.get()
        raw.write("@@AIM " + json.dumps({"x": x, "y": y - top, "label": label, "typed": self.typed}) + "\n")
        self.typed = False
        try:
            word = (await asyncio.to_thread(aims.get, True, 2.5)).split()
        except queue.Empty:
            return True
        if len(word) == 3:
            args["x"], args["y"] = int(word[1]), int(word[2]) + top
        return word[1:] != ["no"]                        # "aim no": this very button was pressed before


def no_repeats():
    from freefall.act import executor
    from freefall.capture import backends
    film, aim = Film(), Aim()
    rule, make, execute = NoRepeat(task), backends.make_backend, executor.Executor.execute

    def watching(*a, **k):
        b = make(*a, **k)
        grab = b.grab

        def seen(*x, **y):
            picture = grab(*x, **y)
            rule.see(picture)
            return picture
        b.grab = seen
        return b

    async def once(self, cmd, frame):
        if cmd.verb == "box":
            aim.box = cmd.args.get("x", 0) + cmd.args.get("w", 0) / 2, cmd.args.get("y", 0) + cmd.args.get("h", 0) / 2, str(cmd.args.get("text") or cmd.args.get("label") or "")
            aim.corner = cmd.args.get("x", 0), cmd.args.get("y", 0)
        elif cmd.verb in ("click", "double") and "x" in cmd.args:
            if aim.box and abs(aim.corner[0] - cmd.args["x"]) + abs(aim.corner[1] - cmd.args["y"]) < 6:      # it also writes the middle as the corner
                aim.box = cmd.args["x"], cmd.args["y"], aim.box[2]
            if not await aim.better(getattr(rule, "picture", None), cmd.args):
                rule.refused += 1
                if rule.refused >= 4:
                    for s in switches:
                        s.trigger(AGAIN)
                return executor.ExecResult(cmd, error="you pressed this button before and it worked, or this row is not the one in the task. Do not press it. Go on with the "
                                           "next part of the task, or say done")
        elif cmd.verb in ("type", "press"):
            aim.typed = True
        if not rule.may(cmd.verb, cmd.args):
            if rule.refused >= 4:                        # it goes round in circles
                for s in switches:
                    s.trigger(AGAIN)
            return executor.ExecResult(cmd, error=rule.why())
        if cmd.verb in ("click", "double", "drag"):
            film.keep(getattr(rule, "picture", None), cmd.verb, cmd.args if "x" in cmd.args else {})
        return await execute(self, cmd, frame)
    backends.make_backend, executor.Executor.execute = watching, once


def _screen_in_front(displays):
    """The screen with most of the window in front, or None (desktop, taskbar, no window)."""
    import ctypes
    from ctypes import wintypes
    u = ctypes.WinDLL("user32")
    u.GetForegroundWindow.restype, u.GetWindowRect.argtypes, u.GetClassNameW.argtypes = wintypes.HWND, [wintypes.HWND, ctypes.POINTER(wintypes.RECT)], [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    h, r, name = u.GetForegroundWindow(), wintypes.RECT(), ctypes.create_unicode_buffer(64)
    if not h or not u.GetWindowRect(h, ctypes.byref(r)):
        return None
    u.GetClassNameW(h, name, 64)
    if name.value in ("Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Progman", "WorkerW"):
        return None
    shows = lambda d: max(0, min(r.right, d.x + d.width_pt) - max(r.left, d.x)) * max(0, min(r.bottom, d.y + d.height_pt) - max(r.top, d.y))
    best = max(displays, key=shows)
    return best if shows(best) else None


games = {a.split("=", 1)[1].lower() for a in sys.argv if a.startswith("--not-in=")}


def follow_screens():
    """Freefall picks one screen at the start and stays on it. Here it follows the window in front, notices when screens are plugged in, moved or
    scaled, and does nothing with a position from a picture of a screen that is not like that any more."""
    from freefall.act import executor
    from freefall.capture import capturer, displays
    once, execute = capturer.Capturer.capture_once, executor.Executor.execute
    where = lambda d: (d.display_id, d.x, d.y, d.width_pt, d.height_pt)

    def following(self):
        all_ = displays.list_displays()
        if all_:
            here = _screen_in_front(all_) or next((d for d in all_ if d.display_id == self.display.display_id), all_[0])
            if where(here) != where(self.display):
                self.display = here
        return once(self)

    def in_game():
        """A game with an anti-cheat is in front (the list is Jarvis's core/anticheat.py): Freefall does nothing there at all."""
        import ctypes, re
        from ctypes import wintypes
        u, k = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
        u.GetForegroundWindow.restype, u.GetWindowThreadProcessId.argtypes = wintypes.HWND, [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        k.OpenProcess.restype, k.CloseHandle.argtypes = wintypes.HANDLE, [wintypes.HANDLE]
        k.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
        pid, name, size = wintypes.DWORD(), ctypes.create_unicode_buffer(600), wintypes.DWORD(600)
        u.GetWindowThreadProcessId(u.GetForegroundWindow(), ctypes.byref(pid))
        h = k.OpenProcess(0x1000, False, pid.value)         # only the question "which program is this", as the task manager asks it
        if not h:
            return False
        k.QueryFullProcessImageNameW(h, 0, name, ctypes.byref(size)); k.CloseHandle(h)
        return os.path.basename(name.value).lower() in games

    async def checked(self, cmd, frame):
        if games and in_game():
            for s in switches:
                s.trigger("a game with an anti-cheat is in front")
            return executor.ExecResult(cmd, error="a game with an anti-cheat is in front: nothing is clicked or pressed there")
        d = getattr(frame, "display", None)
        if d is not None and ("x" in cmd.args or cmd.verb == "drag"):
            all_ = displays.list_displays()
            if where(d) not in [where(o) for o in all_]:
                return executor.ExecResult(cmd, error="the screens changed since this picture. Look at the new screenshot and give the position again")
            here = _screen_in_front(all_)
            if here is not None and here.display_id != d.display_id:
                return executor.ExecResult(cmd, error="the window in front is on another screen now. Look at the new screenshot and give the position again")
        return await execute(self, cmd, frame)
    capturer.Capturer.capture_once, executor.Executor.execute = following, checked


def only_window(pid):
    """For tests: a picture is taken only while the test window covers the whole screen. Anything else in sight = no picture, stop."""
    import ctypes
    from ctypes import wintypes
    from freefall.capture import backends
    u = ctypes.windll.user32
    u.WindowFromPoint.argtypes, u.WindowFromPoint.restype = [wintypes.POINT], wintypes.HWND
    u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]

    def covered():
        w, h, got = u.GetSystemMetrics(0), u.GetSystemMetrics(1), wintypes.DWORD()
        for i in range(17):
            for j in range(11):
                hwnd = u.WindowFromPoint(wintypes.POINT(min(w - 2, 2 + i * w // 16), min(h - 2, 2 + j * h // 10)))
                u.GetWindowThreadProcessId(hwnd, ctypes.byref(got))
                if got.value != pid:
                    return False
        return True
    make = backends.make_backend

    def guarded(*a, **k):
        b = make(*a, **k)
        grab = b.grab

        def safe(*x, **y):
            before = covered()
            picture = grab(*x, **y) if before else None
            if not before or not covered():
                for s in switches:
                    s.trigger("something else than the test page is visible")
                raise RuntimeError("something else than the test page is visible")
            return picture
        b.grab = safe
        return b
    backends.make_backend = guarded


def hidden_page(url):
    """For tests: Freefall sees and uses a page in an invisible browser (tests/freefall_lab.py), never the real screen, mouse or keyboard."""
    import dataclasses, io, urllib.request
    from PIL import Image
    from freefall.act import backend as acting
    from freefall.capture import backends

    class Eyes:
        name = "hidden"

        def grab(self, display, max_edge):
            with urllib.request.urlopen(url + "/shot", timeout=20) as r:
                return backends.downscale(Image.open(io.BytesIO(r.read())).convert("RGB"), max_edge)

    class Hands:
        def post(self, ev):
            data = json.dumps({"screen": hands_screen(), **dataclasses.asdict(ev)}).encode()
            urllib.request.urlopen(urllib.request.Request(url + "/act", data), timeout=20).read()

    def hands_screen():
        import ctypes
        return ctypes.windll.user32.GetSystemMetrics(0), ctypes.windll.user32.GetSystemMetrics(1)
    from freefall.act import interrupt

    class Nobody:                                        # his own mouse has nothing to do with the hidden page
        error, idle_for = "", staticmethod(lambda: 999.0)

        def __init__(self, *a, **k):
            pass

        def start(self):
            return self

        def stop(self):
            pass
    interrupt.UserInputMonitor = Nobody
    backends.make_backend = lambda *a, **k: Eyes()
    acting.live_backend = Hands
    acting.make_input_backend = lambda live: Hands()


safety.KillSwitch, safety.terminal_confirm = Switch, confirm
for a in sys.argv:
    if a.startswith("--page="):
        hidden_page(a.split("=", 1)[1])
no_repeats()
if not any(a.startswith("--page=") for a in sys.argv):
    follow_screens()
for a in sys.argv:
    if a.startswith("--only-pid="):
        only_window(int(a.split("=")[1]))
threading.Thread(target=listen, daemon=True).start()
args = ["run", "--text", task, "--quiet"] + (["--live", "--yes-live"] if live else [])
code = cli.main(args)
raw.flush()
sys.stdout.flush()
os._exit(int(code or 0))
