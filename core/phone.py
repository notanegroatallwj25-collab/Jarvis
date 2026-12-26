"""Phone remote: a small control page Jarvis serves on the home Wi-Fi.
Open http://<PC address>:<port> on the phone, enter the PIN (JARVIS_PHONE_PIN in .env), add it to the home screen.

What it does: sleep / hibernate / shut down / restart / lock, volume and music, PC status, a screenshot,
and a box to type any request to Jarvis (his answers and approval questions show on the phone too).
Turning the PC ON is not done here (Jarvis is off then): a Wake-on-LAN app on the phone does that.

Safety: only devices on the home network (private addresses, not the Radmin VPN), PIN on every request,
5 wrong PINs from one device = locked out for 10 minutes. Every action is written to the action log."""
import collections, ctypes, hmac, io, ipaddress, json, os, secrets, subprocess, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from core import config, events
from core.config import ROOT
from core.logger import log_action

_feed = collections.deque(maxlen=60)      # (id, kind, text): what Jarvis said, and approval questions
_feed_id = 0
_feed_lock = threading.Lock()
_approval = None                           # the approval question waiting right now (dict), or None
_fails = {}                                # ip -> (wrong PIN count, time of last wrong PIN)
_HOME_NETS = [ipaddress.ip_network(n) for n in ("192.168.0.0/16", "10.0.0.0/8", "172.16.0.0/12")]
last_seen = 0.0                            # last time the phone talked to Jarvis
_live_logged = 0.0                         # the live view is written to the action log once, not for every frame


def phone_recent(seconds=60):
    """True while the phone page is open (it checks in every few seconds)."""
    return time.time() - last_seen < seconds


def _add(kind, text):
    global _feed_id
    with _feed_lock:
        _feed_id += 1
        _feed.append((_feed_id, kind, text))


def _on_event(kind, data):
    global _approval
    if kind == "said":
        _add("said", data.get("text", ""))
    elif kind == "heard":
        _add("heard", data.get("text", ""))
    elif kind == "approval":
        _approval = {"number": data.get("number"), "summary": data.get("summary", ""), "risk": data.get("risk", ""),
                     "details": (lambda d: d if len(d) <= 2000 else d[:2000] + f"\n... CUT: {len(d) - 2000} more characters. Read the rest on the PC before you approve.")(str(data.get("details") or ""))}
        _add("approval", data.get("summary", ""))
    elif kind == "approval_done":
        _approval = None
    elif kind == "toast":                 # background notices (monitor, prayer, football...) show on the phone too
        _add("said", data.get("text", ""))


# ---------------------------------------------------------------- PC actions
def _suspend(hibernate):
    time.sleep(1.5)                        # let the phone get its answer first
    # SetSuspendState(hibernate, force, no_wake_events). Not 'rundll32 powrprof': that hibernates when hibernate is on.
    ctypes.windll.powrprof.SetSuspendState(bool(hibernate), True, False)


def _keys(name, times=1):
    import pyautogui
    pyautogui.press(name, presses=times)


def _run(cmd):
    subprocess.Popen(cmd, creationflags=subprocess.CREATE_NO_WINDOW)


ACTIONS = {
    "sleep":        ("Going to sleep.",           lambda: threading.Thread(target=_suspend, args=(False,), daemon=True).start()),
    "hibernate":    ("Hibernating.",              lambda: threading.Thread(target=_suspend, args=(True,), daemon=True).start()),
    "shutdown":     ("Shutting down in 10 seconds.", lambda: _run(["shutdown", "/s", "/t", "10"])),
    "restart":      ("Restarting in 10 seconds.", lambda: _run(["shutdown", "/r", "/t", "10"])),
    "cancel":       ("Cancelled the shut down.",  lambda: _run(["shutdown", "/a"])),
    "lock":         ("Locked.",                   lambda: _run(["rundll32.exe", "user32.dll,LockWorkStation"])),
    "volume_up":    ("Volume up.",                lambda: _keys("volumeup", 5)),
    "volume_down":  ("Volume down.",              lambda: _keys("volumedown", 5)),
    "mute":         ("Mute toggled.",             lambda: _keys("volumemute")),
    "play_pause":   ("Play / pause.",             lambda: _keys("playpause")),
    "next":         ("Next track.",               lambda: _keys("nexttrack")),
    "previous":     ("Previous track.",           lambda: _keys("prevtrack")),
    "monitor_off":  ("Screen off.",               lambda: ctypes.windll.user32.PostMessageW(0xFFFF, 0x0112, 0xF170, 2)),
    "mic_off":      ("Microphone off.",           lambda: __import__("core.privacy", fromlist=["x"]).set_mic(False, "phone")),
    "mic_on":       ("Microphone on.",            lambda: __import__("core.privacy", fromlist=["x"]).set_mic(True, "phone")),
}


def _status():
    from tools.system import system_status
    return system_status()


def _screenshot(width=1600, quality=70):
    """The screen he works on as JPEG, with a red dot where the mouse is (a screenshot has no pointer)."""
    from PIL import ImageDraw
    from core import displays
    m = displays.choose()
    img = displays.grab(m=m).convert("RGB")
    try:
        import pyautogui
        x, y = pyautogui.position()
        x, y = x - m.x, y - m.y
        if 0 <= x < img.width and 0 <= y < img.height:
            r = max(6, img.width // 200)
            ImageDraw.Draw(img).ellipse((x - r, y - r, x + r, y + r), fill=(239, 68, 68), outline=(255, 255, 255), width=2)
    except Exception:
        pass
    img.thumbnail((width, width))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


# ---------------------------------------------------------------- MY LIFE from the phone
def _txt(v, n=80):
    v = str(v or "").strip()
    if len(v) > n:
        raise ValueError(f"Too long (at most {n} letters).")
    return v


def _number(v, lo=0.0, hi=10_000_000.0, required=False):
    if v in (None, ""):
        if required:
            raise ValueError("A number is needed.")
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"'{v}' is not a number.")
    if not lo <= x <= hi or x != x:
        raise ValueError(f"{v} is out of range.")
    return x


def life_summary():
    from core import life
    m, g = life.money_summary(), life.gym_summary()
    return {"currency": life.currency(),
            "habits": life.habits_today(),
            "goals": [{"id": x["id"], "title": x["title"], "line": life.goal_line(x).split(" ", 1)[1],
                       "pct": round(life.pct(x) * 100)} for x in life.goals()],
            "money": {"spent": life.money_fmt(m["spent"]), "earned": life.money_fmt(m["earned"]),
                      "balance": life.money_fmt(m["balance"]),
                      "budget_left": life.money_fmt(m["budget_left"]) if m["budget"] else None,
                      "recent": [f"{r['day'][5:]} {'+' if r['kind'] == 'income' else '−'}{life.money_fmt(r['amount'])} "
                                 f"{r['note'] or r['category']}" for r in m["rows"][-5:][::-1]]},
            "gym": {"sessions": g["sessions"], "recent": [f"{r['day'][5:]} {life.workout_line(r)}" for r in g["rows"][:5]]}}


def life_action(body):
    """One change from the phone. Uses the same tools as voice and chat (same checks, same double-entry guard)."""
    from core import tool_registry as registry
    a = str(body.get("do", ""))
    T = lambda tool_name, **k: str(registry.TOOLS[tool_name].func(**k))
    if a == "habit":
        return T("habit", action="done" if body.get("done", True) else "undo", name=_txt(body.get("name"), 60))
    if a == "habit_add":
        name = _txt(body.get("name"), 60)
        if not name:
            raise ValueError("Which habit?")
        return T("habit", action="add", name=name)
    if a == "money":
        return T("log_money", amount=_number(body.get("amount"), 0.01, required=True),
                 kind="income" if body.get("kind") == "income" else "expense", note=_txt(body.get("note")),
                 again=bool(body.get("again")))
    if a == "workout":
        ex = _txt(body.get("exercise"), 60)
        if not ex:
            raise ValueError("Which exercise?")
        n = lambda k, hi: (int(_number(body.get(k), 0, hi)) if body.get(k) not in (None, "") else None)
        return T("log_workout", exercise=ex, sets=n("sets", 100), reps=n("reps", 1000),
                 weight=_number(body.get("weight"), 0, 1000), minutes=n("minutes", 1440))
    if a == "goal_add":
        return T("goal", action="add", goal=_txt(body.get("title")), target=_number(body.get("target"), 0),
                 unit=_txt(body.get("unit"), 20))
    if a == "goal_step":
        return T("goal", action="progress", goal=str(int(_number(body.get("id"), 1, 10**9, True))),
                 add=_number(body.get("add", 1), -1e6, 1e6))
    raise ValueError("Unknown change.")


# ---------------------------------------------------------------- web server
class _Handler(BaseHTTPRequestHandler):
    server_version = "Jarvis"

    def log_message(self, *a):            # keep the console quiet
        pass

    def _send(self, code, body, ctype="application/json"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _home_network(self):
        try:
            ip = ipaddress.ip_address(self.client_address[0])
        except ValueError:
            return False
        return ip.is_loopback or any(ip in n for n in _HOME_NETS)

    def _authorized(self):
        global last_seen
        ip = self.client_address[0]
        count, at = _fails.get(ip, (0, 0))
        if count >= 5 and time.time() - at < 600:
            self._send(429, {"error": "Too many wrong PINs. Try again in 10 minutes."}); return False
        pin = os.environ.get("JARVIS_PHONE_PIN", "")
        given = self.headers.get("X-Pin", "")
        if pin and hmac.compare_digest(given.encode(), pin.encode()):
            _fails.pop(ip, None)
            last_seen = time.time()
            return True
        _fails[ip] = (count + 1 if time.time() - at < 600 else 1, time.time())
        log_action("PHONE_DENIED", f"wrong PIN from {ip}")
        self._send(401, {"error": "Wrong PIN."}); return False

    def _body(self):
        n = min(int(self.headers.get("Content-Length") or 0), 20000)
        try:
            return json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return {}

    def do_GET(self):
        if not self._home_network():
            self._send(403, {"error": "Home network only."}); return
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            self._send(200, _page(), "text/html; charset=utf-8"); return
        if path == "/manifest.json":
            self._send(200, {"name": "Jarvis", "short_name": "Jarvis", "start_url": "/", "display": "standalone",
                             "background_color": "#0b0f15", "theme_color": "#0b0f15",
                             "icons": [{"src": "/icon.svg", "sizes": "any", "type": "image/svg+xml"}]},
                       "application/manifest+json"); return
        if path == "/icon.svg":
            self._send(200, _ICON, "image/svg+xml"); return
        if not self._authorized():
            return
        if path == "/api/feed":
            try:
                since = int(self.path.split("since=")[1].split("&")[0]) if "since=" in self.path else 0
            except ValueError:
                since = 0
            with _feed_lock:
                items = [{"id": i, "kind": k, "text": t} for i, k, t in _feed if i > since]
            self._send(200, {"items": items, "approval": _approval, "task": events.task_text or ""}); return
        if path == "/api/status":
            self._send(200, {"text": _status()}); return
        if path == "/api/life":
            self._send(200, life_summary()); return
        if path == "/api/push":                  # the secret ntfy address, only to the PIN holder on the home Wi-Fi
            from core import push
            topic = os.environ.get("JARVIS_PUSH_TOPIC", "")
            host = push.server().split("://", 1)[-1]
            self._send(200, {"enabled": push.enabled(), "app": f"ntfy://{host}/{topic}" if topic else "",
                             "web": f"{push.server()}/{topic}" if topic else ""}); return
        if path == "/api/screenshot":
            log_action("PHONE", "screenshot")
            self._send(200, _screenshot(), "image/jpeg"); return
        if path == "/api/live":                  # one frame of the live view (the page asks for the next one at once)
            global _live_logged
            if time.time() - _live_logged > 300:
                log_action("PHONE", "live screen view")
            _live_logged = time.time()
            self._send(200, _screenshot(1280, 55), "image/jpeg"); return
        self._send(404, {"error": "Not found."})

    def do_POST(self):
        if not self._home_network():
            self._send(403, {"error": "Home network only."}); return
        if not self._authorized():
            return
        path, body = self.path.split("?")[0], self._body()
        if path == "/api/action":
            name = str(body.get("action", ""))
            if name not in ACTIONS:
                self._send(400, {"error": "Unknown action."}); return
            reply, fn = ACTIONS[name]
            log_action("PHONE", name)
            try:
                fn()
            except Exception as e:
                self._send(500, {"error": f"{name} failed: {e}"}); return
            self._send(200, {"text": reply}); return
        if path == "/api/life":
            try:
                text = life_action(body)
            except ValueError as e:
                self._send(400, {"error": str(e)}); return
            except Exception as e:                       # a tool error (e.g. a goal that does not exist)
                self._send(400, {"error": str(e)[:200]}); return
            log_action("PHONE", f"my life: {body.get('do')}")
            events.emit("life")                          # the window's Life page updates at once
            self._send(200, {"text": text, "life": life_summary()}); return
        if path == "/api/ask":
            text = str(body.get("text", "")).strip()[:1000]
            if not text:
                self._send(400, {"error": "Empty request."}); return
            log_action("PHONE", f"request: {text}")
            _add("you", text)
            events.typed.put(text)
            self._send(200, {"text": "Sent to Jarvis."}); return
        if path == "/api/approve":
            from core import permissions
            ok = bool(body.get("ok"))
            number = body.get("number")
            if not permissions.gui_answer(ok, number if type(number) is int else None):
                log_action("PHONE", "approval tapped for a question that is over: nothing was approved")
                self._send(409, {"error": "That question is over. Nothing was approved."}); return
            log_action("PHONE", f"approval answered: {'yes' if ok else 'no'}")
            self._send(200, {"text": "Approved." if ok else "Denied."}); return
        self._send(404, {"error": "Not found."})


def _ensure_pin():
    """First start: make a random 6-digit PIN and save it in .env."""
    if os.environ.get("JARVIS_PHONE_PIN", "").strip():
        return os.environ["JARVIS_PHONE_PIN"].strip()
    pin = f"{secrets.randbelow(10**6):06d}"
    path = os.path.join(ROOT, ".env")
    from core import vault
    if vault.exists():                       # keys are encrypted: the PIN too
        vault.set_secret("JARVIS_PHONE_PIN", pin)
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"\n# phone remote PIN (encrypted; to change it write the new PIN over @vault)\n"
                    f"JARVIS_PHONE_PIN={vault.MARK}\n")
        print(f"   New phone PIN: {pin} (stored encrypted)")
    else:
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"\n# phone remote PIN (change it here, then restart Jarvis)\nJARVIS_PHONE_PIN={pin}\n")
    os.environ["JARVIS_PHONE_PIN"] = pin
    return pin


def _lan_ip():
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 9))         # no packet is sent: this only picks the home network's address
        return s.getsockname()[0]
    except OSError:
        return "this-pc"
    finally:
        s.close()


def start():
    if not config.get("phone.enabled", True):
        return
    port = int(config.get("phone.port", 8765))
    _ensure_pin()
    events.subscribe(_on_event)
    srv = ThreadingHTTPServer(("0.0.0.0", port), _Handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True, name="phone").start()
    print(f"   Phone remote: http://{_lan_ip()}:{port}  (PIN is JARVIS_PHONE_PIN in .env)")


_ICON = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><rect width="100" height="100" rx="22" fill="#0b0f15"/>
<circle cx="50" cy="50" r="30" fill="none" stroke="#38bdf8" stroke-width="7"/><circle cx="50" cy="50" r="12" fill="#38bdf8"/></svg>"""


def _page():
    with open(os.path.join(ROOT, "ui", "phone.html"), encoding="utf-8") as f:
        return f.read()
