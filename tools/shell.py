"""PowerShell. DANGEROUS: the exact command is shown and needs 'yes confirm'."""
import os, subprocess, tempfile, time
from core import voice
from core.permissions import DANGEROUS
from core.tool_registry import running, tool, ToolError

SECONDS = 120


def _group(proc):
    """Holds the command and everything it starts, so all of it can be ended together. Programs it opened for him stay when it ends normally."""
    try:
        import win32api, win32con, win32job
        job = win32job.CreateJobObject(None, "")
        win32job.AssignProcessToJobObject(job, win32api.OpenProcess(win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE, False, proc.pid))
        return lambda: win32job.TerminateJobObject(job, 1)
    except Exception:
        return proc.kill


def _end_of(text, most=1500):
    return text if len(text) <= most else f"[{len(text) - most} letters before this left out] " + text[-most:]


@tool("run_powershell", "Run a PowerShell command. Only when no other tool can do the job.",
      {"command": {"type": "string", "description": "PowerShell command"}}, risk=DANGEROUS,
      describe=lambda a: f"run this PowerShell command: {a.get('command')}")
def run_powershell(command):
    utf8 = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
    fd, path = tempfile.mkstemp(prefix="jarvis-ps-")            # a file, no pipe: a program it leaves open would hold the pipe for ever
    cancel = getattr(running, "cancel", None)
    try:
        with os.fdopen(fd, "wb") as out:
            proc = subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-Command", utf8 + command], stdout=out, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
            end_all, start, why = _group(proc), time.time(), ""
            while proc.poll() is None:
                if voice.check_stop() or cancel is not None and cancel.is_set():
                    why = "was stopped"
                elif time.time() - start > SECONDS:
                    why = f"was still running after {SECONDS} seconds, so I ended it"
                if why:
                    end_all(); proc.wait(10)
                    break
                time.sleep(0.05)
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read().replace("\ufeff", "").strip()
    finally:
        try:
            os.remove(path)
        except OSError:
            pass                                                # something it started still writes to it; Windows clears its temp folder
    if why:
        raise TimeoutError(f"the command {why}. A part of it may have been done. Its output so far: {_end_of(text) or 'none'}")
    if proc.returncode:
        raise ToolError(f"the command failed (exit code {proc.returncode}): {_end_of(text) or 'it said nothing'}")
    return _end_of(text) or "Done, no output."
