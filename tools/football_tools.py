"""Football tools: live matches, fixtures by day, a club's page, watching (official only), follow a club, settings."""
import datetime, re, webbrowser
from core import config, football
from core.tool_registry import tool, ToolError

S = lambda d: {"type": "string", "description": d}


def _day(day):
    today = datetime.datetime.now(football.tz()).date()
    d = str(day or "today").lower().strip()
    if d in ("today", "اليوم", "now"):
        return today
    if d in ("tomorrow", "بكرة", "بكره", "غدا", "غداً"):
        return today + datetime.timedelta(days=1)
    if d in ("yesterday", "امبارح", "أمس", "امس"):
        return today - datetime.timedelta(days=1)
    try:
        return datetime.date.fromisoformat(d[:10])
    except ValueError:
        raise ToolError("day must be today, tomorrow, yesterday or YYYY-MM-DD")


def _comp_filter(comp):
    if not comp:
        return None
    c = comp.lower()
    hits = [(code, name) for code, name in football.LEAGUES if c in name.lower() or c == code
            or (c in ("ucl", "cl", "champions", "دوري الابطال", "دوري أبطال أوروبا") and code == "uefa.champions")
            or (c in ("epl", "premier", "الدوري الانجليزي") and code == "eng.1")
            or (c in ("laliga", "liga", "الدوري الاسباني") and code == "esp.1")
            or (c == "world cup" and code == "fifa.world")]
    if not hits:
        raise ToolError(f"Unknown competition '{comp}'. Known: " + ", ".join(n for _, n in football.LEAGUES))
    return hits


def _wrap(lines, problems=(), empty="No matches."):
    out = "\n".join(lines) if lines else empty
    if problems and not lines:
        out += " (Some data could not be loaded: " + "; ".join(problems[:3]) + ")"
    return out


@tool("football_live", "Football matches being played RIGHT NOW in the major competitions, with score, minute, goals "
      "and cards. Never guess scores: always use this.", required=[])
def football_live():
    ms, problems = football.day_matches()
    now = datetime.datetime.now(football.tz())
    if now.hour < 4:
        ms += football.day_matches(now.date() - datetime.timedelta(days=1))[0]
    live = [m for m in ms if m["state"] == "in"]
    lines = []
    for m in live:
        ev = football.key_events(m)
        lines.append(football.describe(m) + (". Events: " + "; ".join(ev[-6:]) if ev else ""))
    if not live:
        nxt = [m for m in ms if m["state"] == "pre"][:3]
        return ("No major match is live right now." +
                (" Next today: " + "; ".join(football.describe(m) for m in nxt) if nxt else "")
                + (f" (Data problems: {'; '.join(problems[:2])})" if problems and not ms else ""))
    return _wrap(lines, problems)


@tool("football_matches", "Football matches on a day (today, tomorrow, yesterday or a date): fixtures with kick-off "
      "times (his time zone), live scores and results; optionally only one competition (e.g. Champions League) or "
      "one team. Most important first (his clubs, big matches).",
      {"day": S("today, tomorrow, yesterday or YYYY-MM-DD"), "competition": S("e.g. Champions League, Premier League"),
       "team": S("only matches of this team"), "limit": {"type": "integer", "description": "default 12"}}, required=[])
def football_matches(day="today", competition=None, team=None, limit=12):
    d = _day(day)
    ms, problems = football.day_matches(d, _comp_filter(competition))
    if team:
        name = football.team_name(team).lower()
        ms = [m for m in ms if name in m["home"]["name"].lower() or name in m["away"]["name"].lower()]
    lines = [football.describe(m) for m in ms[:max(1, min(int(limit or 12), 40))]]
    head = f"Matches on {d:%A %d %B}" + (f" ({competition})" if competition else "") + f", times in {football.tz().key}:"
    return head + "\n" + _wrap(lines, problems, "No matches found" + (f" for {team}" if team else "") + ".")


@tool("club_info", "Everything about one club: live match now, next matches (date, kick-off, opponent, competition, "
      "home/away), last results, league position, recent form. Use it for "
      "'when is Barcelona playing', 'what's the Barcelona score', 'is Inter Miami playing today'.",
      {"team": S("club name in English, e.g. Barcelona, Inter Miami")}, required=["team"])
def club_info(team):
    t = football.find_team(team)
    if not t:
        raise ToolError(f"I could not find '{team}' in the football data (I know his clubs and every team playing "
                        "today or tomorrow).")
    try:
        c = football.club(t["id"])
    except RuntimeError as e:
        raise ToolError(str(e))
    tid = t["id"]

    def line(m):
        home = m["home"]["id"] == tid
        opp = m["away"]["name"] if home else m["home"]["name"]
        return football.describe(m, with_day=True) + f" [{'home' if home else 'away'} vs {opp}]"
    out = [f"{t['name']}:"]
    if c["live"]:
        m = c["live"][0]
        ev = football.key_events(m)
        out.append("LIVE NOW: " + football.describe(m) + (". Events: " + "; ".join(ev) if ev else ""))
    today = datetime.datetime.now(football.tz()).date()
    nxt = c["next"]
    if nxt:
        k = football.kick_local(nxt[0])
        days = (k.date() - today).days if k else None
        when = "today" if days == 0 else "tomorrow" if days == 1 else f"in {days} days" if days is not None else ""
        out.append(f"Next match ({when}): " + line(nxt[0]))
        if len(nxt) > 1:
            out.append("After that: " + "; ".join(line(m) for m in nxt[1:4]))
    else:
        out.append("No upcoming match is listed yet.")
    if c["results"]:
        out.append("Last results: " + "; ".join(line(m) for m in c["results"][:3]))
    if c["form"]:
        out.append(f"Form (latest first): {c['form']}")
    if c["table"]:
        tb = c["table"]
        out.append(f"{tb['league']}{' ' + tb['group'] if re.search(r'(?i)conference|group', tb.get('group') or '') else ''}: "
                   f"position {tb['rank']}, {tb['points']} points from {tb['played']} games "
                   f"({tb['wins']} W, {tb['draws']} D, {tb['losses']} L)")
    if c["stale"]:
        out.append("NOTE: no connection, this is the last saved data (outdated).")
    return "\n".join(out)


def _find_match(match_id=None, team=None):
    pool = list(football.current_matches())
    if football.offer.get("match"):
        pool.insert(0, football.offer["match"])
    if match_id:
        for m in pool:
            if m["id"] == str(match_id):
                return m
    if team:
        t = football.find_team(team)
        if t:
            c = football.club(t["id"])
            return (c["live"] or c["next"] or [None])[0]
    live = [m for m in pool if m["state"] == "in"]
    return live[0] if live else None


@tool("watch_match", "Open an OFFICIAL way to watch a football match (the broadcaster he set for that competition, or "
      "the official match page with the viewing options) in his browser. For a match he was just offered, or a "
      "team's live/next match. Never pirate streams.",
      {"match_id": S("match id from a notice or a football tool"), "team": S("or: the team whose match to open")},
      required=[])
def watch_match(match_id=None, team=None):
    m = _find_match(match_id, team)
    if not m:
        raise ToolError("I could not find that match (nothing live right now).")
    football.offer.clear()
    opts = football.watch_options(m)
    if not opts:
        raise ToolError(f"No official viewing option is known for {m['competition']}. Add one under football.watch in "
                        "config.yaml.")
    opened = None
    for name, url in opts:
        ok, code = football.reachable(url)
        if ok:
            webbrowser.open(url)
            opened = (name, url)
            break
    if not opened:
        raise ToolError(f"The official services did not answer ({', '.join(n for n, _ in opts)}). It may be blocked "
                        "or down in your region right now.")
    more = [n for n, _ in opts if n != opened[0]]
    tv = (" TV listed by ESPN: " + ", ".join(m["broadcasts"]) + " (mostly US channels).") if m["broadcasts"] else ""
    return (f"Opened {opened[0]} for {football.describe(m)}. Watching needs your subscription to that service; "
            f"if it is not available in your country it will say so on the page." +
            (f" Other official options: {', '.join(more)}." if more else "") + tv)


@tool("football_follow", "Notify him about a club's matches too (reminders before kick-off and at kick-off), e.g. "
      "'notify me when Inter Miami starts playing', or stop it.",
      {"team": S("club name in English"), "on": {"type": "boolean", "description": "false to stop"}}, required=["team"])
def football_follow(team, on=True):
    try:
        t = football.follow(team, on)
    except (ValueError, RuntimeError) as e:
        raise ToolError(str(e))
    fav = any(f["id"] == t["id"] for f in football.favorites())
    mins = ", ".join("kick-off" if b == 0 else f"{b} min" for b in football.remind_before())
    if not on:
        return f"I will stop the extra reminders for {t['name']}." + (" (It is one of your clubs, so the normal "
                                                                       "reminders stay.)" if fav else "")
    return (f"Done: I will tell you before {t['name']} matches ({mins} before) and ask at kick-off if you want "
            "to watch." if config.get("football.notifications", True) else
            f"Saved {t['name']}, but football notifications are turned off (football_settings notifications on).")


@tool("football_settings", "Football notifications: turn them on/off, the reminder times (minutes before kick-off, 0 = "
      "at kick-off), big matches without his clubs, goal alerts, whether they are spoken aloud.",
      {"notifications": {"type": "boolean"}, "remind_before": {"type": "array", "items": {"type": "integer"},
                                                               "description": "e.g. [30, 15, 10, 0]"},
       "big_matches": {"type": "boolean"}, "goal_alerts": {"type": "boolean"}, "spoken": {"type": "boolean"}},
      required=[])
def football_settings(notifications=None, remind_before=None, big_matches=None, goal_alerts=None, spoken=None):
    v = {}
    if notifications is not None:
        v["football.notifications"] = bool(notifications)
    if remind_before is not None:
        try:
            mins = sorted({int(x) for x in remind_before if 0 <= int(x) <= 180}, reverse=True)
        except (TypeError, ValueError):
            raise ToolError("remind_before must be minutes, like [30, 15, 10, 0]")
        v["football.remind_before"] = mins
    if big_matches is not None:
        v["football.notify_big_matches"] = bool(big_matches)
    if goal_alerts is not None:
        v["football.goal_alerts"] = bool(goal_alerts)
    if spoken is not None:
        v["notifications.speak_football"] = bool(spoken)
    if v:
        config.save_values(v)
    mins = ", ".join("kick-off" if b == 0 else f"{b} min" for b in football.remind_before())
    return (("Saved. " if v else "") + f"Football notices {'on' if config.get('football.notifications', True) else 'off'}"
            f": {mins}; big matches {'on' if config.get('football.notify_big_matches', True) else 'off'}; goal alerts "
            f"{'on' if config.get('football.goal_alerts', True) else 'off'}; spoken "
            f"{'yes' if config.get('notifications.speak_football', True) else 'no'}.")
