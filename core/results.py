"""The full text of this task's tool results. When a result is shortened to fit a small free plan, the brain can read the rest of it with
read_result('r3') instead of doing the search or the reading again. Only in memory, only for the last tasks, gone when Jarvis closes.
(The idea, exact recall of compacted results in pages, comes from NVIDIA NOCA's context compaction; this is Jarvis's own code.)"""
import threading
from core import llm

PAGE, MOST = 5000, 60
_lock = threading.Lock()
_kept, _by_call, _n = {}, {}, 0          # label -> (tool, text); tool_call_id -> label


def keep(call_id, name, text):
    """Remember a result. Short ones are never shortened, so they are not kept."""
    global _n
    if not call_id or len(text or "") <= 200:
        return
    with _lock:
        _n += 1
        label = f"r{_n}"
        _kept[label] = (name, text)
        _by_call[call_id] = label
        while len(_kept) > MOST:
            old = next(iter(_kept))
            _kept.pop(old)
            for k in [k for k, v in _by_call.items() if v == old]:
                _by_call.pop(k)


def label(call_id):
    got = _by_call.get(call_id)
    return f"; read_result('{got}') gives all of it" if got in _kept else ""


def read(name, page=1, find=""):
    with _lock:
        got = _kept.get(str(name).strip().strip("'\"").lower())
        known = ", ".join(f"{k} ({v[0]})" for k, v in list(_kept.items())[-8:])
    if not got:
        raise LookupError(f"there is no result '{name}'. There are: {known or 'none'}")
    tool, text = got
    if find:
        low, at = text.lower(), text.lower().find(str(find).lower())
        if at < 0:
            return f"'{find}' is not in result {name} of {tool} ({len(text)} characters)."
        start = max(0, at - 700)
        return f"Result {name} of {tool}, around '{find}' ({low.count(str(find).lower())} times in it):\n{text[start:start + 2200]}"
    pages = max(1, -(-len(text) // PAGE))
    page = min(max(int(page or 1), 1), pages)
    return f"Result {name} of {tool}, page {page} of {pages}:\n{text[(page - 1) * PAGE:page * PAGE]}"


def clear():
    with _lock:
        _kept.clear(); _by_call.clear()


def _tool():
    from core import tool_registry
    return next(iter(tool_registry.schemas(only={"read_result"})), None)


llm.result_label, llm.recall_tool = label, _tool
