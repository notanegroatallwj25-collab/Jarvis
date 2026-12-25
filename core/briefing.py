"""Morning briefing: said out loud every morning at briefing.time (config.yaml).

Works offline (calendar, tasks, reminders and notices come from this PC); the weather needs the internet and is
simply left out without it. If the PC was off at that time, he gives it when Jarvis starts, until
briefing.catch_up_hours later. Paused together with all background activity (core\\background.py)."""
import datetime, json, os, shutil
from core import config, jobs
from core.config import ROOT
from core.logger import log_action

STATE = os.path.join(ROOT, "data", "briefing_state.json")
DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def _time():
    h, m = map(int, str(config.get("briefing.time", "08:00")).split(":")[:2])
    return datetime.time(h, m)


def _day_ok(d):
    days = str(config.get("briefing.days", "every day")).lower().strip()
    if days in ("every day", "daily", "all"):
        return True
    if days == "weekdays":
        return d.weekday() < 5            # Monday-Friday
    if days == "weekends":
        return d.weekday() >= 5
    return DAYS[d.weekday()] in [x.strip() for x in days.split(",")]


def last_given():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f).get("last", "")
    except (FileNotFoundError, ValueError):
        return ""


def _mark(d):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump({"last": d.isoformat()}, f)


def is_due(now=None):
    now = now or datetime.datetime.now()
    if not config.get("briefing.enabled", True) or not _day_ok(now.date()):
        return False
    if last_given() == now.date().isoformat():
        return False
    start = datetime.datetime.combine(now.date(), _time())
    end = start + datetime.timedelta(hours=float(config.get("briefing.catch_up_hours", 3)))
    return start <= now <= end


def _plural(n, word):
    return f"{n} {word}{'' if n == 1 else 's'}"


def notices():
    """Important things to know: low disk, failed background jobs, low battery, background paused."""
    out = []
    try:
        free = shutil.disk_usage("C:/").free / 1e9
        if free < float(config.get("monitor.disk_alert_gb", 10)) * 2:
            out.append(f"drive C has only {free:.0f} gigabytes free")
    except OSError:
        pass
    try:
        import psutil
        b = psutil.sensors_battery()
        if b and not b.power_plugged and b.percent < 30:
            out.append(f"the battery is at {b.percent:.0f} percent")
    except Exception:
        pass
    try:
        failed = [j for j in jobs.list_jobs() if j["status"] == "failed"]        # since Jarvis started
        if failed:
            out.append(f"{_plural(len(failed), 'background job')} failed: " + ", ".join(j["name"][:40] for j in failed[:3]))
    except Exception:
        pass
    return out


def compose(day=None):
    """The briefing as spoken text (short, natural sentences)."""
    from tools import secretary as sec
    d = day or datetime.date.today()
    name = config.get("user_name", "sir")
    hour = datetime.datetime.now().hour
    hello = "Good morning" if hour < 12 else "Good afternoon" if hour < 18 else "Good evening"
    parts = [f"{hello} {name}. It's {d:%A the} {d.day}{_suffix(d.day)} of {d:%B}."]
    w = sec.weather(d)
    if w:
        parts.append(w.replace("Weather in", "The weather in").replace(":", " is", 1).replace(" °C", " degrees"))
    evs = sec._events_on(d)
    if evs:
        parts.append(f"You have {_plural(len(evs), 'thing')} in your calendar: " +
                     "; ".join((f"{e['title']} at {e['start']}" if e["start"] else f"{e['title']} (all day)")
                               + (f" at {e['place']}" if e["place"] else "") for e in evs) + ".")
        free = sec._free_slots(evs)
        if free:
            parts.append("You're free " + ", ".join(f"from {f.replace('-', ' to ')}" for f in free[:3]) + ".")
    else:
        parts.append("Your calendar is clear today.")
    upcoming = []
    for i in range(1, 8):
        upcoming += [(d + datetime.timedelta(days=i), e) for e in sec._events_on(d + datetime.timedelta(days=i))]
    if upcoming:
        parts.append("Coming up: " + "; ".join(f"{e['title']} {sec._day_words(x, d)}" + (f" at {e['start']}" if e["start"] else "")
                                             for x, e in upcoming[:3]) + ".")
    open_tasks = sec._db("SELECT * FROM tasks WHERE done=0 ORDER BY due IS NULL, due, id", fetch=True)
    overdue = [t for t in open_tasks if t["due"] and t["due"] < d.isoformat()]
    today = [t for t in open_tasks if t["due"] == d.isoformat()]
    if overdue:
        parts.append(f"Overdue: " + ", ".join(t["title"] for t in overdue[:4]) + ".")
    if today:
        parts.append(f"Due today: " + ", ".join(t["title"] for t in today[:4]) + ".")
    rest = len(open_tasks) - len(overdue) - len(today)
    if rest > 0:
        parts.append(f"{_plural(rest, 'other task')} on your list.")
    rem = [r for r in jobs.list_reminders() if r["at"][:10] == d.isoformat()]
    if rem:
        parts.append("Reminders today: " + "; ".join(f"{r['text']} at {r['at'][11:16]}" for r in rem[:4]) + ".")
    try:
        from core import life
        lf = life.briefing_line()
        if lf:
            parts.append(lf)
    except Exception:
        pass
    n = notices()
    if n:
        parts.append("Worth knowing: " + "; ".join(n) + ".")
    return " ".join(parts)


def _suffix(n):
    return "th" if 11 <= n % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")


def check(now=None):
    """Called by the scheduler every 20 seconds. Gives the briefing once when it is due."""
    from core import background, events
    if background.is_paused() or not is_due(now):
        return False
    d = (now or datetime.datetime.now()).date()
    _mark(d)                                  # first: never twice, even if composing fails
    try:
        text = compose(d)
    except Exception as e:
        log_action("BRIEFING_ERROR", e)
        return False
    events.notify("briefing", text, "Morning briefing")
    events.emit("briefing", text=text)
    log_action("BRIEFING", text[:200])
    return True
