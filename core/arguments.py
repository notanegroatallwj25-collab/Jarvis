"""Puts right what brains get wrong in the FORM of a tool call, before he is asked for permission and before the tool runs.

Weaker brains send "false" as text (which Python counts as true: a switch went ON), a whole list as one text, or name a value 'query' that the tool
calls 'search'. The meaning is never guessed: what is not clear stays as it was, and the brain is told what the tool takes.
The idea of decoding lists sent as text comes from NVIDIA NOCA (argument_repair.py, Apache-2.0); this is our own code."""
import inspect, json, math, re

_YES, _NO = {"true", "yes", "on", "1"}, {"false", "no", "off", "0"}


def _types(form):
    kind = form.get("type") if isinstance(form, dict) else None
    return [kind] if isinstance(kind, str) else list(kind or [])


def _number(text):
    try:
        n = float(text)
    except ValueError:
        return None
    return n if math.isfinite(n) else None


def _value(v, form, depth=0):
    kinds = _types(form)
    if not kinds or depth > 8:
        return v
    if isinstance(v, str) and "string" not in kinds:
        s = v.strip()
        want = {"[": "array", "{": "object"}.get(s[:1])
        if want in kinds:
            try:
                got = json.loads(s)
            except (ValueError, RecursionError):
                return v
            v = got if isinstance(got, (list, dict)) else v
        elif "boolean" in kinds and s.lower() in _YES | _NO:
            return s.lower() in _YES
        elif ("number" in kinds or "integer" in kinds) and re.fullmatch(r"[+-]?(?:\d+\.?\d*|\.\d+)", s):
            n = _number(s)
            return v if n is None else int(n) if n == int(n) and ("integer" in kinds or "." not in s) else n if "number" in kinds else v
    elif kinds == ["string"] and isinstance(v, (int, float)) and not isinstance(v, bool):
        return str(v)
    if isinstance(v, list) and "array" in kinds and isinstance(form.get("items"), dict):
        return [_value(x, form["items"], depth + 1) for x in v]
    if isinstance(v, dict) and "object" in kinds:
        props = form.get("properties") or {}
        return {k: _value(x, props[k], depth + 1) if k in props else x for k, x in v.items()}
    return v


def _plain(name):
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


_LEAK = re.compile(r"</?(?:parameter|function|invoke|tool_call|arg_key|arg_value)\b[^>]*>")


def _leaked(args, params):
    """Some models let their own call format slip into a value: {"path": "a.txt</parameter><parameter name=\"text\">hello"}. The pieces go where they
    belong, but only when every name is one of the tool's and none is given twice. (After repair_plan_arguments in NVIDIA NOCA's planner.py.)"""
    out = dict(args)
    for k, v in args.items():
        if not isinstance(v, str) or "<parameter" not in v:
            continue
        parts = re.split(r"(?:</parameter>\s*)?<parameter(?: name)?=[\"']?(\w+)[\"']?>", v)
        names = parts[1::2]
        if not names or len(set(names)) != len(names) or any(n not in params or n in out for n in names):
            continue
        clean = [_LEAK.sub("", x) if i == len(parts[2::2]) - 1 else x for i, x in enumerate(parts[2::2])]
        out[k] = parts[0]
        out.update(zip(names, (c.strip("\n") for c in clean)))
    return out


def repair(args, params, required=(), rename=False):
    """The same arguments in the form the tool expects. rename: one unknown name may stand for the one that is missing (harmless tools only)."""
    args = _leaked(args, params)
    out = {}
    known = {_plain(k): k for k in params}
    for k, v in args.items():
        if k not in params and known.get(_plain(k)) not in (None, *args):
            k = known[_plain(k)]                                 # startTime -> start_time
        out[k] = v
    odd, gone = [k for k in out if k not in params], [k for k in required if k in params and k not in out]
    if rename and len(odd) == len(gone) == 1 and _types(params[gone[0]]) == ["string"] and isinstance(out[odd[0]], str):
        out[gone[0]] = out.pop(odd[0])
    for k in list(out):
        if k in params:
            if out[k] is None and k not in required and "null" not in _types(params[k]):
                out.pop(k)                                       # null for "not given"
            else:
                out[k] = _value(out[k], params[k])
    return out


def problem(func, args, params, required=()):
    """What is wrong with the names of these arguments, or '' (so he is not asked to allow a call that cannot work)."""
    try:
        inspect.signature(func).bind(**args)
        return ""
    except TypeError as e:
        takes = ", ".join(f"{k} ({'needed' if k in required else 'optional'})" for k in params) or "nothing"
        return f"{e}. It takes: {takes}"
    except ValueError:                                           # no signature to look at
        return ""
