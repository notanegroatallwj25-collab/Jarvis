"""PC status, time, reminders, media keys, lock, plus the background monitor."""
import datetime, shutil, subprocess, threading, time
import psutil, pyautogui
from core import config, events, voice
from core.permissions import CONFIRM
from core.tool_registry import tool

S = lambda d: {"type": "string", "description": d}

def gpu_info():
    """(temperature C, load %, used MB, total MB) from nvidia-smi, or None. Newer drivers print decimals."""
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=temperature.gpu,utilization.gpu,memory.used,memory.total",
                              "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5,
                             creationflags=subprocess.CREATE_NO_WINDOW).stdout
        return tuple(round(float(x)) for x in out.strip().splitlines()[0].split(","))
    except Exception:
        return None


def gpu_temp():
    g = gpu_info()
    return g[0] if g else None


@tool("system_status", "Get CPU, RAM, GPU (temperature, load, video memory) and free disk space.")
def system_status():
    free = shutil.disk_usage("C:/").free / 1e9
    g = gpu_info()
    gpu = f"GPU {g[0]} C, load {g[1]}%, video memory {g[2] / 1024:.1f} of {g[3] / 1024:.1f} GB" if g else "GPU not readable"
    from core import sysmon
    n1 = psutil.net_io_counters()
    cpu = psutil.cpu_percent(interval=0.5)
    n2 = psutil.net_io_counters()
    drives = ", ".join(f"{d['drive']} {d['total_gb'] - d['used_gb']:.0f} GB free of {d['total_gb']:.0f}" for d in sysmon.disks())
    b = sysmon.battery()
    return (f"CPU {cpu}%, RAM {psutil.virtual_memory().percent}%, {gpu}, drives: {drives}. "
            f"Network now: down {(n2.bytes_recv - n1.bytes_recv) / 500:.0f} KB/s, up {(n2.bytes_sent - n1.bytes_sent) / 500:.0f} KB/s. "
            f"Up for {sysmon.uptime()}. " + (f"Battery {b['percent']}%{' charging' if b['plugged'] else ''}. " if b else "")
            + "Live graphs: the System page in the window.")

@tool("top_processes", "List the 5 programs using the most memory.")
def top_processes():
    procs = sorted(psutil.process_iter(["name", "memory_info"]),
                   key=lambda p: p.info["memory_info"].rss if p.info["memory_info"] else 0, reverse=True)[:5]
    return ", ".join(f"{p.info['name']} {p.info['memory_info'].rss / 1e6:.0f} MB" for p in procs)

@tool("get_datetime", "Get the exact current date and time (you already know it from your instructions; only for long tasks).")
def get_datetime():
    return datetime.datetime.now().strftime("%A, %B %d %Y, %I:%M %p")

@tool("media_control", "Control music and volume.",
      {"action": {"type": "string", "enum": ["play_pause", "next", "previous", "volume_up", "volume_down", "mute"]}},
      quick=lambda a, r, lang: ("تم." if lang == "ar" else {"volume_up": "Volume up, sir.", "volume_down": "Volume down, sir.",
                                "mute": "Muted, sir.", "next": "Next track, sir.", "previous": "Previous track, sir.",
                                "play_pause": "Done, sir."}.get(a.get("action"), "Done, sir.")))
def media_control(action):
    keys = {"play_pause": "playpause", "next": "nexttrack", "previous": "prevtrack",
            "volume_up": "volumeup", "volume_down": "volumedown", "mute": "volumemute"}
    pyautogui.press(keys[action], presses=5 if "volume_" in action else 1)
    return f"Did {action}."

@tool("lock_pc", "Lock the computer.", risk=CONFIRM, describe=lambda a: "lock your PC")
def lock_pc():
    subprocess.Popen("rundll32.exe user32.dll,LockWorkStation")
    return "PC locked."

@tool("ask_permission", "Ask the user out loud before publishing, posting, sending, submitting, buying or anything hard to undo.",
      {"action": S("what you are about to do, e.g. 'publish the video publicly'")})
def ask_permission(action):
    from core import permissions
    ok = permissions.check("ask_permission", permissions.CONFIRM, action)
    return "User said YES. Go ahead." if ok else "User said NO. Do NOT do it. Stop and tell him."

def start_monitor():
    """Background thread: warns about a hot GPU or a full disk."""
    def loop():
        last = {}
        while True:
            from core import background
            if background.is_paused():
                time.sleep(60); continue
            t = gpu_temp()
            if t and t >= config.get("monitor.gpu_temp_alert_c", 85) and time.time() - last.get("gpu", 0) > 600:
                events.notify("system", f"Sir, your GPU is running hot at {t} degrees.", "System"); last["gpu"] = time.time()
            free = shutil.disk_usage("C:/").free / 1e9
            if free < config.get("monitor.disk_alert_gb", 10) and time.time() - last.get("disk", 0) > 3600:
                events.notify("system", f"Sir, drive C is almost full, only {free:.0f} gigabytes left.", "System"); last["disk"] = time.time()
            time.sleep(60)
    threading.Thread(target=loop, daemon=True).start()