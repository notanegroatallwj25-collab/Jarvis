"""Prayer tools: times, next prayer with countdown, mark as prayed, history, settings."""
import datetime
from core import config, prayer
from core.permissions import CONFIRM
from core.tool_registry import tool, ToolError

S = lambda d: {"type": "string", "description": d}


def _day(day):
    if not day or str(day).lower() in ("today", "اليوم"):
        return prayer.now_local().date()
    if str(day).lower() in ("tomorrow", "بكرة", "غدا"):
        return prayer.now_local().date() + datetime.timedelta(days=1)
    try:
        return datetime.date.fromisoformat(str(day)[:10])
    except ValueError:
        raise ToolError("day must be today, tomorrow or YYYY-MM-DD")


@tool("prayer_times", "The five prayer times (and sunrise) for today, tomorrow or a date, with the calculation "
      "method used. Never guess prayer times: always use this tool.",
      {"day": S("today, tomorrow or YYYY-MM-DD")}, required=[])
def prayer_times(day="today"):
    try:
        d = _day(day)
        t = prayer.times(d)
        done = prayer.done_on(d)
    except ValueError as e:
        raise ToolError(str(e))
    rows = [f"{prayer.NAMES[p]} {prayer.fmt(t[p])}" + (" (prayed)" if p in done else "") for p in prayer.PRAYERS]
    return (f"Prayer times for {d:%A %d %B} in {prayer.place()[0]}: " + ", ".join(rows)
            + f". Sunrise {prayer.fmt(t['sunrise'])}. Method: {prayer.describe_method()}.")


@tool("next_prayer", "The next prayer, its time and how long until it.", required=[])
def next_prayer():
    p, at, left = prayer.countdown()
    h, m, _ = left.split(":")
    left_words = (f"{int(h)} hour{'s' if int(h) != 1 else ''} and " if int(h) else "") + f"{int(m)} minutes"
    return f"Next is {prayer.NAMES[p]} at {prayer.fmt(at)}, in {left_words}."


@tool("mark_prayer", "Mark one of today's prayers as prayed (or undo the mark), e.g. when he says 'I prayed Asr' / "
      "'صليت العصر'.", {"prayer": S("fajr, dhuhr, asr, maghrib or isha"),
                         "prayed": {"type": "boolean", "description": "false to remove the mark; default true"}},
      required=["prayer"])
def mark_prayer(prayer_name=None, prayed=True, **kw):
    name = prayer_name or kw.get("prayer")
    try:
        p = prayer.mark_done(name, done=prayed)
    except ValueError as e:
        raise ToolError(str(e))
    done = prayer.done_on()
    left = [prayer.NAMES[x] for x in prayer.PRAYERS if x not in done and prayer.times()[x] <= prayer.now_local()]
    return (f"Marked {prayer.NAMES[p]} as {'prayed' if prayed else 'not prayed'} today."
            + (f" Not marked yet today: {', '.join(left)}." if left else ""))


@tool("prayer_history", "Which prayers he marked as prayed on the last days.",
      {"days": {"type": "integer", "description": "how many days, default 7"}}, required=[])
def prayer_history(days=7):
    rows = prayer.history(max(1, min(int(days or 7), 60)))
    return "\n".join(f"{r['date']}: {len(r['done'])}/5 " + (", ".join(prayer.NAMES[p] for p in r["done"]) or "none marked")
                     for r in rows)


@tool("set_prayer_settings",
      "Change prayer settings: city (any city; Ramallah, Jerusalem, Amman... work offline), calculation method "
      "(jordan, egypt, mwl, makkah, karachi, isna), asr (standard or hanafi), time_format (12 or 24), reminders on/off "
      "(notify_15, notify_10), which prayers get reminders, spoken voice and sound on/off.",
      {"city": S("city name"), "method": {"type": "string", "enum": list(prayer.METHODS)},
       "asr": {"type": "string", "enum": ["standard", "hanafi"]}, "time_format": {"type": "integer", "enum": [12, 24]},
       "notify_15": {"type": "boolean"}, "notify_10": {"type": "boolean"},
       "prayers": S("which prayers get reminders, e.g. 'fajr, maghrib' or 'all'"),
       "spoken": {"type": "boolean"}, "sound": {"type": "boolean"}, "enabled": {"type": "boolean"}}, required=[])
def set_prayer_settings(city=None, method=None, asr=None, time_format=None, notify_15=None, notify_10=None,
                        prayers=None, spoken=None, sound=None, enabled=None):
    v = {}
    if city:
        try:
            name, lat, lon, tz = prayer.lookup_city(city)
        except Exception as e:
            raise ToolError(f"Could not find that city: {e}")
        v.update({"prayer.city": name, "prayer.latitude": round(float(lat), 4), "prayer.longitude": round(float(lon), 4),
                  "prayer.timezone": tz})
    if method:
        if method not in prayer.METHODS:
            raise ToolError(f"method must be one of {', '.join(prayer.METHODS)}")
        v["prayer.method"] = method
    if asr:
        v["prayer.asr"] = "hanafi" if asr == "hanafi" else "standard"
    if time_format:
        v["prayer.time_format"] = 12 if int(time_format) == 12 else 24
    if prayers:
        chosen = "fajr, dhuhr, asr, maghrib, isha" if prayers.strip().lower() == "all" else \
            ", ".join(sorted({prayer._prayer_key(x.strip()) for x in prayers.replace(" and ", ",").split(",") if x.strip()},
                             key=prayer.PRAYERS.index))
        v["prayer.notify_prayers"] = chosen
    for key, val in (("notify_15", notify_15), ("notify_10", notify_10), ("spoken", spoken), ("sound", sound),
                     ("enabled", enabled)):
        if val is not None:
            v[f"prayer.{key}"] = bool(val)
    if not v:
        raise ToolError("Nothing to change.")
    config.save_values(v)
    return "Saved. " + prayer.describe_method() + f". Reminders: 15 min {'on' if config.get('prayer.notify_15') else 'off'}, " \
        f"10 min {'on' if config.get('prayer.notify_10') else 'off'}, for {config.get('prayer.notify_prayers')}."


@tool("detect_my_location", "Find his approximate city from his internet connection (sends his IP address to a "
      "free location service) and use it for prayer times. Only when he asks for it.", required=[], risk=CONFIRM,
      describe=lambda a: "look up your approximate location from your internet connection (your IP address goes to "
                         "a free location service) and use it for prayer times")
def detect_my_location():
    import requests
    try:
        r = requests.get("https://ipapi.co/json/", timeout=10).json()
        city, lat, lon, tz = r["city"], r["latitude"], r["longitude"], r["timezone"]
    except Exception as e:
        raise ToolError(f"The location service did not answer: {e}")
    config.save_values({"prayer.city": f"{city}, {r.get('country_name', '')}".strip(", "), "prayer.latitude": round(lat, 4),
                        "prayer.longitude": round(lon, 4), "prayer.timezone": tz})
    return f"Your connection says {city}. Prayer times now use it: {prayer.describe_method()}."
