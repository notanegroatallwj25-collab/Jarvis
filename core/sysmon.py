"""Live PC numbers for the System page: CPU, RAM, disks, network, GPU, processes, uptime, battery.

A sampler thread measures once a second and keeps the last few minutes; the window only reads them, so the
window never waits for a measurement. The sampler runs while someone looks (the page asks with touch()) and
stops by itself 30 seconds after the page is closed, so it costs nothing in the background.
CPU temperature: Windows does not give it to normal programs on most PCs, so it is shown as not available
instead of a made-up number. GPU temperature comes from the NVIDIA driver (nvidia-smi) when there is one."""
import collections, subprocess, threading, time
import psutil

HISTORY = 180                          # samples kept (3 minutes at 1 per second)
_lock = threading.Lock()
_last_touch = 0.0
_thread = None
data = {k: collections.deque(maxlen=HISTORY) for k in ("cpu", "ram", "up", "down", "read", "write", "gpu", "gpu_temp")}
info = {"processes": [], "disks": [], "gpu_name": None, "cores": []}


def gpu():
    """(temperature C, load %, name) from nvidia-smi, or None."""
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=temperature.gpu,utilization.gpu,name",
                              "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=3,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.strip().splitlines()[0]
        t, load, name = [x.strip() for x in out.split(",", 2)]
        return float(t), float(load), name
    except Exception:
        return None


def disks():
    out = []
    for p in psutil.disk_partitions(all=False):
        if "cdrom" in p.opts or not p.fstype:
            continue
        try:
            u = psutil.disk_usage(p.mountpoint)
        except OSError:
            continue
        out.append({"drive": p.device.rstrip("\\"), "used_gb": u.used / 1e9, "total_gb": u.total / 1e9, "percent": u.percent})
    return out


def top_processes(n=8):
    """Biggest processes by CPU (then memory). Needs two looks, so it uses the counters from the last call."""
    procs = []
    cores = psutil.cpu_count() or 1
    for p in psutil.process_iter(["name", "memory_info"]):
        try:
            c = p.cpu_percent(None) / cores
            procs.append((c, (p.info["memory_info"].rss if p.info["memory_info"] else 0), p.info["name"] or "?", p.pid))
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    procs = [x for x in procs if x[2] not in ("System Idle Process", "Idle")]
    procs.sort(key=lambda x: (-x[0], -x[1]))
    return [{"name": name, "pid": pid, "cpu": round(c, 1), "ram_mb": round(m / 1e6)} for c, m, name, pid in procs[:n]]


def uptime():
    s = int(time.time() - psutil.boot_time())
    d, s = divmod(s, 86400); h, s = divmod(s, 3600); m = s // 60
    return (f"{d} d " if d else "") + f"{h} h {m} min"


def battery():
    b = psutil.sensors_battery()
    if not b:
        return None
    return {"percent": round(b.percent), "plugged": b.power_plugged,
            "left_min": None if b.secsleft in (psutil.POWER_TIME_UNLIMITED, psutil.POWER_TIME_UNKNOWN) else b.secsleft // 60}


def _loop():
    psutil.cpu_percent(None)
    net, io, t_prev = psutil.net_io_counters(), psutil.disk_io_counters(), time.time()
    top_processes()                                       # first look primes the per-process counters
    tick = 0
    while time.time() - _last_touch < 30:
        time.sleep(1.0)
        now = time.time(); dt = max(now - t_prev, 0.001); t_prev = now
        n2, io2 = psutil.net_io_counters(), psutil.disk_io_counters()
        with _lock:
            data["cpu"].append(psutil.cpu_percent(None))
            data["ram"].append(psutil.virtual_memory().percent)
            data["up"].append((n2.bytes_sent - net.bytes_sent) / dt / 1e3)        # KB/s
            data["down"].append((n2.bytes_recv - net.bytes_recv) / dt / 1e3)
            if io and io2:
                data["read"].append((io2.read_bytes - io.read_bytes) / dt / 1e6)  # MB/s
                data["write"].append((io2.write_bytes - io.write_bytes) / dt / 1e6)
            info["cores"] = psutil.cpu_percent(None, percpu=True)
        net, io = n2, io2
        if tick % 3 == 0:                                 # slower things every 3 seconds
            g = gpu()
            procs, dk = top_processes(), disks()
            with _lock:
                if g:
                    data["gpu_temp"].append(g[0]); data["gpu"].append(g[1]); info["gpu_name"] = g[2]
                info["processes"], info["disks"] = procs, dk
        tick += 1


def touch():
    """The page is visible: keep (or start) sampling."""
    global _last_touch, _thread
    _last_touch = time.time()
    if _thread is None or not _thread.is_alive():
        _thread = threading.Thread(target=_loop, daemon=True, name="sysmon")
        _thread.start()


def snapshot():
    with _lock:
        return {k: list(v) for k, v in data.items()}, dict(info)
