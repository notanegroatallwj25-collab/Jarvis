"""Writes every action to logs\\actions.log with a timestamp."""
import os, datetime, threading
from core.config import ROOT

LOG_DIR = os.path.join(ROOT, "logs")
os.makedirs(LOG_DIR, exist_ok=True)
_lock = threading.Lock()

MOST = 8_000_000          # then a new file is started; the last three old ones stay


def _rotate():
    path = os.path.join(LOG_DIR, "actions.log")
    try:
        if os.path.getsize(path) < MOST:
            return
        for n in (2, 1):
            if os.path.exists(f"{path}.{n}"):
                os.replace(f"{path}.{n}", f"{path}.{n + 1}")
        os.replace(path, path + ".1")
    except OSError:
        pass                  # another program reads it right now: next time


def log_action(kind, detail):
    from core import redact, vault
    detail = redact.clean(vault.redact(str(detail))[:3000]).replace("\n", " ")[:500]
    line = f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} | {kind} | {detail}\n"
    with _lock:
        _rotate()
        with open(os.path.join(LOG_DIR, "actions.log"), "a", encoding="utf-8") as f:
            f.write(line)