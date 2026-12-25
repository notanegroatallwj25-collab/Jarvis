"""Coding helper: write code into the workspace, run it in the sandbox, read the errors, fix, repeat.
Projects live in <jarvis>\\workspace\\<project>."""
import os, re
from core import permissions, sandbox
from core.permissions import CONFIRM, DANGEROUS
from core.tool_registry import tool, ToolError

S = lambda d: {"type": "string", "description": d}


def _project_dir(project):
    name = re.sub(r"[^\w\- ]+", "_", project or "scratch").strip() or "scratch"
    path = os.path.join(sandbox.WORKSPACE, name)
    os.makedirs(path, exist_ok=True)
    return path


def _safe_file(project, filename):
    folder = _project_dir(project)
    path = os.path.normpath(os.path.join(folder, filename))
    if not path.startswith(folder + os.sep):
        raise ToolError("the file must stay inside the project folder")
    return folder, path


@tool("write_code_file", "Create or replace a code/text file inside a coding project in Jarvis's workspace folder "
      "(not anywhere else). Use it, then run_code_file, read the errors, fix and run again.",
      {"project": S("project name, e.g. 'csv-cleaner'"), "filename": S("e.g. main.py or data/input.csv"),
       "content": S("the full file content")})
def write_code_file(project, filename, content):
    folder, path = _safe_file(project, filename)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    size = os.path.getsize(path)
    return f"Saved {path} ({size} bytes, {content.count(chr(10)) + 1} lines)."


@tool("read_code_file", "Read a file from a coding project in the workspace.", {"project": S("project name"),
      "filename": S("file name")})
def read_code_file(project, filename):
    _, path = _safe_file(project, filename)
    if not os.path.isfile(path):
        raise ToolError(f"not found: {path}")
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read(12000)


@tool("list_code_project", "List the files of a coding project in the workspace.", {"project": S("project name")})
def list_code_project(project):
    folder = _project_dir(project)
    files = []
    for root, _, names in os.walk(folder):
        for n in names:
            p = os.path.join(root, n)
            files.append(f"{os.path.relpath(p, folder)} ({os.path.getsize(p)} B)")
    return f"{folder}: " + (", ".join(files[:100]) if files else "empty")


def _run_desc(a):
    net = " WITH internet access" if a.get("allow_network") else ""
    return f"run {a.get('filename', 'the code')} from project {a.get('project', '')} in the sandbox{net}"


def _code_of(a):
    try:
        _, path = _safe_file(a.get("project"), a.get("filename"))
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read(6000)
    except Exception:
        return "(file not readable)"


@tool("run_code_file", "Run a Python file of a workspace project in the sandbox (no internet, can only write inside "
      "its project folder, time limit). Returns output and errors so you can fix the code.",
      {"project": S("project name"), "filename": S("python file, e.g. main.py"),
       "timeout_seconds": {"type": "number", "description": "default 30, max 300"}},
      risk=CONFIRM, group="code", required=["project", "filename"], describe=_run_desc, details=_code_of)
def run_code_file(project, filename, timeout_seconds=30):
    folder, path = _safe_file(project, filename)
    if not os.path.isfile(path):
        raise ToolError(f"not found: {path}")
    from core import voice
    r = sandbox.run(path, folder, timeout=min(float(timeout_seconds or 30), 300), cancel=voice.interrupted)
    return sandbox.describe_result(r)


@tool("run_code_file_with_internet", "Like run_code_file, but the code may use the internet. DANGEROUS: only when "
      "the program really needs to download something.",
      {"project": S("project name"), "filename": S("python file"), "timeout_seconds": {"type": "number"}},
      risk=DANGEROUS, required=["project", "filename"],
      describe=lambda a: _run_desc({**a, "allow_network": True}), details=_code_of)
def run_code_file_with_internet(project, filename, timeout_seconds=60):
    folder, path = _safe_file(project, filename)
    if not os.path.isfile(path):
        raise ToolError(f"not found: {path}")
    from core import voice
    r = sandbox.run(path, folder, timeout=min(float(timeout_seconds or 60), 300), allow_network=True,
                    cancel=voice.interrupted)
    return sandbox.describe_result(r)


@tool("run_python", "Run a short Python snippet in the sandbox (calculations, data processing, quick checks). "
      "No internet; it can only write in its own temporary folder. Print what you want to see.",
      {"code": S("python code")}, risk=CONFIRM, group="code",
      describe=lambda a: "run a short Python snippet in the sandbox", details=lambda a: a.get("code", ""))
def run_python(code):
    from core import voice
    r = sandbox.run_code(code, timeout=30, cancel=voice.interrupted)
    return sandbox.describe_result(r)
