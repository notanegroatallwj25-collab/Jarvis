"""Daily self-test: checks the parts Jarvis depends on and tells him when something is wrong.

Each check gives (name, status, detail) with status ok / warn / fail. The daily run (health.time, or at start when
the last one is older than a day) also asks one AI brain a tiny question; a quick run skips that. Results are kept in
data\\maintenance_state.json; problems are spoken + tray + phone push (if on), once per run, never with secrets."""
import datetime, os, re, shutil, sqlite3, threading, time
from contextlib import closing
from core import config
from core.config import ROOT


def _c_config():
    import yaml
    yaml.safe_load(open(os.path.join(ROOT, "config.yaml"), encoding="utf-8-sig"))
    return "ok", "config.yaml reads fine"


def _c_databases():
    bad, n = [], 0
    for name in ("memory.db", "secretary.db", "life.db"):
        p = os.path.join(ROOT, "data", name)
        if not os.path.exists(p):
            continue
        n += 1
        with closing(sqlite3.connect(p, timeout=10)) as c:
            r = c.execute("PRAGMA quick_check").fetchone()[0]
        if r != "ok":
            bad.append(f"{name}: {r[:60]}")
    return ("fail", "damaged: " + "; ".join(bad) + " (restore it from a backup)") if bad else ("ok", f"{n} databases intact")


def _c_keys():
    from core import vault
    if not vault.exists():
        return "warn", "API keys are plain text in .env (python jarvis.py --encrypt-keys)"
    try:
        n = len(vault.read())
    except Exception:
        return "fail", "the encrypted keys cannot be opened on this Windows account"
    brains = [k for k in ("GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY") if os.environ.get(k)]
    return ("ok" if brains else "fail"), f"{n} keys encrypted, {len(brains)} main brain keys loaded"


def _c_disk():
    free = shutil.disk_usage(ROOT).free / 2 ** 30
    return ("fail" if free < 1 else "warn" if free < 5 else "ok"), f"{free:.1f} GB free on the Jarvis drive"


def _c_internet():
    import requests
    try:
        r = requests.get("https://www.google.com/generate_204", timeout=8)
        return ("ok" if r.status_code in (204, 200) else "warn"), "internet reachable"
    except Exception as e:
        return "fail", f"no internet ({e.__class__.__name__}): brains, weather, football and the monitor need it"


def _c_brain():
    from core import llm
    t = time.time()
    out = llm.chat([{"role": "user", "content": "Reply with the single word OK."}], tier="fast", hedge=False)
    msg, model = (out[0], out[1]) if isinstance(out, tuple) else (out, "")
    ok = bool(re.search(r"\bok(?:ay)?\b", str((msg or {}).get("content", "")).lower()))
    if not ok:
        return "warn", "the brain answered strangely"
    return "ok", f"{model or 'a brain'} answered in {time.time() - t:.1f}s"


def _c_microphone():
    import sounddevice as sd
    dev = config.get("audio.mic_device", None)
    info = sd.query_devices(dev if dev not in (None, "") else None, "input")
    return "ok", f"microphone: {info['name'][:40]}"


def _c_whisper():
    from faster_whisper.utils import download_model
    name = config.get("audio.whisper_model_gpu", "large-v3-turbo")
    download_model(name, local_files_only=True)
    return "ok", f"speech model {name} is on this PC"


def _c_backup():
    from core import backup
    st = backup.state()
    if not config.get("backup.enabled", True):
        return "warn", "automatic backups are off"
    if st.get("last_backup_error"):
        return "fail", "last backup failed: " + st["last_backup_error"][:100]
    left_out = st.get("last_backup_skipped") or []
    if left_out:
        return "fail", f"the last backup is not complete, missing: {', '.join(left_out[:4])}"
    age = (time.time() - float(st.get("last_backup") or 0)) / 3600
    if not st.get("last_backup"):
        return "warn", "no backup yet"
    return ("ok" if age < 50 else "warn"), f"last backup {age:.0f} h ago, {len(backup.backups())} kept"


def _c_monitor():
    from core import watcher
    rs = watcher.rules()
    bad = [r["name"] for r in rs if (r.get("state") or {}).get("fails", 0) >= 3]
    return ("warn" if bad else "ok"), (f"{len(rs)} watches" + (f", failing: {', '.join(bad[:3])}" if bad else ""))


def _c_logs():
    d = os.path.join(ROOT, "logs")
    mb = sum(os.path.getsize(os.path.join(d, f)) for f in os.listdir(d) if os.path.isfile(os.path.join(d, f))) / 2 ** 20 \
        if os.path.isdir(d) else 0
    return ("warn" if mb > 500 else "ok"), f"logs {mb:.0f} MB"


def _c_background():
    names = {t.name for t in threading.enumerate()}
    if not getattr(_c_background, "running_jarvis", False):
        return "ok", "not checked (Jarvis is not running in this process)"
    missing = [n for n in ("monitor", "maintenance") if n not in names]
    return ("warn" if missing else "ok"), ("background parts running" if not missing else
                                           "not running: " + ", ".join(missing))


CHECKS = [("settings", _c_config), ("databases", _c_databases), ("keys", _c_keys), ("disk", _c_disk),
          ("internet", _c_internet), ("microphone", _c_microphone), ("speech model", _c_whisper),
          ("backups", _c_backup), ("monitor", _c_monitor), ("logs", _c_logs), ("background", _c_background)]


def run(full=False, checks=None):
    """[(name, status, detail)]. A check that crashes counts as failed, with its error."""
    out = []
    for name, fn in (checks or CHECKS) + ([("brain", _c_brain)] if full and checks is None else []):
        try:
            status, detail = fn()
        except Exception as e:
            status, detail = "fail", f"{e.__class__.__name__}: {str(e)[:120]}"
        out.append((name, status, detail))
    return out


def summary(results):
    bad = [r for r in results if r[1] == "fail"]
    warn = [r for r in results if r[1] == "warn"]
    head = "All checks passed" if not bad and not warn else \
        f"{len(bad)} problem(s), {len(warn)} warning(s)"
    return head + ". " + " ".join(f"{n}: {d}." for n, s, d in bad + warn)


def due(now=None):
    if not config.get("health.enabled", True):
        return False
    from core import backup
    now = datetime.datetime.fromtimestamp(now or time.time())
    last = float(backup.state().get("last_health") or 0)
    at = str(config.get("health.time", "10:00"))
    h, m = (int(x) for x in at.split(":"))
    today_at = now.replace(hour=h, minute=m, second=0, microsecond=0)
    return (now >= today_at and last < today_at.timestamp()) or now.timestamp() - last > 26 * 3600


def run_daily(deliver=None):
    from core import backup, events, push
    res = run(full=True)
    backup._state_set(last_health=time.time(), last_health_results=res)
    bad = [r for r in res if r[1] == "fail"]
    if bad:
        text = "Sir, the daily check found a problem: " + "; ".join(f"{n}: {d}" for n, _, d in bad[:3]) + "."
        (deliver or (lambda t: events.notify("system", t, title="Jarvis daily check")))(text)
    return res
