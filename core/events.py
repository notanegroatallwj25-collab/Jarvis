"""Shared message board. Parts of Jarvis announce what they do; the GUI listens."""
import queue, threading

alerts = queue.Queue()   # text Jarvis should say out loud as soon as he is free
typed = queue.Queue()    # text you typed in the GUI
gui_active = False       # True when the window is open
gui_hide = None          # set by the window: hide the main window (keeps the orb and tray)
task_text = ""           # the request being worked on
looked_at = ""           # the request in which he last took a screenshot (chess: no positions guessed from it)
gui_clicker = None       # set by the window: gui_clicker(screen_x, screen_y, right, double) -> True if it clicked
gui_window = None        # set by the window: gui_window(action, page) -> result text (show / hide / a page)
_subscribers = []

def subscribe(func):
    """func(kind, data) is called for every event."""
    _subscribers.append(func)

def emit(kind, **data):
    for func in list(_subscribers):
        try:
            func(kind, data)
        except Exception:
            pass

KINDS = ("reminders", "prayer", "briefing", "jobs", "minecraft", "system", "football", "watch")


def _quiet_now(kind):
    """Inside notifications.quiet_hours (e.g. '23:00-07:00'), except the kinds in notifications.always_speak."""
    from core import config
    import datetime
    span = str(config.get("notifications.quiet_hours", "") or "").strip()
    if not span or "-" not in span:
        return False
    if kind in str(config.get("notifications.always_speak", "prayer")).lower():
        return False
    try:
        a, b = [datetime.datetime.strptime(x.strip(), "%H:%M").time() for x in span.split("-", 1)]
    except ValueError:
        return False
    now = datetime.datetime.now().time()
    return (a <= now < b) if a <= b else (now >= a or now < b)


held = 0                 # notices shown silently while a mood keeps things quiet (told when he leaves the mood)


def notify(kind, text, title=None):
    """A background notice (reminder, prayer, job finished...). Spoken if notifications.speak_<kind> is on and it is
    not quiet hours; always shown in the chat and as a tray notification. Returns True if it will be spoken."""
    global held
    from core import config
    speak = bool(config.get(f"notifications.speak_{kind}", True)) and not _quiet_now(kind)
    if speak:
        alerts.put(text)
    else:
        emit("said", text=text, silent=True)
    if config.get("notifications.calm", False) and not speak:       # Night, Studying: only in the chat, no pop-up, no phone sound
        held += 1
        from core.logger import log_action
        log_action("NOTICE_QUIET", f"{kind}: {text[:120]}")
        return False
    emit("toast", title=title or "Jarvis", text=text)
    try:                                       # also to his phone (ntfy), for the kinds he chose
        if kind in (config.get("phone.push.kinds", []) or []):
            from core import push
            threading.Thread(target=push.send, args=(title or "Jarvis", text, 4 if kind in ("system", "prayer") else 3),
                             daemon=True).start()
    except Exception:
        pass
    return speak
