"""Jarvis makes things: games, websites, apps, small programs. "Make me a space game" -> it is written, tried out, repaired and opened.

1. A strong brain writes the whole thing as ONE page (HTML, works offline, nothing to install). Scripts are one Python file.
2. It is tested for real: core/page_check.py opens it in a hidden browser, plays it / presses its buttons and runs the rule checks the
   page brings with it (window.selfTest). Python runs in the sandbox (core/sandbox.py).
3. What is broken goes back to the brain, which sends small corrections, until it works (at most ROUNDS times).
4. A brain that can see looks at pictures of it and names what looks wrong; one more correction. Never kept when it makes things worse.
5. It is saved in Documents\\Jarvis Creations\\<name> and opened. Every version is kept, so a change can be undone.

Everything runs as a background job: he can go on talking to Jarvis meanwhile."""
import datetime, json, os, re, shutil, subprocess, sys, tempfile, threading, time
from core import config, events, jobs, llm, unity_maker
from core.config import ROOT
from core.logger import log_action

ROUNDS = 4
LONGEST = 15 * 60                        # after this many seconds nothing new is started: he gets the best version so far
KINDS = ("game", "website", "app", "script")      # and "unity": a game made with the real Unity editor (core/unity_maker.py)
FILE = {"script": "main.py", "unity": "Assets/Game.cs"}
THREE = os.path.join(ROOT, "ui", "assets", "lib", "three.min.js")
_one = threading.Lock()                  # one thing at a time: the free brains have small limits
current = {}                             # {"what", "since", "tech"} while something is being made

RULES = """You are an expert front-end and game developer. You write ONE complete, self-contained index.html that works offline by double-clicking it.
- All CSS and JavaScript inside the file. No CDN, no external fonts, pictures or sounds. Draw with canvas, SVG, CSS or emoji; make sounds with WebAudio.
- For real 3D you may use three.js r147: add exactly <script src="three.min.js"></script> before your script (global THREE only, no add-ons such as OrbitControls or loaders).
- It fills the window, adapts when the window is resized and on a phone (touch too), and looks modern and polished: good colours, spacing, readable text with strong contrast, smooth animation, no overlapping text.
- Never use alert, prompt or confirm. Wrap localStorage in try/catch. No placeholders, no "TODO", no unfinished features: everything you show must work.
- <title> is a short, good name.
- Define window.selfTest = () => [{name, ok, info}, ...]: 4 to 8 quick synchronous checks of the REAL rules, calling the same functions the page uses. Each check first sets up the state it needs (positions, score, lists) and must not depend on time, random numbers or the screen size. Afterwards the start state is restored."""
GAME = """This is a GAME, so also:
- A start screen (title, one line on how to play, a big Start button, best score), then play, pause (P or Esc), game over with score and Play again.
- Controls that feel good: keyboard (arrows AND WASD) or mouse as fits, plus touch. preventDefault on arrow keys and Space.
- requestAnimationFrame with delta time (clamped to 50 ms). It starts easy and gets harder; it can be lost (and won, if that fits); the first ten seconds must be survivable.
- What the player controls is always clearly visible, well inside the screen and never covered by text or panels; so are the things to hit, dodge or collect, from far enough away to react.
- Juice: particles, small screen shake, sound effects with a mute button (M), clear feedback for every hit and point. More than one kind of enemy, obstacle or power-up where that fits.
- If he asked for "a game" without saying which, invent an original, really fun one. Known games (snake, chess, tetris...): the correct full rules."""
SCRIPT = """You are an expert Python developer. You write ONE complete main.py for Python 3.14 on Windows.
- Standard library only, or openpyxl, pillow, requests, python-docx if really needed. A clear text menu or command line, helpful messages, no crash on wrong input.
- Files only in the folder of the script unless he gives another path. Never delete or overwrite his files without asking in the program.
- When started with --selftest it must run quick checks of its real functions without any input, internet or files outside its own folder, print what failed and exit with code 1, or print "OK" and exit with code 0.
- No placeholders, no unfinished parts."""
EDITS = """Answer ONLY with corrections in exactly this form, as many as needed, nothing else:
<<<<<<< SEARCH
(lines copied exactly from the current file, enough to be unique)
=======
(the new lines)
>>>>>>> REPLACE
Every SEARCH part must exist exactly once in the file. Keep everything else as it is. If more than half of the file must change, send the complete new file in one code block instead."""


class Stopped(Exception):
    pass


class CannotBuild(Exception):
    """A sentence for him: why nothing came out."""


# ------------------------------------------------------------------ where things are kept
def home():
    from tools.files import alias_path
    path = os.path.join(alias_path("documents"), "Jarvis Creations")
    os.makedirs(path, exist_ok=True)
    return path


def projects():
    """Everything he made, newest first: [{"folder", "title", "kind", "file", "changed", ...}]."""
    out, base = [], home()
    for d in os.listdir(base):
        try:
            with open(os.path.join(base, d, "project.json"), encoding="utf-8") as f:
                p = json.load(f)
            p["folder"] = os.path.join(base, d)
            if os.path.isfile(os.path.join(p["folder"], p["file"])):
                out.append(p)
        except (OSError, ValueError, KeyError):
            continue
    return sorted(out, key=lambda p: p.get("changed", 0), reverse=True)


def find(name=""):
    """The project he means; without a name the last one. None = no such project."""
    every = projects()
    words = [w for w in re.findall(r"\w+", (name or "").lower()) if w not in ("the", "my", "game", "app", "website", "project", "last", "it")]
    if not words:
        return every[0] if every else None

    def score(p):
        hay = f"{p['title']} {os.path.basename(p['folder'])} {p.get('request', '')}".lower()
        return sum((2 if w in p["title"].lower() else 1) for w in words if w in hay)
    best = max(every, key=score, default=None)
    return best if best and score(best) else None


def _slug(title):
    s = re.sub(r"[^\w\- ]+", "", title).strip()[:40].strip() or "Project"
    if re.fullmatch(r"(?i)con|prn|aux|nul|com\d|lpt\d", s):
        s += " 1"
    base, n = s, 2
    while os.path.exists(os.path.join(home(), s)):
        s, n = f"{base} {n}", n + 1
    return s


def _write(p, code, change=None):
    """Save a version. The one before it stays in versions\\."""
    folder = p["folder"]
    os.makedirs(os.path.join(folder, "versions"), exist_ok=True)
    main = os.path.join(folder, p["file"])
    if os.path.isfile(main):
        ext = os.path.splitext(main)[1]
        shutil.copy2(main, os.path.join(folder, "versions", f"{p.get('version', 1):03d}{ext}"))
        p["version"] = p.get("version", 1) + 1
    else:
        p["version"] = 1
    os.makedirs(os.path.dirname(main), exist_ok=True)
    if p["kind"] == "unity":                                # first: when this does not work, his program stays as it was
        try:
            delivered = unity_maker.deliver(code, folder)
        except unity_maker.NoUnity as e:
            raise CannotBuild(str(e))
        if not delivered:
            raise CannotBuild("Unity could not build this version; the one before it is still there")
    with open(main, "w", encoding="utf-8", newline="\n") as f:
        f.write(code)
    if "three.min.js" in code and not os.path.isfile(os.path.join(folder, "three.min.js")):
        shutil.copy2(THREE, folder)
    if p["kind"] == "script":
        with open(os.path.join(folder, "Start.bat"), "w", encoding="utf-8") as f:
            f.write(f'@echo off\nchcp 65001 >nul\ncd /d "%~dp0"\n"{sys.executable}" main.py %*\npause\n')
    p["changed"] = time.time()
    if change:
        p.setdefault("changes", []).append({"text": change, "at": f"{datetime.datetime.now():%Y-%m-%d %H:%M}"})
    _save_card(p)


def _save_card(p):
    """Whole or not at all: a half written card made the project vanish from his list."""
    path = os.path.join(p["folder"], "project.json")
    with open(path + ".new", "w", encoding="utf-8") as f:
        json.dump({k: v for k, v in p.items() if k != "folder"}, f, ensure_ascii=False, indent=1)
    os.replace(path + ".new", path)


def undo(p):
    """Back to the version before. False when there is none."""
    n = p.get("version", 1) - 1
    ext = os.path.splitext(p["file"])[1]
    old = os.path.join(p["folder"], "versions", f"{n:03d}{ext}")
    if n < 1 or not os.path.isfile(old):
        return False
    shutil.copy2(old, os.path.join(p["folder"], p["file"]))
    os.remove(old)
    p["version"], p["changed"] = n, time.time()
    p["changes"] = p.get("changes", [])[:-1]
    _save_card(p)
    return True


def open_it(p):
    """Games and apps in a window of their own, websites in his browser, scripts: their folder."""
    main = os.path.join(p["folder"], p["file"])
    if p["kind"] == "script":
        os.startfile(p["folder"])
        return
    if p["kind"] == "unity":
        exe = unity_maker.program(p["folder"])
        if not exe:                                      # an older version came back (undo): make its program again
            with open(main, encoding="utf-8") as f:
                exe = unity_maker.program(p["folder"]) if unity_maker.deliver(f.read(), p["folder"]) else ""
        if exe:
            subprocess.Popen([exe], cwd=os.path.dirname(exe))
        else:
            os.startfile(p["folder"])
        return
    if p["kind"] in ("game", "app"):
        for base in ("PROGRAMFILES(X86)", "PROGRAMFILES"):
            edge = os.path.join(os.environ.get(base, ""), r"Microsoft\Edge\Application\msedge.exe")
            if os.path.isfile(edge):
                import pathlib
                subprocess.Popen([edge, "--app=" + pathlib.Path(main).as_uri(), "--start-maximized"])
                return
    os.startfile(main)


# ------------------------------------------------------------------ talking to the brains
def _brains(see=False):
    """Strong brains first; the small free plans (short answers only) last."""
    ids = llm.tier_models("smart") + [m for m in llm.tier_models("fast") if m not in llm.tier_models("smart")]
    small = [m for m in ids if (config.get(f"models.providers.{m.split(':', 1)[0]}") or {}).get("compact")]
    ids = [m for m in ids if m not in small] + small
    ids.sort(key=lambda m: time.time() - _slow.get(m, 0) < 7200)           # (sort keeps the order otherwise)
    return [m for m in ids if llm.can_see(m)] if see else ids


_slow = {}                               # brain -> when it was too slow for a long text: asked last for two hours


def race(messages, job, useful, patience=60, most=480):
    """(what useful() made of the answer, brain) from the first brain that delivers something of use, else ("", None).
    A second brain starts when the first is slow or brings nothing. After `most` seconds it is given up."""
    box, lock, done = [], threading.Lock(), threading.Event()
    both = _Either(job)
    ids = [m for m in _brains() if llm.available(m)] or _brains()
    lead = ids[0].split(":", 1)[0] if ids else ""
    orders = [ids, [m for m in ids if m.split(":", 1)[0] != lead] + ids[1:2]]
    running = [0]

    def work(order):
        try:
            text, model = ask(messages, both, order=order)
            code = useful(text)
            with lock:
                if code and not any(b[0] for b in box):
                    box.append((code, model))
                    both.over.set()
        except (CannotBuild, Stopped):
            pass
        except Exception as e:
            log_action("BUILD_ERROR", f"{type(e).__name__}: {e}")
        finally:
            with lock:
                running[0] -= 1
            done.set()
    started, t0 = 0, time.time()
    while not box:
        if job.cancel.is_set():
            both.over.set()
            raise Stopped()
        slow = time.time() - t0 > patience
        if time.time() - t0 > most:
            both.over.set()
            break
        if started < 2 and orders[started] and (started == 0 or slow or running[0] == 0):
            if started:
                job.note("asking a second brain too")
            with lock:
                running[0] += 1
            threading.Thread(target=work, args=(orders[started],), daemon=True, name="build-brain").start()
            started += 1
        elif running[0] == 0:
            break
        done.wait(0.3)
        done.clear()
    return box[0] if box else ("", None)


class _Either:
    """The job as seen by one of two brains: also over when the other one was quicker."""
    def __init__(self, job):
        self.job, self.over, self.waited = job, threading.Event(), 0
        self.cancel, self.note = self, job.note

    def is_set(self):
        return self.over.is_set() or self.job.cancel.is_set()

    def wait(self, seconds):
        end = time.time() + seconds
        while time.time() < end and not self.is_set():
            time.sleep(0.1)
        return self.is_set()


def ask(messages, job, see=False, most=32000, order=None):
    """One long answer, whole: an answer that was cut off is continued."""
    parts, model = [], None
    for _ in range(5):
        if job.cancel.is_set():
            raise Stopped()
        long = {"timeout": 90, "total": 420, "max_tokens": most, "effort": "medium"}
        extra = [{"role": "assistant", "content": "".join(parts)}, {"role": "user", "content":
                 "You were cut off. Continue exactly where you stopped, starting with the very next character. Repeat nothing, no comments."}] if parts else []
        try:
            try:
                m, model = llm.chat(messages + extra, None, "smart", cancel=job.cancel, hedge=False, only=([model] if parts else order or _brains(see)), long=long)
            finally:
                _slow.update({x: time.time() for x in long.get("slow", [])})
        except llm.Cancelled:
            raise Stopped() from None
        except llm.AllModelsFailed as e:
            wait = llm.soonest_back(("smart", "fast"))
            if parts or wait is None or wait > 120 or getattr(job, "waited", 0) > 3:
                log_action("BUILD_NO_BRAIN", str(e)[:400])
                raise CannotBuild("every brain I can use is busy or used up for now") from None
            job.waited = getattr(job, "waited", 0) + 1
            wait = max(wait, 8)
            job.note(f"every brain is busy: waiting {wait:.0f} s")
            if job.cancel.wait(wait):
                raise Stopped() from None
            continue
        text = m.get("content") or ""
        if parts:
            text = re.sub(r"^\s*```\w*\n", "", text)
        parts.append(text)
        if long.get("finish") != "length":
            break
        job.note("a long one: writing the rest")
    return "".join(parts), model


def code_of(text, kind):
    """The program inside an answer, or ''."""
    blocks = re.findall(r"```[\w-]*[ \t]*\r?\n(.*?)(?:\n```|\Z)", text, re.S)
    if kind in FILE:
        return max(blocks, key=len, default="").strip() + "\n" if blocks else ""
    for t in sorted(blocks, key=len, reverse=True) + [text]:
        m = re.search(r"(?is)<!doctype html.*</html>|<html.*</html>", t)
        if m:
            return m.group(0) + "\n"
    return ""


EDIT = re.compile(r"<{5,}[ \t]*SEARCH[ \t]*\r?\n(.*?)\r?\n?={5,}[ \t]*\r?\n(.*?)\r?\n?>{5,}[ \t]*REPLACE", re.S)


def apply_edits(code, answer):
    """(new code, how many corrections fitted, the ones that did not)."""
    done, missed = 0, []
    for old, new in EDIT.findall(answer):
        if old.strip() and code.count(old) == 1:
            code = code.replace(old, new)
            done += 1
            continue
        want = [l.strip() for l in old.splitlines() if l.strip()]             # same lines, other spaces
        lines = code.splitlines()
        real = [(i, l.strip()) for i, l in enumerate(lines) if l.strip()]
        hits = [k for k in range(len(real) - len(want) + 1) if [x[1] for x in real[k:k + len(want)]] == want] if want else []
        if len(hits) == 1:
            a, b = real[hits[0]][0], real[hits[0] + len(want) - 1][0]
            code = "\n".join(lines[:a] + new.splitlines() + lines[b + 1:]) + "\n"
            done += 1
        else:
            missed.append(old[:300])
    return code, done, missed


def secure(code):
    """A page from an AI gets a fence: no program code from the internet, whatever it was told."""
    code = re.sub(r"(?i)<meta[^>]+content-security-policy[^>]*>\s*", "", code)
    fence = ("<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'self' 'unsafe-inline' data: blob: file:; "
             "script-src 'self' 'unsafe-inline' 'unsafe-eval' blob: file:; connect-src https: data: blob:; img-src https: data: blob: file:; "
             "form-action 'none'\">")
    if re.search(r"(?i)<head[^>]*>", code):
        return re.sub(r"(?i)(<head[^>]*>)", lambda m: m.group(1) + "\n" + fence, code, count=1)
    return re.sub(r"(?i)(<html[^>]*>)", lambda m: m.group(1) + "\n<head>" + fence + "</head>", code, count=1)


# ------------------------------------------------------------------ trying it out
def try_out(code, kind, cancel=None):
    """{"errors", "warnings", "shots", "tests"}: what happens when it is really used."""
    if kind == "unity":
        try:
            return unity_maker.try_out(code, cancel)
        except unity_maker.NoUnity as e:
            raise CannotBuild(str(e))
    folder = tempfile.mkdtemp(prefix="jarvis_try_") if kind != "script" else None
    try:
        if kind == "script":
            from core import sandbox
            folder = sandbox.new_folder()
            path = os.path.join(folder, "main.py")
            with open(path, "w", encoding="utf-8") as f:
                f.write(code)
            r = sandbox.run(path, folder, timeout=60, args=["--selftest"], cancel=cancel)
            return {"errors": [] if r["ok"] else [("It took longer than 60 s. " if r["timed_out"] else "") + (r["stderr"] or r["stdout"])[-1500:]],
                    "warnings": [], "shots": [], "tests": []}
        path = os.path.join(folder, "index.html")
        with open(path, "w", encoding="utf-8") as f:
            f.write(code)
        if "three.min.js" in code:
            shutil.copy2(THREE, folder)
        proc = subprocess.Popen([sys.executable, "-X", "utf8", os.path.join(ROOT, "core", "page_check.py"), path, kind,
                                 config.get("browser.channel", "msedge")], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        box = {}
        th = threading.Thread(target=lambda: box.update(zip(("out", "err"), proc.communicate())), daemon=True)
        th.start()
        end = time.time() + 75
        while th.is_alive() and time.time() < end and not (cancel and cancel.is_set()):
            th.join(0.2)
        late = th.is_alive()
        if late:                                         # an endless loop in the page: the browser it started must go too
            _end_tree(proc.pid)
            th.join(5)
        if cancel and cancel.is_set():
            raise Stopped()
        out = (box.get("out") or b"").decode("utf-8", "replace")
        m = re.search(r"@@RESULT (.*)", out)
        if m:
            return json.loads(m.group(1))
        at = (re.findall(r"@@AT (.*)", out) or [""])[-1].strip()
        if late and at:
            return {"errors": [f"The page froze (an endless loop, or far too much work per frame): it stopped answering in {at}."],
                    "warnings": [], "shots": [], "tests": []}
        why = (box.get("err") or b"").decode("utf-8", "replace").strip()[-400:]
        log_action("BUILD_CHECK_FAILED", why or "no result")
        return {"errors": [], "warnings": [], "shots": [], "tests": [], "untested": why or "the test browser did not start"}
    finally:
        if folder and kind != "script":
            shutil.rmtree(folder, ignore_errors=True)


def _end_tree(pid):
    import psutil
    try:
        me = psutil.Process(pid)
        for p in me.children(recursive=True) + [me]:
            try:
                p.kill()
            except psutil.Error:
                pass
    except psutil.Error:
        pass


def _rules(kind, wish=""):
    if kind == "unity":
        return unity_maker.rules()
    from core.voice import has_arabic
    named = re.search(r"(?i)\bin (arabic|english|french|german|spanish|turkish|hebrew|italian|russian)\b", wish)
    lang = named.group(1).title() if named else "Arabic" if has_arabic(wish) else "English"
    return (SCRIPT if kind == "script" else RULES + ("\n" + GAME if kind == "game" else "")) + \
        f"\n- Every text he sees in it is in {lang}" + (' (dir="rtl").' if lang in ("Arabic", "Hebrew") else ".")


def _correct(code, kind, wish, problem, job):
    """Ask for corrections and put them in. Returns the new code ('' = the answer was no use)."""
    lang = {"script": "python", "unity": "csharp"}.get(kind, "html")
    base = [{"role": "system", "content": _rules(kind, wish)},
            {"role": "user", "content": f"What he wants: {wish}\n\nThe current file:\n```{lang}\n{code}\n```\n\n{problem}\n\n{EDITS}"}]
    answer, _ = race(base, job, lambda text: text if EDIT.search(text) or code_of(text, kind) else "")
    if not answer:
        return ""
    whole = code_of(answer, kind) if not EDIT.search(answer) else ""
    if whole and len(whole) > 0.4 * len(code):
        return whole
    new, done, missed = apply_edits(code, answer)
    if missed:
        job.note(f"{len(missed)} correction(s) did not fit: asking again")
        again, _ = ask(base + [{"role": "assistant", "content": answer}, {"role": "user", "content":
                       "The other corrections are in. These SEARCH parts were not found exactly once in the file:\n" + "\n---\n".join(missed) +
                       f"\n\nThis is the file now:\n```{lang}\n{new}\n```\nSend only the missing corrections again, copied exactly.\n\n{EDITS}"}], job)
        new, more, _ = apply_edits(new, again)
        done += more
    return new if done else ""


def _late(job):
    if not hasattr(job, "build_start"):
        job.build_start = time.time()
    return time.time() - job.build_start > LONGEST


def _repair(code, kind, wish, job):
    """Test, correct, test again. Returns (best code, its test result)."""
    best, best_r = code, None
    for n in range(ROUNDS + 1):
        job.note("trying it out" if n == 0 else f"trying it out again ({n})")
        r = try_out(code, kind, job.cancel)
        if best_r is None or len(r["errors"]) <= len(best_r["errors"]):
            best, best_r = code, r
        if not r["errors"] or n == ROUNDS or _late(job):
            break
        job.note(f"found {len(r['errors'])} problem(s): {r['errors'][0][:110]}")
        new = _correct(best, kind, wish, ("It was compiled and played in Unity" if kind == "unity" else "It was tested for real") + ". Problems found:\n- " + "\n- ".join((best_r["errors"] + best_r["warnings"])[:10]) +
                       "\nFind the real cause of each and correct it. If a selfTest check itself is wrong, correct the check; never weaken a check to hide a real fault.", job)
        if not new:
            break
        code = new if kind in FILE else secure(new)
    return best, best_r


def _review(code, kind, wish, r, job):
    """A brain that sees looks at the pictures. Returns a better version, or the same one."""
    if not r["shots"] or r["errors"] or _late(job) or not _brains(see=True):
        return code, r
    job.note("looking at it")
    look = [{"type": "text", "text": f"He asked for: {wish}\nThese are pictures of the {kind} you made: when opened, in use, later. They were taken by an automatic "
             "test that plays badly, so a lost game is normal. As a strict art director and tester, name at most 5 things that are really wrong or clearly "
             "missing compared with what he asked for. In a game ask yourself first: do I SEE the thing the player controls, whole and not covered? Do I see "
             "what he must hit, dodge or collect? Is it bright enough? Then: broken layout, overlapping or unreadable text, things outside the screen, ugly or empty areas, a wish "
             "that was forgotten. One line each, concrete. If it is good, answer only: OK"}] + [
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + s}} for s in r["shots"]]
    try:
        said, _ = ask([{"role": "user", "content": look}], job, see=True, most=6000)
    except CannotBuild:
        return code, r
    said = said.strip()
    if len(said) < 12 or re.match(r"(?i)\W*ok\b", said):
        return code, r
    job.note("improving: " + said.splitlines()[0][:110])
    try:
        new = _correct(code, kind, wish, "Someone looked at it and found:\n" + said[:1800] + "\nImprove these points without breaking anything.", job)
        if not new:
            return code, r
        new, r2 = _repair(new if kind in FILE else secure(new), kind, wish, job)
        return (new, r2) if len(r2["errors"]) <= len(r["errors"]) else (code, r)
    except CannotBuild:
        return code, r


def _title(code, kind, wish):
    if kind == "unity":
        return unity_maker.title_of(code) or "Unity game"
    m = re.search(r"(?is)<title>(.*?)</title>", code) if kind != "script" else re.search(r'^\s*(?:"""|\'\'\'|#)\s*([^\n"\']{3,60})', code)
    t = re.sub(r"\s+", " ", m.group(1)).strip() if m else ""
    import html
    return html.unescape(t)[:60] or wish[:40]


def _left(r):
    if r.get("untested"):
        return " I could not test it here, so please try it."
    return f" One thing is not right yet: {r['errors'][0][:140]}. Tell me to fix it." if r["errors"] else ""


# ------------------------------------------------------------------ the two jobs
def make(wish, kind, job, name="", show=True):
    """Make something new. Returns the project."""
    kind = kind if kind in KINDS or kind == "unity" else "app"
    _late(job)                                           # (starts the clock)
    job.note("designing and writing it")
    code = ""
    for attempt in range(2):
        code, model = race([{"role": "system", "content": _rules(kind, wish)}, {"role": "user", "content":
                          f"He asked (by voice, words may be misheard): \"{wish}\"" + (f"\nName: {name}" if name else "") +
                          f"\nThink about what would make this {'game' if kind == 'unity' else kind} really good, then write it completely. Answer with the file in one code block, nothing else."}], job, lambda text: code_of(text, kind))
        if code:
            break
        if attempt == 0:
            job.note("no complete program came back: asking again")
            if job.cancel.wait(15):
                raise Stopped()
    else:
        raise CannotBuild("no brain gave me a complete program; the free ones may be used up for today")
    if kind not in FILE:
        code = secure(code)
    code, r = _repair(code, kind, wish, job)
    if r.get("broken") or r.get("refused"):               # nothing that could be opened: say so instead of "ready"
        raise CannotBuild("the program did not compile in Unity after several corrections. A stronger brain or a simpler wish helps; try again")
    if kind != "script":
        for _ in range(2):                               # look, improve, look once more
            before = code
            code, r = _review(code, kind, wish, r, job)
            if code == before:
                break
    title = name or _title(code, kind, wish)
    p = {"folder": os.path.join(home(), _slug(title)), "title": title, "kind": kind, "request": wish, "file": FILE.get(kind, "index.html"),
         "created": time.time(), "brain": model}
    _write(p, code)
    p["left"] = _left(r)
    log_action("BUILT", f"{kind} '{title}' by {model}, {len(code)} characters, {len(r['errors'])} error(s) left, {len(r['tests'])} own checks")
    if show:
        open_it(p)
    return p


def change(p, wish, job, show=True):
    """Change something that was made before."""
    with open(os.path.join(p["folder"], p["file"]), encoding="utf-8") as f:
        code = f.read()
    _late(job)
    job.note("changing it: " + wish[:80])
    goal = p.get("request", "") + "".join(f"\nLater he asked: {c['text']}" for c in p.get("changes", [])[-6:]) + f"\nNow he asks: {wish}"
    before = try_out(code, p["kind"], job.cancel) if re.search(r"(?i)fix|work|broken|bug|crash|error|stuck|خراب|مش شغال|صلح|خطأ", wish) else {"errors": []}
    new = _correct(code, p["kind"], goal, f"Do this now, completely: \"{wish}\". Keep the self test up to date." +
                   ("\nA test found: " + "; ".join(before["errors"]) if before["errors"] else ""), job)
    if not new or new == code:
        raise CannotBuild("the brain did not give me a change that fits")
    new, r = _repair(new if p["kind"] in FILE else secure(new), p["kind"], goal, job)
    if r.get("broken") or r.get("refused"):
        raise CannotBuild("the change did not compile in Unity, so I left the game as it was")
    _write(p, new, wish)
    p["left"] = _left(r)
    log_action("BUILT", f"changed '{p['title']}': {wish[:100]}, {len(r['errors'])} error(s) left")
    if show:
        open_it(p)
    return p


def start(what, work, done, tech=""):
    """Run make / change in the background and tell him when it is finished. done(project) -> sentence. tech: how it is made (he asks for it)."""
    def run(job):
        with _one:
            if job.cancel.is_set():
                return "stopped"
            current.update(what=what, since=time.time(), tech=tech)
            try:
                p = work(job)
                said = done(p) + p.get("left", "")
            except Stopped:
                return "stopped"
            except CannotBuild as e:
                said = f"Sorry sir, I could not finish {what}: {e}."
                job.failed = True
            except Exception as e:
                log_action("BUILD_ERROR", f"{type(e).__name__}: {e}")
                said = f"Sorry sir, something went wrong while I was making {what}. It is in the log."
                job.failed = True
            finally:
                current.clear()
        events.notify("jobs", said, "Jarvis made something" if not getattr(job, "failed", False) else "Jarvis")
        return said
    waiting = _one.locked()
    return jobs.start_job(what, run, kind="build", announce=False), waiting


# ------------------------------------------------------------------ "make me a game" needs no brain to be understood
_LEAD = (r"^(?:(?:hey|hi|ok|okay|please|jarvis|now|so|can you|could you|would you|will you|i want you to|i need you to|i'd like you to|let's|"
         r"go|go ahead and|just|يا|جارفس|جارفيس|لو سمحت|ممكن|بدي(?: إياك| اياك| منك)?)[\s,،.!]+)*")
_MAKE = re.compile(_LEAD + r"(?:make|build|create|code|program|develop|design|write)(?: me| us| for me)?(?: a| an| another| one| some)(?: \S+){0,7}? ?"
                   r"\b(game|quiz|web ?site|web ?page|landing page|web ?app|app|application|calculator|dashboard|stopwatch|python script|script|python program)s?\b(.*)$", re.I)
_MAKE_AR = re.compile(_LEAD + r"(?:[اإأ]عمل|تعمل|[اإأ]صنع|تصنع|سوي|تسوي|برمج|تبرمج|صمم|تصمم|[اإأ]بني|تبني|[اإأ]نشئ)(?:ل?ي|\s?لي|\s?إلي)?(?: \S+){0,2}? ?(لعبة|لعبه|موقع|تطبيق|صفحة ويب|سكربت)(.*)$")
_AGAIN = re.compile(_LEAD + r"(?:(?:try|do|make|build|rebuild|remake|create|building|making)\s+)*(?:me )?(?:it|that|this|(?:the )?same(?: \w+){0,3}|(?:that|this) (?:\w+ )?game)(?: again)?,?(?: but)?(?: made| built)? "
                    r"(?:with|in|on|using|by) (?:the )?unity(?: \w+)?(?: please| instead| now| this time)*[.!?]*$", re.I)
_ELSE = re.compile(r"(?i)\b(minecraft|roblox|unreal|godot|fortnite|scratch|valorant|chess\.com|steam|word document|powerpoint|presentation|excel|spreadsheet|"
                   r"playlist|folder|shortcut|reminder|account|server|event|note|mood|mode|video|tutorial|idea|plan|list|picture|image|logo|report|essay|story|"
                   r"game (?:plan|night|mode|server|bar|pass)|app (?:open|start|run)\w*)\b|ماينكرافت|روبلوكس|فيديو|صورة|مجلد|تذكير")


def understand(text):
    """(kind, wish) when the whole sentence is a wish for something new to be made, else None (the brain decides)."""
    t = re.sub(r"\s+", " ", (text or "").strip())
    if _AGAIN.match(t) and unity_maker.wanted(t):        # "the same space game but on unity": the last game, now with Unity
        last = next((p for p in projects() if p["kind"] in ("game", "app", "unity")), None)
        return ("game", t + f"\nThe game he means: {last['title']}. {last.get('request', '')}"[:900]) if last else None
    m = _MAKE.match(t) or _MAKE_AR.match(t)
    if not m or _ELSE.search(t) or len(t) > 1500:
        return None
    from core import planner
    if planner.actions_wanted(t) > 1:                    # "... and email it to Sam": more than one job
        return None
    word = m.group(1).lower()
    kind = "game" if word in ("game", "quiz", "لعبة", "لعبه") else "script" if "script" in word or "python" in word or word == "سكربت" else \
        "website" if re.search(r"site|page|موقع|صفحة", word) else "app"
    return kind, t
