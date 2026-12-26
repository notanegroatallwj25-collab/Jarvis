"""Drop-in plugins: a folder in plugins\\ with a plugin.yaml and a Python file of @tool functions.

    plugins\\my_plugin\\plugin.yaml
        name: My plugin
        description: What it adds
        version: "1.0"
        tools: tools.py              # the Python file with @tool(...) functions
    plugins\\my_plugin\\tools.py

A plugin runs inside Jarvis, so a NEW plugin starts DISABLED. You enable it in the GUI (Plugins tab) or with
'enable plugin X' (which asks for approval). If its code changes later it is disabled again until you re-approve.
Risk levels the plugin declares are raised if its code uses something riskier."""
import hashlib, json, os
import yaml
from core import tool_registry as registry
from core.config import ROOT
from core.logger import log_action

FOLDER = os.path.join(ROOT, "plugins")
STATE = os.path.join(ROOT, "data", "plugins_state.json")
info = {}         # folder -> dict(name, description, version, enabled, loaded, error, tools, approved_changed)


def _state():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return {}


def _save_state(s):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with open(STATE + ".new", "w", encoding="utf-8") as f:
        json.dump(s, f, indent=1)
    os.replace(STATE + ".new", STATE)


def _code_hash(folder, meta):
    h = hashlib.sha256()
    for fn in sorted(os.listdir(folder)):
        if fn.endswith((".py", ".yaml", ".yml")):
            with open(os.path.join(folder, fn), "rb") as f:
                h.update(fn.encode() + f.read())
    return h.hexdigest()


def scan():
    os.makedirs(FOLDER, exist_ok=True)
    state = _state()
    for name in sorted(os.listdir(FOLDER)):
        folder = os.path.join(FOLDER, name)
        meta_path = os.path.join(folder, "plugin.yaml")
        if not os.path.isfile(meta_path):
            continue
        entry = info.setdefault(name, {"loaded": False, "error": "", "tools": []})
        try:
            with open(meta_path, encoding="utf-8") as f:
                meta = yaml.safe_load(f) or {}
        except Exception as e:
            entry.update(name=name, description="", version="", enabled=False, error=f"plugin.yaml: {e}")
            continue
        digest = _code_hash(folder, meta)
        approved = state.get(name, {})
        changed = approved.get("enabled") and approved.get("hash") != digest
        entry.update(name=meta.get("name", name), description=meta.get("description", ""),
                     version=str(meta.get("version", "")), tools_file=meta.get("tools", "tools.py"),
                     enabled=bool(approved.get("enabled")) and not changed, changed=bool(changed), hash=digest)
    return info


def _load(name):
    entry = info[name]
    path = os.path.join(FOLDER, name, entry.get("tools_file") or "tools.py")
    if not os.path.isfile(path):
        entry["error"] = f"missing {entry.get('tools_file')}"
        return
    registry.unregister_source("plugin:" + name)
    before = set(registry.TOOLS)
    try:
        registry.load_file(path, f"plugins.{name}.tools")
        from core import sandbox
        from core.permissions import LEVEL
        with open(path, encoding="utf-8") as f:
            needed, _ = sandbox.min_risk(f.read())
        entry["tools"] = sorted(set(registry.TOOLS) - before)
        for t in entry["tools"]:
            registry.TOOLS[t].source = "plugin:" + name
            if LEVEL[registry.TOOLS[t].risk] < LEVEL[needed]:
                registry.TOOLS[t].risk = needed
        entry["loaded"], entry["error"] = True, ""
        log_action("PLUGIN", f"loaded {name}: {', '.join(entry['tools'])}")
    except Exception as e:
        entry["loaded"], entry["error"] = False, str(e)
        log_action("PLUGIN_ERROR", f"{name}: {e}")


def load_all():
    scan()
    for name, entry in info.items():
        if entry.get("enabled"):
            _load(name)
    on = [n for n, e in info.items() if e.get("loaded")]
    changed = [n for n, e in info.items() if e.get("changed")]
    print(f"Plugins: {len(info)} found, {len(on)} enabled" + (f"; changed since approval (disabled): {', '.join(changed)}" if changed else "") + ".")


def set_enabled(name, enabled):
    """Called by the GUI switch or the enable_plugin tool (which asks permission first)."""
    scan()
    if name not in info:
        match = [k for k, e in info.items() if e.get("name", "").lower() == name.lower()]
        if not match:
            raise KeyError(f"no plugin called {name}")
        name = match[0]
    state = _state()
    state[name] = {"enabled": bool(enabled), "hash": info[name]["hash"]}
    _save_state(state)
    info[name]["enabled"], info[name]["changed"] = bool(enabled), False
    if enabled:
        _load(name)
    else:
        registry.unregister_source("plugin:" + name)
        info[name]["loaded"], info[name]["tools"] = False, []
    log_action("PLUGIN", f"{'enabled' if enabled else 'disabled'} {name}")
    return info[name]
