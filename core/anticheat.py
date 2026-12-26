"""Online games with an anti-cheat (VALORANT with Vanguard, Fortnite, ...): what Jarvis may do there, and what never.

Allowed: opening the game, menus that are not gameplay, ordinary settings, pictures and explaining what is on them.
Never: anything in a match (aim, shoot, move, buy, pick an agent), starting or accepting a match, typing to other players, spending money, and any way around the
anti-cheat. Riot names "actions on your behalf (botting or scripting)" and advice during gameplay as not allowed (support.riotgames.com, third-party applications).

This file only asks Windows which window it is and whether the mouse pointer is shown. It never opens, reads or changes the game or its anti-cheat."""
import re

GAMES = {"valorant-win64-shipping.exe": "VALORANT", "league of legends.exe": "League of Legends", "leagueclientux.exe": "League of Legends", "leagueclientuxrender.exe": "League of Legends", "leagueclient.exe": "League of Legends", "fortniteclient-win64-shipping.exe": "Fortnite", "r5apex.exe": "Apex Legends",
         "r5apex_dx12.exe": "Apex Legends", "cod.exe": "Call of Duty", "cs2.exe": "Counter-Strike 2", "csgo.exe": "Counter-Strike", "rainbowsix.exe": "Rainbow Six",
         "rainbowsix_vulkan.exe": "Rainbow Six", "rainbowsix_dx12.exe": "Rainbow Six", "overwatch.exe": "Overwatch", "tslgame.exe": "PUBG", "rocketleague.exe": "Rocket League"}
_TITLES = {n.lower(): n for n in GAMES.values()}

# words that begin a match, belong to a match, spend money or reach other players: he presses those himself
_NEVER = re.compile(r"(?i)\b(?:start|find (?:a )?match|(?:find|join|enter|accept|re)[ -]?queue|queue|accept|ready(?: up)?|lock[ -]?in|play again|requeue|deploy|surrender|vote|remake|join|invite|"
                    r"buy|purchase|unlock|redeem|confirm|activate|checkout|get (?:vp|v-?bucks|points)|upgrade|gift|send|report|sell|spectate|leave match|quit match)\b|ابدأ|قبول|شراء|تأكيد|انضم|جاهز")
_CHOOSING = re.compile(r"(?i)\b(?:lock[ -]?in|(?:choose|select|pick|declare) (?:your |an? )?(?:agent|champion|hero|legend|operator)|ban (?:a )?champion|agent select|champion select|match found)\b")       # a match is being formed
_PLAY = re.compile(r"(?i)^\W*play\b")
# words that are only on menu pages: at least two of them must be on the screen
_MENU = {"home", "play", "agents", "collection", "career", "premier", "battlepass", "battle pass", "store", "shop", "locker", "social", "news", "inventory", "loadout", "champions", "heroes",
         "settings", "general", "controls", "crosshair", "video", "audio", "accessibility", "interface", "graphics quality", "graphics", "stats", "display mode", "resolution", "language",
         "close settings", "sensitivity", "swiftplay", "unrated", "competitive", "deathmatch", "spike rush", "custom game", "الإعدادات", "الصوت", "الفيديو", "اللعب"}
_WHOLE = ({"esc"}, {"escape"}, {"tab"}, {"alt", "tab"}, {"alt", "f4"}, {"win"}, {"windows"}, {"win", "d"}, {"win", "shift", "s"}, {"printscreen"}, {"prtsc"})


def game_of(hwnd):
    """The protected game this window belongs to, or ''. By its program: a page called 'Valorant tips' is no game."""
    try:
        import win32gui, win32process
        top = win32gui.GetAncestor(hwnd, 2) or hwnd
        title = win32gui.GetWindowText(top).strip().lower()
        try:
            import psutil
            return GAMES.get(psutil.Process(win32process.GetWindowThreadProcessId(top)[1]).name().lower(), "")
        except Exception:                                # Windows does not tell: then the title has to be exactly the game
            return _TITLES.get(title, "")
    except Exception:
        return ""


def front():
    try:
        import win32gui
        return game_of(win32gui.GetForegroundWindow())
    except Exception:
        return ""


def pointer_shown():
    """In a match the game hides the mouse pointer; in a menu it is there."""
    try:
        import win32gui
        return bool(win32gui.GetCursorInfo()[0] & 1)
    except Exception:
        return False


def _himself(game, what):
    return (f"{what} in {game} is not something I do: the game does not allow programs to play or queue for a player, and it could cost him his account. "
            "I also never go around the anti-cheat. Tell him that he does this one himself.")


def click(game, words, screen_words):
    """Why this click on these words is not allowed, or ''. screen_words: all lines that are on the screen now."""
    words = re.sub(r"\s+", " ", words or "").strip()
    if not pointer_shown():
        return _himself(game, "Clicking while a match is running")
    if not words:
        return (f"In {game} I only click buttons with words on them, in menus: use click_text. A place without words could be anything, "
                "so sliders and pictures there are his to click.")
    if _NEVER.search(words) or _PLAY.match(words) and game != "VALORANT":       # (in VALORANT 'PLAY' only opens the page with the modes)
        return _himself(game, f"Pressing '{words[:40]}'") + " Everything before it can be prepared: tell him what is ready."
    lines = {re.sub(r"\s+", " ", t).strip(" .:|").lower() for t in screen_words or ()}
    if any(_CHOOSING.search(t) for t in lines):
        return _himself(game, "Clicking while a match is being formed")
    if len(lines & _MENU) + sum(any(re.search(rf"\b{re.escape(m)}\b", t) for m in ("settings", "career", "collection", "battlepass")) for t in lines - _MENU if len(t) > 14) < 2:
        return f"I cannot see that this is a menu of {game}, so I do not click there. In a match everything is his. If it is a menu, he can open Settings or the main page first."
    return ""


def keys(game, names):
    names = {n.strip().lower() for n in names if n.strip()}
    if names in _WHOLE:
        return ""
    return _himself(game, f"Pressing {'+'.join(sorted(names))[:40]}") + " Only Esc, Tab and leaving the game (alt+tab) are fine."


def other(game, what):
    return _himself(game, what)
