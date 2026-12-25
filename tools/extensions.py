"""Manage plugins and MCP servers by voice."""
from core.permissions import DANGEROUS, CONFIRM
from core.tool_registry import tool, ToolError

S = lambda d: {"type": "string", "description": d}


@tool("list_plugins", "List installed plugins (folders in plugins\\), whether they are enabled, and their tools.")
def list_plugins():
    from core import plugins
    plugins.scan()
    if not plugins.info:
        return "No plugins installed. A plugin is a folder in plugins\\ with a plugin.yaml file."
    return " | ".join(f"{k}: {e.get('name')} - {e.get('description', '')} ({'enabled' if e.get('enabled') else 'disabled'}"
                      f"{', CHANGED since approval' if e.get('changed') else ''}{', error: ' + e['error'] if e.get('error') else ''})"
                      + (f" tools: {', '.join(e['tools'])}" if e.get("tools") else "") for k, e in plugins.info.items())


@tool("enable_plugin", "Enable a plugin so its tools can be used. Plugins run code inside Jarvis, so he must approve.",
      {"name": S("plugin folder or name")}, risk=DANGEROUS,
      describe=lambda a: f"enable the plugin '{a.get('name')}', which runs its code inside Jarvis",
      details=lambda a: _plugin_code(a.get("name", "")))
def enable_plugin(name):
    from core import plugins
    try:
        e = plugins.set_enabled(name, True)
    except KeyError as err:
        raise ToolError(str(err))
    if e.get("error"):
        raise ToolError(f"the plugin failed to load: {e['error']}")
    return f"Enabled {e.get('name')}. New tools: {', '.join(e.get('tools') or []) or 'none'}."


@tool("disable_plugin", "Disable a plugin.", {"name": S("plugin folder or name")}, risk=CONFIRM,
      describe=lambda a: f"disable the plugin '{a.get('name')}'")
def disable_plugin(name):
    from core import plugins
    try:
        e = plugins.set_enabled(name, False)
    except KeyError as err:
        raise ToolError(str(err))
    return f"Disabled {e.get('name')}."


def _plugin_code(name):
    import os
    from core import plugins
    plugins.scan()
    for k, e in plugins.info.items():
        if name.lower() in (k.lower(), str(e.get("name", "")).lower()):
            path = os.path.join(plugins.FOLDER, k, e.get("tools_file") or "tools.py")
            try:
                with open(path, encoding="utf-8") as f:
                    return f"{path}\n{'-' * 60}\n" + f.read(8000)
            except OSError:
                return path
    return "(plugin not found)"


@tool("list_mcp_servers", "List the connected MCP servers, their status and the tools they provide.")
def list_mcp_servers():
    from core import mcp_client
    items = mcp_client.summary()
    if not items:
        return "No MCP servers are configured. Add them under mcp_servers in config.yaml."
    return " | ".join(f"{s['name']}: {s['status']}{' (' + s['error'] + ')' if s['error'] else ''}, tools: "
                      + ", ".join(f"{n} [{r}]" for n, r in s["tools"]) for s in items)
