"""Phone push notifications through ntfy (free; the ntfy app on Android/iPhone). OFF until he turns it on.

On: phone.push.enabled true. The topic is a long random name made by Jarvis and stored ENCRYPTED in the key vault
(JARVIS_PUSH_TOPIC): whoever knows it can read the notices, so it is never printed in logs. ntfy.sh is a public
server: only short notices are sent (what changed), never keys, files or the chat. Subscribe in the ntfy app with
the topic shown once by  python jarvis.py --push-setup ."""
import os, secrets, threading, time
from core import config

_last = {}
_lock = threading.Lock()


def enabled():
    return bool(config.get("phone.push.enabled", False)) and bool(os.environ.get("JARVIS_PUSH_TOPIC"))


def server():
    return str(config.get("phone.push.server", "https://ntfy.sh")).rstrip("/")


def make_topic():
    """A new random topic, saved encrypted (needs the key vault)."""
    from core import vault
    topic = "jarvis-" + secrets.token_urlsafe(18).replace("_", "x").replace("-", "y").lower()
    vault.set_secret("JARVIS_PUSH_TOPIC", topic)
    os.environ["JARVIS_PUSH_TOPIC"] = topic
    return topic


def _header(s):
    """Arabic or other non-ASCII titles: RFC 2047, which ntfy understands."""
    if s.isascii():
        return s
    import base64
    return "=?UTF-8?B?" + base64.b64encode(s.encode("utf-8")).decode() + "?="


def send(title, text, priority=3, post=None):
    """True if the phone was notified. Same text twice within 10 minutes is sent once."""
    if not enabled():
        return False
    key = (title, text)
    with _lock:
        if time.time() - _last.get(key, 0) < 600:
            return False
        _last[key] = time.time()
    from core import vault
    body = vault.redact(str(text))[:400]
    try:
        if post is None:
            import requests
            post = requests.post
        r = post(f"{server()}/{os.environ['JARVIS_PUSH_TOPIC']}", data=body.encode("utf-8"),
                 headers={"Title": _header(vault.redact(str(title))[:80]), "Priority": str(int(priority)),
                          "Tags": "robot"}, timeout=10)
        return 200 <= getattr(r, "status_code", 0) < 300
    except Exception as e:
        print("   [push] phone not notified:", e.__class__.__name__)
        return False
