"""Islamic prayer times and reminders.

Times are CALCULATED offline with the Adhan library (adhanpy), the same astronomy as the widely used Adhan apps,
from the city's coordinates and time zone (zoneinfo/tzdata: daylight saving changes are handled). Nothing is
guessed: if a city cannot be found, there are no times. Checked against the Aladhan API on 7 dates
across both summer-time changes: equal to the minute (tests/run_tests.py keeps reference values).

Reminders for every prayer (his wish, 24 Dec 2026; each can be turned off, per prayer too):
- 15 minutes before: pray the PREVIOUS prayer now (before Asr: Dhuhr). Silent when that one is marked as prayed;
- 10 minutes before: this prayer starts in 10 minutes.
Sent reminders are recorded per day, so none is ever repeated. If Jarvis was off at a reminder time:
- the prayer has not started yet: only the latest missed reminder is given, once;
- the prayer has started: one short note that its time began (if not marked prayed); never a stale "in 10 minutes".
Settings and history are stored on this PC (config.yaml, data\\prayer_state.json)."""
import datetime, json, os, threading
from zoneinfo import ZoneInfo
from core import config
from core.config import ROOT
from core.logger import log_action

STATE = os.path.join(ROOT, "data", "prayer_state.json")
PRAYERS = ["fajr", "dhuhr", "asr", "maghrib", "isha"]
NAMES = {"fajr": "Fajr", "dhuhr": "Dhuhr", "asr": "Asr", "maghrib": "Maghrib", "isha": "Isha"}
NAMES_AR = {"fajr": "الفجر", "dhuhr": "الظهر", "asr": "العصر", "maghrib": "المغرب", "isha": "العشاء"}
_lock = threading.Lock()

# sun angles and offsets: (fajr angle, isha angle or None, isha minutes after maghrib, maghrib minutes after sunset)
METHODS = {
    "jordan": ("Ministry of Awqaf, Jordan (Fajr 18°, Isha 18°, Maghrib sunset + 5 min)", 18.0, 18.0, 0, 5),
    "egypt": ("Egyptian General Authority of Survey (Fajr 19.5°, Isha 17.5°)", 19.5, 17.5, 0, 0),
    "mwl": ("Muslim World League (Fajr 18°, Isha 17°)", 18.0, 17.0, 0, 0),
    "makkah": ("Umm al-Qura, Makkah (Fajr 18.5°, Isha 90 min after Maghrib)", 18.5, None, 90, 0),
    "karachi": ("University of Islamic Sciences, Karachi (Fajr 18°, Isha 18°)", 18.0, 18.0, 0, 0),
    "isna": ("ISNA, North America (Fajr 15°, Isha 15°)", 15.0, 15.0, 0, 0),
}
# cities that work offline; any other city is looked up once (Open-Meteo, free) and then stored
CITIES = {
    "ramallah": ("Ramallah, Palestine", 31.9038, 35.2034, "Asia/Hebron"),
    "jerusalem": ("Jerusalem (Al-Quds), Palestine", 31.7767, 35.2345, "Asia/Hebron"),
    "nablus": ("Nablus, Palestine", 32.2211, 35.2544, "Asia/Hebron"),
    "hebron": ("Hebron (Al-Khalil), Palestine", 31.5326, 35.0998, "Asia/Hebron"),
    "bethlehem": ("Bethlehem, Palestine", 31.7054, 35.2024, "Asia/Hebron"),
    "jenin": ("Jenin, Palestine", 32.4646, 35.2939, "Asia/Hebron"),
    "gaza": ("Gaza, Palestine", 31.5017, 34.4668, "Asia/Gaza"),
    "amman": ("Amman, Jordan", 31.9539, 35.9106, "Asia/Amman"),
    "irbid": ("Irbid, Jordan", 32.5556, 35.85, "Asia/Amman"),
    "zarqa": ("Zarqa, Jordan", 32.0728, 36.088, "Asia/Amman"),
    "makkah": ("Makkah, Saudi Arabia", 21.4225, 39.8262, "Asia/Riyadh"),
    "madinah": ("Madinah, Saudi Arabia", 24.4672, 39.6111, "Asia/Riyadh"),
    "cairo": ("Cairo, Egypt", 30.0444, 31.2357, "Africa/Cairo"),
}


# ---------------------------------------------------------------- settings
def place():
    """(name, latitude, longitude, ZoneInfo) of the chosen city."""
    lat, lon, tz = config.get("prayer.latitude"), config.get("prayer.longitude"), config.get("prayer.timezone")
    name = str(config.get("prayer.city", "") or "")
    if not name:
        raise ValueError("I do not know your city yet. Tell me: my city is ...")
    if lat is None or lon is None or not tz:
        key = str(name).lower().split(",")[0].strip()
        if key not in CITIES:
            raise ValueError(f"I have no coordinates for '{name}'. Choose the city again (set_prayer_settings).")
        name, lat, lon, tz = CITIES[key]
    return name, float(lat), float(lon), ZoneInfo(tz)


def method():
    key = str(config.get("prayer.method", "jordan")).lower()
    if key not in METHODS:
        raise ValueError(f"Unknown calculation method '{key}'. Use one of: {', '.join(METHODS)}")
    return key, METHODS[key]


def asr_method():
    return "hanafi" if str(config.get("prayer.asr", "standard")).lower() == "hanafi" else "standard"


def describe_method():
    _, (label, *_rest) = method()
    asr = "Hanafi (shadow twice the length)" if asr_method() == "hanafi" else "Standard (Shafi'i, Maliki, Hanbali)"
    name, lat, lon, tz = place()
    return f"{label}; Asr: {asr}; {name} ({lat:.4f}, {lon:.4f}), time zone {tz.key}"


def lookup_city(name):
    """Coordinates and time zone of any city (Open-Meteo geocoding, free). Returns (name, lat, lon, tz) or raises."""
    key = name.lower().split(",")[0].strip()
    if key in CITIES:
        return CITIES[key]
    import requests
    r = requests.get("https://geocoding-api.open-meteo.com/v1/search", params={"name": name.split(",")[0], "count": 1},
                     timeout=10).json()
    if not r.get("results"):
        raise ValueError(f"I could not find a city called '{name}'.")
    g = r["results"][0]
    return f"{g['name']}, {g.get('country', '')}".strip(", "), g["latitude"], g["longitude"], g["timezone"]


# ---------------------------------------------------------------- calculation
def times(day=None):
    """{prayer: aware local datetime} plus 'sunrise', for the date (default today in the city's time zone)."""
    from adhanpy.PrayerTimes import PrayerTimes
    from adhanpy.calculation.CalculationParameters import CalculationParameters
    from adhanpy.calculation.PrayerAdjustments import PrayerAdjustments
    from adhanpy.calculation.Madhab import Madhab
    _, lat, lon, tz = place()
    _, (_, fajr, isha, isha_min, maghrib_min) = method()
    day = day or datetime.datetime.now(tz).date()
    p = CalculationParameters(fajr_angle=fajr, isha_angle=isha or 0.0, isha_interval=isha_min)
    p.madhab = Madhab.HANAFI if asr_method() == "hanafi" else Madhab.SHAFI
    p.method_adjustments = PrayerAdjustments(maghrib=maghrib_min)
    t = PrayerTimes((lat, lon), datetime.datetime(day.year, day.month, day.day), calculation_parameters=p, time_zone=tz)
    return {k: getattr(t, k) for k in ("fajr", "sunrise", "dhuhr", "asr", "maghrib", "isha")}


def fmt(dt):
    if int(config.get("prayer.time_format", 24)) == 12:
        return dt.strftime("%I:%M %p").lstrip("0")
    return dt.strftime("%H:%M")


def now_local():
    return datetime.datetime.now(place()[3])


def next_prayer(now=None):
    """(prayer, its time) of the next prayer from now (tomorrow's Fajr after Isha)."""
    now = now or now_local()
    for d in (now.date(), now.date() + datetime.timedelta(days=1)):
        t = times(d)
        for p in PRAYERS:
            if t[p] > now:
                return p, t[p]
    raise RuntimeError("no next prayer found")


def current_prayer(now=None):
    """The prayer whose time it is now (between its start and the next one), or None (sunrise to Dhuhr)."""
    now = now or now_local()
    t = times(now.date())
    if now < t["fajr"]:
        return "isha"                                  # still yesterday's Isha
    if t["sunrise"] <= now < t["dhuhr"]:
        return None
    cur = None
    for p in PRAYERS:
        if t[p] <= now:
            cur = p
    return cur


def countdown(now=None):
    now = now or now_local()
    p, at = next_prayer(now)
    s = int((at - now).total_seconds())
    return p, at, f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"


# ---------------------------------------------------------------- state: reminders sent, prayers done
def _read():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return {"sent": {}, "done": {}}


def _save(s):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    keep = sorted(s.get("sent", {}))[-3:]                 # sent marks: only the last few days are needed
    s["sent"] = {k: s["sent"][k] for k in keep}
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=1)
    __import__("core.tasks", fromlist=["x"]).replace_retry(tmp, STATE)


def _prayer_key(text):
    t = (text or "").lower().strip()
    for p in PRAYERS:
        if t in (p, NAMES[p].lower()) or NAMES_AR[p] in text or t.replace("zuhr", "dhuhr").replace("duhr", "dhuhr") == p:
            return p
    alias = {"zuhr": "dhuhr", "duhr": "dhuhr", "thuhr": "dhuhr", "subh": "fajr", "fajer": "fajr", "asir": "asr",
             "magrib": "maghrib", "ishaa": "isha", "esha": "isha", "الصبح": "fajr", "صبح": "fajr", "ظهر": "dhuhr",
             "عصر": "asr", "مغرب": "maghrib", "عشاء": "isha", "عشا": "isha"}
    for k, v in alias.items():
        if k in t:
            return v
    raise ValueError(f"'{text}' is not one of the five prayers.")


def mark_done(prayer, day=None, done=True):
    p = _prayer_key(prayer)
    if day is None:
        now = now_local()
        day = now.date()
        if p == "isha" and now < times(day)["fajr"]:       # prayed after midnight: that is still yesterday's Isha
            day -= datetime.timedelta(days=1)
    day = day.isoformat()
    with _lock:
        s = _read()
        lst = s.setdefault("done", {}).setdefault(day, {})
        if done:
            lst[p] = now_local().strftime("%H:%M")
        else:
            lst.pop(p, None)
        _save(s)
    log_action("PRAYER", f"{p} {'prayed' if done else 'unmarked'} on {day}")
    return p


def done_on(day=None):
    day = (day or now_local().date()).isoformat()
    return _read().get("done", {}).get(day, {})


def history(days=7):
    today = now_local().date()
    s = _read().get("done", {})
    out = []
    for i in range(days):
        d = today - datetime.timedelta(days=i)
        got = s.get(d.isoformat(), {})
        out.append({"date": d.isoformat(), "done": [p for p in PRAYERS if p in got], "times": got})
    return out


# ---------------------------------------------------------------- reminders
def _enabled(prayer, kind):
    if not config.get("prayer.enabled", True):
        return False
    if not config.get(f"prayer.notify_{kind}", True):          # notify_15 / notify_10
        return False
    return str(config.get(f"prayer.notify_prayers", "fajr, dhuhr, asr, maghrib, isha")).lower().find(prayer) >= 0


def previous(prayer, day=None):
    """(the prayer before this one, its date): before Fajr that is yesterday's Isha."""
    day = day or now_local().date()
    i = PRAYERS.index(prayer)
    return (PRAYERS[i - 1], day) if i else ("isha", day - datetime.timedelta(days=1))


def message(prayer, kind, day=None):
    """The words he says. kind: '15', '10' or 'started'. None = nothing to say (the previous prayer is already prayed)."""
    name = NAMES[prayer]
    if kind == "15":
        if prayer not in str(config.get("prayer.remind_previous", ", ".join(PRAYERS))).lower():
            return f"It's 15 minutes until {name}."
        prev, its_day = previous(prayer, day)
        if prev in done_on(its_day):
            return None
        return f"If you haven't prayed {NAMES[prev]} yet, pray it now. {name} is in 15 minutes."
    if kind == "10":
        return f"{name} prayer starts in 10 minutes. Get ready to pray."
    return f"{name} time has started (it began at {fmt(times(day)[prayer])})."


def due(now=None):
    """Reminders that should go out now: [(key, prayer, kind, text)]. Never one that was already sent."""
    now = now or now_local()
    day = now.date()
    t = times(day)
    sent = set(_read().get("sent", {}).get(day.isoformat(), []))
    out = []
    for p in PRAYERS:
        at = t[p]
        k15, k10, ks = f"{p}-15", f"{p}-10", f"{p}-started"
        if now >= at:
            # past the prayer time: no stale countdowns. One note if a reminder was missed and it's still its time.
            missed = any(_enabled(p, k) and f"{p}-{k}" not in sent for k in ("15", "10"))
            if missed and ks not in sent and p not in done_on(day) and current_prayer(now) == p \
                    and (now - at) < datetime.timedelta(minutes=int(config.get("prayer.missed_note_minutes", 60))):
                out.append((ks, p, "started", message(p, "started", day)))
            elif missed:
                out.append((ks, p, None, None))            # just record it so it is never considered again
            continue
        left = at - now
        if left <= datetime.timedelta(minutes=10):
            if _enabled(p, "10") and k10 not in sent:
                out.append((k10, p, "10", message(p, "10", day)))
            if k15 not in sent:
                out.append((k15, p, None, None))           # the 15-minute one is too late now: skip it, never repeat
        elif left <= datetime.timedelta(minutes=15):
            if _enabled(p, "15") and k15 not in sent:
                out.append((k15, p, "15", message(p, "15", day)))
    return out


def check(now=None, deliver=None):
    """Send what is due. deliver(text, prayer, kind) defaults to speaking + sound + tray notification."""
    from core import background
    if not config.get("prayer.enabled", True):
        return []
    if background.is_paused() and not config.get("prayer.notify_when_paused", False):
        return []
    now = now or now_local()
    with _lock:
        items = due(now)
        if not items:
            return []
        s = _read()
        lst = s.setdefault("sent", {}).setdefault(now.date().isoformat(), [])
        for key, *_ in items:
            if key not in lst:
                lst.append(key)
        _save(s)                                          # recorded BEFORE speaking: never twice, even on a crash
    said = []
    for key, p, kind, text in items:
        if text:
            (deliver or _deliver)(text, p, kind)
            log_action("PRAYER_REMINDER", text)
            said.append(text)
    return said


def _deliver(text, prayer, kind):
    from core import events
    if config.get("prayer.sound", True):
        threading.Thread(target=chime, daemon=True).start()
    if config.get("prayer.spoken", True):
        events.notify("prayer", text, f"{NAMES[prayer]} prayer")
    else:
        events.emit("said", text=text, silent=True)
        events.emit("toast", title=f"{NAMES[prayer]} prayer", text=text)


def chime():
    """A soft two-note chime (made here, no sound file needed)."""
    try:
        import numpy as np, sounddevice as sd
        rate = 24000
        out = []
        for f, dur in ((660, 0.35), (880, 0.6)):
            tt = np.linspace(0, dur, int(rate * dur), False)
            env = np.exp(-3.2 * tt / dur) * np.minimum(1, tt * 40)
            out.append(0.25 * env * (np.sin(2 * np.pi * f * tt) + 0.3 * np.sin(4 * np.pi * f * tt)))
        sd.play(np.concatenate(out).astype("float32"), rate, blocking=True)
    except Exception:
        try:
            import winsound
            winsound.MessageBeep(winsound.MB_ICONASTERISK)
        except Exception:
            pass


_started = False


def start():
    """Background thread: checks every 5 seconds. Runs while Jarvis runs (window hidden or in the tray too)."""
    global _started
    if _started or not config.get("prayer.enabled", True):
        return
    _started = True

    def loop():
        import time
        while True:
            try:
                check()
            except Exception as e:
                log_action("PRAYER_ERROR", e)
            time.sleep(5)
    threading.Thread(target=loop, daemon=True, name="prayer").start()
    try:
        p, at = next_prayer()
        print(f"Prayer times: {describe_method()}. Next: {NAMES[p]} at {fmt(at)}.")
    except Exception as e:
        print("   [prayer times not available]", e)
