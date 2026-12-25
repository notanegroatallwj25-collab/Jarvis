"""Writes every action to logs\\actions.log with a timestamp."""
import os, datetime, threading
from core.config import ROOT

LOG_DIR = os.path.join(ROOT, "logs")
os.makedirs(LOG_DIR, exist_ok=True)
_lock = threading.Lock()

def log_action(kind, detail):
    from core import vault
    detail = vault.redact(str(detail)).replace("\n", " ")[:500]
    line = f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} | {kind} | {detail}\n"
    with _lock:
        with open(os.path.join(LOG_DIR, "actions.log"), "a", encoding="utf-8") as f:
            f.write(line)