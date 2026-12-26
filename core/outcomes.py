"""Actions whose end nobody knows: a time limit, a lost connection, a crash or STOP in the middle of sending, buying, posting or deleting.
Such an action may have happened. The very same action is refused until something was looked at, so nothing is sent or deleted twice.
(The rule "unknown is not failed: inspect, never replay" comes from NVIDIA NOCA's action ledger, internal/relay and the agent's recovery;
this is Jarvis's own code.) Only a fingerprint of the action is kept, never its text."""
import hashlib, json, threading, time

KEEP = 1800
_lock = threading.Lock()
_open = {}                 # fingerprint -> [tool, since, looked]
# they look at nothing outside, so they prove nothing about what happened
BLIND = {"calculate", "convert", "get_datetime", "update_plan", "use_smarter_brain", "find_tools", "ask_user", "ask_permission", "remember", "recall", "think_deeply",
         "read_result", "wait", "run_python", "list_memories", "recall_conversation", "recall_tasks", "memory_stats"}
CHECK = "It is NOT known whether it happened. Do not repeat it: first look with another tool (the list, the page, the screen, the file), then say honestly what you found."


def fingerprint(name, args):
    try:
        args = json.loads(args or "{}") if isinstance(args, str) else dict(args or {})
        text = json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)
    except (ValueError, TypeError):
        text = str(args)
    return hashlib.sha256(f"{name}\0{text}".encode("utf-8", "replace")).hexdigest()


def unknown(name, args=None, print_=None):
    with _lock:
        _open[print_ or fingerprint(name, args)] = [name, time.time(), False]


EYES = {"look_at_screen", "read_screen_text", "list_controls", "list_windows", "browser_read"}


def _area(name):
    """Tools that belong together: the same file, or the same connected server."""
    try:
        from core import tool_registry
        t = tool_registry.TOOLS[name]
        return t.source if t.source not in (None, "", "builtin") else t.func.__module__
    except Exception:
        return ""


def looked(name):
    """Something was read: from now on the same action may be done again. Only a look at the same thing counts (the weather says nothing about an email)."""
    if name in BLIND:
        return
    with _lock:
        for v in _open.values():
            if name in EYES or not _area(name) or not _area(v[0]) or _area(name) == _area(v[0]):
                v[2] = True


def refuse(name, args):
    """Why this action must not run now, or ''."""
    key = fingerprint(name, args)
    with _lock:
        v = _open.get(key)
        if not v:
            return ""
        if time.time() - v[1] > KEEP or v[2]:
            _open.pop(key)
            return ""
    return f"this exact {name} was started before and its end is unknown. {CHECK}"


def clear():
    with _lock:
        _open.clear()
