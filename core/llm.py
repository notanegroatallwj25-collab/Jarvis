"""Talks to the language models. Knows three tiers of brain:

  fast   - quick model for chat and simple commands (answers in about 1 second)
  smart  - strongest free model for planning, research, coding and hard tasks (slower, rate limited)
  local  - Ollama on your own GPU, used when the internet or the online quota is gone

Every model is written "provider:model", e.g. "gemini:gemini-3.5-flash-lite" or "ollama:jarvis-local".
Providers are OpenAI-compatible chat endpoints listed in config.yaml under models.providers.

Speed and reliability on the free tier:
  - failover: a slow, busy (503), rate-limited (429) or missing (404) model is skipped and rested
  - rate limits: Google says how long to wait; a per-minute limit rests the model for seconds, not minutes
  - hedging: if the fast model has not started answering after a few seconds, the next fast model is asked
    too and whichever answers first wins (free servers are sometimes slow for no reason)
  - streaming: the answer arrives piece by piece so speech can start before it is finished"""
import copy, hashlib, json, os, re, threading, time
import requests
from core import config
from core.logger import log_action

TIERS = ("fast", "smart", "local")
_cooldown = {}                 # "provider:model" -> time when it may be used again
_strikes = {}                  # "provider:model" -> (times rate-limited in a row, last time): rests grow
_lock = threading.Lock()
_local = threading.local()     # one connection pool per thread (keeps HTTPS connections open)
stats = {}                     # "provider:model" -> {"calls", "fails", "total_s"}  (shown in the GUI)
_reasons = {}                  # "provider:model" -> why it is resting (shown in the GUI)


class Cancelled(Exception):
    """The user said stop while the model was answering (or another model won the race)."""


class AllModelsFailed(Exception):
    pass


class _ModelFailed(Exception):
    def __init__(self, reason, spoke=False):
        super().__init__(reason)
        self.spoke = spoke


def _session():
    s = getattr(_local, "s", None)
    if s is None:
        s = _local.s = requests.Session()
    return s


def _provider(name):
    p = config.get(f"models.providers.{name}")
    if not p:
        raise AllModelsFailed(f"provider '{name}' is not set up in config.yaml")
    key = os.environ.get(p.get("key_env", ""), "") if p.get("key_env") else p.get("key", "none")
    url = re.sub(r"\{(\w+)\}", lambda m: os.environ.get(m.group(1), ""), p["url"])   # e.g. Cloudflare's account id
    return url, key, p


_key_out = {}            # (scope, key name) -> time this key may be used again for that model
_key_lock = threading.Lock()


def keys(p):
    """[(name, key)] for a provider: its key, then extra accounts' keys named like GROQ_API_KEY_2 ... _9."""
    env = p.get("key_env")
    if not env:
        return [("", p.get("key", "none"))]
    out = []
    for name in [env] + [f"{env}_{i}" for i in range(2, 10)]:
        k = os.environ.get(name, "").strip()
        if k and k not in (x[1] for x in out):
            out.append((name, k))
    return out


def _key_scope(model_id, text=""):
    # OpenRouter's free daily limit is one limit per account for every free model
    if model_id.startswith("openrouter:") and re.search(r"per[- ]?day|daily|free-models-per-day", text or "", re.I):
        return "openrouter:free"
    return model_id


def _key_ready(model_id, name):
    now = time.time()
    return _key_out.get((model_id, name), 0) <= now and _key_out.get(("openrouter:free", name), 0) <= now \
        if model_id.startswith("openrouter:") else _key_out.get((model_id, name), 0) <= now


def _rest_key(model_id, name, text):
    """One account's key hit its limit for this model: the next account's key is tried at once."""
    wait = _asked_wait(text)
    if re.search(r"per[- ]?day|PerDay|daily|\bRPD\b|requests per day|free-models-per-day", text or "", re.I):
        until = next_reset(model_id)
    else:
        until = time.time() + min(300, 60 if wait is None else wait + 0.5)
    with _key_lock:
        _key_out[(_key_scope(model_id, text), name)] = until
    log_action("KEY_REST", f"{model_id} account {name[-2:] if name[-2:-1] == '_' else '1'} for "
                           f"{until - time.time():.0f}s, trying the next account")


def _keyed(model_id):
    """False for a provider whose API key is not in .env: it is skipped quietly."""
    p = config.get(f"models.providers.{model_id.split(':', 1)[0]}")
    if not p or (p.get("key_env") and not keys(p)):
        return False
    return all(os.environ.get(e, "").strip() for e in p.get("needs_env") or [])


_free_picks = {}          # "openrouter:auto-free" -> the free models found today
tool_picker = None
vision_tools = None          # set by the brain: names of tools only a seeing model can use


def tier_models(tier):
    out = []
    for m in config.get(f"models.tiers.{tier}", []) or []:
        if not _keyed(m):
            continue
        if m.endswith(":auto-free") or m.endswith(":auto"):
            for x in _free_picks.get(m, []):
                if x not in out:
                    out.append(x)
        elif m not in out:
            out.append(m)
    return out


def discover(verbose=False):
    """Once at start: find today's free OpenRouter models that can use tools, and check that the listed
    Groq / Mistral models still exist (free model lists change). Models that no longer exist are rested."""
    used = {m.split(":", 1)[0] for t in TIERS for m in (config.get(f"models.tiers.{t}", []) or [])}
    for name in [n for n in (config.get("models.providers") or {}) if n not in ("gemini", "ollama") and n in used]:
        p = config.get(f"models.providers.{name}")
        if not p or not _keyed(name + ":x"):
            if verbose:
                print(f"  -        {name}: no key in .env ({p.get('key_env') if p else '?'})")
            continue
        url, key, _ = _provider(name)
        try:
            r = _session().get(p.get("models_url") or url.rsplit("/chat/completions", 1)[0] + "/models",
                               headers={"Authorization": f"Bearer {key}"}, timeout=10)
            r.raise_for_status()
            data = r.json()
            data = data if isinstance(data, list) else data.get("data", [])      # GitHub's catalog is a plain list
        except Exception as e:
            if verbose:
                print(f"  ?        {name}: key set, model list not available ({str(e)[:60]}) - using the listed model")
            continue
        ids = {d.get("id") for d in data}
        if p.get("prefer"):                          # "name:auto": the best current models of this provider
            picks = []
            for want in p["prefer"]:
                for i in sorted(i for i in ids if i):
                    if want.lower() in i.lower() and not re.search(r"(?i)embed|guard|whisper|tts|vision-only|rerank", i) \
                            and f"{name}:{i}" not in picks:
                        picks.append(f"{name}:{i}")
                        break
            _free_picks[f"{name}:auto"] = picks[:2]
            if verbose:
                print(f"  OK       {name}: key works, using " + (", ".join(x.split(':', 1)[1] for x in picks[:2]) or "nothing suitable"))
        if name == "openrouter":
            free = [d for d in data if str(d.get("id", "")).endswith(":free")
                    and "tools" in (d.get("supported_parameters") or [])]
            free.sort(key=lambda d: -(d.get("context_length") or 0))
            _free_picks["openrouter:auto-free"] = ["openrouter:" + d["id"] for d in free[:6]]
            if verbose:
                print(f"  OK       openrouter: {len(free)} free models with tools, using "
                      + (", ".join(d["id"] for d in free[:6]) or "none"))
            continue
        listed = {m.split(":", 1)[1] for t in TIERS for m in (config.get(f"models.tiers.{t}", []) or [])
                  if m.startswith(name + ":") and not m.endswith(":auto")}
        for m in ([] if p.get("list_incomplete") else listed):
            if m not in ids:
                rest(f"{name}:{m}", 86400, "this model is no longer offered")
                print(f"   [{name}: model '{m}' is not offered any more - skipped. Available: "
                      + ", ".join(sorted(i for i in ids if i)[:12]) + "]")
        if verbose and not p.get("prefer"):
            print(f"  OK       {name}: " + ("key set (not tested here)" if p.get("public_list") else "key works")
                  + f", {len(ids)} models")


def can_see(model_id):
    return model_id.startswith("gemini:") or model_id in (config.get("models.vision", []) or [])


def _has_image(messages):
    return any(p.get("type") == "image_url" for m in messages if isinstance(m.get("content"), list) for p in m["content"])


def available(model_id):
    return time.time() >= _cooldown.get(model_id, 0)


def rest(model_id, seconds=None, reason=""):
    seconds = float(config.get("models.cooldown_minutes", 10)) * 60 if seconds is None else float(seconds)
    with _lock:
        _cooldown[model_id] = time.time() + seconds
        _reasons[model_id] = reason
    if seconds >= 300:
        _save_rests()
    log_action("MODEL_COOLDOWN", f"{model_id} for {seconds:.0f}s: {reason[:160]}")


_WAIT = re.compile(r'(?:retry[- ]?(?:Delay|after| in)|try again in)["\s:]*"?((?:\d+(?:\.\d+)?(?:ms|h|m|s)\s?)+)', re.I)


def _asked_wait(text):
    """The seconds a service asks to wait ("Please try again in 7.66s", "retryDelay": "32s", "2m59.5s"), or None."""
    m = _WAIT.search(text or "")
    return _duration(m.group(1).strip()) if m else None


def _busy_rest(model_id, seconds, reason):
    """A model that is rate-limited again soon after its rest rests twice as long each time (up to 30 min), so
    Jarvis stops wasting tries on it and goes straight to a free one. Forgotten after 30 quiet minutes."""
    n, last = _strikes.get(model_id, (0, 0))
    n = n + 1 if time.time() - last < 1800 else 1
    _strikes[model_id] = (n, time.time())
    rest(model_id, min(1800, max(seconds, 60 * 2 ** (n - 1))), f"{reason} (busy {n}x in a row)" if n > 1 else reason)


def _rest_for_429(model_id, text):
    """Per-minute limit: rest as long as the service asks (usually under a minute), longer when it keeps happening.
    Per-day limit: rest until that service's daily reset, and remember the limit for the Brains page."""
    wait = _asked_wait(text)
    if re.search(r"per[- ]?day|PerDay|daily|\bRPD\b|requests per day|free-models-per-day|neurons", text, re.I):
        lim = re.search(r"limit: (\d+)", text)
        until = next_reset(model_id)
        same = [model_id]
        if model_id.startswith("openrouter:") and model_id.endswith(":free"):
            same = [x for t in TIERS for x in tier_models(t) if x.startswith("openrouter:") and x.endswith(":free")]
        elif model_id.startswith("cloudflare:"):               # one free daily pool ("neurons") for every model
            same = [x for t in TIERS for x in tier_models(t) if x.startswith("cloudflare:")]
        for x in dict.fromkeys(same):              # OpenRouter's free limit is one shared limit for all free models
            rest(x, max(60, until - time.time()), "out for today")
            u = _use(x)
            u["left"] = 0
            if lim and x == model_id:
                u["limit"] = int(lim.group(1))
            u["reset_at"] = until
        _save_usage()
    elif wait is not None:
        n, last = _strikes.get(model_id, (0, 0))
        if n < 3 or time.time() - last >= 1800:                # the service knows best (Groq: often 5-20 s, not a minute)
            _strikes[model_id] = (n + 1 if time.time() - last < 1800 else 1, time.time())
            rest(model_id, min(wait + 0.5, 300), "per-minute limit")
        else:                                                  # still busy after three such waits in a row: longer each time
            _busy_rest(model_id, min(wait + 0.5, 300), "per-minute limit")
    else:
        _busy_rest(model_id, 60, "rate limited")


def soonest_back(tiers=("fast",)):
    """Seconds until the first model of these tiers may be used again (0 if one is free now), None if none is keyed."""
    models = [m for t in tiers for m in tier_models(t)]
    if not models:
        return None
    now = time.time()
    return max(0.0, min(_cooldown.get(m, 0) - now for m in models))


def status():
    """Which models are usable right now (for the GUI and for 'which brain are you using')."""
    out = {}
    for tier in TIERS:
        out[tier] = [(m, available(m), max(0, int(_cooldown.get(m, 0) - time.time()))) for m in tier_models(tier)]
    return out


def has_key(tier="fast"):
    """True if at least one online model of the tier has its API key."""
    for m in tier_models(tier):
        if m.startswith("ollama:"):
            continue
        try:
            _, key, _ = _provider(m.split(":", 1)[0])
            if key:
                return True
        except Exception:
            pass
    return False


# ------------------------------------------------------------------ which brain first: learned from real answers
HEALTH_FILE = os.path.join(config.ROOT, "logs", "model_health.json")
_recent = {}                   # "provider:model" -> [[time, ok, seconds], ...] (last 12 answers, last 6 hours count)
_health_saved = 0.0


def _load_health():
    try:
        with open(HEALTH_FILE, encoding="utf-8") as f:
            data = json.load(f)
        cut = time.time() - 6 * 3600
        for k, v in data.items():
            _recent[k] = [x for x in v if x[0] > cut][-12:]
    except Exception:
        pass


def _rests_file():
    return os.path.join(os.path.dirname(HEALTH_FILE), "model_rests.json")


def _save_rests():
    """Kept over a restart: asking three used-up models again cost 3 s at the first question (24 Dec)."""
    with _lock:
        now = time.time()
        data = {m: [t, _reasons.get(m, "")[:200]] for m, t in _cooldown.items() if t > now + 60}
    try:
        with open(_rests_file(), "w", encoding="utf-8") as f:
            json.dump(data, f)
    except Exception:
        pass


def _load_rests():
    try:
        with open(_rests_file(), encoding="utf-8") as f:
            data = json.load(f)
        now = time.time()
        for m, (t, why) in data.items():
            if now < t < now + 26 * 3600:
                _cooldown.setdefault(m, t); _reasons.setdefault(m, why)
    except Exception:
        pass


def _save_health(force=False):
    global _health_saved
    if not force and time.time() - _health_saved < 30:
        return
    _health_saved = time.time()
    try:
        tmp = HEALTH_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(_recent, f)
        os.replace(tmp, HEALTH_FILE)
    except Exception:
        pass


def health(model_id):
    """(answers counted, share that failed, typical seconds of a good answer or None) over the last 6 hours."""
    cut = time.time() - 6 * 3600
    h = [x for x in _recent.get(model_id, []) if x[0] > cut]
    if not h:
        return 0, 0.0, None
    good = sorted(x[2] for x in h if x[1])
    return len(h), sum(1 for x in h if not x[1]) / len(h), (good[len(good) // 2] if good else None)


def order(models, tier):
    """The tier's models, best first: the configured order (best quality first), with models that keep failing or are
    clearly slow moved down (fast tier: slower than about 4 s; smart tier: slower than about 20 s). The config order
    is still a tie-breaker, and a model with no record yet gets a fair chance."""
    if not config.get("models.adaptive_order", True):
        return list(models)
    timeout = float(config.get(f"models.timeouts.{tier}", 20))
    scored = []
    for i, m in enumerate(models):
        n, fail, secs = health(m)
        if tier == "fast":
            # the config order is the quality order: a brain moves down only for failing or being clearly slow,
            # never up for being a little faster (a fast weak brain must not overtake a smarter one)
            slow = max(0.0, (secs - 4) / 1.5) if (secs is not None and n >= 2) else 0
            scored.append((i + (6 * fail if n >= 2 else 0) + slow, i, m))
        else:
            slow = max(0.0, (secs - 20) / 10) if (secs is not None and n >= 2) else 0     # 160 s answers: way down
            scored.append((i + (8 * fail if n >= 2 else 0) + slow, i, m))
    return [m for _, _, m in sorted(scored)]


def _record(model_id, seconds, ok, long=False):
    with _lock:
        if not long:                          # writing a whole program takes minutes: that says nothing about quick answers
            _recent.setdefault(model_id, []).append([time.time(), bool(ok), round(seconds, 2)])
        _recent.setdefault(model_id, [])
        del _recent[model_id][:-12]
        s = stats.setdefault(model_id, {"calls": 0, "fails": 0, "total_s": 0.0})
        s["calls"] += 1
        s["total_s"] += seconds
        if not ok:
            s["fails"] += 1
    _save_health()
    if ok:
        u = _use(model_id)
        u["used"] += 1
        if u.get("left") and not u.get("from_headers"):
            u["left"] = max(0, u["left"] - 1)
        _save_usage()


# ------------------------------------------------------------------ daily usage (for the Brains page)
USAGE_FILE = os.path.join(config.ROOT, "logs", "usage.json")
_usage = {}                    # "provider:model" -> {"day", "used", "limit", "left", "reset_at"}
_usage_saved = 0.0


def _pacific_now():
    """Google's free limits reset at midnight Pacific time (UTC-8, UTC-7 in summer)."""
    utc = time.gmtime()
    y = utc.tm_year
    def nth_sunday(month, n):                      # US daylight saving: 2nd Sunday of March to 1st Sunday of November
        first = time.strptime(f"{y}-{month}-1", "%Y-%m-%d")
        return 1 + (6 - first.tm_wday) % 7 + 7 * (n - 1)
    import calendar
    start = calendar.timegm((y, 3, nth_sunday(3, 2), 10, 0, 0))     # 2:00 Pacific, in UTC
    end = calendar.timegm((y, 11, nth_sunday(11, 1), 9, 0, 0))
    offset = -7 if start <= time.time() < end else -8
    return time.time() + offset * 3600, offset


def next_reset(model_id):
    """When this model's daily allowance comes back (a time.time() value)."""
    if model_id.startswith("gemini:"):
        local, offset = _pacific_now()
        return (local // 86400 + 1) * 86400 - offset * 3600
    u = _usage.get(model_id) or {}
    if u.get("reset_at") and u["reset_at"] > time.time():
        return u["reset_at"]
    return (time.time() // 86400 + 1) * 86400            # most services: midnight UTC


def _day(model_id):
    if model_id.startswith("gemini:"):
        return time.strftime("%Y-%m-%d", time.gmtime(_pacific_now()[0]))
    return time.strftime("%Y-%m-%d", time.gmtime())


def _use(model_id):
    u = _usage.get(model_id)
    if not u or u.get("day") != _day(model_id):          # a new day: the allowance is back
        old = u or {}
        u = _usage[model_id] = {"day": _day(model_id), "used": 0, "limit": old.get("limit"),
                                "left": old.get("limit"), "reset_at": None}
    return u


def _save_usage(force=False):
    global _usage_saved
    if not force and time.time() - _usage_saved < 5:
        return
    _usage_saved = time.time()
    try:
        tmp = USAGE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(_usage, f)
        os.replace(tmp, USAGE_FILE)
    except Exception:
        pass


def _load_usage():
    try:
        with open(USAGE_FILE, encoding="utf-8") as f:
            _usage.update(json.load(f))
    except Exception:
        pass


def _duration(text):
    """'12h0m0s' / '2m59.5s' / '577ms' -> seconds."""
    if re.fullmatch(r"[\d.]+ms", text or ""):
        return float(text[:-2]) / 1000
    total = 0.0
    for n, unit in re.findall(r"([\d.]+)([hms])", text or ""):
        total += float(n) * {"h": 3600, "m": 60, "s": 1}[unit]
    return total


def _note_headers(model_id, h):
    """Groq and OpenRouter say how many requests are left today in every answer."""
    try:
        lim = h.get("x-ratelimit-limit-requests") or h.get("X-RateLimit-Limit")
        left = h.get("x-ratelimit-remaining-requests") or h.get("X-RateLimit-Remaining")
        if lim is None or left is None:
            return
        u = _use(model_id)
        u["limit"], u["left"], u["from_headers"] = int(float(lim)), int(float(left)), True
        reset = h.get("x-ratelimit-reset-requests") or h.get("X-RateLimit-Reset")
        if reset:
            u["reset_at"] = float(reset) / 1000 if reset.isdigit() and len(reset) > 11 else time.time() + _duration(reset)
    except Exception:
        pass


def clear_rests():
    """The Brains page's "Try all again" button."""
    with _lock:
        _cooldown.clear()
        _reasons.clear()
        _strikes.clear()
    _save_rests()


def forget_failures(names=()):
    """New keys were put in: services that were resting for a wrong key are asked again, and their models looked up."""
    services = {n for n, p in (config.get("models.providers") or {}).items()
                if isinstance(p, dict) and {p.get("key_env"), *(p.get("needs_env") or [])} & set(names)}
    with _lock:
        for m in [m for m in _cooldown if m.split(":", 1)[0] in services]:
            _cooldown.pop(m); _reasons.pop(m, None); _strikes.pop(m, None)
    with _key_lock:
        for k in [k for k in _key_out if k[1] in names]:
            _key_out.pop(k)
    _save_rests()
    if services:
        threading.Thread(target=discover, daemon=True).start()


def usage_report():
    """One row per model Jarvis may use, for the Brains page."""
    rows, now = [], time.time()
    for tier in ("fast", "smart"):
        for m in tier_models(tier):
            if any(r["model"] == m for r in rows):
                next(r for r in rows if r["model"] == m)["tiers"].append(tier)
                continue
            u = dict(_use(m))
            if not u.get("limit"):
                known = (config.get("models.daily_limits") or {}).get(m)
                if known:
                    u["limit"] = int(known)
            wait = max(0, _cooldown.get(m, 0) - now)
            why = _reasons.get(m, "") if wait else ""
            if not wait:
                state = "ready" if u.get("left") != 0 else "out"
            elif re.search(r"subscription|plan activation|no longer offered|keeps rejecting", why):
                state = "unusable"
            elif why == "out for today" or wait > 3000:
                state = "out"
            else:
                state = "busy"
            n, bad, typical = health(m)
            rows.append({"model": m, "answers": n, "failed": round(bad, 2), "seconds": typical and round(typical, 1), "provider": m.split(":", 1)[0], "name": m.split(":", 1)[1],
                         "tiers": [tier], "state": state, "wait": wait, "why": why,
                         "used": u.get("used", 0), "limit": u.get("limit"), "left": u.get("left"),
                         "reset_at": u.get("reset_at") or (next_reset(m) if state == "out" else None)})
    return rows


_load_usage()
_load_health()
_load_rests()


def _strip_signatures(messages):
    """Thought signatures belong to the model that made them; another model rejects them."""
    out = copy.deepcopy(messages)
    for m in out:
        m.pop("extra_content", None)
        for c in m.get("tool_calls") or []:
            # Gemini 3+ needs a signature on earlier tool calls; this documented placeholder skips the check
            c["extra_content"] = {"google": {"thought_signature": "skip_thought_signature_validator"}}
    return out


def _strip_images(messages):
    out = copy.deepcopy(messages)
    for m in out:
        if isinstance(m.get("content"), list):
            m["content"] = " ".join(p.get("text", "") for p in m["content"] if p.get("type") == "text") + \
                           " [screenshot not available to this model]"
    return out


def _for_provider(messages, provider):
    """Small format differences: Ollama does not know Gemini's extra fields."""
    if provider == "gemini":
        return messages
    out = copy.deepcopy(messages)
    short = lambda i: hashlib.md5(str(i).encode()).hexdigest()[:9]     # Mistral: ids of exactly 9 letters/digits
    for m in out:
        m.pop("extra_content", None)
        for c in m.get("tool_calls") or []:
            c.pop("extra_content", None)
            if provider == "mistral":
                c["id"] = short(c.get("id"))
        if provider == "mistral" and m.get("role") == "tool" and m.get("tool_call_id"):
            m["tool_call_id"] = short(m["tool_call_id"])
    return out


NOTE = re.compile(r"^\s*\[|^Screen right now|^Enlarged part")


def his_request(messages):
    """The message with what he asked for in this task: the last one of his that is not a screenshot or a system note."""
    for m in reversed(messages):
        c = m.get("content")
        if m.get("role") == "user" and isinstance(c, str) and c.strip() and not NOTE.search(c):
            return m
    return None


recall_tool = None       # set by core/results.py: the schema of read_result
result_label = None      # set by core/results.py: tool_call_id -> how the rest of a shortened result can be read


def _more(m):
    tail = result_label(m.get("tool_call_id")) if result_label else ""
    return f" ...(shortened{tail})"


STEPS = "[Steps of this task that were left out to save room"


def _steps_note(dropped):
    """One short note instead of the steps that are cut away, so a small brain does not do them again (after NVIDIA NOCA's ledger.py; our own code).
    Only the tool, its input and how it ended: words of a page or mail must never come back looking like a message of his."""
    lines, calls = [], {}
    for m in dropped:
        c = m.get("content")
        if m.get("role") == "user" and isinstance(c, str) and c.startswith(STEPS):
            lines += [l for l in c.split("\n")[1:] if l.startswith("- ")]          # shortened a second time
        for t in m.get("tool_calls") or []:
            f = t.get("function") or {}
            calls[t.get("id")] = f"{f.get('name')} {str(f.get('arguments') or '')[:120]}"
        if m.get("role") == "tool" and m.get("tool_call_id") in calls:
            text = str(c or "")
            how = "he said NO" if text.startswith("DENIED") else "stopped" if text.startswith("Stopped by") else "FAILED" if text.startswith("Error") else "ran"
            lines.append("- " + re.sub(r"\s+", " ", calls[m["tool_call_id"]]) + f" -> {how}" + (result_label(m["tool_call_id"]) if result_label else ""))
    if not lines:
        return None
    return {"role": "user", "content": STEPS + ". This is a list, not proof that something worked. Do not repeat a step only because it is listed; newer messages count more.]\n" + "\n".join(lines[-12:])}


def _compact(messages, keep, most=900):
    """For free plans with small per-minute limits: the system prompt, the last few messages (starting at a
    user message so tool calls stay paired) and long tool results shortened."""
    system = [m for m in messages[:1] if m.get("role") == "system"]
    rest_ = messages[len(system):]
    if len(rest_) > keep:
        start = len(rest_) - keep
        users = [i for i, m in enumerate(rest_) if m.get("role") == "user"]
        later = [i for i in users if i >= start]
        cut = later[0] if later else (users[-1] if users else 0)   # keep his current request in any case
        rest_ = rest_[cut:]
        asked = his_request(messages)
        if asked is not None and not any(m is asked for m in rest_):    # a screen task: the last "user" messages are screenshots and notes
            at = next(i for i, m in enumerate(messages) if m is asked) - len(system)
            note = _steps_note(messages[len(system):][at + 1:cut])
            rest_ = [asked] + ([note] if note else []) + rest_
    out = []
    for m in rest_:
        if m.get("role") == "tool" and isinstance(m.get("content"), str) and len(m["content"]) > most:
            m = dict(m, content=m["content"][:most] + _more(m))
        out.append(m)
    return system + out


# ---- requests that fit a free plan (idea: context compaction in NVIDIA NOCA; our own code)
_room = {}               # "provider:model" -> [tokens one request may have, real tokens per estimated token], learned from its refusals


_answer_room = {}        # "provider:model" -> tokens its answer may have (Groq's Qwen: 1000 a minute, hidden thinking included)
_ANSWER_LIMIT = re.compile(r"(?i)output tokens per minute[^:]*: Limit (\d+), Requested \d+")


def _guess_tokens(messages, tools):
    pictures = 0
    plain = []
    for m in messages:                                          # a picture costs about the same whatever its size; its letters counted as text made every request with one look too big
        if isinstance(m.get("content"), list):
            pictures += sum(p.get("type") == "image_url" for p in m["content"])
            m = {**m, "content": [p for p in m["content"] if p.get("type") != "image_url"]}
        plain.append(m)
    s = json.dumps([plain, tools or []], ensure_ascii=False)
    ascii_ = len(s.encode("ascii", "ignore"))
    return pictures * 1100 + ascii_ / 4 + (len(s) - ascii_) / 2                   # Arabic takes about twice as many


def _learn_room(model_id, text, messages, tools):
    """A refusal like 'Limit 8000, Requested 13077' says exactly what fits."""
    guess = max(1.0, _guess_tokens(messages, tools))
    lim, req = re.search(r"Limit:? (\d+)", text), re.search(r"Requested:? (\d+)", text)
    if lim and req and int(req.group(1)) > int(lim.group(1)):
        _room[model_id] = [int(lim.group(1)), int(req.group(1)) / guess]
    else:                                                       # no numbers: a third smaller than what was refused
        _room[model_id] = [guess * 0.65, 1.0]


def _fit(model_id, messages, tools):
    """(messages, tools) small enough for this model, or None when even the smallest version is too large. The least important goes first:
    old tool results, spare tools, old talk. The rules, his request and the newest result always stay."""
    if model_id not in _room:
        return messages, tools
    limit, scale = _room[model_id]
    fits = lambda: _guess_tokens(messages, tools) * scale <= limit * 0.93

    def cut(m, n):
        return dict(m, content=m["content"][:n] + (_more(m) if m.get("role") == "tool" else " ...(shortened)")) if isinstance(m.get("content"), str) and len(m["content"]) > n + 20 else m

    def results(keep, n):
        at = [i for i, m in enumerate(messages) if m.get("role") == "tool"]
        old = set(at[:-keep])
        return [cut(m, n) if i in old else m for i, m in enumerate(messages)]
    if fits():
        return messages, tools
    asked = his_request(messages)
    messages = results(2, 240)
    for k in (12, 8):
        if not fits() and tools and len(tools) > k and tool_picker:
            tools = tool_picker(messages, tools, k)
    for keep in (6, 3):
        if not fits():
            messages = _compact(messages, keep, most=10 ** 9)             # (the old results are short already)
            if asked is not None and not any(m is asked for m in messages):
                at = 1 if messages and messages[0].get("role") == "system" else 0
                messages = messages[:at] + [asked] + messages[at:]
    if not fits():
        messages = results(1, 160)
        messages = [cut(m, 400) if m.get("role") in ("user", "assistant") and m is not asked else m for m in messages]
    return (messages, tools) if fits() else None


class _CutOff(Exception):
    """The answer reached the service's length limit in the middle of a tool call or of its thinking."""


class _Filtered(Exception):
    """The service's filter emptied the answer. The model itself is fine."""


def _json_ok(text):
    try:
        json.loads(text or "{}")
        return True
    except ValueError:
        return False


SHORTER = ("[System note: your last answer was cut off by the length limit, so none of it was used. Answer again and be short: think briefly, and call one tool "
           "with short arguments, or give a short answer.]")

# ---- tool schemas a service refuses (after NVIDIA NOCA's model_compat.py: an explicit schema refusal gets a simpler schema and one more try; our own code)
_plain_schema = set()    # "provider:model" that refused a detailed tool schema: gets the simple form from now on
_SCHEMA_PLACE = re.compile(r"(?i)tool schema|function schema|schema for (?:function|tool)|tools?\[|function[._]?(?:declarations?|parameters)|input_schema|parameters schema")
_SCHEMA_WRONG = re.compile(r"(?i)unsupported|not (?:supported|allowed|permitted)|does not support|invalid|unrecognized|unknown (?:keyword|name|field)|cannot find field|missing field")
_KEEP = ("type", "description", "enum", "properties", "required", "items", "nullable")


def schema_refused(text):
    return bool(_SCHEMA_PLACE.search(text) and _SCHEMA_WRONG.search(text))


def simple_schema(schema, root=None, depth=0):
    """The same parameters with only what every service knows: $ref put in place, unions reduced to their first real form. What a tool really accepts is
    still checked when it is called."""
    root = root if root is not None else schema
    if not isinstance(schema, dict) or depth > 8:
        return {"type": "string"}
    ref = schema.get("$ref")
    if isinstance(ref, str):
        node = root
        for part in ref.lstrip("#/").split("/"):
            node = node.get(part.replace("~1", "/").replace("~0", "~"), {}) if isinstance(node, dict) else {}
        return simple_schema({**node, **{k: v for k, v in schema.items() if k != "$ref"}}, root, depth + 1)
    forms = [f for k in ("anyOf", "oneOf", "allOf") for f in schema.get(k) or [] if isinstance(f, dict) and f.get("type") != "null"]
    if forms and "type" not in schema:
        first = simple_schema(forms[0], root, depth + 1)
        return {**first, **({"description": schema["description"]} if schema.get("description") else {})}
    out = {k: v for k, v in schema.items() if k in _KEEP}
    if isinstance(out.get("type"), list):
        out["type"] = next((t for t in out["type"] if t != "null"), "string")
    if "const" in schema and "enum" not in out:
        out["enum"] = [schema["const"]]
    if "enum" in out and not all(isinstance(v, str) for v in out["enum"]):
        out.pop("enum")
    if isinstance(out.get("properties"), dict):
        out["properties"] = {k: simple_schema(v, root, depth + 1) for k, v in out["properties"].items()}
        out.setdefault("type", "object")
        if "required" in out:
            out["required"] = [r for r in out["required"] if r in out["properties"]]
    if "items" in out:
        out["items"] = simple_schema(out["items"], root, depth + 1)
    elif out.get("type") == "array":
        out["items"] = {"type": "string"}
    out.setdefault("type", "string")
    return out


def _simple_tools(tools):
    return [{**t, "function": {**t["function"], "parameters": simple_schema(t["function"].get("parameters") or {"type": "object", "properties": {}})}} for t in tools]


# ---- how much one task costs: requests, tokens (estimated the same way for every service) and seconds of waiting
_count_lock = threading.Lock()
counts = {"requests": 0, "failed": 0, "tokens": 0, "seconds": 0.0}


def _count(messages, tools, seconds, ok):
    with _count_lock:
        counts["requests"] += 1
        counts["failed"] += not ok
        counts["seconds"] = round(counts["seconds"] + seconds, 2)
        if ok:
            counts["tokens"] += int(_guess_tokens(messages, tools))


def _merge_delta(msg, delta):
    """Build one full message from streamed pieces."""
    if delta.get("content") is not None and not isinstance(delta["content"], (str, list)):
        delta["content"] = json.dumps(delta["content"])         # Cloudflare sends a piece like 750 as a number, not as text
    if delta.get("content"):
        msg["content"] = (msg.get("content") or "") + delta["content"]
    if delta.get("extra_content"):
        msg["extra_content"] = delta["extra_content"]
    for tc in delta.get("tool_calls") or []:
        idx = tc.get("index", len(msg.setdefault("tool_calls", [])))
        calls = msg.setdefault("tool_calls", [])
        while len(calls) <= idx:
            calls.append({"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
        slot = calls[idx]
        if tc.get("id"):
            slot["id"] = tc["id"]
        f = tc.get("function") or {}
        if f.get("name"):
            slot["function"]["name"] += f["name"]
        if f.get("arguments"):
            a = f["arguments"]
            slot["function"]["arguments"] += a if isinstance(a, str) else json.dumps(a)
        if tc.get("extra_content"):
            slot["extra_content"] = tc["extra_content"]


def _effort(p, model):
    e = p.get("reasoning_effort")
    if isinstance(e, dict):
        return e.get(model, e.get("default"))
    if model.startswith("gemma"):
        return None                                   # Gemma models reject the thinking setting
    return e


THOUGHT = re.compile(r"^\s*<thought.*?(</thought>\s*|$)", re.S)


def _has_words(text):
    """True once an answer contains something for him (not only hidden thinking)."""
    head = (text or "").lstrip()
    if not head or len(head) < 8 and "<thought".startswith(head):
        return False
    return not head.startswith("<thought") or bool(head.partition("</thought>")[2].strip())


class _ThoughtFilter:
    """Some models (gemma) write their private thinking first, as <thought>...</thought>. That is never spoken."""
    def __init__(self, on_text):
        self.on_text, self.buf, self.mode = on_text, "", None

    def feed(self, piece):
        if not self.on_text:
            return
        if self.mode == "text":
            self.on_text(piece); return
        self.buf += piece
        if self.mode is None:
            head = self.buf.lstrip()
            if len(head) < 8 and "<thought".startswith(head):
                return                                   # can't tell yet
            self.mode = "thought" if head.startswith("<thought") else "text"
            if self.mode == "text":
                out, self.buf = self.buf, ""
                self.on_text(out); return
        i = self.buf.find("</thought>")
        if i >= 0:
            rest, self.buf, self.mode = self.buf[i + 10:].lstrip(), "", "text"
            if rest:
                self.on_text(rest)

    def end(self):
        if self.mode is None and self.buf and self.on_text:
            self.on_text(self.buf)


def _post(model_id, messages, tools, timeout, on_text, cancel, on_first=None, long=None):
    provider, model = model_id.split(":", 1)
    url, key, p = _provider(provider)
    pool = keys(p)
    if p.get("key_env") and not pool:
        raise PermissionError(f"no API key in .env for {provider} ({p.get('key_env')})")
    body = {"model": model, "messages": _for_provider(messages, provider), "stream": True}
    if tools:
        body["tools"] = tools
    effort = _effort(p, model)
    if effort and not p.get("_no_effort", {}).get(model):
        body["reasoning_effort"] = effort
    if not p.get("_no_effort", {}).get(model):
        body.update((p.get("extra") or {}).get(model) or {})       # e.g. NVIDIA: thinking on or off, answer length
    if model_id in _answer_room and not long:
        body["max_tokens"] = _answer_room[model_id]
        if "qwen" in model:
            body["reasoning_effort"] = "none"             # its thinking would use up the whole answer
    whole = timeout * 2                                   # seconds for the complete answer
    if long:                                              # a whole program: many tokens, minutes instead of seconds
        whole = long.get("total", 420)
        body["max_completion_tokens" if provider == "openai" else "max_tokens"] = int(long.get("max_tokens", 32000))
        if "reasoning_effort" in body and long.get("effort") and body["reasoning_effort"] != "none":
            body["reasoning_effort"] = long["effort"]
    start = time.time()
    first = True                                          # nothing useful has come yet
    spoken = _ThoughtFilter(on_text)
    ready = [x for x in pool if _key_ready(model_id, x[0])] or pool[:1]
    for n, (name, key) in enumerate(ready):
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        # (connect timeout, time allowed between two streamed pieces)
        r = _session().post(url, headers=headers, json=body, stream=True, timeout=(6, timeout))
        if r.status_code == 429 and _ANSWER_LIMIT.search(r.text or "") and "too large" in r.text:
            break                                                 # the same for every account: none of them is used up
        if r.status_code == 429 and n + 1 < len(ready):          # this account is out: the next account at once
            text = r.text[:600]
            r.close()
            _rest_key(model_id, name, text)
            continue
        if r.status_code == 429 and len(pool) > 1:
            _rest_key(model_id, name, r.text[:600])
        break
    with r:
        _note_headers(model_id, r.headers)
        if r.status_code != 200:
            text, after = r.text[:600], str(r.headers.get("retry-after") or "")
            if r.status_code == 429 and after.isdigit() and _asked_wait(text) is None:
                text += f" (retry after {after}s)"
            raise requests.HTTPError(f"{r.status_code}: {text}", response=r)
        msg = {"role": "assistant", "content": ""}
        finished, why_ended = False, ""
        for raw in r.iter_lines():
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            if time.time() - start > whole:
                if long is not None:
                    long.setdefault("slow", []).append(model_id)
                raise requests.Timeout(f"answer took longer than {whole:.0f} s")
            if not raw or not raw.startswith(b"data:"):
                continue
            data = raw[5:].strip()
            if data == b"[DONE]":
                finished = True
                break
            try:
                chunk = json.loads(data)
            except ValueError:
                continue
            if chunk.get("error"):                 # an error sent inside an answer that started fine
                err = chunk["error"] if isinstance(chunk["error"], dict) else {"message": str(chunk["error"])}
                code = err.get("status_code") or err.get("code")
                code = 400 if code == "tool_use_failed" else code if isinstance(code, int) else 500
                print(f"   [{model_id}: {str(err.get('message'))[:160]}]")
                e = requests.HTTPError(f"{code}: {str(err)[:300]}", response=r)
                e.code = code
                raise e
            for ch in chunk.get("choices") or []:
                if ch.get("finish_reason"):
                    finished = True
                    why_ended = ch["finish_reason"]
                    if long is not None:
                        long["finish"] = ch["finish_reason"]          # "length" = cut off, the caller asks for the rest
                delta = ch.get("delta") or {}
                _merge_delta(msg, delta)
                # it wins the race with its first real word or tool call. (It used to win with an EMPTY first piece: a
                # model that then went silent blocked every other one, 20-27 s of nothing on 24 Dec.)
                if first and (delta.get("tool_calls") or _has_words(msg.get("content"))):
                    first = False
                    if on_first is not None and not on_first():
                        raise Cancelled()             # another model already won the race
                if delta.get("content"):
                    spoken.feed(delta["content"])
    spoken.end()
    if msg.get("content") and "<thought" in msg["content"][:40]:
        msg["content"] = THOUGHT.sub("", msg["content"], count=1)
    if not finished:
        # overloaded servers sometimes close the stream after a word or two, with no error: that is not an answer
        raise requests.ConnectionError(f"the answer stopped early: {(msg.get('content') or '')[:40]!r}")
    if long is None:
        broken = [c for c in msg.get("tool_calls") or [] if not _json_ok(c["function"]["arguments"])]
        if why_ended == "length" and (broken or not (msg.get("content") or "").strip()):
            raise _CutOff("the answer was cut off before it was complete")            # half a tool call must never run
        if why_ended in ("content_filter", "SAFETY", "safety") and not msg.get("tool_calls") and not (msg.get("content") or "").strip():
            raise _Filtered("the service's own filter removed the answer")
    for c in msg.get("tool_calls") or []:
        if not c["function"]["arguments"]:
            c["function"]["arguments"] = "{}"
        if not c.get("id"):
            c["id"] = f"call_{int(time.time() * 1000)}"
    return msg


def _try_model(model_id, messages, tools, timeout, on_text, cancel, vision, on_first, long=None):
    """All the retries for one model. Returns the message or raises _ModelFailed / Cancelled."""
    sees = can_see(model_id)
    msgs = messages if sees else _strip_images(messages)      # a model that cannot see must never get images
    p = config.get(f"models.providers.{model_id.split(':', 1)[0]}") or {}
    k = int(p.get("max_tools") or 0)
    if tools and not sees and vision_tools:
        hide = vision_tools()                                     # it cannot see: no "look at the screen" tool
        tools = [t for t in tools if t["function"]["name"] not in hide]
    every = tools or []
    if tools and k and len(tools) > k and tool_picker:
        tools = tool_picker(msgs, tools, k)                       # small free plans: only the tools needed
    if p.get("compact") and not long:
        msgs = _compact(msgs, int(p.get("compact_messages", 10)))
    spoken = []

    def text_cb(piece):
        spoken.append(piece)
        if on_text:
            on_text(piece)
    if model_id in _plain_schema and tools:
        tools = _simple_tools(tools)
    for attempt in range(2):
        fitted = _fit(model_id, msgs, tools) if not long else (msgs, tools)
        if fitted is None:                                        # it can never take this one: no try, no rest (smaller requests still work)
            raise _ModelFailed(f"{model_id}: request too large for this free plan", False)
        msgs, tools = fitted
        if tools and recall_tool and not any(t["function"]["name"] == "read_result" for t in tools) and any(
                "; read_result('" in str(x.get("content")) for x in msgs if x.get("role") == "tool"):
            tools = tools + [x for x in (recall_tool(),) if x]    # something was shortened: the way to read the rest comes with it
        t = time.time()
        try:
            msg = _post(model_id, msgs, tools, timeout, text_cb, cancel, on_first, **({"long": long} if long is not None else {}))
            _record(model_id, time.time() - t, True, bool(long))
            _count(msgs, tools, time.time() - t, True)
            _strikes.pop(model_id, None)                          # it works: the next "too many requests" is a new one
            print(f"   [brain {model_id} answered in {time.time() - t:.1f}s]")
            return msg
        except Cancelled:
            raise
        except (_CutOff, _Filtered) as e:                         # nothing is wrong with the service: no rest
            _count(msgs, tools, time.time() - t, False)
            print(f"   [{model_id}: {e}]")
            if attempt == 0 and not spoken and isinstance(e, _CutOff):
                msgs = msgs + [{"role": "user", "content": SHORTER}]
                continue
            raise _ModelFailed(f"{model_id}: {e}", bool(spoken))
        except requests.HTTPError as e:
            _count(msgs, tools, time.time() - t, False)
            code = getattr(e, "code", 0) or getattr(e.response, "status_code", 0) or 0
            text = str(e)
            answer = _ANSWER_LIMIT.search(text)
            if answer and "too large" in text and not long and attempt == 0 and model_id not in _answer_room:
                _answer_room[model_id] = max(200, int(int(answer.group(1)) * 0.7))
                continue
            if code == 413 and not long and attempt == 0:         # too large for ONE request, not used up: a smaller one goes through
                _learn_room(model_id, text, msgs, tools)
                print(f"   [{model_id}: request too large, sending a shorter one]")
                continue
            if re.search(r"(?i)neurons|daily free allocation", text):
                _record(model_id, time.time() - t, False, bool(long))
                _rest_for_429(model_id, text)                  # Cloudflare's free daily pool is used up
                raise _ModelFailed(f"{model_id}: daily free allowance used up", False)
            if code in (400, 422) and attempt == 0 and re.search(r"tool_use_failed|hallucinated|not in request.tools", text):
                _record(model_id, time.time() - t, False, bool(long))
                want = re.search(r"attempted to call tool \\?['\"]([\w-]+)", text)
                more = [x for x in every if want and x["function"]["name"] == want.group(1) and x not in (tools or [])]
                tools = (tools or []) + more                      # it wanted a real tool that was left out to save room: give it
                continue                                          # a one-off slip: ask the same fast model again
            if code in (400, 422) and tools and schema_refused(text):       # one tool's description is the trouble, not the model
                if attempt == 0 and model_id not in _plain_schema:
                    _plain_schema.add(model_id)
                    tools = _simple_tools(tools)
                    print(f"   [{model_id}: does not know a tool's schema, sending simple ones]")
                    continue
                rest(model_id, 120, "does not accept a tool's description: " + text[:120])
                raise _ModelFailed(f"{model_id}: HTTP {code} (tool schema)", bool(spoken))
            _record(model_id, time.time() - t, False, bool(long))
            if code == 400 and attempt == 0 and re.search(r"signature|thought", text, re.I):
                msgs = _strip_signatures(msgs); continue          # history came from another model
            if code == 400 and attempt == 0 and re.search(r"reasoning|thinking|chat_template", text, re.I):
                p = config.get(f"models.providers.{model_id.split(':', 1)[0]}")
                if isinstance(p, dict):
                    p.setdefault("_no_effort", {})[model_id.split(":", 1)[1]] = True
                continue
            if code == 429:
                if model_id.startswith("openrouter:") and not re.search(r"per[- ]?day|daily", text, re.I):
                    _busy_rest(model_id, 300, "free model busy upstream")   # free OpenRouter models stay busy for minutes
                else:
                    _rest_for_429(model_id, text)
            elif code == 413:
                rest(model_id, 120, "request too large for this free plan")
            elif code in (400, 422) and re.search(r"tool_use_failed|failed to call a function|tool call|hallucinated", text, re.I):
                rest(model_id, 20, "wrote a broken tool call once")         # a one-off slip, not a broken model
            elif code == 400:
                rest(model_id, 3600, "keeps rejecting Jarvis's requests: " + text[:120])
            elif code in (401, 403, 404):                 # wrong or expired key, or no such model
                rest(model_id, 3600, text)
            elif code == 402:                             # needs a paid plan / plan not switched on
                rest(model_id, 86400, "needs a subscription or plan activation: " + text[:120])
            elif code >= 500:
                rest(model_id, 30, text)
            raise _ModelFailed(f"{model_id}: HTTP {code}", bool(spoken))
        except (requests.Timeout, requests.ConnectionError) as e:
            _record(model_id, time.time() - t, False, bool(long))
            _count(msgs, tools, time.time() - t, False)
            if isinstance(e, requests.ConnectionError) and model_id.startswith("gemini:") and not spoken and not _online():
                raise _ModelFailed("no internet connection")
            rest(model_id, 60, str(e))
            raise _ModelFailed(f"{model_id}: {type(e).__name__}", bool(spoken))
        except PermissionError as e:
            raise _ModelFailed(str(e))
    raise _ModelFailed(f"{model_id}: failed twice")


QUICK_COMPANIES = ("groq", "cerebras", "cloudflare", "nvidia")      # measured: groq answers in 0.5-0.8 s


def chat(messages, tools=None, tier="fast", on_text=None, cancel=None, vision=False, exclude=(), hedge=True, only=None, long=None):
    """Send a conversation to the best available model of a tier, falling through to the next model on trouble.
    only: a list of models to use instead of the tier's own.
    long: {"timeout", "total", "max_tokens", "effort"} for answers that take minutes (a whole program); gets "finish".
    Returns (message, model_id). Raises AllModelsFailed if every model in the tier failed."""
    timeout = float((long or {}).get("timeout") or config.get(f"models.timeouts.{tier}", 20 if tier == "fast" else 60))
    # hedging (asking a second model when the first is slow) costs quota, so only where speed matters most
    name = {"fast": "hedge_after_seconds", "smart": "hedge_smart_seconds"}.get(tier)
    hedge = float(config.get("models." + name, 0) or 0) if (name and hedge) else 0
    candidates = order([m for m in ([x for x in only if _keyed(x)] if only else tier_models(tier)) if m not in exclude], tier)
    if _has_image(messages):                          # a picture is useless to a brain that cannot see it
        candidates.sort(key=lambda m: not can_see(m))
    pending = [m for m in candidates if available(m)]
    if not pending and candidates:                    # everything is resting: try the one that rests the least
        pending = [min(candidates, key=lambda m: _cooldown.get(m, 0))]
    if not pending:
        raise AllModelsFailed(f"no models configured for tier '{tier}'")
    # strong brains can hang for a minute when their servers are full: after two waits a quick brain is asked as well,
    # from another company if possible (one company's servers are usually full together)
    company = pending[0].split(":")[0] if pending else ""
    rescue = [m for m in tier_models("fast") if available(m) and m not in exclude and m != candidates[0]
              and (can_see(m) or not _has_image(messages))] if (tier == "smart" and hedge) else []
    first = {}                                        # (one from each company: 26 Dec the only quick one had failed too, and he waited a minute for strong brains that were used up)
    for m in rescue:
        first.setdefault(m.split(":")[0], m)
    rescue = sorted(first.values(), key=lambda m: m.split(":")[0] == company)[:3]
    started = {}                                      # model -> when it was asked, while it has not answered or failed
    most, began = (4 if tier == "smart" else 2), time.time()
    cv = threading.Condition()
    state = {"winner": None, "result": None, "running": 0, "errors": [], "spoke": False}
    own_cancel = {}

    def launch(model_id):
        ev = threading.Event()
        own_cancel[model_id] = ev

        def claim():
            with cv:
                if state["winner"] is None:
                    state["winner"] = model_id
                    started.pop(model_id, None)
                    for other, t0 in list(started.items()):         # still silent: skip it for the next steps
                        if tier == "smart" and hedge and time.time() - t0 > hedge:
                            rest(other, 180, "did not answer in time")
                    for other, oev in own_cancel.items():
                        if other != model_id:
                            oev.set()
                return state["winner"] == model_id

        def forward(piece):
            if state["winner"] == model_id and on_text:
                on_text(piece)

        class Both:                                   # stop if the user said stop OR this model lost the race
            def is_set(self):
                return ev.is_set() or (cancel is not None and cancel.is_set())

        def run():
            try:
                msg = _try_model(model_id, messages, tools, timeout, forward, Both(), vision, claim, **({"long": long} if long is not None else {}))
                with cv:
                    if state["winner"] in (None, model_id) and state["result"] is None:
                        state["winner"], state["result"] = model_id, msg
            except Cancelled:
                pass
            except _ModelFailed as e:
                with cv:
                    state["errors"].append(str(e))
                    if state["winner"] == model_id:
                        if e.spoke:
                            state["spoke"] = True
                        else:
                            state["winner"] = None    # it failed before saying anything: others may still win
            except Exception as e:
                with cv:
                    state["errors"].append(f"{model_id}: {type(e).__name__}: {e}")
                    if state["winner"] == model_id:
                        state["winner"] = None
            finally:
                with cv:
                    started.pop(model_id, None)
                    state["running"] -= 1
                    cv.notify_all()
        with cv:
            state["running"] += 1
            started[model_id] = time.time()
        threading.Thread(target=run, daemon=True, name=f"llm-{model_id}").start()

    launch(pending.pop(0))
    last_launch = time.time()
    with cv:
        while True:
            if state["result"] is not None:
                return state["result"], state["winner"]
            if state["spoke"]:
                raise AllModelsFailed("the model stopped in the middle of its answer")
            if cancel is not None and cancel.is_set():
                for ev in own_cancel.values():
                    ev.set()
                raise Cancelled()
            nobody_running = state["running"] == 0
            slow = hedge and state["winner"] is None and time.time() - last_launch > hedge and state["running"] < most
            if (pending and (nobody_running or slow)) or (rescue and slow):
                rescue = [m for m in rescue if m not in own_cancel]
                late = rescue and slow and not nobody_running and len(own_cancel) > 1 and time.time() - began > 2 * hedge      # (a PC that stalls for a moment must not cost the second strong brain)
                if not rescue and not pending:
                    continue
                nxt = rescue.pop(0) if (late or not pending) else pending.pop(0)
                if tier == "fast" and slow and not nobody_running:       # its servers are slow: another company is the better bet
                    asked = {m.split(":")[0] for m in started}
                    other = next((m for m in pending if m.split(":")[0] not in asked and m.split(":")[0] in QUICK_COMPANIES
                                  and (can_see(m) or not _has_image(messages))), None)
                    if other:
                        pending.insert(0, nxt); nxt = other
                pending = [m for m in pending if m != nxt]
                if not nobody_running:
                    print(f"   [no answer after {hedge:g}s -> also asking {nxt}]")
                elif state["errors"]:
                    print(f"   [{state['errors'][-1]} -> trying {nxt}]")
                cv.release()
                try:
                    launch(nxt)
                finally:
                    cv.acquire()
                last_launch = time.time()
                continue
            if nobody_running and not pending:
                raise AllModelsFailed("; ".join(state["errors"]) or "no model answered")
            cv.wait(0.1)


def _online():
    try:
        requests.head("https://www.google.com", timeout=3)
        return True
    except Exception:
        return False


def warm_local():
    """Load the local model into the GPU in the background so the first offline answer is quick."""
    def go():
        for m in tier_models("local"):
            if m.startswith("ollama:"):
                try:
                    base = config.get("models.ollama_url", "http://localhost:11434")
                    requests.post(base + "/api/generate", json={"model": m.split(":", 1)[1], "keep_alive": "30m"}, timeout=60)
                except Exception:
                    pass
    threading.Thread(target=go, daemon=True).start()
