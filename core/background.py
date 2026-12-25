"""One switch for ALL scheduled background activity: workflows on a schedule, the morning briefing, reminders,
PC health alerts and the file index. While paused nothing of that runs; reminders wait and are said after resume.
The switch is saved (data\\background_state.json), so it stays paused after a restart."""
import datetime, json, os, threading
from core import events
from core.config import ROOT
from core.logger import log_action

STATE = os.path.join(ROOT, "data", "background_state.json")
_lock = threading.Lock()


def _read():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return {"paused": False}


def is_paused():
    return bool(_read().get("paused"))


def set_paused(paused, by="you"):
    with _lock:
        s = {"paused": bool(paused), "since": datetime.datetime.now().isoformat(timespec="seconds"), "by": by}
        os.makedirs(os.path.dirname(STATE), exist_ok=True)
        tmp = STATE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(s, f)
        __import__('core.tasks', fromlist=['x']).replace_retry(tmp, STATE)
    log_action("BACKGROUND", ("paused" if paused else "resumed") + f" by {by}")
    events.emit("background", paused=bool(paused))
    return s


def status_text():
    s = _read()
    if s.get("paused"):
        return f"Background activity is PAUSED (since {s.get('since', '?')[:16].replace('T', ' ')})."
    return "Background activity is running."
