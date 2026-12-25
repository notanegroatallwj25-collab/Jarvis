"""Microphone privacy: one switch for the microphone that every control uses (window button, tray, phone, a hotkey,
voice/chat), automatic mute while Windows is locked, and keeping his words out of the log files.

When the microphone is off, sound is not even cut into sentences (nothing is recognized, nothing is kept). Turning it
back on cannot be done by voice (it is not listening): use the window, the tray, the phone page or the hotkey.
  privacy.mute_when_locked   true = the microphone is off while the PC is locked, back on when you unlock
  privacy.log_speech         false = what you say is not written into logs\\console-*.log ("[speech]" instead)
  audio.mic_hotkey           a key that turns the microphone on/off from anywhere (e.g. pause, f9; empty = none)"""
import ctypes, threading, time
from core import config, events
from core.logger import log_action

_by_lock = False
_started = False


def mic_on():
    from core import voice
    return not voice.muted


def set_mic(on, by="you"):
    """The one switch. Returns the new state (True = listening)."""
    from core import voice
    on = bool(on)
    if voice.muted == (not on):
        return on
    voice.muted = not on
    log_action("MIC", f"microphone {'ON' if on else 'OFF'} ({by})")
    events.emit("mic", on=on, by=by)
    return on


def locked():
    """True while the Windows lock screen is shown (the input desktop is not the user's)."""
    try:
        u = ctypes.windll.user32
        h = u.OpenInputDesktop(0, False, 0x0100)          # DESKTOP_SWITCHDESKTOP
        if not h:
            return True
        name = ctypes.create_unicode_buffer(64)
        u.GetUserObjectInformationW(h, 2, name, ctypes.sizeof(name), None)   # UOI_NAME
        u.CloseDesktop(h)
        return name.value.lower() != "default"
    except Exception:
        return False


def log_speech():
    return bool(config.get("privacy.log_speech", True))


def spoken(text):
    """What may be written in the log for something he said."""
    return text if log_speech() else "[speech]"


def tick(is_locked=None):
    """One check of the lock-screen rule (the loop calls this every second)."""
    global _by_lock
    if not config.get("privacy.mute_when_locked", False):
        if _by_lock:                                       # the setting was turned off while locked
            _by_lock = False
            set_mic(True, "lock rule off")
        return
    lk = locked() if is_locked is None else is_locked
    if lk and mic_on():
        _by_lock = True
        set_mic(False, "PC locked")
    elif not lk and _by_lock:
        _by_lock = False
        set_mic(True, "PC unlocked")


capturing = threading.Event()          # the Settings page is waiting for a new key: the current one does nothing


def _hotkey():
    k = str(config.get("audio.mic_hotkey", "") or "").strip().lower()
    if not k:
        return None
    from core import voice
    try:
        return voice.VK[k] if k in voice.VK else None
    except Exception:
        return None


def start():
    global _started
    if _started:
        return
    _started = True

    def loop():
        get = ctypes.windll.user32.GetAsyncKeyState
        was_down = False
        n = 0
        while True:
            try:
                vk = _hotkey()
                down = bool(vk and get(vk) & 0x8000)
                if down and not was_down and not capturing.is_set():
                    set_mic(not mic_on(), "hotkey")
                was_down = down
                n += 1
                if n % 25 == 0:                            # the lock check once a second
                    tick()
            except Exception:
                pass
            time.sleep(0.04)
    threading.Thread(target=loop, daemon=True, name="privacy").start()
