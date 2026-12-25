"""What fills the disk: free space and the biggest folders and files. Only looks (names and sizes); never opens, moves or deletes anything."""
import os, shutil, threading, time
from concurrent.futures import ThreadPoolExecutor
from core.tool_registry import tool, ToolError

SECONDS = 20
_HERE_TOO = {"$recycle.bin": "the Recycle Bin", "windows": "Windows itself, leave it alone", "programdata": "data of programs"}


def _size(n):
    return f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{n / 1e6:.0f} MB"


def scan(root, seconds=SECONDS, stop=lambda: False):
    """({folder directly inside: bytes}, [(bytes, file)], folders not finished in time, places without permission).
    Links are not followed, so nothing counts twice. Eight folders are read at the same time."""
    end, lock, big, totals, open_, closed = time.time() + seconds, threading.Lock(), [], {}, set(), [0]

    def file(n, path):
        if n > 50e6:
            with lock:
                big.append((n, path))

    def walk(top):
        stack, total, missed = [top], 0, 0
        while stack:
            if time.time() > end or stop():
                open_.add(top)
                break
            try:
                with os.scandir(stack.pop()) as it:
                    for e in it:
                        try:
                            if e.is_dir(follow_symlinks=False):
                                if not e.is_junction():
                                    stack.append(e.path)
                            elif e.is_file(follow_symlinks=False):
                                n = e.stat(follow_symlinks=False).st_size
                                total += n
                                file(n, e.path)
                        except OSError:
                            missed += 1
            except OSError:
                missed += 1
        with lock:
            totals[top] = total
            closed[0] += missed
    tops = []
    for e in os.scandir(root):
        try:
            if e.is_dir(follow_symlinks=False):
                if not e.is_junction():
                    tops.append(e.path)
            elif e.is_file(follow_symlinks=False):
                file(e.stat(follow_symlinks=False).st_size, e.path)
        except OSError:
            closed[0] += 1
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(walk, tops))
    return totals, sorted(big, reverse=True)[:12], open_, closed[0]


@tool("disk_space", "Free space and what fills it: the biggest folders and files of a drive or ANY folder (drive C, Program Files x86, his user folder, Downloads). "
      "For 'scan my C drive', 'free up space', 'why is my disk full'. Only looks, deletes nothing.",
      {"path": {"type": "string", "description": "a drive or folder: 'C:', 'program files x86', 'downloads', a full path; default C:"}}, required=[])
def disk_space(path="C:"):
    from core import voice
    from tools import files
    p = files.known_folder(path or "C:")
    if not p:
        raise ToolError(f"I found no folder or drive called {path}")
    try:
        totals, big, late, closed = scan(p, stop=voice.interrupted.is_set)
    except PermissionError:
        raise ToolError(f"Windows does not let me look into {p}")
    use = shutil.disk_usage(p)
    rows = sorted(totals.items(), key=lambda t: -t[1])[:12]
    note = lambda f: f" ({_HERE_TOO[os.path.basename(f).lower()]})" if os.path.basename(f).lower() in _HERE_TOO else ""
    out = [f"Drive {p[:1]} has {_size(use.free)} free of {_size(use.total)}.", f"Biggest folders in {p}: " + ("; ".join(f"{os.path.basename(f)} {'at least ' if f in late else ''}{_size(n)}{note(f)}" for f, n in rows if n > 1e6) or "none")]
    files_ = [(n, f) for n, f in big if n > 100e6 and os.path.basename(f).lower() not in ("pagefile.sys", "hiberfil.sys", "swapfile.sys")]
    if files_:
        out.append("Biggest files: " + "; ".join(f"{f} {_size(n)}" for n, f in files_[:8]))
    if late:
        out.append("The time was up for the folders marked 'at least'. For one of them exactly, call this again with its path.")
    if closed:
        out.append(f"{closed} places are closed to me (Windows permissions).")
    out.append("Nothing was changed. To free space: he can uninstall programs or clean temporary files himself in the Windows storage settings; delete_file sends one of his own files to the Recycle Bin, after he agrees.")
    return "\n".join(out)
