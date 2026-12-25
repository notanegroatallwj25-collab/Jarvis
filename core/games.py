"""Which games are really installed on this PC (Steam, Riot, Epic, Xbox, Minecraft, game folders), and starting them.

A shortcut proves nothing: his VALORANT shortcut pointed to a drive the game had left, and Steam keeps shortcuts of games
that are gone. So a game counts only when its files are on the disk, and 'it opened' only when its process is running."""
import difflib, glob, json, os, re, string, time
from core.desktop import Done, _never, wait_for, windows
from core.logger import log_action

NOT_GAMES = {"228980", "431960", "993090"}            # Steam: shared files, Wallpaper Engine, Lossless Scaling
_HELPERS = re.compile(r"(?i)unins|crash|redist|setup|install|report|dxweb|vc_|helper|updat|anticheat|prereq")
ALIASES = {"valo": "valorant", "val": "valorant", "gta": "grand theft auto", "mc": "minecraft", "mine craft": "minecraft",
           "lol": "league of legends", "league": "league of legends", "tft": "teamfight tactics", "cs": "counter strike",
           "csgo": "counter strike", "cs go": "counter strike", "cs2": "counter strike 2", "cod": "call of duty",
           "فالورانت": "valorant", "فالو": "valorant", "ماينكرافت": "minecraft", "ماين كرافت": "minecraft",
           "جراند": "grand theft auto", "قراند": "grand theft auto", "فورتنايت": "fortnite", "ليج": "league of legends"}
_ROMAN = {"ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6", "vii": "7", "viii": "8", "ix": "9"}
_WORDS = {"two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7"}


class Game:
    def __init__(self, name, source, target, args="", folder="", exes=(), title=""):
        self.name, self.source, self.target, self.args, self.folder = name, source, target, args, folder
        self.exes = {e.lower() for e in exes}          # its own programs (found in its folder)
        self.title = title                             # a window title that proves the game itself is running

    def __repr__(self):
        return f"Game({self.name}, {self.source})"


def _exes(folder, depth=4, most=300):
    """The game's own programs, without uninstallers and crash reporters."""
    out, base, seen = set(), folder.rstrip("\\/").count(os.sep), 0
    for d, dirs, files in os.walk(folder):
        seen += 1
        if d.count(os.sep) - base >= depth or seen > most:
            dirs[:] = []
        out |= {f for f in files if f.lower().endswith(".exe") and not _HELPERS.search(f)}
    return out


def _steam():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            steam = os.path.normpath(winreg.QueryValueEx(k, "SteamPath")[0])
        with open(os.path.join(steam, "steamapps", "libraryfolders.vdf"), encoding="utf-8", errors="replace") as f:
            libs = [p.replace("\\\\", "\\") for p in re.findall(r'"path"\s+"([^"]+)"', f.read())]
    except OSError:
        return []
    return [g for lib in dict.fromkeys(libs) for g in steam_library(lib)]


def steam_library(lib):
    out = []
    for path in glob.glob(os.path.join(lib, "steamapps", "appmanifest_*.acf")):
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
        v = {k: (re.search(rf'"{k}"\s+"([^"]*)"', text) or [0, ""])[1] for k in ("appid", "name", "installdir", "StateFlags")}
        folder = os.path.join(lib, "steamapps", "common", v["installdir"])
        if v["appid"] in NOT_GAMES or not int(v["StateFlags"] or 0) & 4 or not os.path.isdir(folder) \
                or re.search(r"(?i)^(proton|steam linux|steamworks)", v["name"]):
            continue                                   # 4 = fully installed
        out.append(Game(v["name"], "Steam", f"steam://rungameid/{v['appid']}", folder=folder, exes=_exes(folder)))
    return out


RIOT = {"valorant.live": ("VALORANT", "valorant", ["VALORANT.exe", "VALORANT-Win64-Shipping.exe"]),
        "league_of_legends.live": ("League of Legends", "league_of_legends", ["LeagueClient.exe", "LeagueClientUx.exe",
                                                                             "League of Legends.exe"]),
        "bacon.live": ("Legends of Runeterra", "bacon", ["LoR.exe"])}


def _riot(root=None):
    root = root or os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), "Riot Games")
    try:
        with open(os.path.join(root, "RiotClientInstalls.json"), encoding="utf-8") as f:
            info = json.load(f)
    except (OSError, ValueError):
        return []
    known = [info.get("rc_live"), info.get("rc_default")] + list((info.get("associated_client") or {}).values())
    client = next((os.path.normpath(p) for p in known if p and os.path.isfile(p)), "")
    out = []
    for product, (name, launch, exes) in RIOT.items():
        try:
            with open(os.path.join(root, "Metadata", product, product + ".product_settings.yaml"), encoding="utf-8") as f:
                m = re.search(r'product_install_full_path:\s*"?([^"\n]+)', f.read())
        except OSError:
            continue
        folder = os.path.normpath(m.group(1).strip()) if m else ""
        if client and folder and os.path.isdir(folder) and any(os.path.isfile(os.path.join(folder, e)) for e in exes):
            out.append(Game(name, "Riot", client, f"--launch-product={launch} --launch-patchline=live", folder, exes))
    return out


def _epic(root=None):
    out = []
    root = root or os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), r"Epic\EpicGamesLauncher\Data\Manifests")
    for path in glob.glob(os.path.join(root, "*.item")):
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            continue
        folder = d.get("InstallLocation") or ""
        if d.get("bIsIncompleteInstall") or not os.path.isdir(folder) or "games" not in (d.get("AppCategories") or ["games"]):
            continue
        out.append(Game(d.get("DisplayName") or d.get("AppName"), "Epic",
                        f"com.epicgames.launcher://apps/{d.get('AppName')}?action=launch&silent=true", folder=folder,
                        exes=[os.path.basename(d["LaunchExecutable"])] if d.get("LaunchExecutable") else _exes(folder)))
    return out


def _folders():
    """Games in their own folder (D:\\Games\\..., C:\\XboxGames\\...) that have a shortcut or an Xbox game file."""
    out = []
    for drive in string.ascii_uppercase:
        for folder in glob.glob(rf"{drive}:\XboxGames\*\Content"):
            helper = os.path.join(folder, "gamelaunchhelper.exe")
            if os.path.isfile(helper):
                out.append(Game(os.path.basename(os.path.dirname(folder)), "Xbox", helper, folder=folder, exes=_exes(folder)))
    try:
        import win32com.client
        shell = win32com.client.Dispatch("WScript.Shell")
    except Exception:
        return out
    home, data = os.path.expanduser("~"), os.environ.get("ProgramData", r"C:\ProgramData")
    places = [os.path.join(home, "Desktop"), os.path.join(home, "OneDrive", "Desktop"), r"C:\Users\Public\Desktop",
              os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs"),
              os.path.join(data, r"Microsoft\Windows\Start Menu\Programs")]
    for place in places:
        for link in glob.glob(os.path.join(place, "**", "*.lnk"), recursive=True):
            try:
                s = shell.CreateShortcut(link)
                target, args = s.TargetPath, s.Arguments
            except Exception:
                continue
            m = re.match(r"(?i)^([a-z]:\\(?:.*\\)?games\\[^\\]+)\\.*\.exe$", target or "")
            if m and os.path.isfile(target) and not re.search(r"(?i)\\(riot|epic|steam)", target) \
                    and not _HELPERS.search(os.path.basename(target)):
                out.append(Game(os.path.splitext(os.path.basename(link))[0], "folder", target, args, m.group(1),
                                _exes(m.group(1)) | {os.path.basename(target)}))
    return out


def _minecraft():
    # Dawn first: that is the launcher he uses ("just use dawn", 24 Dec)
    for exe in glob.glob(os.path.join(os.environ.get("LOCALAPPDATA", ""), "Dawn", "Dawn*", "Dawn*.exe")):
        return [Game("Minecraft", "Dawn launcher", exe, folder=os.path.dirname(exe), title=r"minecraft|dawn|feather")]
    d = os.path.join(os.environ.get("APPDATA", ""), ".minecraft")
    exe = os.path.join(d, "TLauncher.exe")
    if os.path.isfile(exe):
        return [Game("Minecraft", "launcher", exe, folder=d, title=r"^minecraft(\*|\s|$)")]
    for base in ("ProgramFiles(x86)", "ProgramFiles"):
        exe = os.path.join(os.environ.get(base, ""), "Minecraft Launcher", "MinecraftLauncher.exe")
        if os.path.isfile(exe):
            return [Game("Minecraft", "launcher", exe, folder=os.path.dirname(exe), title=r"^minecraft(\*|\s[\d.]+|$)")]
    return []


_cache = [0.0, []]


def installed(refresh=False):
    """Every game whose files are on this PC."""
    if refresh or time.time() - _cache[0] > 300:
        found = {}
        for scan in (_steam, _riot, _epic, _minecraft, _folders):
            try:
                for g in scan():
                    found.setdefault(key(g.name), g)
            except Exception as e:
                log_action("GAMES_ERROR", f"{scan.__name__}: {type(e).__name__}: {e}")
        _cache[:] = [time.time(), list(found.values())]
    return _cache[1]


# ---------------------------------------------------------------- which game does he mean?
def key(name):
    """'Grand Theft Auto VI' and 'gta 6' -> 'grand theft auto 6'"""
    t = re.sub(r"[^\w\s]", " ", (name or "").lower().replace("'", ""))
    t = re.sub(r"\s+", " ", t).strip()
    for short, full in sorted(ALIASES.items(), key=lambda x: -len(x[0])):
        t = re.sub(rf"(?<!\w){short}(?!\w)", full, t)
    return " ".join(_ROMAN.get(w, _WORDS.get(w, w)) for w in t.split())


_LEAD = re.compile(r"(?i)^\W*((hey |ok |okay |um+ |uh+ |well |yes |yeah |hmm+ )*(jarvis\W+)?)"
                   r"((i (want|would like|wanna|feel like)( to)?|i'd like( to)?|let'?s|lets|we|can you|could you|please|maybe|i think|"
                   r"to|play|playing|open|start|launch|run|the game|a game of|some|game called|it'?s)\s+)*")
_LEAD_AR = re.compile(r"^\W*(يا جارفس )?((بدي|اريد|أريد|خلينا|ممكن|العب|ألعب|نلعب|افتح|شغل|لعبة)\s+)*")
NOTHING = re.compile(r"(?i)^\W*(no|nope|nah|nothing|none|never ?mind|no game|not now|cancel|forget it|i don'?t know|لا|ولا شي|ولا اشي|"
                     r"خلص|مش هلأ|الغاء|إلغاء)( thanks| thank you| sir| jarvis| please| شكرا)*\W*$")


def wanted(answer):
    """The game's name in his answer: 'uh, I want to play Valorant please' -> 'Valorant'. '' = he wants none."""
    if not (answer or "").strip() or NOTHING.match(answer):
        return ""
    t = _LEAD_AR.sub("", _LEAD.sub("", answer))
    return re.sub(r"(?i)(\s+(please|sir|jarvis|now|for me|today|لو سمحت|هلأ))+\W*$", "", t).strip(" .,!?؟،")


def find(name, games=None):
    """The installed games that fit. One = that one, several = ask him, none = not installed. Never a guess."""
    games = installed() if games is None else games
    k = key(name)
    if not k:
        return []
    exact = [g for g in games if key(g.name) == k]
    if exact:
        return exact
    words = set(k.split())
    inside = [g for g in games if words <= set(key(g.name).split())]
    if inside:
        return inside
    if re.search(r"\d", k):                            # 'gta 5' must never open part 6
        games = [g for g in games if re.findall(r"\d+", key(g.name)) == re.findall(r"\d+", k)]
    return [g for g in games if difflib.SequenceMatcher(None, k.replace(" ", ""), key(g.name).replace(" ", "")).ratio() >= 0.82][:1]


# ---------------------------------------------------------------- starting it
def state(game):
    """'running' (the game itself), 'launcher' (only its launcher) or ''."""
    import psutil
    if game.title:
        own = os.path.basename(game.target).lower()
        if game.source == "Dawn launcher":                # the game is a Java window, Dawn itself only the launcher
            seen = list(windows())
            if any(w.exe in ("javaw.exe", "java.exe") and re.search(game.title, w.title, re.I) for w in seen):
                return "running"
            if any(w.exe == own for w in seen):
                return "launcher"
        titles = [w.title for w in windows() if game.source != "Dawn launcher"]
        if any(re.search(game.title, t, re.I) and "launcher" not in t.lower() for t in titles):
            return "running"
        if any("launcher" in t.lower() for t in titles if re.search(r"(?i)tlauncher|minecraft", t)):
            return "launcher"
        exe = os.path.basename(game.target).lower()       # it runs without a window: it is updating itself
        return "starting" if any((p.info["name"] or "").lower() == exe for p in psutil.process_iter(["name"])) else ""
    folder, names = os.path.normcase(os.path.abspath(game.folder)) + os.sep if game.folder else "", set()
    for p in psutil.process_iter(["name", "exe"]):
        n, path = (p.info["name"] or "").lower(), os.path.normcase(p.info["exe"] or "")
        # (anti-cheat games hide their path: then the program's name decides)
        if (path.startswith(folder) if path and folder else True) and (n in game.exes):
            names.add(n)
    if not names:
        return ""
    return "launcher" if all("launcher" in n for n in names) else "running"


def launch(game, stop=_never, timeout=75):
    """Start it once and wait until its own process runs."""
    before = state(game)
    if before == "running":
        for w in windows():
            if w.exe in game.exes:
                from core.desktop import focus
                focus(w.hwnd)
                break
        return Done(True, f"{game.name} is already running", f"{game.name} تعمل أصلاً", already=True)
    if not before:
        try:
            if game.args:
                os.startfile(game.target, "open", game.args, os.path.dirname(game.target))
            elif "://" in game.target:
                os.startfile(game.target)
            else:
                os.startfile(game.target, "open", "", os.path.dirname(game.target))
        except OSError as e:
            if getattr(e, "winerror", 0) == 1223:
                return Done(False, f"{game.name} did not start: Windows asked for administrator permission and it was not given",
                            f"لم تبدأ {game.name}: ويندوز طلب إذن المسؤول ولم يُعطَ")
            return Done(False, f"{game.name} did not start: {e.strerror or e}", f"لم تبدأ {game.name}")
    timeout = min(timeout, 30) if game.title else timeout
    t = time.time()
    # (a launcher waits for him to press Play: seeing it for 8 seconds is enough)
    got = wait_for(lambda: (s := state(game)) == "running" or (game.title and s == "launcher" and time.time() - t > 8), timeout, stop, 1.0)
    got = got and state(game) == "running"
    if got:
        return Done(True, f"{game.name} is running", f"{game.name} تعمل الآن")
    if stop():
        return Done(False, f"{game.name} was started, but you stopped me before I could check it", f"أوقفتني قبل التأكد من {game.name}")
    if state(game) == "starting":
        return Done(False, f"the launcher of {game.name} is still starting or updating itself, {game.name} is not open yet",
                    f"مشغّل {game.name} ما زال يبدأ أو يحدّث نفسه")
    if state(game) == "launcher":
        return Done(True, f"the launcher of {game.name} is open, press Play there", f"مشغّل {game.name} مفتوح، اضغط Play", launcher=True)
    helper = {"Riot": "the Riot Client may need you to log in or update", "Steam": "Steam may need you to log in or update",
              "Epic": "the Epic launcher may need you to log in or update"}.get(game.source, "it may still be loading")
    return Done(False, f"I started {game.name}, but it has not opened after {timeout} seconds: {helper}",
                f"شغّلت {game.name} لكنها لم تفتح بعد")
