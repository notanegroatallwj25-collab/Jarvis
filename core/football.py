"""Football center: live scores, fixtures, favourite clubs, reminders, "want to watch?".

Data: ESPN's public football feeds (site.api.espn.com, free, no key; the same data espn.com shows). Every match
carries the time it was fetched; when the internet is down the last saved copy is shown and labelled OUTDATED.
Nothing is ever made up: no data = "I could not get the football data".

Polling (light): every 10 minutes normally; every 60 seconds only while a followed or big match is live or starts
within 35 minutes. Each answer is cached (data\\football_cache.json), so the window and the voice tools reuse it.

Reminders (football.remind_before, default 30, 15, 10 minutes and kick-off) for favourite clubs, big matches and
clubs he asked about ("notify me when Inter Miami plays"). Each is recorded before it is said: never twice.
At kick-off he asks "Would you like to watch?"; "yes" opens the official broadcaster (football.watch) or, if none
is known for that competition, the official match page with the viewing options. Never pirate streams, never
paywall or region tricks."""
import datetime, json, os, re, threading, time
from zoneinfo import ZoneInfo
from core import config
from core.config import ROOT
from core.logger import log_action

BASE = "https://site.api.espn.com/apis/site/v2/sports/soccer"
STAND = "https://site.api.espn.com/apis/v2/sports/soccer"
CACHE = os.path.join(ROOT, "data", "football_cache.json")
STATE = os.path.join(ROOT, "data", "football_state.json")
_lock = threading.RLock()
_cache = None
last_error = ""

LEAGUES = [  # (ESPN code, name) in order of importance
    ("uefa.champions", "Champions League"), ("eng.1", "Premier League"), ("esp.1", "La Liga"), ("ita.1", "Serie A"),
    ("ger.1", "Bundesliga"), ("fra.1", "Ligue 1"), ("usa.1", "MLS"), ("fifa.world", "FIFA World Cup"),
    ("fifa.cwc", "FIFA Club World Cup"), ("uefa.europa", "Europa League"), ("uefa.euro", "European Championship"),
    ("conmebol.america", "Copa América"), ("uefa.nations", "Nations League"), ("esp.copa_del_rey", "Copa del Rey"),
    ("esp.super_cup", "Spanish Supercopa"), ("concacaf.champions", "CONCACAF Champions Cup"),
    ("concacaf.leagues.cup", "Leagues Cup"), ("fifa.friendly", "International friendly"),
]
LEAGUE_NAME = dict(LEAGUES)
BIG = {"Barcelona", "Real Madrid", "Atlético Madrid", "Atletico Madrid", "Manchester City", "Manchester United",
       "Liverpool", "Arsenal", "Chelsea", "Tottenham Hotspur", "Bayern Munich", "Borussia Dortmund",
       "Paris Saint-Germain", "Juventus", "Internazionale", "Inter Milan", "AC Milan", "Napoli", "Inter Miami CF",
       "Argentina", "Brazil", "France", "Spain", "England", "Germany", "Portugal", "Netherlands", "Italy"}
TOURNAMENTS = {"fifa.world", "uefa.euro", "conmebol.america", "fifa.cwc"}
ALIASES = {"barca": "Barcelona", "barça": "Barcelona", "fc barcelona": "Barcelona", "برشلونة": "Barcelona",
           "برشلونه": "Barcelona", "البارسا": "Barcelona", "inter miami": "Inter Miami CF", "miami": "Inter Miami CF",
           "انتر ميامي": "Inter Miami CF", "إنتر ميامي": "Inter Miami CF", "real madrid": "Real Madrid",
           "ريال مدريد": "Real Madrid", "الريال": "Real Madrid", "man city": "Manchester City",
           "مانشستر سيتي": "Manchester City", "man united": "Manchester United", "man utd": "Manchester United",
           "مانشستر يونايتد": "Manchester United", "ليفربول": "Liverpool", "psg": "Paris Saint-Germain",
           "باريس": "Paris Saint-Germain", "بايرن": "Bayern Munich", "inter milan": "Internazionale",
           "يوفنتوس": "Juventus", "ارسنال": "Arsenal", "أرسنال": "Arsenal", "تشيلسي": "Chelsea"}


def tz():
    name = config.get("football.timezone", "") or config.get("prayer.timezone", "")
    return ZoneInfo(name) if name else datetime.datetime.now().astimezone().tzinfo


def favorites():
    """[{name, id, league}] from football.favorites."""
    out = []
    for f in config.get("football.favorites") or []:
        if isinstance(f, dict) and f.get("id"):
            out.append({"name": str(f.get("name")), "id": str(f["id"]), "league": f.get("league", "")})
    return out


# ---------------------------------------------------------------- fetching with a cache
def _load_cache():
    global _cache
    if _cache is None:
        try:
            with open(CACHE, encoding="utf-8") as f:
                _cache = json.load(f)
        except (FileNotFoundError, ValueError):
            _cache = {}
    return _cache


_dirty = [False]


def flush():
    """Write the cache once after a batch of requests (it is a few MB: not after every request)."""
    with _lock:
        if _dirty[0]:
            _save_cache()
            _dirty[0] = False


def _save_cache():
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    c = _load_cache()
    now = time.time()
    for k in [k for k, v in c.items() if now - v.get("t", 0) > 3 * 86400]:   # keep 3 days
        del c[k]
    tmp = CACHE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(c, f, ensure_ascii=False)
    __import__("core.tasks", fromlist=["x"]).replace_retry(tmp, CACHE)


def fetch(url, params=None, ttl=600):
    """(json, fetched_at, stale). Uses the cache when fresh; on failure the last copy, marked stale; else raises."""
    global last_error
    key = url + "?" + "&".join(f"{k}={v}" for k, v in sorted((params or {}).items()))
    with _lock:
        hit = _load_cache().get(key)
        if hit and time.time() - hit["t"] < ttl:
            return hit["j"], hit["t"], False
    try:
        import requests
        r = requests.get(url, params=params, timeout=10, headers={"User-Agent": "Mozilla/5.0 (personal assistant)"})
        r.encoding = "utf-8"                     # names like Málaga come out wrong otherwise
        if r.status_code != 200:
            raise RuntimeError(f"HTTP {r.status_code}")
        j = r.json()
        if not isinstance(j, dict) or j.get("code") and not j.get("events"):
            raise RuntimeError(str(j.get("message", "unexpected answer"))[:100])
        with _lock:
            _load_cache()[key] = {"t": time.time(), "j": j}
            _dirty[0] = True
        last_error = ""
        return j, time.time(), False
    except Exception as e:
        last_error = f"{type(e).__name__}: {e}"[:200]
        if hit:
            return hit["j"], hit["t"], True
        raise RuntimeError(f"I could not get the football data ({last_error}).")


# ---------------------------------------------------------------- matches
def _match(ev, league=None, fetched=0.0, stale=False):
    c = (ev.get("competitions") or [{}])[0]
    st = ev.get("status") or c.get("status") or {}
    typ = st.get("type") or {}
    teams = {x.get("homeAway"): x for x in c.get("competitors") or []}
    home, away = teams.get("home", {}), teams.get("away", {})

    def side(x):
        t = x.get("team") or {}
        score = x.get("score")
        if isinstance(score, dict):
            score = score.get("displayValue")
        return {"id": str(t.get("id", "")), "name": t.get("displayName") or t.get("name") or "?",
                "short": t.get("abbreviation", ""), "score": score if score not in (None, "") else None,
                "form": x.get("form", ""), "logo": t.get("logo", "")}
    lg = ev.get("league") if isinstance(ev.get("league"), dict) else {}
    code = league or (lg.get("slug") or "")
    events = []
    for d in c.get("details") or []:
        kind = (d.get("type") or {}).get("text", "")
        who = ", ".join(a.get("displayName", "") for a in d.get("athletesInvolved") or [])
        tid = str((d.get("team") or {}).get("id", ""))
        events.append({"minute": (d.get("clock") or {}).get("displayValue", ""), "type": kind,
                       "goal": bool(d.get("scoringPlay")), "red": bool(d.get("redCard")),
                       "yellow": bool(d.get("yellowCard")), "player": who,
                       "team": side(home)["name"] if tid == side(home)["id"] else side(away)["name"] if tid else ""})
    try:
        kick = datetime.datetime.fromisoformat(ev["date"].replace("Z", "+00:00")).astimezone(tz())
    except Exception:
        kick = None
    casts = []
    for b in c.get("broadcasts") or []:
        casts += b.get("names") or []
    for g in c.get("geoBroadcasts") or []:
        n = (g.get("media") or {}).get("shortName")
        if n and n not in casts:
            casts.append(n)
    link = next((l.get("href") for l in ev.get("links") or [] if "match" in str(l.get("href", ""))), "")
    return {"id": str(ev.get("id")), "league": code, "competition": lg.get("name") or LEAGUE_NAME.get(code, code),
            "home": side(home), "away": side(away), "state": typ.get("state", "pre"),  # pre / in / post
            "status": typ.get("shortDetail") or typ.get("detail") or "", "minute": st.get("displayClock", ""),
            "kickoff": kick.isoformat() if kick else None, "time_confirmed": c.get("timeValid", True) is not False,
            "events": events, "broadcasts": casts[:6], "link": link, "fetched": fetched, "stale": stale,
            "postponed": typ.get("name", "") in ("STATUS_POSTPONED", "STATUS_CANCELED", "STATUS_SUSPENDED")}


def day_matches(day=None, leagues=None):
    """All matches of the major competitions on a day (local time zone). Returns (matches, problems)."""
    day = day or datetime.datetime.now(tz()).date()
    today = datetime.datetime.now(tz()).date()
    out, problems = [], []
    # a local day spans two UTC dates near midnight: ask for both, keep the ones on this local day
    dates = sorted({(datetime.datetime.combine(day, datetime.time(0, 0), tz())).astimezone(datetime.timezone.utc).date(),
                    (datetime.datetime.combine(day, datetime.time(23, 59), tz())).astimezone(datetime.timezone.utc).date()})
    jobs = [(code, d) for code, _ in leagues or LEAGUES for d in dates]

    def get(job):
        code, d = job
        ttl = 60 if d == today and _any_live_or_soon(code) else (600 if abs((d - today).days) <= 1 else 6 * 3600)
        try:
            return code, fetch(f"{BASE}/{code}/scoreboard", {"dates": d.strftime("%Y%m%d")}, ttl), None
        except RuntimeError as e:
            return code, None, f"{LEAGUE_NAME.get(code, code)}: {e}"
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(8) as ex:
        answers = list(ex.map(get, jobs))
    for code, got, err in answers:
        if err:
            problems.append(err)
            continue
        j, t, stale = got
        if True:
            for ev in j.get("events") or []:
                m = _match(ev, code, t, stale)
                if m["kickoff"] and datetime.datetime.fromisoformat(m["kickoff"]).date() == day:
                    if not any(x["id"] == m["id"] for x in out):
                        out.append(m)
    out.sort(key=lambda m: (rank(m), m["kickoff"] or ""))
    flush()
    return out, problems


_live_codes = set()


def _any_live_or_soon(code):
    return code in _live_codes


def team_schedule(team_id):
    """(results, fixtures) for a club across all its competitions."""
    fav = any(f["id"] == str(team_id) for f in favorites())
    live = any(m["state"] == "in" for m in _team_cache.get(str(team_id), []))
    ttl = 60 if live else (1800 if fav else 3600)
    res, t1, s1 = fetch(f"{BASE}/all/teams/{team_id}/schedule", None, ttl)
    fix, t2, s2 = fetch(f"{BASE}/all/teams/{team_id}/schedule", {"fixture": "true"}, ttl)
    results = [_match(e, None, t1, s1) for e in res.get("events") or []]
    fixtures = [_match(e, None, t2, s2) for e in fix.get("events") or []]
    results = [m for m in results if m["state"] == "post"]
    if len(results) < 5:                     # new season not started yet (MLS = calendar year): last season too
        try:
            old, t3, s3 = fetch(f"{BASE}/all/teams/{team_id}/schedule",
                                {"season": str(datetime.datetime.now(tz()).year - 1)}, 6 * 3600)
            have = {m["id"] for m in results}
            results += [m for m in (_match(e, None, t3, s3) for e in old.get("events") or [])
                        if m["state"] == "post" and m["id"] not in have]
        except RuntimeError:
            pass
    results.sort(key=lambda m: m["kickoff"] or "", reverse=True)
    fixtures.sort(key=lambda m: m["kickoff"] or "")
    _team_cache[str(team_id)] = fixtures[:2] + results[:1]
    flush()
    return results, fixtures


_team_cache = {}


def standing(team_id, league):
    """{'rank', 'points', 'played', 'wins', 'draws', 'losses', 'league'} or None."""
    if not league:
        return None
    try:
        j, _, _ = fetch(f"{STAND}/{league}/standings", None, 3 * 3600)
    except RuntimeError:
        return None
    for ch in j.get("children") or [j]:
        for e in (ch.get("standings") or {}).get("entries") or []:
            if str((e.get("team") or {}).get("id")) == str(team_id):
                s = {x.get("name"): x.get("displayValue") for x in e.get("stats") or []}
                return {"rank": s.get("rank"), "points": s.get("points"), "played": s.get("gamesPlayed"),
                        "wins": s.get("wins"), "draws": s.get("ties"), "losses": s.get("losses"),
                        "league": LEAGUE_NAME.get(league, league), "group": ch.get("name", "")}
    return None


def form(results, team_id, n=5):
    out = []
    for m in results[:n]:
        me, other = (m["home"], m["away"]) if m["home"]["id"] == str(team_id) else (m["away"], m["home"])
        try:
            a, b = int(me["score"]), int(other["score"])
        except (TypeError, ValueError):
            continue
        out.append("W" if a > b else "L" if a < b else "D")
    return "".join(out)


def club(team_id):
    """Everything about a club: next matches, live match, results, table position, form."""
    results, fixtures = team_schedule(team_id)
    live = [m for m in fixtures + results if m["state"] == "in"]
    upcoming = [m for m in fixtures if m["state"] == "pre"]
    league = next((f["league"] for f in favorites() if f["id"] == str(team_id)), "") or \
        next((m["league"] for m in results if m["league"]), "")
    return {"live": live, "next": upcoming[:6], "results": results[:6], "form": form(results, team_id),
            "table": standing(team_id, league), "stale": any(m["stale"] for m in results[:1] + fixtures[:1]),
            "fetched": max([m["fetched"] for m in results[:1] + fixtures[:1]] or [0])}


# ---------------------------------------------------------------- importance and finding teams
def is_favorite(m):
    ids = {f["id"] for f in favorites()}
    return m["home"]["id"] in ids or m["away"]["id"] in ids


def is_big(m):
    return is_favorite(m) or (m["home"]["name"] in BIG and m["away"]["name"] in BIG) or m["league"] in TOURNAMENTS


def rank(m):
    order = [c for c, _ in LEAGUES]
    live = 0 if m["state"] == "in" else 1
    return (0 if is_favorite(m) else 1 if is_big(m) else 2, live,
            order.index(m["league"]) if m["league"] in order else 99)


def team_name(text):
    t = (text or "").strip().lower()
    return ALIASES.get(t, text.strip())


def find_team(text):
    """A favourite club by name, or any team seen in today's/tomorrow's matches: {'id', 'name'} or None."""
    name = team_name(text).lower()
    for f in favorites():
        if name and (name in f["name"].lower() or f["name"].lower() in name):
            return {"id": f["id"], "name": f["name"]}
    today = datetime.datetime.now(tz()).date()
    for d in (today, today + datetime.timedelta(days=1)):
        for m in day_matches(d)[0]:
            for s in (m["home"], m["away"]):
                if name and (name in s["name"].lower() or s["name"].lower().startswith(name)):
                    return {"id": s["id"], "name": s["name"]}
    return None


# ---------------------------------------------------------------- words
def kick_local(m):
    return datetime.datetime.fromisoformat(m["kickoff"]) if m.get("kickoff") else None


def fmt_time(dt):
    return dt.strftime("%H:%M") if int(config.get("prayer.time_format", 24)) != 12 else dt.strftime("%I:%M %p").lstrip("0")


def describe(m, with_day=False):
    h, a = m["home"], m["away"]
    if m["state"] == "in":
        s = f"LIVE {h['name']} {h['score']}-{a['score']} {a['name']} ({m['status'] or m['minute']})"
    elif m["state"] == "post":
        s = f"{h['name']} {h['score']}-{a['score']} {a['name']} ({m['status'] or 'FT'})"
    else:
        k = kick_local(m)
        when = (k.strftime("%a %d %b ") if with_day and k else "") + (fmt_time(k) if k and m["time_confirmed"]
                                                                       else "time not confirmed")
        s = f"{h['name']} vs {a['name']}, {when}" + (" (postponed)" if m["postponed"] else "")
    s += f" - {m['competition']}"
    if m.get("stale"):
        age = int((time.time() - m["fetched"]) / 60)
        s += f" [OUTDATED: last updated {age} min ago, no connection]"
    return s


def key_events(m):
    out = []
    for e in m["events"]:
        if e["goal"] or e["red"] or e["yellow"]:
            kind = "goal" if e["goal"] else "red card" if e["red"] else "yellow card"
            out.append(f"{e['minute']} {kind} {e['player']} ({e['team']})")
    return out


# ---------------------------------------------------------------- reminders, offers, background
def _read_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return {"sent": {}, "follow": {}, "dismissed": []}


def _save_state(s):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    cut = time.time() - 4 * 86400
    s["sent"] = {k: v for k, v in s.get("sent", {}).items() if v > cut}
    s["dismissed"] = s.get("dismissed", [])[-50:]
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=1)
    __import__("core.tasks", fromlist=["x"]).replace_retry(tmp, STATE)


def follow(team, on=True):
    """Remind him about this club's matches too ('notify me when Inter Miami plays')."""
    t = find_team(team)
    if not t:
        raise ValueError(f"I could not find a team called '{team}' in the football data.")
    with _lock:
        s = _read_state()
        if on:
            s.setdefault("follow", {})[t["id"]] = t["name"]
        else:
            s.setdefault("follow", {}).pop(t["id"], None)
        _save_state(s)
    return t


def watched(m):
    ids = {f["id"] for f in favorites()} | set(_read_state().get("follow", {}))
    if m["home"]["id"] in ids or m["away"]["id"] in ids:
        return True
    return bool(config.get("football.notify_big_matches", True)) and is_big(m)


def remind_before():
    out = []
    for x in config.get("football.remind_before", [30, 15, 10, 0]) or []:
        try:
            out.append(int(x))
        except (TypeError, ValueError):
            pass
    return sorted(set(out), reverse=True)


def name_of(m):
    return f"{m['home']['name']} versus {m['away']['name']}"


offer = {}   # the match he was just asked about: {"match": m, "until": time}


def due(matches, now=None):
    """Notices to give now: [(key, text, match, ask_to_watch)]. Never one already sent."""
    now = now or datetime.datetime.now(tz())
    sent = _read_state().get("sent", {})
    out = []
    for m in matches:
        if not watched(m) or m["postponed"] or not m["kickoff"] or m.get("stale"):
            continue
        k = kick_local(m)
        mins = (k - now).total_seconds() / 60
        if m["state"] == "pre" and m["time_confirmed"]:
            for b in remind_before():
                if b == 0:
                    continue
                key = f"{m['id']}-{b}"
                # the latest reminder whose time has come (if Jarvis started late, only that one, never stale ones)
                if b - 1 < mins <= b and key not in sent:
                    out.append((key, f"Sir, {name_of(m)} starts in {b} minutes ({m['competition']}).", m, False))
                    break
        if m["state"] == "in" and 0 in remind_before():
            key = f"{m['id']}-kickoff"
            if key not in sent:
                late = mins < -20
                text = (f"Sir, {name_of(m)} is currently underway, {m['home']['score']}-{m['away']['score']} "
                        f"({m['status'] or m['minute']}). Would you like to watch?" if late else
                        f"Sir, {name_of(m)} has kicked off ({m['competition']}). Would you like to watch?")
                out.append((key, text, m, True))
        if m["state"] == "in" and is_favorite(m) and config.get("football.goal_alerts", True):
            goals = [e for e in m["events"] if e["goal"]]
            for i, g in enumerate(goals):
                key = f"{m['id']}-goal{i}"
                if key not in sent:
                    out.append((key, f"Goal for {g['team']}! {g['player']}, {g['minute']}. "
                                f"{m['home']['name']} {m['home']['score']}, {m['away']['name']} {m['away']['score']}.",
                                m, False))
        if m["state"] == "post" and is_favorite(m):
            key = f"{m['id']}-final"
            if key not in sent and f"{m['id']}-kickoff" in sent:
                out.append((key, f"Full time: {m['home']['name']} {m['home']['score']}, {m['away']['name']} "
                            f"{m['away']['score']}.", m, False))
    return out


def check(matches=None, now=None, deliver=None):
    """Give the due notices. deliver(text, match, ask) defaults to events.notify (spoken + tray)."""
    from core import background
    if not config.get("football.enabled", True) or not config.get("football.notifications", True):
        return []
    if background.is_paused():
        return []
    if matches is None:
        matches = current_matches()
    with _lock:
        items = due(matches, now)
        if not items:
            return []
        s = _read_state()
        for key, *_ in items:
            s.setdefault("sent", {})[key] = time.time()
        _save_state(s)                                   # recorded before it is said: never twice
    said = []
    for key, text, m, ask in items:
        if ask:
            offer.update(match=m, until=time.time() + 180, text=text)
        (deliver or _deliver)(text, m, ask)
        log_action("FOOTBALL_NOTICE", text)
        said.append(text)
    return said


def _deliver(text, m, ask):
    from core import events
    events.notify("football", text, "Football")


def offer_block():
    """For the brain: the 'want to watch?' question he was just asked."""
    if not offer or offer.get("until", 0) < time.time():
        return ""
    m = offer["match"]
    return (f"\nYou just asked him: \"{offer['text']}\" (match id {m['id']}). If he says yes, call watch_match with "
            f"match_id {m['id']}. If he says no, just say okay; nothing else.")


def dismiss():
    if offer:
        with _lock:
            s = _read_state(); s.setdefault("dismissed", []).append(offer["match"]["id"]); _save_state(s)
    offer.clear()


def current_matches():
    """Today's matches + favourites' next/live ones (deduplicated)."""
    ms, _ = day_matches()
    now = datetime.datetime.now(tz())
    if now.hour < 4:                                     # late matches from yesterday still running
        ms += [m for m in day_matches(now.date() - datetime.timedelta(days=1))[0] if m["state"] == "in"]
    for tid in [f["id"] for f in favorites()] + list(_read_state().get("follow", {})):
        try:
            r, f = team_schedule(tid)
            ms += [m for m in f[:2] + r[:1]]
        except RuntimeError:
            pass
    seen, out = set(), []
    for m in ms:
        if m["id"] not in seen:
            seen.add(m["id"]); out.append(m)
    _live_codes.clear()
    for m in out:
        k = kick_local(m)
        if m["state"] == "in" or (k and m["state"] == "pre" and 0 < (k - now).total_seconds() < 35 * 60):
            _live_codes.add(m["league"])
    return out


def poll_seconds(matches):
    now = datetime.datetime.now(tz())
    for m in matches:
        if not watched(m):
            continue
        k = kick_local(m)
        if m["state"] == "in" or (k and m["state"] == "pre" and -5 * 60 < (k - now).total_seconds() < 35 * 60):
            return 60
    return int(config.get("football.poll_minutes", 10)) * 60


_started = False


def start():
    """Background: load today's football at start, then poll gently and give the reminders."""
    global _started
    if _started or not config.get("football.enabled", True):
        return
    _started = True

    def loop():
        from core import events, background
        while True:
            wait = 600
            try:
                if not background.is_paused():
                    ms = current_matches()
                    check(ms)
                    events.emit("football", count=len(ms))
                    wait = poll_seconds(ms)
            except Exception as e:
                log_action("FOOTBALL_ERROR", e)
                wait = 300
            time.sleep(wait)
    threading.Thread(target=loop, daemon=True, name="football").start()


# ---------------------------------------------------------------- watching
def watch_options(m):
    """Official ways to watch this match: [(name, url)] from football.watch for its competition, then the official
    match page. (Which service has the rights depends on the country; he sets his in config.yaml.)"""
    opts = []
    table = config.get("football.watch") or {}
    for entry in table.get(m["league"]) or table.get("default") or []:
        if isinstance(entry, dict) and entry.get("url"):
            opts.append((entry.get("name", entry["url"]), entry["url"]))
    if m.get("link"):
        opts.append(("ESPN match page (live score, official broadcasters)", m["link"]))
    return opts


def reachable(url):
    try:
        import requests
        r = requests.head(url, timeout=6, allow_redirects=True, headers={"User-Agent": "Mozilla/5.0"})
        if r.status_code in (405, 403):
            r = requests.get(url, timeout=8, allow_redirects=True, headers={"User-Agent": "Mozilla/5.0"}, stream=True)
        return r.status_code < 400, r.status_code
    except Exception as e:
        return False, type(e).__name__
