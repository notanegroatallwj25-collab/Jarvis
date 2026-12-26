"""Task progress on disk, so a long task survives a crash.

While a task runs, data\\tasks\\current.json holds the request, the plan and the conversation so far.
When the task ends it moves to data\\tasks\\history\\. If Jarvis starts and current.json is still there,
the last task was interrupted (crash, power cut, closed window) and he offers to resume it."""
import copy, datetime, json, os, re, threading
from core.config import ROOT
from core import events

FOLDER = os.path.join(ROOT, "data", "tasks")
CURRENT = os.path.join(FOLDER, "current.json")
HISTORY = os.path.join(FOLDER, "history")
_lock = threading.Lock()
current = None          # the running task (dict) or None


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    replace_retry(tmp, path)                      # atomic: never a half-written file


def replace_retry(tmp, path, tries=20):
    """os.replace, retried briefly: on Windows antivirus or the search indexer often holds a just-written file
    for a moment, and then replacing it fails with 'Access is denied'."""
    import time
    for i in range(tries):
        try:
            os.replace(tmp, path); return
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(0.05 * (i + 1))


def _no_images(messages):
    out = copy.deepcopy(messages)
    for m in out:
        if isinstance(m.get("content"), list):
            m["content"] = " ".join(p.get("text", "") for p in m["content"] if p.get("type") == "text") + " [screenshot]"
    return out


def start(request, tier):
    global current
    with _lock:
        current = {"id": datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:-3], "request": request, "tier": tier,
                   "started": datetime.datetime.now().isoformat(timespec="seconds"), "status": "running",
                   "plan": [], "step": 0, "failures": 0, "messages": [], "resumed": 0}
    events.emit("plan", plan=[], request=request)
    return current


def save(messages=None, step=None):
    if not current:
        return
    with _lock:
        if messages is not None:
            from core import redact, vault
            current["messages"] = [redact.clean({k: vault.redact(v) if isinstance(v, str) else v for k, v in m.items()}) for m in _no_images(messages)[-60:]]
        if step is not None:
            current["step"] = step
        _write(CURRENT, current)


def doing(tool, args=""):
    """The action that starts now (None: it ended). Only kept while it runs."""
    if not current:
        return
    if tool is None:
        current.pop("doing", None)
        return
    from core import outcomes, redact
    current["doing"] = {"tool": tool, "args": str(redact.clean(str(args)))[:400], "print": outcomes.fingerprint(tool, args)}
    save()


def set_plan(steps):
    """steps: list of {"step": text, "status": "todo|doing|done|failed"}"""
    if not current:
        return
    current["plan"] = steps
    save()
    events.emit("plan", plan=steps, request=current["request"])


def finish(status, reply=""):
    global current
    if not current:
        return
    with _lock:
        current["status"], current["reply"] = status, reply
        current["ended"] = datetime.datetime.now().isoformat(timespec="seconds")
        from core import memory
        if not memory.looks_sensitive(current["request"]):       # a password he said is not kept in a file
            _write(os.path.join(HISTORY, current["id"] + ".json"), current)
        try:
            os.remove(CURRENT)
        except FileNotFoundError:
            pass
        current = None
    events.emit("plan_done", status=status)


def interrupted_task():
    """The task that was running when Jarvis last stopped unexpectedly, or None."""
    try:
        with open(CURRENT, encoding="utf-8") as f:
            t = json.load(f)
    except (FileNotFoundError, ValueError):
        return None
    if t.get("status") != "running":
        return None
    try:
        age = (datetime.datetime.now() - datetime.datetime.fromisoformat(t.get("started", ""))).total_seconds()
    except ValueError:
        age = 0
    # never offer to repeat a shutdown/restart (it is usually what stopped Jarvis), or a task from long ago
    if age > 6 * 3600 or _POWER.search(t.get("request", "")):
        _drop(t)
        return None
    return t


_POWER = re.compile(r"(?i)\b(shut ?down|turn off|power off|restart|reboot|log ?off|sign out|hibernate|sleep)\b"
                    r"|اطفي|طفي|أطفئ|اطفئ|إعادة تشغيل|ريستارت")


def _drop(t):
    t["status"] = "abandoned"
    try:
        from core import memory
        if not memory.looks_sensitive(t.get("request", "")):
            _write(os.path.join(HISTORY, t["id"] + ".json"), t)
        os.remove(CURRENT)
    except OSError:
        pass


def discard_interrupted():
    t = interrupted_task()
    if t:
        _drop(t)


def recent(n=5):
    try:
        names = sorted(os.listdir(HISTORY))[-n:]
    except FileNotFoundError:
        return []
    out = []
    for name in names:
        try:
            with open(os.path.join(HISTORY, name), encoding="utf-8") as f:
                t = json.load(f)
            out.append({k: t.get(k) for k in ("id", "request", "status", "reply", "plan")})
        except Exception:
            pass
    return out
