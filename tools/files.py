"""File tools. They ONLY work inside the allowed_folders from config.yaml.
Deleting sends files to the Recycle Bin - never a permanent delete."""
import os, re, shutil
from send2trash import send2trash
from core import permissions
from core.permissions import CONFIRM, DANGEROUS
from core.tool_registry import tool, ToolError

S = lambda d: {"type": "string", "description": d}
HOME = os.path.expanduser("~")
ALIASES = {"desktop": "Desktop", "downloads": "Downloads", "documents": "Documents",
           "videos": "Videos", "pictures": "Pictures", "music": "Music"}

def alias_path(alias):
    for c in (os.path.join(HOME, ALIASES[alias]), os.path.join(HOME, "OneDrive", ALIASES[alias])):
        if os.path.isdir(c): return c
    return os.path.join(HOME, ALIASES[alias])

def resolve(path):
    """Turn 'desktop/video.mp4' or 'notes.txt' into a full path, and refuse anything outside the allowlist."""
    p = os.path.expandvars(os.path.expanduser(str(path).strip().strip('"')))
    parts = re.split(r"[\\/]+", p)
    first = parts[0].lower().replace("my ", "")
    if first in ALIASES:
        p = os.path.join(alias_path(first), *parts[1:])
    elif not os.path.isabs(p):
        p = os.path.join(alias_path("desktop"), p)
    p = os.path.abspath(p)
    if not permissions.path_allowed(p):
        raise PermissionError(f"{p} is outside the allowed folders in config.yaml")
    return p

@tool("list_folder", "List files in a folder: desktop, downloads, documents, videos, pictures, or a full path.", {"path": S("folder name or path")})
def list_folder(path):
    p = resolve(path)
    if not os.path.isdir(p): raise ToolError(f"folder not found: {p}")
    items = [n + ("/" if os.path.isdir(os.path.join(p, n)) else "") for n in os.listdir(p)[:120]]
    return f"Folder {p} contains: " + ", ".join(items)

@tool("find_file", "Search his PC (the allowed folders) for files whose name contains some text. Returns full paths. "
      "For 'find my X file' use this first; only look in Google Drive if he says Drive or nothing is found here.", {"name": S("part of the file name, e.g. .mp4")})
def find_file(name):
    want, found, seen = name.lower().strip(), [], 0
    for root in permissions.allowed_folders():
        if not os.path.isdir(root): continue
        for dirpath, dirs, files in os.walk(root):
            if dirpath[len(root):].count(os.sep) >= 3: dirs[:] = []
            for f in files:
                seen += 1
                if want in f.lower(): found.append(os.path.join(dirpath, f))
            if len(found) >= 15 or seen > 50000: break
    return ("Found: " + " | ".join(found[:15])) if found else "No file with that name found."

@tool("read_file", "Read a text file (first 4000 characters).", {"path": S("file path")}, untrusted=True)
def read_file(path):
    p = resolve(path)
    if not os.path.isfile(p): raise ToolError(f"file not found: {p}")
    with open(p, "r", encoding="utf-8", errors="replace") as f:
        return f.read(4000)

@tool("write_file", "Create a NEW text file (on the desktop unless a full path is given). Cannot overwrite.",
      {"path": S("file name or path"), "content": S("file content")}, risk=CONFIRM,
      describe=lambda a: f"create the file {a.get('path')}")
def write_file(path, content):
    p = resolve(path)
    if os.path.exists(p): raise ToolError(f"{p} already exists. I never overwrite files; choose another name.")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f: f.write(content)
    if not os.path.isfile(p): raise ToolError(f"the file {p} was not created")
    return f"Saved {p}. Verified: it exists, {os.path.getsize(p)} bytes."

@tool("make_folder", "Create a new folder.", {"path": S("folder path")}, risk=CONFIRM,
      describe=lambda a: f"create the folder {a.get('path')}")
def make_folder(path):
    p = resolve(path); os.makedirs(p, exist_ok=True)
    return f"Created folder {p}. Verified: {'it exists' if os.path.isdir(p) else 'NOT FOUND afterwards'}."

@tool("move_file", "Move or rename a file or folder.", {"source": S("current path"), "destination": S("new path")}, risk=CONFIRM,
      describe=lambda a: f"move {a.get('source')} to {a.get('destination')}")
def move_file(source, destination):
    src, dst = resolve(source), resolve(destination)
    if not os.path.exists(src): raise ToolError(f"not found: {src}")
    if os.path.isdir(dst): dst = os.path.join(dst, os.path.basename(src))
    if os.path.exists(dst): raise ToolError(f"{dst} already exists. Nothing moved.")
    shutil.move(src, dst)
    if not os.path.exists(dst): raise ToolError("the move did not complete")
    return f"Moved to {dst}. Verified: it is there and the old location is {'empty' if not os.path.exists(src) else 'STILL PRESENT'}."

@tool("copy_file", "Copy a file.", {"source": S("file path"), "destination": S("new path")}, risk=CONFIRM,
      describe=lambda a: f"copy {a.get('source')} to {a.get('destination')}")
def copy_file(source, destination):
    src, dst = resolve(source), resolve(destination)
    if not os.path.isfile(src): raise ToolError(f"file not found: {src}")
    if os.path.isdir(dst): dst = os.path.join(dst, os.path.basename(src))
    if os.path.exists(dst): raise ToolError(f"{dst} already exists. Nothing copied.")
    shutil.copy2(src, dst)
    if os.path.getsize(dst) != os.path.getsize(src): raise ToolError("the copy has a different size than the original")
    return f"Copied to {dst}. Verified: same size ({os.path.getsize(dst)} bytes)."

@tool("delete_file", "Send a file or folder to the Recycle Bin.", {"path": S("path to delete")}, risk=DANGEROUS,
      describe=lambda a: f"send {a.get('path')} to the Recycle Bin")
def delete_file(path):
    p = resolve(path)
    if not os.path.exists(p): raise ToolError(f"not found: {p}")
    send2trash(p)
    if os.path.exists(p): raise ToolError(f"{p} is still there; the Recycle Bin refused it")
    return f"Sent {p} to the Recycle Bin. Verified: it is gone from its folder (restore it from the Recycle Bin if needed)."