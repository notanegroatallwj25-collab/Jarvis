"""Moods: one voice command prepares the whole PC. This is the ONLY place that switches them.

A mood is: settings (they lie on top of config.yaml while it is active, see config.OVERLAY, and never change the file) and
actions (real steps on the PC, core/desktop.py and core/games.py, each one checked). Switching always takes the old mood's
settings away completely first, so nothing of it stays behind. Every step returns what really happened, and that is
exactly what he hears.

data\\mood_state.json keeps the active mood, the screen's own brightness while Night mood dims it (so even a crash cannot
leave it dark) and what he changed inside a mood ("louder" in Night mood)."""
import datetime, json, os, re, threading, time
from core import config, desktop, events, games, voice
from core.desktop import Done
from core.logger import log_action

STATE = os.path.join(config.ROOT, "data", "mood_state.json")
KEEP_HOURS = 10                      # after a restart Night mood goes on for the same night only
IMPORTANT = "prayer, reminders, system"
QUIET = {"notifications.speak_jobs": False, "notifications.speak_minecraft": False, "notifications.speak_football": False,
         "notifications.speak_watch": False, "notifications.speak_briefing": False, "notifications.speak_reminders": True,
         "notifications.speak_prayer": True, "notifications.speak_system": True,
         "notifications.always_speak": IMPORTANT, "notifications.calm": True}
_busy = threading.Lock()             # one switch at a time
_state_lock = threading.RLock()


class Mood:
    def __init__(self, key, name, ar, icon, about, settings=None, actions=None, note=""):
        self.key, self.name, self.ar, self.icon, self.about = key, name, ar, icon, about
        self.settings, self.actions, self.note = settings or {}, actions or [], note


# ---------------------------------------------------------------- the steps of each mood (each returns Done or a list)
def _dim(stop):
    """The monitor's own brightness, only when it can be read, set and read back. The old value is saved first."""
    try:
        now = desktop.brightness()
        saved = _read().get("brightness") or {}
        if not now:
            return Done(True, "", note="this monitor's brightness cannot be controlled, so I left it")
        if saved:
            return Done(True, "", note="already dimmed")
        want = {i: max(lo, lo + round((v - lo) * 0.4)) for i, (lo, v, hi) in now.items()}
        want = {i: w for i, w in want.items() if w < now[i][1]}
        if not want:
            return Done(True, "", note="already dark")
        _write(brightness={str(i): {"was": now[i][1], "set": w} for i, w in want.items()})
        got = desktop.set_brightness(want)
        if any(abs(got.get(i, -99) - w) > 3 for i, w in want.items()):
            _undim()
            return Done(False, "the screen did not take the lower brightness, so I put it back", "لم تقبل الشاشة خفض السطوع")
        return Done(True, "the screen is dimmed", "خففت سطوع الشاشة")
    except Exception as e:
        log_action("MOOD_ERROR", f"brightness: {type(e).__name__}: {e}")
        return Done(False, "I could not dim the screen", "لم أستطع خفض السطوع")


def _undim(forget=True):
    """The brightness he had. A value he changed himself in the meantime is left alone."""
    saved = _read().get("brightness") or {}
    if not saved:
        return True
    try:
        now = desktop.brightness()
        back = {int(i): v["was"] for i, v in saved.items() if int(i) in now and abs(now[int(i)][1] - v["set"]) <= 3}
        got = desktop.set_brightness(back) if back else {}
        ok = all(abs(got.get(i, -99) - w) <= 3 for i, w in back.items()) and all(int(i) in now for i in saved)
    except Exception as e:
        log_action("MOOD_ERROR", f"brightness back: {type(e).__name__}: {e}")
        ok = False
    if ok and forget:
        _write(brightness=None)
    return ok                                          # not ok: the value stays saved and is tried again later


def _site(key):
    return lambda stop: desktop.open_site(key, stop)


def _coding(stop):
    already = desktop.start_vscode()                   # it loads while the browser is prepared
    out = [desktop.open_site("claude", stop), desktop.open_site("chatgpt", stop), desktop.wait_vscode(already, stop)]
    hwnd = next((r.info["hwnd"] for r in out[:2] if r.info.get("hwnd")), None)
    if hwnd and out[2].ok and not stop() and not all(r.info.get("reused") for r in out):
        if desktop.arrange(hwnd, out[2].info["hwnd"]):
            out.append(Done(True, "the browser is on the left and VS Code on the right", "المتصفح يسار و VS Code يمين"))
    return out


def _clear(stop):
    out = desktop.clear_desk(stop, {e for g in games.installed() for e in g.exes})
    try:
        paused = desktop.pause_others()
        if paused:
            out.text += f", and paused {paused[0][:50]}"
    except Exception as e:
        log_action("MOOD_ERROR", f"pausing other media: {e}")
    return out


def _ask_game(stop, game=""):
    ar = _lang[0] == "ar"
    answer = game or voice.ask("أي لعبة بدك تلعب؟" if ar else "What game do you want to play?", 20)
    for turn in range(2):
        if stop():
            return Done(False, "no game was started: you stopped me", "لم أشغل أي لعبة: أوقفتني")
        name = games.wanted(answer)
        if not name:
            return Done(True, "no game for now. Say play and its name when you are ready", "بدون لعبة الآن. قل لي اسمها عندما تكون جاهزاً")
        hits = games.find(name)
        if len(hits) == 1:
            if not game:
                voice.say(f"أشغل {hits[0].name}." if ar else f"Starting {hits[0].name}.", wait=False)
            return games.launch(hits[0], stop)
        if not hits:
            have = ", ".join(g.name for g in games.installed()[:6])
            return Done(False, f"{name} is not installed on this PC, so I started nothing." + (f" You have {have}" if have else ""),
                        f"{name} غير مثبتة على هذا الجهاز، فلم أشغل شيئاً." + (f" عندك {have}" if have else ""))
        if turn == 0:
            names = " or ".join(g.name for g in hits[:4])
            answer, game = voice.ask(f"أيها: {names}؟" if ar else f"Which one: {names}?", 20), ""
    return Done(False, "I was not sure which game you mean, so I started nothing", "لم أعرف أي لعبة تقصد، فلم أشغل شيئاً")


MOODS = {m.key: m for m in [
    Mood("normal", "Normal", "الوضع العادي", "●", "Your own settings, nothing changed"),
    Mood("night", "Night", "وضع الليل", "🌙", "Whispering voice, dim screen, only important notices aloud",
         {**QUIET, "audio.tts_volume": 30, "audio.tts_style": "whisper", "audio.tts_rate": "-5%", "audio.wake_sound": False,
          "prayer.sound": False, "style.personality": "calm", "style.reply_length": "short", "style.fillers": False,
          "ui.calm": True}, [_dim],
         "It is night and you whisper: one short calm sentence, no jokes, no offers, no extra remarks."),
    Mood("gaming", "Gaming", "وضع الألعاب", "🎮", "Asks which game, starts it and checks that it runs",
         {"style.reply_length": "short"}, [_ask_game], "He is playing: keep it short. To start a game use launch_game."),
    Mood("coding", "Coding", "وضع البرمجة", "💻", "Claude and ChatGPT in Brave, with VS Code beside them", {}, [_coding],
         "He is programming."),
    Mood("chess", "Chess", "وضع الشطرنج", "♟", "Your Liked Songs on Spotify and Chess.com in Brave", {},
         [desktop.play_liked_songs, _site("chess")], "He is playing chess on chess.com."),
    Mood("studying", "Studying", "وضع الدراسة", "📚", "A clear desk, your Liked Songs, only important notices aloud",
         {**QUIET, "audio.tts_volume": 60, "style.reply_length": "short", "style.fillers": False},
         [_clear, desktop.play_liked_songs], "He is studying: short answers, no offers, no small talk."),
    Mood("eating", "Eating", "وضع الأكل", "🍽", "YouTube in Brave: you choose what to watch", {}, [_site("youtube")],
         "He is eating with YouTube open. Never choose a video for him unless he asks."),
]}
_active = ["normal"]
_lang = ["en"]


def active():
    return MOODS[_active[0]]


# ---------------------------------------------------------------- saved state
def _read():
    try:
        with open(STATE, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(**changes):
    with _state_lock:
        d = {k: v for k, v in {**_read(), **changes}.items() if v is not None}
        os.makedirs(os.path.dirname(STATE), exist_ok=True)
        with open(STATE + ".tmp", "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        from core.tasks import replace_retry
        replace_retry(STATE + ".tmp", STATE)


def _remember(changed):
    """He changed a setting that belongs to the active mood: next time this mood starts with it."""
    with _state_lock:
        prefs = _read().get("prefs") or {}
        prefs.setdefault(_active[0], {}).update(changed)
        _write(prefs=prefs)
    log_action("MOOD", f"{_active[0]}: own setting {', '.join(changed)}")


config.overlay_changed = _remember


def _use(key):
    """Exactly this mood's settings, in one step: nothing of the mood before stays."""
    mine = (_read().get("prefs") or {}).get(key) or {}
    settings = MOODS[key].settings
    config.OVERLAY = {**settings, **{k: v for k, v in mine.items() if k in settings}}
    _active[0] = key


# ---------------------------------------------------------------- switching
def _run(action, stop, **kw):
    t = time.time()
    try:
        r = action(stop, **kw)
    except Exception as e:                             # one broken step never stops the others
        log_action("MOOD_ERROR", f"{getattr(action, '__name__', action)}: {type(e).__name__}: {e}")
        r = Done(False, "one step failed, the reason is in the log", "فشلت خطوة، والسبب في السجل")
    out = r if isinstance(r, list) else [r]
    for x in out:
        log_action("MOOD" if x.ok else "MOOD_FAILED", f"{_active[0]}: {x.text or x.info.get('note', 'nothing to do')} ({time.time() - t:.1f}s)")
    return out


def _cap(s):
    return s[:1].upper() + s[1:]


def summary(mood, results, lang="en", again=False, held=0):
    """What he hears: only what really happened, failures included."""
    ar = lang == "ar"
    good = [r.ar if ar else r.text for r in results if r.ok and r.text]
    bad = [r.ar if ar else r.text for r in results if not r.ok]
    if ar:
        head = f"{mood.ar} {'مفعّل أصلاً' if again else 'مفعّل'}."
        return " ".join([head] + [g.rstrip(".") + "." for g in good] + ([f"لكن {b.rstrip('.')}." for b in bad]))
    head = f"{mood.name} mood is {'already on' if again else 'on' if not bad else 'on, but not everything worked'}, sir."
    plain = [re.fullmatch(r"(.+) is (already open|open)", g) for g in good]       # "X is open" three times -> one sentence
    parts = []
    for how in ("open", "already open"):
        names = [m.group(1) for m in plain if m and m.group(2) == how]
        if names:
            parts.append((names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1])
                         + (" is " if len(names) == 1 else " are ") + how)
    parts += [g for g, m in zip(good, plain) if not m]
    if held:
        parts.append(f"{held} notice{'s' if held > 1 else ''} came while it was quiet, {'they are' if held > 1 else 'it is'} in the chat")
    return " ".join([head] + [_cap(p).rstrip(".") + "." for p in parts + bad])


def switch(key, stop=None, lang="en", game=""):
    """Leave the old mood, start this one, do its steps. Returns (what to say, everything worked)."""
    stop = stop or voice.check_stop
    mood = MOODS[key]
    if not _busy.acquire(timeout=0.2):
        return ("لحظة، ما زلت أبدّل الوضع." if lang == "ar" else "One moment, sir: I am still switching the mood."), False
    try:
        old = active()
        _lang[0] = lang
        again = old.key == key
        results, held = [], 0
        if not again:
            held, events.held = events.held, 0
            _use(key)
            _write(mood=key, since=datetime.datetime.now().isoformat(timespec="seconds"))
            if key != "night" and not _undim():
                results.append(Done(False, "the screen brightness could not be put back yet, I will try again at the next start",
                                    "لم أستطع إرجاع سطوع الشاشة"))
            log_action("MOOD", f"{old.key} -> {key}")
            print(f"   [mood: {old.key} -> {key}]")
        events.emit("mood", key=key, name=mood.name, icon=mood.icon, working=bool(mood.actions))
        if mood.actions and key not in ("night", "gaming") and not game:
            voice.say(f"{mood.ar}، لحظة." if lang == "ar" else f"{mood.name} mood, one moment.", wait=False)
        for action in mood.actions:
            if stop():
                results.append(Done(False, "I stopped, the rest was not done", "توقفت، ولم أكمل الباقي"))
                break
            results += _run(action, stop, **({"game": game} if action is _ask_game else {}))
        ok = all(r.ok for r in results)
        events.emit("mood", key=key, name=mood.name, icon=mood.icon, working=False, ok=ok)
        if key == "normal":
            bad = "".join(" " + _cap(r.text) + "." for r in results if not r.ok)
            if lang == "ar":
                return ("أنت في الوضع العادي أصلاً." if again else "رجعت للوضع العادي وصوتي الطبيعي."), ok
            more = f" {held} notice{'s' if held > 1 else ''} came while it was quiet: see the chat." if held else ""
            return ("You are in Normal mood already, sir." if again else "Back to Normal mood, sir: my normal voice and your own settings.") + more + bad, ok
        return summary(mood, results, lang, again, held), ok
    finally:
        _busy.release()


def status(lang="en"):
    m = active()
    if lang == "ar":
        return f"الآن: {m.ar}."
    others = ", ".join(x.name for x in MOODS.values() if x.key != m.key)
    return f"{m.name} mood is active, sir. The others are {others}."


# ---------------------------------------------------------------- understanding "night mood", "وضع الدراسة"
_NAMES = {"night": r"night|night ?time|sleep|sleeping|bed ?time", "gaming": r"gaming|game|games",
          "coding": r"coding|code|programming|developer", "chess": r"chess", "studying": r"studying|study|focus|homework",
          "eating": r"eating|eat|food|lunch|dinner|breakfast", "normal": r"normal|default|regular|usual"}
_NAMES_AR = {"night": r"(ال)?(ليل|ليلي|نوم)", "gaming": r"(ال)?([اأ]لعاب|لعب|قيمنج|جيمنج|جيمينج)", "coding": r"(ال)?(برمجة|برمجه|كود|كودنج|كودينج)",
             "chess": r"(ال)?شطرنج", "studying": r"(ال)?(دراسة|دراسه|مذاكرة|تركيز)", "eating": r"(ال)?([اأ]كل|طعام|غداء|عشاء|فطور)",
             "normal": r"(ال)?(عادي|طبيعي)"}
_W = r"(?:mood|mode|mod|moods|modes)"
_ON = (r"(?:(?:please|can you|could you|will you|i want you to|i want to|i want|let'?s|now|okay|ok|hey|jarvis) )*"
       r"(?:(?:activate|enable|start|begin|switch|turn|turn on|change|set|put|put on|go|go back|get|come back|return|open|enter|use|launch|back)(?: me)? )?"
       r"(?:it )?(?:in ?to |to |in |on )?(?:the |my |a |your )?")
_TAIL = r"(?: (?:on|now|please|sir|jarvis|again|activated?|for me|thanks))*"
_OFF = r"(?:(?:please|can you|could you|okay|ok|hey|jarvis) )*(?:turn off|switch off|exit|leave|stop|end|disable|deactivate|quit|close|cancel)(?: the| my)? "


def understand(text):
    """What a sentence asks: ('on', mood), ('off', mood), ('status', None) or None. Only a whole sentence that is clearly
    this command counts: 'I'm in a chess mood' or 'what is dark mode' go to the brain as before."""
    t = voice.normalize(text)
    if re.search(r"[\u0600-\u06ff]", text or ""):
        a = re.sub(r"[\u064b-\u0652\u0640]", "", text)
        a = re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", a)).strip()
        if re.fullmatch(r"(?:يا جارفس )?(?:شو|ما|ايش|أي) (?:هو )?(?:ال)?(?:وضع|مود)(?: الحالي| الان| الآن| هلأ)?", a):
            return "status", None
        for key, names in _NAMES_AR.items():
            m = re.fullmatch(rf"(?:يا )?(?:جارفس |جارفيس )?(?:(شغل|شغلي|فعل|فعلي|افتح|حط|حول|روح|ارجع|رجع|ادخل|بدي|طفي|اطفي|سكر|وقف|اوقف|أوقف|الغي|اطلع من)(?: لي)? )?"
                             rf"(?:على |الى |إلى |لل|ل|عل)?(?:ال)?(?:وضع|مود|مزاج) (?:{names})(?: لو سمحت| الان| الآن| هلأ| يا جارفس)*", a)
            if m:
                off = (m.group(1) or "") in ("طفي", "اطفي", "سكر", "وقف", "اوقف", "أوقف", "الغي", "اطلع من")
                return ("off" if off else "on"), key
        return None
    if re.fullmatch(r"(?:hey |ok )?(?:jarvis )?(?:what|which)(?:'s| is)? ?(?:the |my |your )?(?:current |active )?" + _W +
                    r"(?: is (?:it|on|active)| are (?:you|we) (?:in|on)| am i in)?(?: now| right now)?(?: jarvis)?", t):
        return "status", None
    if re.fullmatch(_ON + r"(?:back )?(?:to )?normal(?: again)?" + _TAIL, t) and re.search(r"\bback|return|switch|go\b", t):
        return "on", "normal"
    for key, names in _NAMES.items():
        name = rf"(?:(?:{names}) {_W}|{_W} (?:{names}))"
        if re.fullmatch(_OFF + name + _TAIL, t) or re.fullmatch(rf"(?:turn|switch) (?:the |my )?{name} off" + _TAIL, t):
            return "off", key
        if re.fullmatch(_ON + name + _TAIL, t):
            return "on", key
    return None


def command(text, lang="en"):
    """Do a mood command. Returns the sentence to say, or None when the text is not one."""
    got = understand(text)
    if not got:
        return None
    what, key = got
    if what == "status":
        return status(lang)
    if what == "off":
        if key == "normal":
            return None
        if _active[0] != key:
            return (f"{MOODS[key].ar} ليس مفعّلاً." if lang == "ar" else f"{MOODS[key].name} mood is not on, sir. ") + ("" if lang == "ar" else status(lang))
        key = "normal"
    return switch(key, lang=lang)[0]


def prompt_note():
    m = active()
    return f"\nACTIVE MOOD: {m.name}. {m.note}" if m.key != "normal" else ""


# ---------------------------------------------------------------- start and end of Jarvis
def restore(now=None):
    """At start: Night mood goes on if it is still the same night (its settings only, nothing is opened). Any other mood
    has ended with Jarvis. A brightness left over from a crash is put back."""
    s = _read()
    now = now or datetime.datetime.now()
    try:
        fresh = datetime.timedelta(0) <= now - datetime.datetime.fromisoformat(s.get("since", "")) < datetime.timedelta(hours=KEEP_HOURS)
    except ValueError:
        fresh = False
    key = "night" if s.get("mood") == "night" and fresh else "normal"
    _use(key)
    if key == "night":
        _run(_dim, _never_stop)
    else:
        _undim()
        if s.get("mood", "normal") != "normal":
            _write(mood="normal")
    events.emit("mood", key=key, name=MOODS[key].name, icon=MOODS[key].icon, working=False)
    if key != "normal":
        print(f"   [mood: {key} goes on (same night)]")
    return key


def _never_stop():
    return False


def goodbye():
    """Jarvis closes: the screen gets its own brightness back."""
    _undim()
