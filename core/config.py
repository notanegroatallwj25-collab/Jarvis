"""Loads config.yaml and .env once, so every module reads the same settings."""
import os, re, threading
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_saving = threading.RLock()
KEYS = {}            # what happened to the keys at start (vault on?, how many, errors): names only


def _load_env():
    global KEYS
    for name in ("NO_PROXY", "no_proxy"):              # Jarvis's own helpers on this PC are never asked through a company proxy
        have = [x for x in os.environ.get(name, "").split(",") if x.strip()]
        os.environ[name] = ",".join(dict.fromkeys(have + ["127.0.0.1", "localhost"]))
    try:
        from core import vault           # encrypted keys (DPAPI) first, then .env
        KEYS = vault.load()
        vault.guard_children()
        if KEYS.get("moved"):
            print("Encrypted the new key(s) from .env: " + ", ".join(KEYS["moved"]))
        if KEYS.get("error"):
            print("WARNING: " + KEYS["error"] + ". Run  python jarvis.py --key-status")
        return
    except ImportError:                  # pywin32 missing: plain .env as before
        pass
    path = os.path.join(ROOT, ".env")
    if not os.path.isfile(path):
        return
    with open(path, encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                os.environ[key.strip()] = value.strip().strip('"').strip("'")

DEFAULT = os.path.join(ROOT, "config.default.yaml")       # what a new Jarvis starts with (never changed by the program)
FEATURES = ("prayer", "football", "life", "chess", "minecraft")


def _path():
    return os.environ.get("JARVIS_CONFIG") or os.path.join(ROOT, "config.yaml")   # JARVIS_CONFIG: for tests


def _first_start():
    """No config.yaml yet: a new user gets the default settings."""
    if not os.path.isfile(_path()) and os.path.isfile(DEFAULT):
        with open(DEFAULT, encoding="utf-8-sig") as f:
            text = f.read()
        with open(_path(), "w", encoding="utf-8") as f:
            f.write(text)


def _expand(node):
    """{jarvis} = this folder. (%USERPROFILE% and the like only in allowed_folders, see below.)"""
    if isinstance(node, dict):
        return {k: _expand(v) for k, v in node.items()}
    if isinstance(node, list):
        return [_expand(v) for v in node]
    return node.replace("{jarvis}", ROOT) if isinstance(node, str) else node


def _fill(mine, default):
    for k, v in default.items():
        if k not in mine:
            mine[k] = v
        elif isinstance(v, dict) and isinstance(mine[k], dict):
            _fill(mine[k], v)
    return mine


def complete(cfg):
    """His settings plus what a newer version added, so an old config.yaml keeps working after an update. A file from before
    the setup window and the feature switches keeps everything it had: all features on, no setup window."""
    try:
        with open(DEFAULT, encoding="utf-8-sig") as f:
            default = yaml.safe_load(f) or {}
    except OSError:
        default = {}
    if cfg:
        if not isinstance(cfg.get("features"), dict):
            cfg["features"] = {f: True for f in FEATURES}
        if not isinstance(cfg.get("setup"), dict):
            cfg["setup"] = {"done": True}
    m, dm = cfg.get("models"), default.get("models") or {}
    if isinstance(m, dict) and isinstance(m.get("tiers"), dict):          # a service this file does not know yet joins the lists
        new = set(dm.get("providers") or {}) - set(m.get("providers") or {})
        for tier, models in (dm.get("tiers") or {}).items():
            mine = m["tiers"].get(tier)
            if isinstance(mine, list):
                m["tiers"][tier] = [x for x in models if x.split(":", 1)[0] in new and x not in mine] + mine
        if new:
            m["vision"] = list(m.get("vision") or []) + [x for x in dm.get("vision") or [] if x.split(":", 1)[0] in new]
    cfg = _expand(_fill(cfg, default))
    folders = [os.path.expandvars(str(p)) for p in cfg.get("allowed_folders") or []]
    cfg["allowed_folders"] = list(dict.fromkeys(p for p in folders if "%" not in p))      # e.g. no OneDrive on this PC
    return cfg


def _load_yaml():
    path = _path()
    with open(path, encoding="utf-8-sig") as f:
        text = f.read()
    try:
        return complete(yaml.safe_load(text) or {})
    except yaml.YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        line = text.splitlines()[mark.line] if mark and mark.line < len(text.splitlines()) else ""
        raise SystemExit(
            f"\nconfig.yaml has a typo on line {mark.line + 1 if mark else '?'}:\n    {line.strip()}\n"
            f"({getattr(e, 'problem', e)}). Each line must look like   name: value   with the name written once.\n"
            "Fix that line and save the file (Jarvis picks it up by himself).\n") from None

_load_env()
_first_start()
CFG = _load_yaml()
_PATH = _path()
_mtime = os.path.getmtime(_PATH)


def _watch():
    """Save config.yaml while Jarvis runs and the change applies within 2 seconds (no restart).
    A file with a typo is not loaded: the old settings stay and the bad line is printed.
    (Changing the speech recognizer model or the microphone still needs a restart.)"""
    import threading, time
    global _mtime

    def loop():
        global _mtime
        last_error = ""
        while True:
            time.sleep(2)
            try:
                m = os.path.getmtime(_PATH)
                if m == _mtime:
                    continue
                time.sleep(0.3)                          # let the editor finish writing
                _mtime = os.path.getmtime(_PATH)
                if not os.path.getsize(_PATH):
                    raise SystemExit("\nconfig.yaml is empty\n")          # half saved, or emptied by accident: not "all settings back to normal"
                new = _load_yaml()
                CFG.clear(); CFG.update(new)             # same dict object: every module sees the change
                last_error = ""
                print("   [config.yaml changed: new settings are active]")
            except SystemExit as e:
                if str(e) != last_error:
                    last_error = str(e)
                    print("   [config.yaml NOT reloaded, old settings kept]" + str(e))
            except Exception:
                pass
    threading.Thread(target=loop, daemon=True, name="config-watch").start()

# Temporary settings of the active mood (core/moods.py). They lie on top of config.yaml and are never written into it,
# so leaving a mood always brings back exactly his own settings.
OVERLAY = {}
overlay_changed = None         # set by core.moods: called with {key: value} when he changes such a setting himself


def get(dotted, default=None):
    """get('audio.mic_device') -> value of the active mood, else from config.yaml, else default."""
    over = OVERLAY
    if dotted in over:
        return over[dotted]
    node = CFG
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return default
        node = node[part]
    return node

def user():
    """What he is called when there is no better word: his name, else 'sir' or 'ma'am'."""
    name = str(get("user_name", "") or "").strip()
    return name or (str(get("style.address", "sir")) if get("style.address", "sir") != "name" else "my friend")


def feature(name):
    """Is this part switched on (features.<name>)?"""
    return bool(get(f"features.{name}", True))


def _yaml_value(value):
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    import json
    text = str(value)
    try:                                          # "No", "123" or "a: b" as a name must stay a text
        if isinstance(value, str) and re.fullmatch(r"[\w .,:+-]*[\w]", text) and ":" not in text and yaml.safe_load(text) == value:
            return text
    except yaml.YAMLError:
        pass
    return json.dumps(value, ensure_ascii=False)


def _add_key(lines, want, value):
    """A setting that is new in this version: written below its section (made when it is missing)."""
    at, indent, depth = None, 0, 0
    stack = []
    for i, line in enumerate(lines):
        m = re.match(r"^( *)([A-Za-z_][\w-]*):(.*)$", line)
        if not m:
            continue
        n = len(m.group(1))
        while stack and stack[-1][0] >= n:
            stack.pop()
        path = [k for _, k in stack] + [m.group(2)]
        stack.append((n, m.group(2)))
        if len(path) > depth and path == want[:len(path)] and len(path) < len(want):
            if re.sub(r"\s+#.*$", "", m.group(3)).strip():
                raise KeyError(f"{'.'.join(want)}: {'.'.join(path)} has a value of its own in config.yaml")
            at, indent, depth = i, n + 2, len(path)
    new = [f"{' ' * (indent + 2 * j)}{key}:" for j, key in enumerate(want[depth:])]
    new[-1] += " " + _yaml_value(value)
    if at is None:
        lines.extend(new if not lines or lines[-1].strip() else new + [""])
    else:
        lines[at + 1:at + 1] = new


def save_values(values):
    """One at a time, and never over a change somebody else (his editor) saved in the same moment."""
    with _saving:
        for _ in range(4):
            if _save_values(values):
                return
        raise RuntimeError("config.yaml is being changed by another program: the setting was not saved")


def _save_values(values):
    """Change settings in config.yaml without touching anything else (comments and layout stay).
    values: {"audio.end_silence": 1.0, ...}. A key the file does not have yet must exist in config.default.yaml."""
    global _mtime, OVERLAY
    mine = {k: v for k, v in values.items() if k in OVERLAY}
    if mine:                                      # "speak louder" in Night mood changes Night mood, not his normal voice
        OVERLAY = {**OVERLAY, **mine}
        if overlay_changed:
            overlay_changed(mine)
        values = {k: v for k, v in values.items() if k not in mine}
        if not values:
            return True
    was = os.stat(_PATH).st_mtime_ns
    with open(_PATH, encoding="utf-8-sig") as f:
        lines = f.read().split("\n")
    for dotted, value in values.items():
        want, stack, done = dotted.split("."), [], False
        for i, line in enumerate(lines):
            m = re.match(r"^( *)([A-Za-z_][\w-]*):(.*)$", line)
            if not m:
                continue
            indent, key, rest = len(m.group(1)), m.group(2), m.group(3)
            while stack and stack[-1][0] >= indent:
                stack.pop()
            path = [k for _, k in stack] + [key]
            if path == want:
                comment = re.search(r"\s+#.*$", rest)
                lines[i] = f"{m.group(1)}{key}: {_yaml_value(value)}" + ("   " + comment.group(0).strip() if comment else "")
                if not re.sub(r"\s+#.*$", "", rest).strip():        # a list written over several lines: replaced as a whole
                    while i + 1 < len(lines) and (re.match(rf"^ {{{indent}}}- ", lines[i + 1]) or
                                                  re.match(rf"^ {{{indent + 1},}}\S", lines[i + 1])):
                        del lines[i + 1]
                done = True
                break
            stack.append((indent, key))
        if not done:
            node = CFG
            for part in want:
                if not isinstance(node, dict) or part not in node:
                    raise KeyError(f"{dotted} is not in config.yaml")
                node = node[part]
            _add_key(lines, want, value)
    new_text = "\n".join(lines)
    now = yaml.safe_load(new_text)                # never write a broken file
    for dotted, value in values.items():
        node = now
        for part in dotted.split("."):
            node = node.get(part) if isinstance(node, dict) else None
        if node != yaml.safe_load(_yaml_value(value)):
            raise ValueError(f"{dotted} could not be saved: that name is most likely written twice in config.yaml, and only the last one counts. Remove one of them")
    tmp = _PATH + ".new"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(new_text)
        f.flush(); os.fsync(f.fileno())
    if os.stat(_PATH).st_mtime_ns != was:
        os.remove(tmp)
        return False
    os.replace(tmp, _PATH)                        # whole or not at all: a crash in the middle left half a file before
    CFG.clear(); CFG.update(complete(now or {}))
    _mtime = os.path.getmtime(_PATH)
    return True
