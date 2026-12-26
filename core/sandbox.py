"""Run Python code that the AI wrote, in a separate process with limits.

What the sandbox enforces
  - Windows Job Object (enforced by Windows itself): the code cannot start other programs,
    memory is capped (1 GB by default), and everything is killed when the time limit ends.
  - Python audit hook: no writing, deleting or renaming outside its own folder; no network unless allowed;
    no registry, no ctypes, no reading Jarvis's own folder (so .env and your tokens stay out of reach).
  - A clean environment: no API keys or other secrets are passed to the child process.

Honest limit: this stops mistakes and casual misbehaviour. It is NOT a security boundary against code that is
written specifically to escape it. That is why running code still needs your approval."""
import ast, datetime, os, shutil, subprocess, sys, tempfile, textwrap, threading, time
from core.config import ROOT, get

WORKSPACE = os.path.join(ROOT, "workspace")

HOOK = r'''
import os, sys, runpy, site
for _d in sys.argv[6].split("|"):
    if _d:
        site.addsitedir(_d)               # the jarvis-env packages (numpy, docx, ...)
_ROOT = os.path.normcase(os.path.realpath(sys.argv[1]))
_NET = sys.argv[2] == "1"
_SCRIPT = sys.argv[3]
_JARVIS = os.path.normcase(os.path.realpath(sys.argv[4]))
_READ = [os.path.normcase(os.path.realpath(p)) for p in sys.argv[5].split("|") if p]
_READ += [os.path.normcase(os.path.realpath(p)) for p in [sys.prefix, sys.base_prefix, sys.exec_prefix] + sys.path if p]
_WS = os.path.normcase(os.path.realpath(os.path.join(sys.argv[4], "workspace")))
def _inside(p, root):
    return p == root or p.startswith(root.rstrip("\\/") + os.sep)
def _path(x):
    try:
        return os.path.normcase(os.path.realpath(os.fsdecode(x)))
    except Exception:
        return None
_BLOCK = ("subprocess.", "os.system", "os.exec", "os.spawn", "os.posix_spawn", "os.startfile", "winreg.",
          "_winapi.CreateProcess", "os.kill", "msvcrt.")
_DLL_OK = ("kernel32", "kernel32.dll")
_FILES = ("os.remove", "os.unlink", "os.rmdir", "os.rename", "os.replace", "shutil.rmtree", "shutil.move",
          "shutil.copyfile", "shutil.copytree", "os.mkdir", "os.chmod", "os.truncate", "os.link", "os.symlink")
_NETEV = ("socket.connect", "socket.getaddrinfo", "socket.sendto", "socket.bind", "socket.gethostbyname",
          "urllib.Request", "http.client.connect")
def _hook(event, args):
    if event == "open":
        p = _path(args[0]) if args and not isinstance(args[0], int) else None
        if p is None:
            return
        mode = args[1] if len(args) > 1 and isinstance(args[1], str) else "r"
        flags = args[2] if len(args) > 2 and isinstance(args[2], int) else 0
        writing = any(c in mode for c in "wax+") or (flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC))
        if writing and not _inside(p, _ROOT):
            raise PermissionError(f"sandbox: writing outside the sandbox folder is blocked: {p}")
        if _inside(p, _JARVIS) and not _inside(p, _WS) and not any(_inside(p, r) for r in _READ if not _inside(r, _JARVIS)):
            if not _inside(p, _ROOT):
                raise PermissionError("sandbox: Jarvis's own files are off limits")
        if not writing and not _inside(p, _ROOT) and not any(_inside(p, r) for r in _READ):
            raise PermissionError(f"sandbox: reading outside the allowed folders is blocked: {p}")
    elif event == "ctypes.dlopen":
        name = str(args[0] if args else "")
        p = _path(name) if os.sep in name or "/" in name else None
        if name.lower() not in _DLL_OK and not (p and any(_inside(p, r) for r in _READ)):
            raise PermissionError(f"sandbox: loading the system library {name} is blocked")
    elif event.startswith(_BLOCK):
        raise PermissionError(f"sandbox: {event} is blocked")
    elif event in _FILES:
        for a in args:
            if isinstance(a, (str, bytes, os.PathLike)):
                p = _path(a)
                if p and not _inside(p, _ROOT):
                    raise PermissionError(f"sandbox: {event} outside the sandbox folder is blocked")
    elif event in _NETEV and not _NET:
        raise PermissionError("sandbox: network access is blocked (ask for permission to allow it)")
sys.addaudithook(_hook)
sys.argv = [_SCRIPT] + sys.argv[7:]
sys.path.insert(0, os.path.dirname(_SCRIPT))
os.chdir(_ROOT)
runpy.run_path(_SCRIPT, run_name="__main__")
'''


def _job_object(proc, memory_mb):
    """Put the process in a Windows Job Object: memory cap, no child processes, killed with the job."""
    try:
        import win32api, win32con, win32job
        job = win32job.CreateJobObject(None, "")
        info = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
        info["BasicLimitInformation"]["LimitFlags"] = (win32job.JOB_OBJECT_LIMIT_PROCESS_MEMORY
                                                       | win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
                                                       | win32job.JOB_OBJECT_LIMIT_ACTIVE_PROCESS)
        info["BasicLimitInformation"]["ActiveProcessLimit"] = 1
        info["ProcessMemoryLimit"] = memory_mb * 1024 * 1024
        win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, info)
        handle = win32api.OpenProcess(win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE, False, proc.pid)
        win32job.AssignProcessToJobObject(job, handle)
        return job
    except Exception as e:
        print("   [sandbox: Job Object not applied]", e)
        return None


def new_folder(project=None):
    name = project or datetime.datetime.now().strftime("run-%Y%m%d-%H%M%S-%f")
    folder = os.path.join(WORKSPACE, "sandbox" if not project else "", "".join(c for c in name if c.isalnum() or c in "-_ "))
    os.makedirs(folder, exist_ok=True)
    return folder


def _clean_env(folder):
    keep = ("SYSTEMROOT", "WINDIR", "PATHEXT", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "COMSPEC")
    env = {k: v for k, v in os.environ.items() if k.upper() in keep}
    env.update({"PATH": os.path.dirname(getattr(sys, "_base_executable", None) or sys.executable), "TEMP": folder, "TMP": folder, "HOME": folder,
                "USERPROFILE": folder, "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1",
                "MPLBACKEND": "Agg"})
    return env


def run(script_path, folder, timeout=30, allow_network=False, args=(), memory_mb=1024, cancel=None):
    """Run a .py file in the sandbox. Returns dict(ok, returncode, stdout, stderr, seconds, timed_out, files)."""
    hook_dir = tempfile.mkdtemp(prefix="jarvis_hook_")       # its own copy: two runs at once shared one file, and one could
    hook_file = os.path.join(hook_dir, "jarvis_sandbox_hook.py")   # read it half written and "succeed" without running anything
    with open(hook_file, "w", encoding="utf-8") as f:
        f.write(HOOK)
    read_dirs = "|".join(p for p in (get("allowed_folders", []) or []) if not os.path.normcase(p).startswith(os.path.normcase(ROOT)))
    before = set(os.listdir(folder))
    import site
    site_dirs = "|".join(p for p in site.getsitepackages() if os.path.isdir(p))
    # the real python.exe: the venv launcher would start a second process, which the Job Object forbids
    exe = getattr(sys, "_base_executable", None) or sys.executable
    cmd = [exe, "-I", "-X", "utf8", hook_file, folder, "1" if allow_network else "0",
           os.path.abspath(script_path), ROOT, read_dirs, site_dirs, *map(str, args)]
    start = time.time()
    proc = subprocess.Popen(cmd, cwd=folder, env=_clean_env(folder), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    job = _job_object(proc, memory_mb)
    timed_out = False
    # read while it runs: a program that prints more than a few thousand letters waited for ever to get rid of them, and was called "too slow"
    got = {"out": bytearray(), "err": bytearray()}

    def drain(pipe, into):
        for piece in iter(lambda: pipe.read1(65536), b""):
            into += piece
            if len(into) > 2_000_000:                        # only the end is shown: endless output does not fill the memory
                del into[:-1_000_000]
    readers = [threading.Thread(target=drain, args=a, daemon=True) for a in ((proc.stdout, got["out"]), (proc.stderr, got["err"]))]
    for r in readers:
        r.start()
    while proc.poll() is None:
        if time.time() - start > timeout or (cancel is not None and cancel.is_set()):
            timed_out = time.time() - start > timeout
            proc.kill()
            break
        time.sleep(0.05)
    proc.wait()
    for r in readers:
        r.join(5)
    out, err = bytes(got["out"]), bytes(got["err"])
    if job is not None:
        try:
            import win32api
            win32api.CloseHandle(job)
        except Exception:
            pass
    shutil.rmtree(hook_dir, ignore_errors=True)
    after = set(os.listdir(folder))
    return {"ok": proc.returncode == 0 and not timed_out, "returncode": proc.returncode,
            "stdout": out.decode("utf-8", "replace")[-6000:], "stderr": _short_trace(err.decode("utf-8", "replace")),
            "seconds": round(time.time() - start, 2), "timed_out": timed_out, "files": sorted(after - before)}


def _short_trace(err):
    """Drop the sandbox's own lines from a traceback so the error points at the real code."""
    lines = [l for l in err.splitlines() if "jarvis_sandbox_hook.py" not in l and "runpy.py" not in l
             and "<frozen runpy>" not in l]
    return "\n".join(lines)[-4000:]


def run_code(code, timeout=30, allow_network=False, folder=None, filename="main.py", cancel=None):
    folder = folder or new_folder()
    path = os.path.join(folder, filename)
    with open(path, "w", encoding="utf-8") as f:
        f.write(code)
    result = run(path, folder, timeout, allow_network, cancel=cancel)
    result["folder"] = folder
    return result


def describe_result(r):
    parts = [f"{'Success' if r['ok'] else 'FAILED'} (exit code {r['returncode']}, {r['seconds']}s"
             + (", TIMED OUT" if r["timed_out"] else "") + ")."]
    if r["stdout"].strip():
        parts.append("Output:\n" + r["stdout"].strip()[-3000:])
    if r["stderr"].strip():
        parts.append("Errors:\n" + r["stderr"].strip()[-3000:])
    if r.get("files"):
        parts.append("New files: " + ", ".join(r["files"][:20]))
    return "\n".join(parts)


# ---------------------------------------------------------------- risk check for AI-written code
DANGEROUS_CALLS = {"subprocess", "os.system", "os.remove", "os.unlink", "os.rmdir", "shutil.rmtree", "shutil.move",
                   "ctypes", "winreg", "smtplib", "socket", "os.startfile", "send2trash", "requests.post",
                   "requests.put", "requests.delete", "httpx.post", "eval", "exec", "__import__", "pyautogui", "importlib", "nt", "sys.modules", "os.*", "shutil.*", "builtins", "runpy", "pty", "multiprocessing",
                   "os.popen", "os.spawnl", "os.spawnv", "os.execv", "os.execl", "os.kill", "os.removedirs", "os.truncate", "win32api", "win32process", "_winapi", "_posixsubprocess"}
CONFIRM_CALLS = {"open", "requests", "httpx", "urllib", "shutil.copy", "os.rename", "os.replace", "os.makedirs",
                 "webbrowser", "pyperclip", "win32clipboard", "pathlib"}
LEVEL = {"SAFE": 0, "CONFIRM": 1, "DANGEROUS": 2}


def _dotted(node, alias):
    """'os.path.join' for that expression, with its aliases resolved; '' when it is something else."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return ""
    return ".".join([alias.get(node.id, node.id)] + parts[::-1])


def min_risk(code):
    """The lowest risk level this code may honestly claim, from what it imports and calls.
    Returns (level, reasons)."""
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        return "DANGEROUS", [f"syntax error: {e}"]
    names, alias = set(), {}
    for node in ast.walk(tree):                      # 'import os as x', 'from os import system as s', 'y = os'
        if isinstance(node, ast.Import):
            alias.update({a.asname: a.name for a in node.names if a.asname})
        elif isinstance(node, ast.ImportFrom) and node.module:
            alias.update({a.asname or a.name: f"{node.module}.{a.name}" for a in node.names})
    for _ in range(3):
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and isinstance(node.value, (ast.Name, ast.Attribute)):
                full = _dotted(node.value, alias)
                if full:
                    alias.update({t.id: full for t in node.targets if isinstance(t, ast.Name) and t.id != full})
    for node in ast.walk(tree):
        if isinstance(node, (ast.Name, ast.Attribute)):
            full = _dotted(node, alias)              # also when it is only passed on: map(os.remove, files)
            if full and (isinstance(node, ast.Attribute) or full != node.id or full in ("eval", "exec", "__import__", "open")):
                names.add(full)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("getattr", "vars", "globals", "locals", "compile"):
            if node.func.id != "getattr":
                names.add("eval" if node.func.id == "compile" else "open")
            elif len(node.args) > 1 and not isinstance(node.args[1], ast.Constant):
                names.add("eval")                    # which function it is cannot be seen
            elif len(node.args) > 1:
                names.add(f"{_dotted(node.args[0], alias) or '?'}.{node.args[1].value}")
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
            names.update(f"{node.module}.{a.name}" for a in node.names)
        elif isinstance(node, ast.Call):
            f = node.func
            if isinstance(f, ast.Name):
                names.add(f.id)
            elif isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name):
                names.add(f"{f.value.id}.{f.attr}")
    hits_d = sorted(n for n in names if any(n == d or n.startswith(d + ".") for d in DANGEROUS_CALLS))
    if hits_d:
        return "DANGEROUS", hits_d
    hits_c = sorted(n for n in names if any(n == c or n.startswith(c + ".") for c in CONFIRM_CALLS))
    if hits_c:
        return "CONFIRM", hits_c
    return "SAFE", []
