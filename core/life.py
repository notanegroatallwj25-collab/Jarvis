"""MY LIFE OS inside Jarvis: money, gym, habits and goals (the features of his MY LIFE OS app).

Everything stays on this PC in data\\life.db (free, offline). The calendar and to-do list (the Planner part) are in
tools/secretary.py. Amounts use life.currency from config.yaml."""
import datetime, os, re, sqlite3
from contextlib import closing
from core import config
from core.config import ROOT

DB = os.path.join(ROOT, "data", "life.db")
SCHEMA = [
    "CREATE TABLE IF NOT EXISTS money (id INTEGER PRIMARY KEY, day TEXT, amount REAL, kind TEXT, category TEXT, "
    "note TEXT, created TEXT)",
    "CREATE TABLE IF NOT EXISTS workouts (id INTEGER PRIMARY KEY, day TEXT, exercise TEXT, sets INTEGER, reps INTEGER, "
    "weight REAL, minutes INTEGER, note TEXT)",
    "CREATE TABLE IF NOT EXISTS habits (id INTEGER PRIMARY KEY, name TEXT, created TEXT, active INTEGER DEFAULT 1)",
    "CREATE TABLE IF NOT EXISTS habit_log (habit INTEGER, day TEXT, PRIMARY KEY (habit, day))",
    "CREATE TABLE IF NOT EXISTS goals (id INTEGER PRIMARY KEY, title TEXT, target REAL, unit TEXT, progress REAL "
    "DEFAULT 0, due TEXT, done INTEGER DEFAULT 0, created TEXT)",
]
CATEGORIES = {   # words he says -> category
    "food": r"food|lunch|dinner|breakfast|restaurant|groceries|grocery|coffee|snack|اكل|أكل|غدا|عشا|فطور|مطعم|قهوة",
    "transport": r"taxi|bus|fuel|gas|petrol|uber|car|transport|مواصلات|تكسي|بنزين|سيارة",
    "bills": r"bill|bills|electric|electricity|water|internet|phone|rent|فاتورة|فواتير|كهرباء|المية|انترنت|ايجار|إيجار",
    "shopping": r"clothes|shoes|shopping|amazon|bought|ملابس|اواعي|تسوق|شوز",
    "health": r"doctor|pharmacy|medicine|gym|protein|supplement|دكتور|صيدلية|دوا|دواء|جيم",
    "fun": r"game|games|movie|cinema|steam|playstation|netflix|subscription|لعبة|العاب|سينما|اشتراك",
    "education": r"book|books|course|school|university|tuition|كتاب|كورس|مدرسة|جامعة",
    "salary": r"salary|pay|paycheck|wage|راتب|معاش",
    "gift": r"gift|eid|present|هدية|عيدية",
}


def _db(sql, args=(), fetch=False):
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    with closing(sqlite3.connect(DB, timeout=10)) as c:
        c.row_factory = sqlite3.Row
        for s in SCHEMA:
            c.execute(s)
        cur = c.execute(sql, args)
        rows = [dict(r) for r in cur.fetchall()] if fetch else cur.lastrowid
        c.commit()
        return rows


def today():
    return datetime.date.today()


def currency():
    return str(config.get("life.currency", "ILS"))


def money_fmt(x):
    x = round(float(x or 0), 2)
    return (f"{x:,.0f}" if x == int(x) else f"{x:,.2f}") + " " + currency()


def guess_category(text):
    """English words must match whole ('car' is not 'card'); Arabic ones may carry a prefix like ال or بال."""
    text = (text or "").lower()
    for cat, rx in CATEGORIES.items():
        for w in rx.split("|"):
            if (re.search(rf"\b{re.escape(w)}s?\b", text) if w.isascii() else w in text):
                return cat
    return "other"


# ---------------------------------------------------------------- money
def add_money(amount, kind="expense", category="", note="", day=None):
    amount = abs(float(amount))
    if amount <= 0:
        raise ValueError("The amount must be more than zero.")
    kind = "income" if str(kind).lower().startswith(("in", "earn", "got", "receiv", "salary")) else "expense"
    cat = (category or "").strip().lower() or guess_category(note)
    d = (day or today()).isoformat() if not isinstance(day, str) else day
    return _db("INSERT INTO money (day, amount, kind, category, note, created) VALUES (?,?,?,?,?,?)",
               (d, amount, kind, cat, note or "", datetime.datetime.now().isoformat(timespec="seconds")))


def month_range(d=None):
    d = d or today()
    start = d.replace(day=1)
    end = (start + datetime.timedelta(days=32)).replace(day=1)
    return start, end


def money_summary(start=None, end=None):
    if start is None:
        start, end = month_range()
    rows = _db("SELECT * FROM money WHERE day>=? AND day<? ORDER BY day, id", (start.isoformat(), end.isoformat()),
               fetch=True)
    spent = sum(r["amount"] for r in rows if r["kind"] == "expense")
    earned = sum(r["amount"] for r in rows if r["kind"] == "income")
    cats = {}
    for r in rows:
        if r["kind"] == "expense":
            cats[r["category"]] = cats.get(r["category"], 0) + r["amount"]
    budget = float(config.get("life.monthly_budget", 0) or 0)
    return {"start": start, "end": end, "spent": spent, "earned": earned, "balance": earned - spent,
            "categories": sorted(cats.items(), key=lambda kv: -kv[1]), "rows": rows, "budget": budget,
            "budget_left": (budget - spent) if budget else None}


# ---------------------------------------------------------------- gym
def add_workout(exercise, sets=None, reps=None, weight=None, minutes=None, note="", day=None):
    exercise = (exercise or "").strip()
    if not exercise:
        raise ValueError("Which exercise?")
    d = (day or today()).isoformat() if not isinstance(day, str) else day
    return _db("INSERT INTO workouts (day, exercise, sets, reps, weight, minutes, note) VALUES (?,?,?,?,?,?,?)",
               (d, exercise, sets, reps, weight, minutes, note or ""))


def workout_line(w):
    bits = [w["exercise"]]
    if w.get("sets") and w.get("reps"):
        bits.append(f"{w['sets']}x{w['reps']}")
    elif w.get("reps"):
        bits.append(f"{w['reps']} reps")
    if w.get("weight"):
        bits.append(f"{w['weight']:g} kg")
    if w.get("minutes"):
        bits.append(f"{w['minutes']} min")
    return " ".join(bits)


def gym_summary(days=7):
    since = (today() - datetime.timedelta(days=days - 1)).isoformat()
    rows = _db("SELECT * FROM workouts WHERE day>=? ORDER BY day DESC, id DESC", (since,), fetch=True)
    last = _db("SELECT * FROM workouts ORDER BY day DESC, id DESC LIMIT 1", fetch=True)
    best = {}
    for w in _db("SELECT exercise, MAX(weight) AS w FROM workouts WHERE weight IS NOT NULL GROUP BY lower(exercise)",
                 fetch=True):
        best[w["exercise"]] = w["w"]
    return {"days": days, "rows": rows, "sessions": len({r["day"] for r in rows}),
            "minutes": sum(r["minutes"] or 0 for r in rows), "last": last[0] if last else None, "best": best}


# ---------------------------------------------------------------- habits
def find_habit(name, add=False):
    name = (name or "").strip()
    rows = _db("SELECT * FROM habits WHERE active=1 AND lower(name)=lower(?)", (name,), fetch=True) or \
        _db("SELECT * FROM habits WHERE active=1 AND lower(name) LIKE lower(?) ORDER BY id", (f"%{name}%",), fetch=True)
    if rows:
        return rows[0]
    if add and name:
        hid = _db("INSERT INTO habits (name, created) VALUES (?,?)", (name, today().isoformat()))
        return {"id": hid, "name": name}
    return None


def check_habit(name, day=None, done=True):
    h = find_habit(name, add=True)
    d = (day or today()).isoformat()
    if done:
        _db("INSERT OR IGNORE INTO habit_log (habit, day) VALUES (?,?)", (h["id"], d))
    else:
        _db("DELETE FROM habit_log WHERE habit=? AND day=?", (h["id"], d))
    return h


def streak(habit_id, until=None):
    days = {r["day"] for r in _db("SELECT day FROM habit_log WHERE habit=?", (habit_id,), fetch=True)}
    d = until or today()
    if d.isoformat() not in days:            # today not done yet: the streak up to yesterday still counts
        d -= datetime.timedelta(days=1)
    n = 0
    while d.isoformat() in days:
        n += 1
        d -= datetime.timedelta(days=1)
    return n


def habits_today(day=None):
    d = (day or today()).isoformat()
    out = []
    for h in _db("SELECT * FROM habits WHERE active=1 ORDER BY id", fetch=True):
        done = bool(_db("SELECT 1 FROM habit_log WHERE habit=? AND day=?", (h["id"], d), fetch=True))
        out.append({"id": h["id"], "name": h["name"], "done": done, "streak": streak(h["id"], day)})
    return out


def remove_habit(name):
    h = find_habit(name)
    if not h:
        return None
    _db("UPDATE habits SET active=0 WHERE id=?", (h["id"],))     # kept, so its history is not lost
    return h


# ---------------------------------------------------------------- goals
def add_goal(title, target=None, unit="", due=None):
    title = (title or "").strip()
    if not title:
        raise ValueError("What is the goal?")
    return _db("INSERT INTO goals (title, target, unit, due, created) VALUES (?,?,?,?,?)",
               (title, float(target) if target not in (None, "") else None, unit or "", due,
                today().isoformat()))


def find_goal(ref):
    if str(ref).strip().isdigit():
        r = _db("SELECT * FROM goals WHERE id=?", (int(ref),), fetch=True)
        if r:
            return r[0]
    r = _db("SELECT * FROM goals WHERE lower(title) LIKE lower(?) ORDER BY done, id DESC", (f"%{ref}%",), fetch=True)
    return r[0] if r else None


def update_goal(ref, progress=None, add=None, done=None):
    g = find_goal(ref)
    if not g:
        return None
    p = g["progress"] or 0
    if add not in (None, ""):
        p += float(add)
    if progress not in (None, ""):
        p = float(progress)
    finished = done if done is not None else bool(g["target"] and p >= g["target"])
    _db("UPDATE goals SET progress=?, done=? WHERE id=?", (p, int(bool(finished)), g["id"]))
    return find_goal(g["id"])


def goals(include_done=False):
    return _db("SELECT * FROM goals" + ("" if include_done else " WHERE done=0") + " ORDER BY done, due IS NULL, due, id",
               fetch=True)


def goal_line(g):
    s = f"#{g['id']} {g['title']}"
    if g.get("target"):
        pct = min(100, round(100 * (g["progress"] or 0) / g["target"]))
        s += f": {g['progress'] or 0:g} of {g['target']:g} {g['unit'] or ''}".rstrip() + f" ({pct}%)"
    elif g.get("progress"):
        s += f": {g['progress']:g} {g['unit'] or ''}".rstrip()
    if g.get("due"):
        s += f", by {g['due']}"
    if g.get("done"):
        s += " - DONE"
    return s


def pct(g):
    return min(1.0, (g["progress"] or 0) / g["target"]) if g.get("target") else (1.0 if g.get("done") else 0.0)


def briefing_line():
    """One line for the morning briefing (empty when he uses none of it)."""
    hs = habits_today()
    parts = []
    if hs:
        parts.append(f"habits today: {', '.join(h['name'] for h in hs)}")
    m = money_summary()
    if m["budget"]:
        parts.append(f"{money_fmt(m['budget_left'])} of this month's budget left")
    return ("Life: " + "; ".join(parts) + ".") if parts else ""
