"""Simple commands that need no AI: "what time is it", "volume up", "open Spotify", "when is Asr".
Only when the WHOLE sentence is that command. Anything else, or anything unclear, goes to the brain as always."""
import datetime, os, re, time
from core import tool_registry as registry

_START = re.compile(r"(?i)^(?:(?:hey|hi|hello|ok|okay|yo|please|can you|could you|would you|will you|just|now|jarvis|javis|يا|جارفس|جارفيس|لو سمحت|ممكن)\b[\s,،.!]*)+")
_END = re.compile(r"(?i)[\s,،]*(?:please|again|now|for me|sir|jarvis|لو سمحت|هلأ|هلا|الآن|جارفس|جارفيس)$")
_PRAYERS = {"fajr": r"fajr|الفجر", "dhuhr": r"dhuhr|duhr|zuhr|dhuhur|الظهر", "asr": r"asr|aser|العصر",
            "maghrib": r"maghrib|magrib|المغرب", "isha": r"isha|esha|العشاء|العشا"}
_SITES = {"youtube": "youtube.com", "google": "google.com", "gmail": "mail.google.com", "github": "github.com", "chatgpt": "chatgpt.com",
          "يوتيوب": "youtube.com", "اليوتيوب": "youtube.com", "جوجل": "google.com"}
_AR_APPS = {"المفكرة": "notepad", "الحاسبة": "calculator", "الالة الحاسبة": "calculator", "الآلة الحاسبة": "calculator",
            "سبوتيفاي": "spotify", "ديسكورد": "discord", "الرسام": "paint"}
_MEDIA = [(k, re.compile(rf"(?i)^(?:{p})$")) for k, p in {
    "volume_up": r"(?:turn (?:the |it |my )?(?:volume )?up(?: the volume)?|(?:raise|increase) (?:the )?volume|volume up|louder|make it louder|"
                 r"(?:ارفع|علي|علّي|زيد) الصوت)",
    "volume_down": r"(?:turn (?:the |it |my )?(?:volume )?down(?: the volume)?|(?:lower|decrease|reduce) (?:the )?volume|volume down|quieter|"
                   r"make it quieter|(?:اخفض|وطي|وطّي|نزل) الصوت)",
    "next": r"(?:next|skip)(?: the| this)? (?:song|track)|play the next (?:song|track)|(?:الأغنية|الاغنية) (?:التالية|اللي بعدها)",
    "previous": r"(?:previous|last) (?:song|track)|play the previous (?:song|track)|(?:الأغنية|الاغنية) السابقة",
}.items()]


def plain(text):
    t = re.sub(r"\s+", " ", (text or "").strip()).strip(" .,!?؟،\"'")
    t = _START.sub("", t)
    for _ in range(2):
        t = _END.sub("", t).strip(" .,!?؟،")
    return t


def _clock(t, ar):
    hour = t.strftime("%I:%M").lstrip("0")
    return f"{hour} {'صباحاً' if t.hour < 12 else 'مساءً'}" if ar else f"{hour} {t:%p}"


def _time(a, r, lang):
    return f"الساعة {_clock(datetime.datetime.now(), True)}." if lang == "ar" else f"It's {_clock(datetime.datetime.now(), False)}, sir."


def _date(a, r, lang):
    n = datetime.datetime.now()
    if lang == "ar":
        days = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]
        return f"اليوم {days[n.weekday()]}، {n.day}/{n.month}/{n.year}."
    return f"It's {n:%A}, {n:%B} {n.day}, sir."


def _next_prayer(a, r, lang):
    from core import prayer
    if lang != "ar":
        return r[:-1] + ", sir."
    p, at, left = prayer.countdown()
    h, m, _ = (int(x) for x in left.split(":"))
    return f"الصلاة القادمة {prayer.NAMES_AR[p]} الساعة {_clock(at, True)}، بعد " + \
        (f"{h} ساعة و" if h else "") + f"{m} دقيقة."


def _one_prayer(key):
    def reply(a, r, lang):
        from core import prayer
        at = prayer.times(datetime.date.today())[key]
        if lang == "ar":
            return f"{prayer.NAMES_AR[key]} اليوم الساعة {_clock(at, True)}."
        return f"{prayer.NAMES[key]} today is at {_clock(at, False)}, sir."
    return reply


def _open(name):
    from tools import apps, jarvis_window as jw
    name = re.sub(r"(?i)^(?:the|my|up)\s+", "", name.strip()).lower()
    page = re.match(r"^(.+?) (?:tab|page)$", name)
    if page:
        want = next((p for p in jw.PAGES if page.group(1) in (p.lower(), p.lower().split(" ")[0])), None)
        return ("jarvis_window", {"action": "page", "page": want}, None) if want else None
    if re.search(r" folder$", name) or name in ("downloads", "documents", "videos", "pictures"):
        from tools import files
        return ("open_folder", {"path": name}, None) if files.known_folder(name) else None
    if name in _SITES:
        return "open_website", {"url": _SITES[name]}, None
    if re.fullmatch(r"(?:www\.)?[a-z0-9-]+\.(?:com|org|net|io|ps|edu)", name):
        return "open_website", {"url": name}, None
    name = _AR_APPS.get(name, re.sub(r" (?:app|application|program)$", "", name))
    if name in apps.BUILTIN:
        return "open_app", {"name": name}, None
    if name in apps._start_menu:                                     # exactly an app he has; a near miss is for the brain
        from core import games
        return None if games.find(name) else ("open_app", {"name": name}, None)
    return None


_BEST_MOVE = re.compile(r"(?i)\b(?:best|next|good|right) move\b|\bwhat (?:should|do|can) i (?:play|move)(?: now| here| next)?$|(?:أفضل|افضل|أحسن|احسن) (?:نقلة|حركة|نقله|حركه)")
_NOT_THIS = re.compile(r"(?i)\b(?:opening|gambit|against|versus|why|if|after|before|last game|career|business|valorant|minecraft|football|fc|fortnite|roblox|song|music)\b|\b[a-h][1-8]\b")


def _chess_now(t):
    """He means chess: he says so, or a chess game or the chess mood is not long ago."""
    if re.search(r"(?i)\bchess|\bposition\b|شطرنج", t):
        return True
    from core import moods
    from tools import chess_tools
    try:
        return moods.active() == "chess" or time.time() - os.path.getmtime(chess_tools.GAME_FILE) < 3 * 3600
    except OSError:
        return False


def _no_position(args, result, lang):
    """Said word for word, without the AI. None (a chess.com board was read): the brain tells it."""
    if not result.startswith("TELL HIM THIS"):
        return None
    return ("ما عندي وضعية أعطيك نقلة إلها. ما في لعبة شغالة على لوحي، وما بقدر أقرأ اللعبة من متصفحك. بساعدك على لوحي، أو ضد بوت من chess.com أفتحه إلك، أو بأي لعبة بعد ما تخلص."
            if lang == "ar" else result.split(": ", 1)[1])


def understand(text):
    """(tool, arguments, reply function or None) or None."""
    from core import builder
    wish = builder.understand(text)
    if wish:                                     # "make me a game": straight to work
        return "make_project", {"wish": wish[1], "kind": wish[0]}, None
    from tools import chess_lessons
    lesson = chess_lessons.understand(text)
    if lesson:                                   # "teach me the danish gambit", "next line"
        return "chess_lesson", lesson, None
    if not text or len(text) > 90:
        return None
    t = plain(text)
    if not t:
        return None
    if _BEST_MOVE.search(t) and not _NOT_THIS.search(t):
        from tools import chess_tools
        if _chess_now(t) and chess_tools.no_position():
            return "chess_explain", {}, _no_position
    if re.fullmatch(r"(?i)(?:what(?:'s| is)? the time|what time is it|tell me (?:the time|what time it is)|the time|كم الساعة|قديش الساعة|الساعة كم)(?: right)?", t):
        return "get_datetime", {}, _time
    if re.fullmatch(r"(?i)what(?:'s| is)? (?:the date|today'?s date|the date today|day is it|day is today|day is it today)|شو اليوم|ما تاريخ اليوم|كم التاريخ", t):
        return "get_datetime", {}, _date
    if re.fullmatch(r"(?i)(?:when(?:'s| is)?|what(?:'s| is)?) (?:the )?next (?:prayer|salah|salat|adhan|azan)(?: time)?|next (?:prayer|salah)|"
                    r"(?:متى|ايمتى|إيمتى|شو|ما هي) (?:الصلاة|صلاة|الأذان|الاذان) (?:الجاي|الجاية|القادمة|القادم|التالية)", t):
        return "next_prayer", {}, _next_prayer
    for key, words in _PRAYERS.items():
        if re.fullmatch(rf"(?i)(?:when(?:'s| is)?|what time is) (?:the )?(?:{words})(?: prayer| salah| today)?|(?:متى|ايمتى|إيمتى) (?:صلاة |أذان |اذان )?(?:{words})", t):
            return "prayer_times", {"day": "today"}, _one_prayer(key)
    m = re.fullmatch(r"(?i)(?:(?:turn|switch) (on|off) (?:the )?free ?-?(?:fall|wall)|(?:turn|switch) (?:the )?free ?-?(?:fall|wall) (on|off)|(enable|disable) free ?-?(?:fall|wall)|"
                     r"(شغل|شغّل|فعل|طفي|طفّي|وقف|أوقف) فري ?فول)", t)
    if m:
        return "freefall_switch", {"on": next(g for g in m.groups() if g).lower() in ("on", "enable", "شغل", "شغّل", "فعل")}, None
    for action, rx in _MEDIA:
        if rx.match(t):
            return "media_control", {"action": action}, None
    m = re.fullmatch(r"(?i)(?:open|launch|go (?:back )?to|show(?: me)?|افتح|إفتح|شغل) (?:up )?(.{2,40})", t)
    if m and not re.search(r"(?i)\b(?:and|then|with|on|in)\b|\sو", m.group(1)):
        found = _open(m.group(1))
        if found and (found[0] == "jarvis_window" or re.match(r"(?i)open|launch|افتح|إفتح|شغل", t)):
            return found
    return None


def reply(tool, args, result, lang, make=None):
    """What he says after it. None: the result needs the brain."""
    quick = make or registry.TOOLS[tool].quick
    return quick(args, result, lang) if quick else None
