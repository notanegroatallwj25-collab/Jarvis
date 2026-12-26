"""Small games with the real Unity editor. core/builder.py writes and repairs the program (Game.cs); this file compiles it with the Unity
that is installed on this PC (no window opens), plays the finished game on an invisible desktop, and hands over the errors and pictures.

One warm workspace (runtime\\unity) is used for every game: the first build takes a minute or two, the next ones about 15 seconds.
Only the finished project is copied to Documents\\Jarvis Creations: it can be opened in Unity Hub like any other project."""
import base64, glob, hashlib, io, json, os, re, shutil, subprocess, tempfile, threading, time
from core.config import ROOT
from core.logger import log_action

PARTS = os.path.join(ROOT, "core", "unity")
FIRST, LATER = 600, 300                  # seconds a build may take
_lock = threading.Lock()

WANTED = re.compile(r"(?i)\bunity(?:[ -]?(?:3d|2d|engine|hub))?\b|يونيتي|يونتي|يونيتى")
_NOT = re.compile(r"(?i)\b(?:not|without|no|instead of|don'?t use|never)\s+(?:use |using |with |in |the )*unity\b|(?:بدون|مش)\s*(?:ب|في )?(?:يونيتي|يونتي)")
OTHER = re.compile(r"(?i)\b(?:with|in|on|using|use|by)\s+(?:the )?(unreal(?: engine)?|godot|roblox(?: studio)?|game ?maker|cryengine|rpg maker)\b")

RULES = """You are an expert Unity developer. You write ONE complete C# file, Game.cs, for Unity %s (built-in render pipeline, Windows).
- The first line is a comment with a short, good name: // Title: Star Dash
- It has "public class Game : MonoBehaviour" (no namespace). The scene is empty except for a Main Camera, a Directional Light and one object with this Game component. Create EVERYTHING else from code. More classes may follow in the same file.
- There are no pictures, models, prefabs, tags, layers or packages: build things from several primitives (a ship = body + wings + engine glow), Mesh, LineRenderer or generated textures. No TextMeshPro, no UnityEngine.UI, no Canvas, no new Input System.
- These helpers exist already. Use them with exactly these parameters and do not write them again:
  Material J.Mat(Color color, float glow = 0, bool transparent = false)
  GameObject J.Shape(PrimitiveType type, Vector3 localPosition, Vector3 localScale, Color color, float glow = 0, Transform parent = null)   // brings a collider
  Ready models, use them where they fit instead of building your own (each has one trigger collider; turn and scale them as you like):
  GameObject J.Ship(Vector3 position, Color color, Color light)     // about 2 wide, 2 long, nose to +z. In a game seen from the side turn it with Quaternion.Euler(0, 90, 0) or as needed
  GameObject J.Saucer(Vector3 position, Color color, Color light)   // enemy, about 2 wide
  GameObject J.Rock(Vector3 position, float size, Color color)
  GameObject J.Car(Vector3 position, Color color)                   // 1.6 wide, 3.2 long, drives to +z, wheels on y
  ParticleSystem J.Stars(int count = 600, Vector3? drift = null)    // the starry sky behind everything, call it once AFTER placing the camera. drift = how it moves, e.g. new Vector3(0, 0, -20). Never make stars from spheres
  GameObject J.Grid(float y, float size, float step, Color line)    // dark floor with shining lines
  void J.Trail(GameObject moving, Color color, float width = 0.3f, float seconds = 0.4f)   // a shining tail: engines, bullets
  void J.Burst(Vector3 position, Color color, int count = 24, float speed = 6, float size = 0.25f)
  void J.Beep(float frequency, float seconds, float volume = 0.25f, float slide = 0, bool noise = false);   bool J.Muted
  Only inside OnGUI (x, y, sizes are parts of the screen from 0 to 1; 0,0 = top left; x, y = the MIDDLE of a button, panel or centred text, so 0.5 is the middle of the screen):
  void J.Text(string text, float x, float y, float size = 0.05f, Color? color = null, TextAnchor anchor = TextAnchor.MiddleCenter)
  bool J.Button(string text, float x, float y, float width = 0.25f, float height = 0.09f)   // true when pressed
  void J.Panel(float x, float y, float width, float height, float dark = 0.6f)
- All text and buttons are made with these, in OnGUI. Let nothing overlap.
- Keys and mouse with the classic Input class. Never use Shader.Find; get materials from J.Mat.
- Not allowed (the build refuses it): files, internet, other programs, reflection, UnityEditor, #if, unsafe code. PlayerPrefs is fine for the best score.
- public string SelfTest() in class Game: 3 to 6 quick checks of the real rules (scoring, hits, lives), calling the same functions the game uses. It returns "" when all is right, else what failed. It must not wait or depend on random numbers.
- Unity 6 names: Rigidbody.linearVelocity (not velocity), FindFirstObjectByType. Destroy what leaves the screen."""
GAME = """The game:
- SMALL and finished: at most about 450 lines, one good idea that is fun. No half-done features, no TODO.
- A start screen (title, one line on how to play, Start button; Enter and Space start too), play, pause (P or Esc), game over with score, best score and Play again (Enter too).
- Arrows AND WASD move, Space or the mouse for the action. It starts easy and gets harder; the first ten seconds must be survivable.
- The camera has a dark plain background already; set its position and rotation (a camera behind and above, looking slightly down on the action along +z, looks best) and turn the light. The things of the game are big enough: the player about a tenth of the screen width. What the player controls is always whole and clearly visible, and so is what must be hit, dodged or collected. Bright colours against a calm background.
- It looks good, never like bare boxes: perspective camera with depth, every ship, enemy, car or person built from at least 5 fitting parts (rotated cubes, spheres, capsules, cylinders) (or a ready model) with 2 or 3 matching colours, glow 1 to 3 only on small details, trails behind fast things, slow turning or bobbing, a background with depth (stars, hills, buildings, a grid) in dark calm colours.
- Particles, sounds and small camera movement for hits and points. M mutes.
- Restart by clearing the lists and objects, not by loading the scene again."""

_BANNED = re.compile(r"\b(IO|Net|Diagnostics|Reflection|InteropServices|CompilerServices|Win32|Process|ProcessStartInfo|File|FileInfo|FileStream|Directory|DirectoryInfo|StreamWriter|StreamReader|"
                     r"Environment|Registry|DllImport|extern|unsafe|UnityEditor|AssetDatabase|OpenURL|UnityWebRequest|WWW|Networking|Assembly|Activator|AppDomain|InvokeMember|GetMethod|"
                     r"Marshal|IntPtr|WebClient|HttpClient|Socket|dynamic|InitializeOnLoad\w*|ExecuteInEditMode|ExecuteAlways|OnValidate|Threading|ScreenCapture|AssetBundle|persistentDataPath|JarvisTest)\b")


class NoUnity(Exception):
    """A sentence for him: why Unity cannot be used here."""


def wanted(text):
    return bool(WANTED.search(text or "")) and not _NOT.search(text or "")


def editors():
    """[(version, Unity.exe)] that can build Windows programs, the best one first."""
    places = [os.path.join(os.environ.get(p, ""), "Unity", "Hub", "Editor") for p in ("PROGRAMFILES", "PROGRAMFILES(X86)")]
    try:
        with open(os.path.join(os.environ.get("APPDATA", ""), "UnityHub", "secondaryInstallPath.json"), encoding="utf-8") as f:
            places.append(json.load(f))
    except (OSError, ValueError):
        pass
    out = {}
    for place in places:
        for exe in glob.glob(os.path.join(glob.escape(place), "*", "Editor", "Unity.exe")) if place and isinstance(place, str) else []:
            v = os.path.basename(os.path.dirname(os.path.dirname(exe)))
            if re.match(r"\d{4}\.\d", v) and int(v[:4]) >= 6000 and os.path.isdir(os.path.join(os.path.dirname(exe), "Data", "PlaybackEngines", "windowsstandalonesupport")):
                out[v] = exe
    number = lambda v: [int(n) for n in re.findall(r"\d+", v)]
    long = lambda v: number(v)[:2] in ([6000, 0], [6000, 3])            # the long-term versions change least
    return sorted(out.items(), key=lambda e: (long(e[0]), number(e[0])), reverse=True)


def ready():
    """The editor to use, or NoUnity with the reason."""
    found = editors()
    if found:
        return found[0]
    raise NoUnity("Unity 6 with Windows Build Support is not installed on this PC. Install it with Unity Hub (free), sign in there once, then ask again")


def rules():
    found = editors()
    return RULES % (found[0][0] if found else "6") + "\n" + GAME + "\n- Every text in the game is in English (Unity's simple text cannot join Arabic letters)."


def not_allowed(code):
    """Words in the program that could reach files, internet or other programs: []. Text and comments do not count."""
    if re.search(r"\\u[0-9a-fA-F]{4}|\\U[0-9a-fA-F]{8}", code):
        return ["unicode escapes"]
    bare = re.sub(r'//[^\n]*|/\*.*?\*/|@"(?:[^"]|"")*"|\'(?:\\.|[^\'\\\n])\'|"(?:\\.|[^"\\\n])*"', lambda m: " " if m.group(0)[0] == "/" else '""', code, flags=re.S)
    inside = " ".join(re.findall(r'\{([^{}"]*)\}', " ".join(re.findall(r'\$@?"(?:\\.|[^"\\\n])*"', code))))            # $"{this runs}"
    bad = set(_BANNED.findall(bare + " " + inside))
    if re.search(r"(?m)^\s*#", bare):
        bad.add("#if and other # lines")
    return sorted(bad)


def title_of(code):
    m = re.search(r"//\s*Title:\s*([^\r\n]{2,60})", code)
    return re.sub(r"[^\w\- '!?&:]+", "", m.group(1)).strip() if m else ""


def _put(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        with open(path, encoding="utf-8") as f:
            if f.read() == text:                         # an unchanged file is not compiled again
                return
    except OSError:
        pass
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _workspace(version, code):
    base = os.path.join(ROOT, "runtime", "unity", version)
    for name, to in (("Jarvis.cs", "Assets/Jarvis/Jarvis.cs"), ("JarvisTest.cs", "Assets/Jarvis/JarvisTest.cs"), ("JarvisBuild.cs", "Assets/Jarvis/Editor/JarvisBuild.cs")):
        with open(os.path.join(PARTS, name + ".txt"), encoding="utf-8") as f:
            _put(os.path.join(base, to), f.read())
    _put(os.path.join(base, "Assets", "Game.cs"), code)
    if not os.path.isfile(os.path.join(base, "Packages", "manifest.json")):
        mods = "animation audio imageconversion imgui jsonserialize particlesystem physics physics2d screencapture".split()
        _put(os.path.join(base, "Packages", "manifest.json"), json.dumps({"dependencies": {f"com.unity.modules.{m}": "1.0.0" for m in mods}}, indent=1))
        _put(os.path.join(base, "ProjectSettings", "ProjectVersion.txt"), f"m_EditorVersion: {version}\n")
    return base


def _stamp(code):
    return hashlib.sha256(code.encode()).hexdigest()


def build(code, cancel=None):
    """(workspace, []) or (workspace, what the compiler says)."""
    from core import builder, model_bridge
    version, exe = ready()
    base = _workspace(version, code)
    mark, log = os.path.join(base, "Build", "source.txt"), os.path.join(base, "build.log")
    try:
        with open(mark, encoding="utf-8") as f:
            if f.read() == _stamp(code) and os.path.isfile(os.path.join(base, "Build", "Game.exe")):
                return base, []
    except OSError:
        pass
    shutil.rmtree(os.path.join(base, "Build"), ignore_errors=True)
    end = time.time() + (LATER if os.path.isdir(os.path.join(base, "Library", "ScriptAssemblies")) else FIRST)
    env = dict(model_bridge.clean_env(), JARVIS_TITLE=title_of(code) or "Game")
    proc = subprocess.Popen([exe, "-batchmode", "-quit", "-projectPath", base, "-executeMethod", "JarvisBuild.Build", "-logFile", log], env=env,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
    while proc.poll() is None:
        if cancel and cancel.is_set():
            builder._end_tree(proc.pid)
            raise builder.Stopped()
        if time.time() > end:
            builder._end_tree(proc.pid)
            raise NoUnity("Unity did not finish building in time")
        time.sleep(0.2)
    try:
        with open(log, encoding="utf-8", errors="replace") as f:
            said = f.read()
    except OSError:
        said = ""
    if proc.returncode == 0 and "JARVIS_BUILD Succeeded" in said:
        _put(mark, _stamp(code))
        return base, []
    wrong = list(dict.fromkeys(m.strip() for m in re.findall(r"(?m)^Assets[\\/][^\n]*?: error [^\n]*", said)))
    if wrong:
        return base, wrong[:12]
    log_action("UNITY_FAILED", f"exit {proc.returncode}: {said[-600:]}")
    if re.search(r"(?i)no valid unity editor license|no ulf license|license is not (?:active|valid)|com\.unity\.editor\.headless", said):
        raise NoUnity("Unity has no active licence on this PC. Open Unity Hub, sign in, and take the free Personal licence")
    if "another Unity instance is running" in said:
        raise NoUnity("Unity already has my workspace open. Close that Unity window")
    raise NoUnity("Unity could not build it; the reason is in my log")


def play(base, cancel=None):
    """Play the finished game on a desktop nobody sees. Returns {"errors", "warnings", "shots", "tests"}."""
    import win32con, win32event, win32process, win32service
    from core import builder, model_bridge
    from PIL import Image, ImageChops, ImageStat
    out = tempfile.mkdtemp(prefix="jarvis_unity_")
    desk = win32service.CreateDesktop("JarvisUnity", 0, win32con.GENERIC_ALL, None)
    try:
        si = win32process.STARTUPINFO()
        si.lpDesktop = "winsta0\\JarvisUnity"
        exe = os.path.join(base, "Build", "Game.exe")
        args = [exe, "-jarvistest", out, "-logFile", os.path.join(out, "player.log"), "-screen-fullscreen", "0", "-screen-width", "1280", "-screen-height", "720"]
        h, th, pid, _ = win32process.CreateProcess(None, subprocess.list2cmdline(args), None, None, False,
                                                   win32con.CREATE_NO_WINDOW | win32process.BELOW_NORMAL_PRIORITY_CLASS, model_bridge.clean_env(), out, si)
        th.Close()
        end, late = time.time() + 50, False
        while win32event.WaitForSingleObject(h, 200) != win32event.WAIT_OBJECT_0:
            stop = cancel and cancel.is_set()
            late = time.time() > end
            if stop or late:
                builder._end_tree(pid)
                win32event.WaitForSingleObject(h, 5000)
                if stop:
                    raise builder.Stopped()
                break
        h.Close()
        errors, warnings, tests, ended, fps = [], [], [], False, None
        try:
            with open(os.path.join(out, "result.txt"), encoding="utf-8") as f:
                for line in f:
                    kind, _, text = line.rstrip("\n").partition("\t")
                    if kind == "ERROR":
                        errors.append("While playing: " + text)
                    elif kind == "SELFTEST":
                        tests.append({"name": "SelfTest", "ok": not text.strip(), "info": text})
                        if text.strip():
                            errors.append("SelfTest says: " + text[:400])
                    elif kind == "FPS":
                        fps = float(text)
                    ended = ended or kind == "END"
        except OSError:
            pass
        pics = []
        for p in sorted(glob.glob(os.path.join(glob.escape(out), "shot*.png"))):
            try:
                with Image.open(p) as im:
                    pics.append(im.convert("RGB").copy())
            except OSError:
                pass
        if not ended:
            if not pics and not errors and not late:
                return {"errors": [], "warnings": [], "shots": [], "tests": [], "untested": "the game could not be started on the invisible desktop"}
            errors.append("The game froze: an endless loop, or far too much work per frame" if late else "The game closed by itself while it was played")
        same = lambda a, b: sum(ImageStat.Stat(ImageChops.difference(a.resize((160, 90)), b.resize((160, 90)))).mean) < 0.6
        if pics and max(hi - lo for lo, hi in pics[-1].getextrema()) < 12:
            errors.append("The screen is one empty colour while playing: check the camera position, its direction and the light")
        elif len(pics) > 1 and same(pics[0], pics[1]):
            errors.append("Nothing changed after pressing Enter on the start screen and then the arrow keys and Space: Enter must start the game")
        if fps is not None and fps < 20:
            warnings.append(f"It runs slowly: {fps:.0f} pictures per second")
        shots = []
        for im in pics:
            im.thumbnail((960, 960))
            b = io.BytesIO()
            im.save(b, "JPEG", quality=82)
            shots.append(base64.b64encode(b.getvalue()).decode())
        return {"errors": errors[:10], "warnings": warnings, "shots": shots, "tests": tests}
    finally:
        desk.CloseDesktop()
        shutil.rmtree(out, ignore_errors=True)


def try_out(code, cancel=None):
    bad = not_allowed(code)
    if bad:
        return {"errors": ["Not allowed in the program, use another way or another name: " + ", ".join(bad)], "warnings": [], "shots": [], "tests": [], "refused": True}
    with _lock:
        base, wrong = build(code, cancel)
        return {"errors": wrong, "warnings": [], "shots": [], "tests": [], "broken": True} if wrong else play(base, cancel)


def deliver(code, folder, cancel=None):
    """Put the Unity project and the finished program into his folder. False = this version does not compile."""
    if not_allowed(code):
        return False
    exe = os.path.join(folder, "Build", "Game.exe")
    if os.path.isfile(exe):
        try:
            open(exe, "r+b").close()
        except OSError:                                     # Windows keeps a running program locked: half of the new version would be copied
            raise NoUnity("the game is still open: close it, then tell me again. Nothing was changed")
    with _lock:
        base, wrong = build(code, cancel)
        if wrong:
            return False
        for d in ("Assets", "Packages", "ProjectSettings", "Build"):
            shutil.copytree(os.path.join(base, d), os.path.join(folder, d), dirs_exist_ok=True)
    return True


def program(folder):
    """The finished Game.exe of a project, when it fits the program text that is there now. Else ''."""
    try:
        with open(os.path.join(folder, "Build", "source.txt"), encoding="utf-8") as f, open(os.path.join(folder, "Assets", "Game.cs"), encoding="utf-8") as g:
            fits = f.read() == _stamp(g.read())
    except OSError:
        return ""
    exe = os.path.join(folder, "Build", "Game.exe")
    return exe if fits and os.path.isfile(exe) else ""
