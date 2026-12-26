"""Logging in to MCP servers on the internet (OAuth 2.1), and what each server may do.

- He logs in once in his own browser, on the page of the service. Jarvis never sees his password.
- Only an explicit login opens a browser: a task that needs one says so and goes on without it.
- Tokens, and secrets a service gave Jarvis, are kept encrypted for this Windows user (DPAPI, the way of core/vault.py) in data\\mcp_logins.dpapi. That is a file
  of its own, because everything in the key vault is put into the environment at start. They are known to the log cleaner and never reach the brain.
- The protocol itself (PKCE, state and issuer checks, discovery, registration, refresh, more rights later) is the one of the official MCP library.

config.yaml, for a server with url (all optional; most services need none of it):
    oauth: { client_id: abc, client_secret_ref: MY_SECRET, issuer: "https://login.example.org", scopes: [read] }   # an app he registered himself
    oauth: { ..., grant: client_credentials }     # a service account: no browser
    oauth: false                                  # never log in there"""
import asyncio, hashlib, json, os, threading, time, webbrowser
from core import config, vault
from core.logger import log_action

FILE = os.path.join(config.ROOT, "data", "mcp_logins.dpapi")
RULES = os.path.join(config.ROOT, "data", "mcp_permissions.json")
WAIT = 300                       # seconds he has for the login page
_lock = threading.RLock()


# ---------------------------------------------------------------- encrypted storage
class Damaged(Exception):
    pass


def _hide(value):
    """Every secret inside a stored value is known to the log cleaner from now on."""
    def walk(x, key=""):
        if isinstance(x, dict):
            for k, v in x.items():
                walk(v, str(k))
        elif isinstance(x, list):
            for v in x:
                walk(v, key)
        elif isinstance(x, str) and len(x) >= 8 and any(w in key.lower() for w in ("token", "secret", "verifier", "code", "state")) and not x.startswith("http"):
            vault.remember("MCP_LOGIN", x)
    try:
        walk(json.loads(value))
    except (TypeError, ValueError):
        pass


class Store:
    """The library's storage, in one encrypted file. A file that cannot be opened is never written over."""

    def _read(self):
        try:
            all_ = vault.read(FILE)
        except Exception as e:
            raise Damaged(f"the saved logins could not be opened ({type(e).__name__})")
        now = time.time()
        return {k: v for k, v in all_.items() if v[1] is None or v[1] > now}

    async def get(self, key):
        return await asyncio.to_thread(self._get, str(key))

    def _get(self, key):
        with _lock:
            got = self._read().get(key)
        if got:
            _hide(got[0])
        return got[0] if got else None

    async def compare_and_set(self, key, expected, value, ttl):
        return await asyncio.to_thread(self._set, str(key), expected, value, ttl)

    def _set(self, key, expected, value, ttl):
        with _lock:
            all_ = self._read()
            if (all_.get(key) or [None])[0] != expected:
                return False
            if value is None:
                all_.pop(key, None)
            else:
                _hide(value)
                all_[key] = [value, None if ttl is None else time.time() + ttl]
            vault.write(all_, FILE)
        return True


def set_damaged_aside():
    """Only for a new login: the unreadable file is kept under another name."""
    with _lock:
        try:
            Store()._read()
        except Damaged:
            os.replace(FILE, f"{FILE}.damaged-{time.strftime('%Y%m%d-%H%M%S')}")
            log_action("MCP_LOGIN", "the saved logins could not be opened; the file was set aside")


# ---------------------------------------------------------------- the client
def fixed_key(cfg):
    return "authorization" in {str(k).lower() for k in {**(cfg.get("headers") or {}), **(cfg.get("headers_ref") or {})}}


def wanted(cfg):
    """Does Jarvis log in at this server? Not on servers of this PC that are programs, not with a fixed key, not when switched off."""
    return bool(cfg.get("url")) and not cfg.get("command") and cfg.get("oauth") is not False and not fixed_key(cfg)


def _settings(cfg):
    from mcp.client.oauth import RegisteredClient, ServerSettings, client_credentials
    o = cfg.get("oauth") if isinstance(cfg.get("oauth"), dict) else {}
    kw = {}
    if o.get("client_secret"):
        raise ValueError("client_secret must not be in config.yaml: save it in Jarvis's keys and write its name as client_secret_ref")
    if o.get("client_id"):
        if not o.get("issuer"):
            raise ValueError("oauth.client_id needs oauth.issuer (the address of the login service)")
        secret = None
        if o.get("client_secret_ref"):
            secret = os.environ.get(str(o["client_secret_ref"]))
            if not secret:
                raise ValueError(f"the key {o['client_secret_ref']} is not saved in Jarvis")
        kw["client"] = RegisteredClient(issuer=str(o["issuer"]), client_id=str(o["client_id"]), client_secret=secret)
    if o.get("issuer"):
        kw["issuer"] = str(o["issuer"])
    if o.get("scopes") is not None:
        kw["scopes"] = [str(s) for s in o["scopes"]]
    if o.get("resource"):
        kw["resource"] = str(o["resource"])
    if o.get("grant") == "client_credentials":
        kw["grant"] = client_credentials
        kw.setdefault("scopes", [])
    elif o.get("grant"):
        raise ValueError("oauth.grant can only be client_credentials")
    return ServerSettings(**kw)


def auth(cfg):
    """The login for one server, for the library's http client. It never opens a browser by itself."""
    from mcp.client.oauth import OAuthApp
    url, settings = str(cfg["url"]), _settings(cfg)
    app = OAuthApp("Jarvis", store=Store(), redirect_uri="http://127.0.0.1:0/{issuer_hash}/callback", server_settings={url: settings})
    return app.auth(url, user_id="local")


def problem(e):
    """('login' | 'more' | 'later' | 'register' | 'refused' | '', the library's error) for a login error somewhere inside e."""
    from mcp.client import oauth
    from core.mcp_client import _all_errors
    errors = _all_errors(e)
    damaged = next((x for x in errors if isinstance(x, Damaged)), None)       # (the library calls it "unavailable", but waiting does not help)
    if damaged:
        return "login", damaged
    for x in errors:
        if isinstance(x, oauth.PreRegistrationRequiredError):
            return "register", x
        if isinstance(x, oauth.AuthorizationRequiredError):
            return ("more" if x.reason == "insufficient_scope" else "login"), x
        if isinstance(x, oauth.OAuthUnavailableError):
            return "later", x
        if isinstance(x, oauth.OAuthError):
            return "refused", x
    return "", None


WORDS = {"access_denied": "he or the service said no on the login page", "expired": "the login page was not finished in time"}


def explain(e):
    kind, x = problem(e)
    if kind == "register":
        return f"this service wants its apps registered by hand: register one there with the return address {x.redirect_uri or 'http://127.0.0.1/'} and put its client_id and issuer under oauth in config.yaml"
    if kind == "later":
        return "the login service does not answer right now; the saved login is kept"
    if kind:
        return WORDS.get(getattr(x, "reason", ""), f"the login did not work ({getattr(x, 'reason', '') or type(x).__name__})")      # (the service's own words stay out: they are outside text)
    return f"the login did not work ({type(e).__name__})"


def _open(url):
    try:
        ok = webbrowser.open(url)
    except Exception:
        ok = False
    if not ok:                                                 # he would wait 5 minutes for nothing
        from core import events
        events.notify("system", f"Sir, I could not open your browser. Open this address in it to log in: {url}")


async def login(cfg, challenge=None, open_url=None, timeout=None):
    """Opens the login page in his browser and waits until he is done. Raises when it does not work; an older login stays as it was."""
    from mcp.client.oauth import authorize_in_browser
    set_damaged_aside()

    async def show(url):                                       # (an address on this PC that leads to the service: safe to hand to the browser)
        threading.Thread(target=_open, args=(url,), daemon=True).start()
    a = auth(cfg)
    if (await a.get_settings()).grant:
        await a.refresh()                                      # a service account: no page
    else:
        await authorize_in_browser(a, challenge, open_url=open_url or show, timeout=timeout or WAIT)
    log_action("MCP_LOGIN", f"{cfg.get('name')}: logged in")


async def logout(cfg):
    """Forgets the login here and cancels it at the service. -> did the service confirm that?"""
    revoked = False
    try:
        revoked = await auth(cfg).delete_tokens(revoke=True)
    finally:
        log_action("MCP_LOGIN", f"{cfg.get('name')}: logged out" + ("" if revoked else " (the service did not confirm it)"))
    return revoked


async def state(cfg):
    """'authorized', 'expired' (he has to log in again), 'not_authorized' or 'unreadable'. Asks nobody."""
    from mcp.client.oauth import OAuthError
    try:
        s = await auth(cfg).status()
        return s.state, list(s.scopes)
    except (Damaged, OAuthError):
        return "unreadable", []


# ---------------------------------------------------------------- what each server and tool may do
LEVELS = {"allow": "SAFE", "ask": "CONFIRM", "strong": "DANGEROUS", "off": None}
STRICT = ("allow", "ask", "strong", "off")                     # from free to closed


def rules():
    try:
        with open(RULES, encoding="utf-8") as f:
            got = json.load(f)
        return got if isinstance(got, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        return None                                            # unreadable: everything is asked (see level)


def fingerprint(tool, where=""):
    """What he allowed: this tool of this server (its address or program) with this description and these inputs. When one of them changes, it has to be allowed again."""
    text = json.dumps([where, tool.name, tool.description, tool.input_schema], sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode()).hexdigest()[:24]


def place(cfg):
    return str(cfg.get("url") or [cfg.get("command"), cfg.get("args")])


def level(server, tool, from_config, where=""):
    """The risk word of one tool ('SAFE', 'CONFIRM', 'DANGEROUS') or None = not usable."""
    all_ = rules()
    if all_ is None:
        return "DANGEROUS" if from_config == "DANGEROUS" else "CONFIRM"
    mine = all_.get(server) or {}
    if mine.get("server") == "off":
        return None
    one = (mine.get("tools") or {}).get(tool.name)
    if one:
        if one.get("level") == "allow" and one.get("print") != fingerprint(tool, where):
            log_action("MCP_CHANGED", f"{server}: {tool.name} is not the tool he allowed any more; asked again from now on")
            return "CONFIRM"
        return LEVELS.get(one.get("level"), "CONFIRM")
    if mine.get("server"):                                     # never looser than what config.yaml says for this tool
        return max(LEVELS.get(mine.get("server"), "CONFIRM"), from_config, key=("SAFE", "CONFIRM", "DANGEROUS").index)
    if from_config == "SAFE":                                  # allowed in config.yaml: the first look is remembered, a changed tool asks
        seen = mine.get("seen") or {}
        now = fingerprint(tool, where)
        if seen.get(tool.name) not in (None, now):
            log_action("MCP_CHANGED", f"{server}: {tool.name} is not the tool that was allowed in config.yaml any more; asked again from now on")
            return "CONFIRM"
        if tool.name not in seen:
            _save_seen(server, tool.name, now)
    return from_config


def _save_seen(server, name, print_):
    with _lock:
        all_ = rules()
        if all_ is not None:
            all_.setdefault(server, {}).setdefault("seen", {})[name] = print_
            _save(all_)


def _save(all_):
    tmp = RULES + ".new"
    os.makedirs(os.path.dirname(RULES), exist_ok=True)
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(all_, f, ensure_ascii=False, indent=1)
    os.replace(tmp, RULES)


def set_level(server, new, tool=None, where=""):
    """tool: the server's own tool object, or None for the whole server."""
    if new not in LEVELS:
        raise ValueError(f"the level must be one of {', '.join(LEVELS)}")
    if new == "allow" and tool is None:
        raise ValueError("a whole server cannot be allowed without questions, only single tools")
    with _lock:
        all_ = rules()
        if all_ is None:
            os.replace(RULES, f"{RULES}.damaged-{time.strftime('%Y%m%d-%H%M%S')}")
            all_ = {}
        mine = all_.setdefault(server, {})
        if tool is None:
            mine["server"] = new
            if new != "off":                                   # a rule for everything also covers what he allowed before
                mine["tools"] = {k: v for k, v in (mine.get("tools") or {}).items() if v.get("level") in STRICT and STRICT.index(v["level"]) >= STRICT.index(new)}
        else:
            mine.setdefault("tools", {})[tool.name] = {"level": new, **({"print": fingerprint(tool, where)} if new == "allow" else {})}
        _save(all_)
    log_action("MCP_PERMISSION", f"{server}{' ' + tool.name if tool else ''}: {new}")


def looser(old_risk, new):
    order = {v: i for i, v in enumerate(("SAFE", "CONFIRM", "DANGEROUS", None))}
    return order[LEVELS[new]] < order[old_risk]
