"""MY LIFE OS tools: money, gym, habits, goals (all kept on this PC, data\\life.db)."""
import datetime
from core import config, life
from core.permissions import CONFIRM
from core.tool_registry import tool, ToolError

S = lambda d: {"type": "string", "description": d}
N = lambda d: {"type": "number", "description": d}
I = lambda d: {"type": "integer", "description": d}
B = lambda d: {"type": "boolean", "description": d}


def _day(day):
    """Life entries are about the past: today, yesterday, 'N days ago', 'last monday', a date."""
    if not day:
        return None
    import re
    t = str(day).strip().lower()
    today = life.today()
    if t in ("today", "اليوم", "now"):
        return today
    if t in ("yesterday", "امبارح", "مبارح", "أمس", "امس", "البارحة"):
        return today - datetime.timedelta(days=1)
    m = re.match(r"(\d+)\s*days?\s*ago", t)
    if m:
        return today - datetime.timedelta(days=int(m.group(1)))
    from tools.secretary import parse_day, DAYS
    m = re.match(r"(?:last\s+)?(monday|tuesday|wednesday|thursday|friday|saturday|sunday)$", t)
    if m:                                     # the most recent such day (today counts)
        back = (today.weekday() - DAYS.index(m.group(1))) % 7
        return today - datetime.timedelta(days=back)
    try:
        d = parse_day(str(day))
    except ToolError:
        d = None
    if not d:
        raise ToolError(f"I did not understand the day '{day}'. Say today, yesterday, '3 days ago', a weekday or a date.")
    if isinstance(d, str):
        d = datetime.date.fromisoformat(d[:10])
    if d > today:
        raise ToolError("That day is in the future: I only write down what already happened.")
    return d


@tool("log_money", "Write down money he SPENT or RECEIVED (MY LIFE OS finance), e.g. 'I spent 30 on lunch', "
      "'I got my salary, 3000'. Only call this when he tells you an amount.",
      {"amount": N("the amount, a positive number"), "kind": S("expense (spent/paid) or income (got/earned/salary)"),
       "category": S("food, transport, bills, shopping, health, fun, education, salary, gift or other (optional: "
                     "guessed from the note)"),
       "note": S("what it was for, in his words"), "day": S("the day, if not today (e.g. yesterday)"),
       "again": B("true only if he says it is a SECOND, separate payment of the same amount")},
      required=["amount"])
def log_money(amount, kind="expense", category="", note="", day=None, again=False):
    inc = str(kind).lower().startswith(("in", "earn", "got", "rec", "sal"))
    recent = life._db("SELECT * FROM money WHERE amount=? AND kind=? AND created>=? ORDER BY id DESC LIMIT 1",
                      (abs(float(amount or 0)), "income" if inc else "expense",
                       (datetime.datetime.now() - datetime.timedelta(minutes=3)).isoformat(timespec="seconds")),
                      fetch=True)
    if recent and not again:
        r = recent[0]
        return (f"Already written down (entry #{r['id']}: {'received' if inc else 'spent'} {life.money_fmt(r['amount'])}"
                f" {r['note']}). Nothing added twice. If it really is a second payment, call again with again=true.")
    try:
        life.add_money(amount, kind, category, note, _day(day))
    except ValueError as e:
        raise ToolError(str(e))
    m = life.money_summary()
    out = (f"Written down: {'received' if inc else 'spent'} "
           f"{life.money_fmt(amount)}" + (f" ({note})" if note else "") + f". This month: spent {life.money_fmt(m['spent'])}"
           f", received {life.money_fmt(m['earned'])}.")
    if m["budget"]:
        out += f" Budget left: {life.money_fmt(m['budget_left'])} of {life.money_fmt(m['budget'])}."
    return out


@tool("money_summary", "How much he spent and received this month (or last month), by category, and the budget left.",
      {"month": S("'this' (default) or 'last'")})
def money_summary(month="this"):
    d = life.today()
    if str(month).lower().startswith("last") or "الماضي" in str(month):
        d = d.replace(day=1) - datetime.timedelta(days=1)
    start, end = life.month_range(d)
    m = life.money_summary(start, end)
    if not m["rows"]:
        return f"Nothing written down for {start:%B %Y} yet."
    lines = [f"{start:%B %Y}: spent {life.money_fmt(m['spent'])}, received {life.money_fmt(m['earned'])}, "
             f"balance {life.money_fmt(m['balance'])}."]
    if m["categories"]:
        lines.append("Spending by category: " + ", ".join(f"{c} {life.money_fmt(v)}" for c, v in m["categories"]))
    if m["budget"]:
        lines.append(f"Budget: {life.money_fmt(m['budget_left'])} left of {life.money_fmt(m['budget'])}.")
    lines.append("Latest: " + "; ".join(f"#{r['id']} {r['day']} {'+' if r['kind'] == 'income' else '-'}"
                                        f"{life.money_fmt(r['amount'])} {r['note'] or r['category']}"
                                        for r in m["rows"][-5:]))
    return "\n".join(lines)


@tool("set_budget", "Set his monthly spending budget (0 = no budget) or the currency.",
      {"amount": N("monthly budget"), "currency": S("currency code, e.g. ILS, JOD, USD")})
def set_budget(amount=None, currency=None):
    vals = {}
    if amount is not None:
        vals["life.monthly_budget"] = float(amount)
    if currency:
        vals["life.currency"] = str(currency).upper()[:6]
    if not vals:
        raise ToolError("Tell me the budget amount or the currency.")
    config.save_values(vals)
    return "Saved: " + ", ".join(f"{k.split('.')[1]} {v}" for k, v in vals.items())


@tool("log_workout", "Write down an exercise he did at the gym (MY LIFE OS gym): exercise, sets, reps, weight, minutes.",
      {"exercise": S("e.g. bench press, squats, running"), "sets": I("sets"), "reps": I("reps per set"),
       "weight": N("weight in kg"), "minutes": I("minutes (cardio)"), "note": S("anything else"),
       "day": S("the day, if not today")}, required=["exercise"])
def log_workout(exercise, sets=None, reps=None, weight=None, minutes=None, note="", day=None):
    best_before = life.gym_summary()["best"]
    try:
        life.add_workout(exercise, sets, reps, weight, minutes, note, _day(day))
    except ValueError as e:
        raise ToolError(str(e))
    w = {"exercise": exercise, "sets": sets, "reps": reps, "weight": weight, "minutes": minutes}
    out = f"Written down: {life.workout_line(w)}."
    prev = next((v for k, v in best_before.items() if k.lower() == exercise.lower()), None)
    if weight and prev is not None and float(weight) > prev:
        out += f" New personal best (was {prev:g} kg)."
    g = life.gym_summary()
    return out + f" This week: {g['sessions']} gym day(s)."


@tool("gym_summary", "His workouts of the last days (MY LIFE OS gym): gym days, exercises, personal bests.",
      {"days": I("how many days back (default 7)")})
def gym_summary(days=7):
    g = life.gym_summary(int(days or 7))
    if not g["rows"]:
        last = g["last"]
        return f"No workouts in the last {g['days']} days." + (f" The last one was on {last['day']}: "
                                                               f"{life.workout_line(last)}." if last else "")
    by_day = {}
    for r in g["rows"]:
        by_day.setdefault(r["day"], []).append(life.workout_line(r))
    lines = [f"Last {g['days']} days: {g['sessions']} gym day(s)" + (f", {g['minutes']} minutes of cardio" if g["minutes"]
                                                                     else "") + "."]
    lines += [f"{d}: " + ", ".join(v) for d, v in by_day.items()]
    if g["best"]:
        lines.append("Personal bests: " + ", ".join(f"{k} {v:g} kg" for k, v in list(g["best"].items())[:8]))
    return "\n".join(lines)


@tool("habit", "His daily habits (MY LIFE OS habits): tick one off as done today, untick it, add a new habit, "
      "remove one, or list today's habits with streaks.",
      {"action": S("done (default), undo, add, remove or list"), "name": S("the habit, e.g. read 20 pages, "
                                                                           "drink water, Quran"),
       "day": S("the day, if not today")}, required=["action"])
def habit(action="done", name="", day=None):
    a = str(action or "done").lower()
    if a in ("list", "show", "today"):
        hs = life.habits_today(_day(day))
        if not hs:
            return "No habits yet. Tell me one to start, e.g. 'add the habit read 20 pages'."
        return "Habits today: " + "; ".join(f"{h['name']} {'done' if h['done'] else 'not yet'} (streak {h['streak']} "
                                            f"day{'s' if h['streak'] != 1 else ''})" for h in hs)
    if not name:
        raise ToolError("Which habit?")
    if a in ("add", "new", "start"):
        h = life.find_habit(name)
        if h:
            return f"'{h['name']}' is already one of your habits."
        h = life.find_habit(name, add=True)
        return f"Added the habit '{h['name']}'. Tell me when you have done it and I will keep your streak."
    if a in ("remove", "delete", "stop"):
        h = life.remove_habit(name)
        return f"Removed '{h['name']}' (its history is kept)." if h else f"There is no habit like '{name}'."
    h = life.check_habit(name, _day(day), done=a not in ("undo", "untick", "not"))
    st = life.streak(h["id"])
    if a in ("undo", "untick", "not"):
        return f"Unticked '{h['name']}'."
    return f"Ticked off '{h['name']}'. Streak: {st} day{'s' if st != 1 else ''}."


@tool("goal", "His goals (MY LIFE OS goals): add a goal (with a target number if he gives one), update the progress, "
      "mark one done, or list them.",
      {"action": S("add, progress (set or add to the progress), done or list"), "goal": S("the goal's words or number"),
       "target": N("target number, e.g. 12 for 'read 12 books'"), "unit": S("unit, e.g. books, kg, km"),
       "progress": N("the new total progress"), "add": N("add this much to the progress"),
       "due": S("by when, e.g. 2027-06-01 or 'end of year'")}, required=["action"])
def goal(action="list", goal="", target=None, unit="", progress=None, add=None, due=None):
    a = str(action or "list").lower()
    if a in ("list", "show"):
        gs = life.goals()
        return ("Your goals: " + "; ".join(life.goal_line(g) for g in gs)) if gs else "No goals yet."
    if not goal:
        raise ToolError("Which goal?")
    if a in ("add", "new", "set"):
        d = None
        if due:
            dd = _day(due) if not str(due)[:4].isdigit() else None
            d = dd.isoformat() if dd else str(due)[:10]
        gid = life.add_goal(goal, target, unit, d)
        return "Added: " + life.goal_line(life.find_goal(gid))
    g = life.update_goal(goal, progress=progress, add=add, done=True if a in ("done", "finish", "complete") else None)
    if not g:
        return f"There is no goal like '{goal}'. Your goals: " + ("; ".join(life.goal_line(x) for x in life.goals())
                                                                  or "none")
    return ("Goal reached! " if g["done"] else "Updated: ") + life.goal_line(g)


@tool("delete_life_entry", "Delete one written-down money entry or workout by its number (when he says it was wrong).",
      {"kind": S("money or workout"), "number": I("its number")}, risk=CONFIRM, required=["kind", "number"])
def delete_life_entry(kind, number):
    table = "money" if str(kind).lower().startswith(("mon", "exp", "inc")) else "workouts"
    rows = life._db(f"SELECT * FROM {table} WHERE id=?", (int(number),), fetch=True)
    if not rows:
        raise ToolError(f"There is no {table} entry number {number}.")
    life._db(f"DELETE FROM {table} WHERE id=?", (int(number),))
    return f"Deleted {table} entry {number}."
