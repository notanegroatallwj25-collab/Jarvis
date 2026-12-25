"""Personal secretary: calendar events, to-do list, notes and the daily briefing.

Everything is kept on this PC in data\\secretary.db (free, works offline). Events and task deadlines also get
spoken reminders through the normal reminder system, so they survive a restart.
Weather in the briefing comes from Open-Meteo (free, no key). Set secretary.city in config.yaml."""
import datetime, os, re, sqlite3
from contextlib import closing
import requests
from core import config, jobs
from core.config import ROOT
from core.permissions import CONFIRM
from core.tool_registry import tool, ToolError

DB = os.path.join(ROOT, "data", "secretary.db")
S = lambda d: {"type": "string", "description": d}
I = lambda d: {"type": "integer", "description": d}
DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def _db(sql, args=(), fetch=False):
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    with closing(sqlite3.connect(DB, timeout=10)) as c:
        c.row_factory = sqlite3.Row
        c.execute("CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, title TEXT, day TEXT, start TEXT, "
                  "minutes INTEGER, place TEXT, notes TEXT)")
        c.execute("CREATE TABLE IF NOT EXISTS tasks (id INTEGER PRIMARY KEY, title TEXT, due TEXT, priority TEXT, "
                  "done INTEGER DEFAULT 0, created TEXT, done_at TEXT)")
        c.execute("CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY, title TEXT, text TEXT, created TEXT)")
        cur = c.execute(sql, args)
        rows = [dict(r) for r in cur.fetchall()] if fetch else cur.lastrowid
        c.commit()
        return rows


def parse_day(text, today=None):
    """'today', 'tomorrow', 'friday', 'next monday', 'in 3 days', '2026-12-25', '25/12' -> date."""
    today = today or datetime.date.today()
    t = str(text or "today").strip().lower()
    t = {"اليوم": "today", "بكرة": "tomorrow", "بكره": "tomorrow", "غدا": "tomorrow", "غداً": "tomorrow"}.get(t, t)
    if t in ("today", "tonight", "now"):
        return today
    if t == "tomorrow":
        return today + datetime.timedelta(days=1)
    if t in ("day after tomorrow", "the day after tomorrow"):
        return today + datetime.timedelta(days=2)
    m = re.fullmatch(r"in (\d+) days?", t)
    if m:
        return today + datetime.timedelta(days=int(m.group(1)))
    m = re.fullmatch(r"(next |this )?(" + "|".join(DAYS) + r")", t)
    if m:
        ahead = (DAYS.index(m.group(2)) - today.weekday()) % 7 or 7     # always the coming one, never today
        return today + datetime.timedelta(days=ahead)
    try:
        return datetime.date.fromisoformat(t[:10])
    except ValueError:
        pass
    m = re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})(?:[/.-](\d{2,4}))?", t)
    if m:
        d, mo = int(m.group(1)), int(m.group(2))
        y = int(m.group(3)) if m.group(3) else today.year
        y += 2000 if y < 100 else 0
        try:
            out = datetime.date(y, mo, d)
        except ValueError:
            raise ToolError(f"'{text}' is not a real date.")
        if not m.group(3) and out < today:
            out = out.replace(year=y + 1)
        return out
    raise ToolError(f"I could not understand the day '{text}'. Use today, tomorrow, a weekday, or YYYY-MM-DD.")


def parse_time(text):
    """'18:30', '6pm', '6:30 pm', '9' -> 'HH:MM', or None."""
    if not text:
        return None
    t = str(text).strip().lower().replace(".", ":")
    m = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", t)
    if not m:
        raise ToolError(f"I could not understand the time '{text}'. Use 18:30 or 6:30 pm.")
    h, mi, ap = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    if ap == "pm" and h < 12:
        h += 12
    if ap == "am" and h == 12:
        h = 0
    if h > 23 or mi > 59:
        raise ToolError(f"'{text}' is not a real time.")
    return f"{h:02d}:{mi:02d}"


def _day_words(d, today=None):
    today = today or datetime.date.today()
    if d == today:
        return "today"
    if d == today + datetime.timedelta(days=1):
        return "tomorrow"
    return f"{d:%A %d %B}"


# ---------------------------------------------------------------- calendar
@tool("add_event",
      "Put an appointment, meeting or plan in the user's calendar (on this PC). He gets a spoken reminder before it.",
      {"title": S("what it is"), "day": S("today, tomorrow, a weekday, or YYYY-MM-DD"),
       "time": S("start time like 18:30 or 6 pm; leave out for all day"), "minutes": I("how long, default 60"),
       "place": S("where, if said"), "remind_before": I("minutes before to remind him, default 15; 0 = no reminder")},
      required=["title", "day"])
def add_event(title, day, time=None, minutes=60, place="", remind_before=15):
    d, start = parse_day(day), parse_time(time)
    clash = [e for e in _events_on(d) if start and e["start"] and _overlap(e, start, minutes or 60)]
    eid = _db("INSERT INTO events (title, day, start, minutes, place, notes) VALUES (?,?,?,?,?,?)",
              (title.strip(), d.isoformat(), start, int(minutes or 60), place or "", ""))
    text = f"Added to your calendar (#{eid}): {title}, {_day_words(d)}" + (f" at {start}" if start else " (all day)")
    if place:
        text += f", at {place}"
    _db("UPDATE events SET notes=? WHERE id=?", (str(int(remind_before or 0)), eid))
    if _remind_event(eid, title, d, start, place, remind_before):
        text += f". I'll remind you {int(remind_before)} minutes before"
    if clash:
        text += ". Note: it overlaps with " + ", ".join(f"{e['title']} at {e['start']}" for e in clash)
    return text + "."


def _remind_event(eid, title, d, start, place, before):
    """(Re)set the spoken reminder of event #eid. True if one was set."""
    jobs.remove_reminders(f"event:{eid}")
    if not start or not before:
        return False
    when = datetime.datetime.combine(d, datetime.time.fromisoformat(start)) - datetime.timedelta(minutes=int(before))
    if when <= datetime.datetime.now():
        return False
    jobs.add_reminder(when, f"In {int(before)} minutes: {title}" + (f" at {place}" if place else ""), tag=f"event:{eid}")
    return True


def _overlap(e, start, minutes):
    a = datetime.datetime.strptime(e["start"], "%H:%M")
    b = datetime.datetime.strptime(start, "%H:%M")
    return a < b + datetime.timedelta(minutes=minutes) and b < a + datetime.timedelta(minutes=e["minutes"] or 60)


def _events_on(d):
    return _db("SELECT * FROM events WHERE day=? ORDER BY start IS NOT NULL, start", (d.isoformat(),), fetch=True)


def _event_line(e):
    when = e["start"] or "all day"
    return f"#{e['id']} {when} {e['title']}" + (f" ({e['place']})" if e["place"] else "") + \
           (f", {e['minutes']} min" if e["start"] and e["minutes"] and e["minutes"] != 60 else "")


@tool("show_calendar", "Show the user's calendar events for a day or the next few days.",
      {"day": S("first day: today, tomorrow, a weekday or YYYY-MM-DD; default today"),
       "days": I("how many days to show, default 1, at most 31")}, required=[])
def show_calendar(day="today", days=1):
    d0 = parse_day(day)
    out = []
    for i in range(max(1, min(int(days or 1), 31))):
        d = d0 + datetime.timedelta(days=i)
        evs = _events_on(d)
        if evs:
            out.append(f"{_day_words(d)}: " + "; ".join(_event_line(e) for e in evs))
    span = _day_words(d0) if (days or 1) <= 1 else f"the {days} days from {_day_words(d0)}"
    return "\n".join(out) if out else f"Nothing in your calendar for {span}."


@tool("delete_event", "Remove an event from the calendar, by its number or its name.",
      {"event": S("event number like 3, or words from its title")}, risk=CONFIRM,
      describe=lambda a: f"delete the calendar event '{a.get('event')}'")
def delete_event(event):
    e = _find("events", event, "title", "day >= ?", (datetime.date.today().isoformat(),))
    _db("DELETE FROM events WHERE id=?", (e["id"],))
    jobs.remove_reminders(f"event:{e['id']}")
    return f"Deleted {e['title']} on {e['day']}."


@tool("move_event", "Change the day or time of a calendar event.",
      {"event": S("event number or words from its title"), "day": S("new day, if it changes"),
       "time": S("new start time, if it changes")}, required=["event"])
def move_event(event, day=None, time=None):
    e = _find("events", event, "title", "day >= ?", (datetime.date.today().isoformat(),))
    d = parse_day(day).isoformat() if day else e["day"]
    t = parse_time(time) if time else e["start"]
    _db("UPDATE events SET day=?, start=? WHERE id=?", (d, t, e["id"]))
    before = int(e["notes"]) if str(e["notes"] or "").isdigit() else 15
    _remind_event(e["id"], e["title"], datetime.date.fromisoformat(d), t, e["place"], before)
    return f"Moved {e['title']} to {_day_words(datetime.date.fromisoformat(d))}" + (f" at {t}" if t else "") + "."


def _find(table, ref, col, extra="1=1", extra_args=()):
    ref = str(ref).strip().lstrip("#")
    if ref.isdigit():
        rows = _db(f"SELECT * FROM {table} WHERE id=?", (int(ref),), fetch=True)
    else:
        rows = _db(f"SELECT * FROM {table} WHERE {col} LIKE ? AND {extra} ORDER BY id DESC", (f"%{ref}%", *extra_args), fetch=True)
    if not rows:
        raise ToolError(f"I could not find '{ref}'.")
    if len(rows) > 1 and not ref.isdigit():
        exact = [r for r in rows if r[col].lower() == ref.lower()]
        if len(exact) != 1:
            raise ToolError("Several match: " + "; ".join(f"#{r['id']} {r[col]}" for r in rows[:6]) + ". Which number?")
        rows = exact
    return rows[0]


# ---------------------------------------------------------------- to-do list
@tool("add_task", "Add something to the user's to-do list, with a deadline if he gives one. "
      "He is reminded at 9:00 on the deadline day.",
      {"title": S("the task"), "due": S("deadline day: today, tomorrow, a weekday or YYYY-MM-DD"),
       "priority": {"type": "string", "enum": ["high", "normal", "low"]}}, required=["title"])
def add_task(title, due=None, priority="normal"):
    d = parse_day(due) if due else None
    tid = _db("INSERT INTO tasks (title, due, priority, created) VALUES (?,?,?,?)",
              (title.strip(), d.isoformat() if d else None, priority or "normal",
               datetime.datetime.now().isoformat(timespec="seconds")))
    text = f"Added to your to-do list (#{tid}): {title}"
    if d:
        text += f", due {_day_words(d)}"
        at = datetime.datetime.combine(d, datetime.time(9, 0))
        if at > datetime.datetime.now():
            jobs.add_reminder(at, f"Deadline today: {title}", tag=f"task:{tid}")
    return text + "."


@tool("show_tasks", "Show the user's to-do list (open tasks, overdue first), or the finished ones.",
      {"which": {"type": "string", "enum": ["open", "done", "all"]}}, required=[])
def show_tasks(which="open"):
    where = {"open": "done=0", "done": "done=1", "all": "1=1"}.get(which or "open", "done=0")
    rows = _db(f"SELECT * FROM tasks WHERE {where} ORDER BY done, due IS NULL, due, "
               "CASE priority WHEN 'high' THEN 0 WHEN 'normal' THEN 1 ELSE 2 END, id", fetch=True)
    if not rows:
        return "Your to-do list is empty." if which != "done" else "No finished tasks yet."
    return "\n".join(_task_line(t) for t in rows[:40])


def _task_line(t, today=None):
    today = today or datetime.date.today()
    s = f"#{t['id']} {'[done] ' if t['done'] else ''}{t['title']}"
    if t["due"]:
        d = datetime.date.fromisoformat(t["due"])
        s += f" (OVERDUE since {_day_words(d)})" if d < today and not t["done"] else f" (due {_day_words(d)})"
    if t["priority"] == "high":
        s += " [high priority]"
    return s


@tool("complete_task", "Tick off a task on the to-do list as done.", {"task": S("task number or words from it")})
def complete_task(task):
    t = _find("tasks", task, "title", "done=0")
    _db("UPDATE tasks SET done=1, done_at=? WHERE id=?", (datetime.datetime.now().isoformat(timespec="seconds"), t["id"]))
    jobs.remove_reminders(f"task:{t['id']}")
    left = _db("SELECT COUNT(*) n FROM tasks WHERE done=0", fetch=True)[0]["n"]
    return f"Done: {t['title']}. {left} task{'s' if left != 1 else ''} left."


@tool("delete_task", "Remove a task from the to-do list without doing it.", {"task": S("task number or words from it")},
      risk=CONFIRM, describe=lambda a: f"delete the task '{a.get('task')}'")
def delete_task(task):
    t = _find("tasks", task, "title")
    _db("DELETE FROM tasks WHERE id=?", (t["id"],))
    jobs.remove_reminders(f"task:{t['id']}")
    return f"Deleted the task: {t['title']}."


# ---------------------------------------------------------------- notes
@tool("add_note", "Save a note for the user (ideas, lists, things to keep). Not for passwords.",
      {"text": S("the note"), "title": S("short title, optional")}, required=["text"])
def add_note(text, title=""):
    from core import memory
    if memory.looks_sensitive(text):
        raise ToolError("That looks like a password or secret. I don't keep those in notes.")
    title = (title or text.split("\n")[0])[:60]
    nid = _db("INSERT INTO notes (title, text, created) VALUES (?,?,?)",
              (title, text, datetime.datetime.now().isoformat(timespec="seconds")))
    return f"Saved note #{nid}: {title}."


@tool("find_notes", "Search the user's notes, or list the latest ones.",
      {"query": S("words to look for; leave out for the latest notes")}, required=[], untrusted=True)
def find_notes(query=""):
    if query:
        words = [w for w in re.findall(r"\w+", query.lower()) if len(w) > 2] or [query.lower()]
        rows = _db("SELECT * FROM notes ORDER BY id DESC", fetch=True)
        rows = [r for r in rows if any(w in (r["title"] + " " + r["text"]).lower() for w in words)]
    else:
        rows = _db("SELECT * FROM notes ORDER BY id DESC LIMIT 10", fetch=True)
    if not rows:
        return "No notes found." if query else "You have no notes yet."
    return "\n".join(f"#{r['id']} ({r['created'][:10]}) {r['title']}: {r['text'][:300]}" for r in rows[:10])


@tool("delete_note", "Delete one of the user's notes.", {"note": S("note number or words from its title")},
      risk=CONFIRM, describe=lambda a: f"delete the note '{a.get('note')}'")
def delete_note(note):
    n = _find("notes", note, "title")
    _db("DELETE FROM notes WHERE id=?", (n["id"],))
    return f"Deleted the note: {n['title']}."


# ---------------------------------------------------------------- briefing
WEATHER_CODES = {0: "clear sky", 1: "mostly clear", 2: "partly cloudy", 3: "cloudy", 45: "fog", 48: "fog",
                 51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 61: "light rain", 63: "rain",
                 65: "heavy rain", 71: "light snow", 73: "snow", 75: "heavy snow", 80: "rain showers",
                 81: "rain showers", 82: "heavy showers", 95: "thunderstorms", 96: "thunderstorms with hail",
                 99: "thunderstorms with hail"}


def weather(day, city=None):
    """One sentence about the weather for that day (Open-Meteo, free, no key), or '' if offline."""
    city = city or config.get("secretary.city", "") or str(config.get("prayer.city", "") or "").split(",")[0]
    try:
        g = requests.get("https://geocoding-api.open-meteo.com/v1/search", params={"name": city, "count": 1},
                         timeout=6).json()["results"][0]
        w = requests.get("https://api.open-meteo.com/v1/forecast", timeout=6, params={
            "latitude": g["latitude"], "longitude": g["longitude"], "timezone": "auto",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "start_date": day.isoformat(), "end_date": day.isoformat()}).json()["daily"]
        rain = w["precipitation_probability_max"][0]
        return (f"Weather in {g['name']}: {WEATHER_CODES.get(w['weather_code'][0], 'mixed')}, "
                f"{round(w['temperature_2m_min'][0])} to {round(w['temperature_2m_max'][0])} °C"
                + (f", {rain}% chance of rain" if rain else "") + ".")
    except Exception:
        return ""


@tool("daily_briefing",
      "The user's briefing for a day: calendar, tasks due and overdue, reminders and the weather. Use it for "
      "'prepare my schedule for tomorrow', 'what's my day like', 'morning briefing'. Then suggest a sensible plan.",
      {"day": S("today or tomorrow (or a date); default today"), "city": S("for the weather, if not the usual city")},
      required=[])
def daily_briefing(day="today", city=None):
    d, today = parse_day(day), datetime.date.today()
    lines = [f"Briefing for {_day_words(d)} ({d:%A %d %B}):"]
    evs = _events_on(d)
    lines.append("Calendar: " + ("; ".join(_event_line(e) for e in evs) if evs else "nothing booked."))
    open_tasks = _db("SELECT * FROM tasks WHERE done=0 ORDER BY due IS NULL, due, id", fetch=True)
    due = [t for t in open_tasks if t["due"] and t["due"] <= d.isoformat()]
    later = [t for t in open_tasks if t not in due]
    lines.append("Due or overdue: " + ("; ".join(_task_line(t) for t in due) if due else "nothing."))
    if later:
        lines.append(f"Other open tasks ({len(later)}): " + "; ".join(_task_line(t) for t in later[:5]))
    rem = [r for r in jobs.list_reminders() if r["at"][:10] == d.isoformat()]
    if rem:
        lines.append("Reminders: " + "; ".join(f"{r['at'][11:16]} {r['text']}" for r in rem))
    w = weather(d, city)
    if w:
        lines.append(w)
    if d >= today and evs:
        free = _free_slots(evs)
        if free:
            lines.append("Free time: " + ", ".join(free))
    return "\n".join(lines)


def _free_slots(evs, start="08:00", end="22:00"):
    busy = sorted((e["start"], (datetime.datetime.strptime(e["start"], "%H:%M")
                                + datetime.timedelta(minutes=e["minutes"] or 60)).strftime("%H:%M"))
                  for e in evs if e["start"])
    out, cur = [], start
    for a, b in busy:
        if a > cur and (datetime.datetime.strptime(a, "%H:%M") - datetime.datetime.strptime(cur, "%H:%M")).seconds >= 1800:
            out.append(f"{cur}-{a}")
        cur = max(cur, b)
    if cur < end:
        out.append(f"{cur}-{end}")
    return out
